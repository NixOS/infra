#!/usr/bin/env python3

r"""
Usage: supervisor.py <database_file> <input_dir> <worker_socket>

This script has two responsibilities:

  * Watch all files in a directory for tasks to give to workers, and
    store those tasks in a priority queue.

  * Listen for requests from workers and hand out tasks.

The input directory is expected to contain files conforming to the
following:

  * The name of the file must match [^.]+\.[0-9]+\.txt(\.part)?

  * The numeric part of the file name should be an integer that
    increases whenever the file is recreated (such as the current Unix
    time, but the supervisor doesn't require that).

  * The .part suffix should be present if data is still being written
    to that file. When the file is complete, it should be renamed to
    lose the .part suffix.

  * The file should consist of lines that look like

    attribute_path old_ver new_ver optional_url

    (though in reality, the supervisor only cares that there are at
    least two fields; everything past the first space is passed on
    to the workers without the supervisor getting involved).

These files are produced by fetcher processes, and are referred to
as fetcher files or fetcher runs throughout this script.

Tasks are distributed to workers using a priority-tiered fair scheduler:

  * Tier 1: Fresh or changed versioned candidates (non-updatescript entries
    whose exact (attr_path, payload) has not yet been attempted) are
    dispatched ahead of periodic polls.
  * Tier 2: Periodic updatescript polls and eligible versioned retries, with
    two slots per ten dispatches reserved for polls and one for eligible
    retries. Outside reservations, versioned fetchers win ties over polls.
  * Exact-signature exponential backoff: When a non-updatescript
    (attr_path, payload) exits non-zero, retries back off exponentially
    (10d -> 20d -> 40d -> capped at 60d). A new/changed payload for the
    same attr_path immediately resets to Tier 1 with zero backoff.

The worker socket is a Unix stream socket that uses a line-based
protocol for communication. The following commands are expected:

    READY2 <request_id>
    DONE2 <completed_dispatch_id> <exit_code> <request_id>

The worker generates a unique request ID and reuses it until it receives
a reply. On a JOB response that ID becomes the job's dispatch ID.

The possible responses to either command are:

    NOJOBS
    JOB <attribute_path> <rest_of_line>

When a worker receives NOJOBS, it is expected to wait some period of
time before asking for jobs again (with a new READY2 request).

When a worker receives JOB, it is expected to complete that job and
then send a new DONE2 request to get the next job.

During a rolling upgrade the original READY and DONE <attr_path> <exit_code>
commands remain available. Untagged completions can only close untagged
jobs and never supply versioned failure history. A hard link to the live
socket at <worker_socket>.v2 advertises dispatch ID support to new workers.

This code has a unit test suite in supervisor_test.py.
"""

import asyncio
import contextlib
import functools
import hashlib
import os
import pathlib
import sqlite3
import sys
import time
from collections.abc import Callable, Generator, Iterable
from enum import Enum
from typing import (
    Concatenate,
    NamedTuple,
    ParamSpec,
    Protocol,
    TextIO,
    TypeVar,
    overload,
)

import asyncinotify

P = ParamSpec("P")
S = TypeVar("S")
T = TypeVar("T")
A_co = TypeVar("A_co", covariant=True)
B_co = TypeVar("B_co", covariant=True)
StorageSelf = TypeVar("StorageSelf", bound="Storage")


class Wrapped(Protocol[A_co, B_co]):
    """Protocol for result of `functools.wraps`"""

    @property
    def __wrapped__(self) -> A_co: ...

    @property
    def __call__(self) -> B_co: ...


CurMethod = Callable[Concatenate[S, sqlite3.Cursor, P], T]
WrappedCurMethod = Wrapped[CurMethod[S, P, T], Callable[P, T]]


JOB = b"JOB "
NOJOBS = b"NOJOBS\n"

UPDATESCRIPT_FETCHER = "updatescript"
BACKOFF_BASE_SECONDS = 10 * 86400
BACKOFF_MAX_SECONDS = 60 * 86400
IN_FLIGHT_EXCLUSION_SECONDS = 12 * 3600


class Tier(Enum):
    FRESH = ("q.is_updatescript = 0 AND q.is_attempted = 0", "last_started")
    # A poll shares the in-flight exclusion of every version for its attr.
    # Check the whole attribute, even when another retry sorts ahead of it.
    # Fresh inputs have ready_at = 0. A version in cooldown leaves the poll free.
    POLL = (
        """q.is_updatescript = 1 AND NOT EXISTS (
            SELECT 1 FROM queue AS v
            WHERE v.attr_path = q.attr_path AND v.is_updatescript = 0
              AND v.is_current = 1 AND v.is_dequeued = 0 AND v.ready_at <= :now
        )""",
        "last_started",
    )
    ANY_POLL = ("q.is_updatescript = 1", "last_started")
    RETRY = (
        "q.is_updatescript = 0 AND q.is_attempted = 1 AND q.ready_at <= :now",
        "ready_at",
    )


class Candidate(NamedTuple):
    fetcher_id: int
    attr_path: str
    payload: str
    ready: int | None
    jitter: int

    def sort_key(self) -> tuple[bool, int, int, str]:
        return self.ready is not None, self.ready or 0, self.jitter, self.attr_path


def compute_backoff_seconds(fail_count: int) -> int:
    """Return bounded exponential backoff duration in seconds for a failure streak."""
    if fail_count <= 0:
        return 0
    exponent = min(fail_count - 1, 10)
    return min(BACKOFF_BASE_SECONDS * (1 << exponent), BACKOFF_MAX_SECONDS)


def jitter_hash(data: str) -> int:
    """
    Deterministically produce a 32-bit integer from a string, not correlated
    with the sort order of the string.

    The implementation shouldn't matter but if it ever changes, the database
    queue will need to be recreated.
    """
    h = hashlib.md5(data.encode(), usedforsecurity=False)
    return int.from_bytes(h.digest()[:4], byteorder="little", signed=True)


class Storage:
    """
    Abstracts over the database that stores the supervisor state.

    Each fetcher file contributes a run and its queue entries. Partial
    indexes cover only the newest entry per fetcher and attribute path.
    The log records the latest start and outcome for each path. Dispatches
    retain the exact inputs of live jobs independently of file replacement.
    Payload history tracks completed versioned attempts and their deadlines.
    """

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    @overload
    @staticmethod
    def _cursor_method(
        fun: CurMethod[StorageSelf, P, T],
    ) -> WrappedCurMethod[StorageSelf, P, T]: ...

    @overload
    @staticmethod
    def _cursor_method(
        *,
        transaction: bool = False,
    ) -> Callable[
        [CurMethod[StorageSelf, P, T]], WrappedCurMethod[StorageSelf, P, T]
    ]: ...

    # NOTE: mypy <1.6 claims this implementation doesn't match the first
    # overload; it's wrong.
    @staticmethod
    def _cursor_method(
        fun: CurMethod[StorageSelf, P, T] | None = None,
        transaction: bool = False,
    ) -> (
        WrappedCurMethod[StorageSelf, P, T]
        | Callable[[CurMethod[StorageSelf, P, T]], WrappedCurMethod[StorageSelf, P, T]]
    ):
        def decorator(
            fun: CurMethod[StorageSelf, P, T],
        ) -> WrappedCurMethod[StorageSelf, P, T]:
            if transaction:

                def wrapper(self: StorageSelf, *args: P.args, **kwargs: P.kwargs) -> T:
                    with self._conn:
                        with contextlib.closing(self._conn.cursor()) as cur:
                            cur.execute("BEGIN IMMEDIATE")
                            return fun(self, cur, *args, **kwargs)

            else:

                def wrapper(self: StorageSelf, *args: P.args, **kwargs: P.kwargs) -> T:
                    with contextlib.closing(self._conn.cursor()) as cur:
                        return fun(self, cur, *args, **kwargs)

            return functools.wraps(fun)(wrapper)  # type: ignore

        return decorator if fun is None else decorator(fun)

    @_cursor_method
    def upgrade(self, cur: sqlite3.Cursor, version: int = 3) -> None:
        """
        Create or update the database schema.

        The database stores a version number to allow for future schema
        modifications. This function contains scripts for migrating to
        each version number from its immediate predecessor. Every script
        from the current database version to the target version is run.

        For testing purposes, the optional `version` parameter can be
        used to create a database at an earlier version of the schema.

        The `Storage` class documentation explains the current schema.
        """

        cur.execute("PRAGMA user_version")
        user_version = cur.fetchone()[0]
        if user_version < 1 <= version:
            # Here is as good a place as any: we're using backtick quotation
            # extensively in these statements as a way to protect against
            # having a token mistaken for a keyword. The standard SQL quotation
            # style for this purpose is double-quote, which SQLite supports,
            # but SQLite also interprets double-quoted identifiers as strings
            # if they are in a position where an identifier isn't expected;
            # this can suppress or obfuscate error messages when one has made a
            # syntax error. Backticks are nonstandard but used in MySQL and
            # supported by SQLite, and SQLite doesn't try to interpret
            # backtick-quoted tokens as anything other than identifiers.
            cur.executescript(
                """
                BEGIN;

                CREATE TABLE `fetchers` (
                    `fetcher_id` `integer` PRIMARY KEY AUTOINCREMENT,
                    `name` `text` NOT NULL UNIQUE
                ) STRICT;

                CREATE TABLE `fetcher_runs` (
                    `fetcher_id` `integer` NOT NULL REFERENCES `fetchers` (`fetcher_id`),
                    `run_started` `integer` NOT NULL,
                    `is_complete` `integer` NOT NULL DEFAULT 0,
                    PRIMARY KEY (`fetcher_id`, `run_started`)
                ) STRICT;

                CREATE INDEX `fetcher_run_started_index`
                ON `fetcher_runs` (`run_started`, `fetcher_id`);

                CREATE TRIGGER `fetcher_runs_delete`
                AFTER DELETE
                ON `fetcher_runs`
                BEGIN
                    DELETE FROM `fetchers`
                    WHERE `fetcher_id` = OLD.`fetcher_id`
                    AND (
                        SELECT `fetcher_id`
                        FROM `fetcher_runs`
                        WHERE `fetcher_id` = OLD.`fetcher_id`
                    ) IS NULL;
                END;

                CREATE TABLE `queue` (
                    `fetcher_id` `integer` NOT NULL,
                    `fetcher_run_started` `integer` NOT NULL,
                    `attr_path` `text` NOT NULL,
                    `payload` `text` NOT NULL,
                    `is_dequeued` `integer` NOT NULL DEFAULT 0,
                    `last_started` `integer`,
                    PRIMARY KEY (`fetcher_run_started`, `fetcher_id`, `attr_path`),
                    FOREIGN KEY (`fetcher_id`, `fetcher_run_started`)
                        REFERENCES `fetcher_runs` (`fetcher_id`, `run_started`)
                        ON DELETE CASCADE
                ) STRICT;

                CREATE INDEX `queue_order_index`
                ON `queue` (
                    `last_started` ASC,
                    `attr_path`,
                    `fetcher_id`,
                    `fetcher_run_started` DESC
                );

                CREATE INDEX `queue_attr_path_index`
                ON `queue` (`attr_path` ASC);

                CREATE TABLE `log` (
                    `attr_path` `text` PRIMARY KEY,
                    `started` `integer` NOT NULL,
                    `finished` `integer`,
                    `exit_code` `integer`
                ) STRICT, WITHOUT ROWID;

                CREATE TRIGGER `queue_insert_started`
                AFTER INSERT
                ON `queue`
                BEGIN
                    UPDATE `queue` SET
                        `last_started` = `started`
                    FROM `log`
                    WHERE
                        `log`.`attr_path` = NEW.`attr_path` AND
                        `queue`.`rowid` = NEW.`rowid`;
                END;

                CREATE TRIGGER `log_insert_started`
                AFTER INSERT
                ON `log`
                BEGIN
                    UPDATE `queue` SET
                        `last_started` = NEW.`started`
                    WHERE `queue`.`attr_path` = NEW.`attr_path`;
                END;

                CREATE TRIGGER `log_update_started`
                AFTER UPDATE OF `started`
                ON `log`
                BEGIN
                    UPDATE `queue` SET
                        `last_started` = NEW.`started`
                    WHERE `queue`.`attr_path` = NEW.`attr_path`;
                END;

                COMMIT;
                """
            )
        if user_version < 2 <= version:
            # We want to add some disorder to the initial order of packages;
            # dispatching packages that are alphabetically adjacent increases
            # the chances of parallel duplicates or getting stuck on a large
            # block of time-consuming packages.
            #
            # Unfortunately, to apply this jitter retroactively we need to
            # delete most of the rows already in the database.
            cur.executescript(
                """
                BEGIN;

                DELETE FROM `fetcher_runs`;
                DELETE FROM `log`;

                ALTER TABLE `queue`
                ADD COLUMN `order_jitter` `integer`;

                DROP INDEX `queue_order_index`;

                CREATE INDEX `queue_order_index`
                ON `queue` (
                    `last_started` ASC,
                    `order_jitter`,
                    `attr_path`,
                    `fetcher_id`,
                    `fetcher_run_started` DESC
                );

                COMMIT;
                """
            )
        if version >= 3 and user_version <= 3:
            # v2 always writes user_version = 2 on startup, even after a
            # rollback. Detect the physical schema before adding any columns.
            tables = {
                r[0]
                for r in cur.execute(
                    "SELECT name FROM sqlite_schema WHERE type = 'table'"
                )
            }
            if "dispatches" not in tables or user_version < 3:
                self._upgrade_scheduler(cur, tables)
        elif user_version < version:
            cur.execute(f"PRAGMA user_version = {version}")

    @staticmethod
    def _upgrade_scheduler(cur: sqlite3.Cursor, tables: set[str]) -> None:
        # Keep log compatible with v2's unqualified SELECT payload FROM
        # queue JOIN log. Dispatch identity and its exact input live separately.
        additions = ""
        if "payload_history" not in tables:
            additions = """
                ALTER TABLE queue ADD COLUMN is_updatescript INTEGER NOT NULL DEFAULT 0;
                ALTER TABLE queue ADD COLUMN is_attempted INTEGER NOT NULL DEFAULT 0;
                ALTER TABLE queue ADD COLUMN ready_at INTEGER NOT NULL DEFAULT 0;

                CREATE TABLE payload_history (
                    attr_path TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    fetcher TEXT,
                    last_finished INTEGER NOT NULL,
                    last_exit_code INTEGER NOT NULL,
                    fail_count INTEGER NOT NULL,
                    next_retry_at INTEGER NOT NULL,
                    PRIMARY KEY (attr_path, payload)
                ) STRICT, WITHOUT ROWID;

                CREATE TABLE scheduler_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    slot INTEGER NOT NULL
                ) STRICT, WITHOUT ROWID;
                INSERT INTO scheduler_state VALUES (1, 0);
            """
        elif "dispatches" not in tables:
            # Upgrade databases created by the first v3 implementation.
            additions = """
                ALTER TABLE log RENAME COLUMN payload TO job_payload;
                ALTER TABLE payload_history ADD COLUMN fetcher TEXT;
                ALTER TABLE scheduler_state RENAME COLUMN tier1_streak TO slot;
                DROP INDEX queue_tier1_index;
                DROP INDEX queue_tier2_versioned_index;
                DROP INDEX queue_updatescript_index;
                CREATE INDEX queue_order_index ON queue(
                    last_started, order_jitter, attr_path, fetcher_id, fetcher_run_started DESC
                );

                -- The draft triggers also advanced a retry's deadline when
                -- another fetcher ran for the same path. Restore v2 semantics.
                DROP TRIGGER queue_insert_started;
                DROP TRIGGER log_insert_started;
                DROP TRIGGER log_update_started;
                CREATE TRIGGER queue_insert_started AFTER INSERT ON queue BEGIN
                    UPDATE queue SET last_started = started FROM log
                    WHERE log.attr_path = NEW.attr_path AND queue.rowid = NEW.rowid;
                END;
                CREATE TRIGGER log_insert_started AFTER INSERT ON log BEGIN
                    UPDATE queue SET last_started = NEW.started WHERE attr_path = NEW.attr_path;
                END;
                CREATE TRIGGER log_update_started AFTER UPDATE OF started ON log BEGIN
                    UPDATE queue SET last_started = NEW.started WHERE attr_path = NEW.attr_path;
                END;
            """

        if "dispatches" not in tables:
            additions += """
                CREATE TABLE dispatches (
                    attr_path TEXT PRIMARY KEY REFERENCES log(attr_path) ON DELETE CASCADE,
                    dispatch_id TEXT NOT NULL UNIQUE,
                    fetcher TEXT NOT NULL,
                    payload TEXT NOT NULL
                ) STRICT, WITHOUT ROWID;
                CREATE TRIGGER expire_dispatch AFTER UPDATE OF started ON log
                BEGIN
                    DELETE FROM dispatches WHERE attr_path = NEW.attr_path;
                END;

                ALTER TABLE queue ADD COLUMN is_current INTEGER NOT NULL DEFAULT 1;
                CREATE INDEX IF NOT EXISTS queue_fetcher_attr_run_index
                    ON queue(fetcher_id, attr_path, fetcher_run_started DESC);

                -- Keep superseded rows out of all three hot indexes, even
                -- during overlapping fetches and out-of-order startup scans.
                CREATE TRIGGER queue_new_run AFTER INSERT ON queue
                BEGIN
                    UPDATE queue SET is_current = 0
                    WHERE fetcher_id = NEW.fetcher_id AND attr_path = NEW.attr_path
                      AND is_current = 1 AND fetcher_run_started < (
                          SELECT max(fetcher_run_started) FROM queue
                          WHERE fetcher_id = NEW.fetcher_id AND attr_path = NEW.attr_path
                      );
                END;
                CREATE TRIGGER queue_restore_run AFTER DELETE ON queue WHEN OLD.is_current = 1
                BEGIN
                    UPDATE queue SET is_current = 1 WHERE rowid = (
                        SELECT rowid FROM queue WHERE fetcher_id = OLD.fetcher_id
                        AND attr_path = OLD.attr_path ORDER BY fetcher_run_started DESC LIMIT 1
                    );
                END;

                CREATE INDEX queue_tier1_index
                    ON queue(last_started, order_jitter, attr_path, fetcher_id)
                    WHERE is_current = 1 AND is_dequeued = 0 AND is_updatescript = 0 AND is_attempted = 0;
                CREATE INDEX queue_tier2_versioned_index
                    ON queue(ready_at, order_jitter, attr_path, fetcher_id)
                    WHERE is_current = 1 AND is_dequeued = 0 AND is_updatescript = 0 AND is_attempted = 1;
                CREATE INDEX queue_updatescript_index
                    ON queue(last_started, order_jitter, attr_path, fetcher_id)
                    WHERE is_current = 1 AND is_dequeued = 0 AND is_updatescript = 1;
            """

        # Rebuild scheduling fields for legacy writes on every v2 -> v3
        # transition. A v2 log has no payload, so never infer a failed version
        # from an attribute's exit code alone.
        reconcile = """
            UPDATE queue AS q SET
                is_current = (q.fetcher_run_started = (
                    SELECT max(fetcher_run_started) FROM queue
                    WHERE fetcher_id = q.fetcher_id AND attr_path = q.attr_path
                )),
                is_updatescript = (f.name = 'updatescript'),
                is_attempted = 0,
                ready_at = 0
            FROM fetchers AS f WHERE q.fetcher_id = f.fetcher_id;

            UPDATE queue AS q SET
                is_attempted = 1, ready_at = max(h.last_finished, h.next_retry_at)
            FROM payload_history AS h
            WHERE q.attr_path = h.attr_path AND q.payload = h.payload AND q.is_updatescript = 0;
            PRAGMA user_version = 3;
            COMMIT;
        """
        cur.executescript("BEGIN IMMEDIATE;\n" + additions + reconcile)

    @_cursor_method
    def get_fetcher_runs(self, cur: sqlite3.Cursor) -> dict[tuple[str, int], bool]:
        """Return a set of fetcher runs known to the database."""
        cur.execute(
            """
            SELECT `name`, `run_started`, `is_complete`
            FROM `fetchers`
            JOIN `fetcher_runs` USING (`fetcher_id`)
            """
        )
        return {(r[0], r[1]): r[2] for r in cur}

    @_cursor_method
    def delete_fetcher_run(
        self, cur: sqlite3.Cursor, fetcher: str, run_started: int
    ) -> None:
        """Delete a fetcher run and all of its queue items."""
        cur.execute(
            """
            DELETE FROM `fetcher_runs`
            WHERE `fetcher_id` = (SELECT `fetcher_id` FROM `fetchers` WHERE `name` = ?)
            AND `run_started` = ?
            """,
            (fetcher, run_started),
        )

    @_cursor_method(transaction=True)
    def delete_fetcher_runs(
        self, cur: sqlite3.Cursor, fetchers: Iterable[tuple[str, int]]
    ) -> None:
        """Delete multiple fetcher runs and their queue items."""
        for fetcher, run_started in fetchers:
            self.delete_fetcher_run.__wrapped__(self, cur, fetcher, run_started)

    @_cursor_method(transaction=True)
    def upsert_fetcher_run(
        self,
        cur: sqlite3.Cursor,
        fetcher: str,
        run_started: int,
        is_complete: bool,
    ) -> None:
        """Add or update a fetcher."""
        cur.execute("INSERT OR IGNORE INTO `fetchers` (`name`) VALUES (?)", (fetcher,))
        cur.execute(
            """
            INSERT INTO `fetcher_runs` (`fetcher_id`, `run_started`, `is_complete`)
            VALUES ((SELECT `fetcher_id` FROM `fetchers` WHERE `name` = ?), ?, ?)
            ON CONFLICT DO UPDATE SET `is_complete` = excluded.`is_complete`
            """,
            (fetcher, run_started, is_complete),
        )

    @_cursor_method(transaction=True)
    def enqueue(
        self,
        cur: sqlite3.Cursor,
        fetcher: str,
        run_started: int,
        entries: list[tuple[str, str]],
    ) -> None:
        """
        Add entries for a given fetcher to the queue.

        The same attribute paths can appear multiple times in the queue
        with different payloads, but only once per fetcher run. Fetcher
        files shouldn't contain more than one line for a given attribute
        path, but if they do, the later line overwrites the earlier one.
        """
        cur.executemany(
            """
            INSERT INTO queue (
                fetcher_id, fetcher_run_started, attr_path, payload, order_jitter,
                is_updatescript, is_attempted, ready_at
            )
            SELECT f.fetcher_id, :run, :attr, :payload, :jitter,
                   f.name = 'updatescript', h.attr_path IS NOT NULL,
                   coalesce(max(h.last_finished, h.next_retry_at), 0)
            FROM fetchers AS f
            LEFT JOIN payload_history AS h
                ON f.name != 'updatescript' AND h.attr_path = :attr AND h.payload = :payload
            WHERE f.name = :fetcher
            ON CONFLICT DO UPDATE SET
                payload = excluded.payload,
                is_dequeued = CASE WHEN queue.payload != excluded.payload THEN 0 ELSE queue.is_dequeued END,
                is_attempted = excluded.is_attempted,
                ready_at = excluded.ready_at
            """,
            (
                {
                    "run": run_started,
                    "attr": a,
                    "payload": p,
                    "jitter": jitter_hash(a),
                    "fetcher": fetcher,
                }
                # A restart rereads every complete line in the .part file.
                # Apply only the final payload so an earlier duplicate can't
                # reset is_dequeued on an otherwise identical replay.
                for a, p in dict(entries).items()
            ),
        )

    @staticmethod
    def _pick(cur: sqlite3.Cursor, start_time: int, tier: Tier) -> Candidate | None:
        # Use literal predicates so SQLite can match the partial indexes.
        predicate, order = tier.value
        cur.execute(
            f"""
            SELECT q.fetcher_id, q.attr_path, q.payload, q.{order}, q.order_jitter
            FROM queue AS q LEFT JOIN log AS l USING (attr_path)
            WHERE q.is_current = 1 AND q.is_dequeued = 0 AND {predicate}
              AND (l.started IS NULL OR l.finished IS NOT NULL OR l.started < :cutoff)
            ORDER BY q.{order}, q.order_jitter, q.attr_path, q.fetcher_id
            LIMIT 1
            """,  # noqa: S608
            {
                "cutoff": start_time - IN_FLIGHT_EXCLUSION_SECONDS,
                "now": start_time,
            },
        )
        row = cur.fetchone()
        return Candidate(*row) if row else None

    def _choose(self, cur: sqlite3.Cursor, now: int, slot: int) -> Candidate | None:
        # A persistent ten-dispatch cycle. Empty reservations fall through
        # without wasting a worker. No counter advances on an empty queue.
        if slot in (4, 9):
            poll = self._pick(cur, now, Tier.POLL)
            if poll:
                return poll
            # When all waiting polls are blocked by versions, give a due
            # retry the slot so the poll can run as soon as it finishes.
            if self._pick(cur, now, Tier.ANY_POLL):
                return self._pick(cur, now, Tier.RETRY) or self._pick(
                    cur, now, Tier.FRESH
                )
        if slot == 8:
            retry = self._pick(cur, now, Tier.RETRY)
            if retry:
                return retry
        fresh = self._pick(cur, now, Tier.FRESH)
        if fresh:
            return fresh

        retry = self._pick(cur, now, Tier.RETRY)
        poll = self._pick(cur, now, Tier.POLL)
        if not retry or not poll:
            return retry or poll
        return retry if retry.sort_key() <= poll.sort_key() else poll

    @_cursor_method(transaction=True)
    def dequeue(
        self,
        cur: sqlite3.Cursor,
        start_time: int,
        dispatch_id: str | None,
        completed: tuple[str, int] | None = None,
    ) -> tuple[str, str] | None:
        """Acknowledge the previous job and assign the next in one transaction."""
        if dispatch_id is None:
            # Legacy workers know only the attribute. Never allow a delayed
            # DONE to finish a tagged assignment or infer a failed payload.
            if completed is not None:
                attr, code = completed
                cur.execute(
                    """UPDATE log SET finished = ?, exit_code = ?
                       WHERE attr_path = ? AND finished IS NULL
                         AND NOT EXISTS (SELECT 1 FROM dispatches WHERE attr_path = ?)""",
                    (start_time, code, attr, attr),
                )
                if not cur.rowcount:
                    return None
        else:
            # The worker reuses its request ID when a reply is lost, including
            # across a supervisor restart. Replay only a still-live assignment.
            cur.execute(
                """SELECT d.attr_path, d.payload, l.started FROM dispatches d
                   JOIN log l USING (attr_path) WHERE d.dispatch_id = ?""",
                (dispatch_id,),
            )
            existing = cur.fetchone()
            if existing:
                if existing[2] < start_time - IN_FLIGHT_EXCLUSION_SECONDS:
                    return None
                return existing[0], existing[1]

            if completed is not None:
                previous_id, exit_code = completed
                if not self.finish.__wrapped__(
                    self, cur, previous_id, start_time, exit_code
                ):
                    return None

        (slot,) = cur.execute(
            "SELECT slot FROM scheduler_state WHERE id = 1"
        ).fetchone()
        chosen = self._choose(cur, start_time, slot)
        if not chosen:
            return None

        fetcher_id, attr_path, payload, _, _ = chosen
        cur.execute(
            "UPDATE queue SET is_dequeued = 1 WHERE fetcher_id = ? AND attr_path = ?",
            (fetcher_id, attr_path),
        )
        cur.execute(
            """
            INSERT INTO log (attr_path, started) VALUES (?, ?)
            ON CONFLICT DO UPDATE SET started = excluded.started, finished = NULL, exit_code = NULL
            """,
            (attr_path, start_time),
        )
        if dispatch_id is not None:
            cur.execute(
                """INSERT INTO dispatches (attr_path, dispatch_id, fetcher, payload)
                   SELECT ?, ?, name, ? FROM fetchers WHERE fetcher_id = ? RETURNING fetcher""",
                (attr_path, dispatch_id, payload, fetcher_id),
            )
            (fetcher,) = cur.fetchone()
            if fetcher != UPDATESCRIPT_FETCHER:
                self._reset_changed_payload(cur, fetcher, attr_path, payload)
        cur.execute("UPDATE scheduler_state SET slot = (slot + 1) % 10 WHERE id = 1")
        return attr_path, payload

    @staticmethod
    def _reset_changed_payload(
        cur: sqlite3.Cursor, fetcher: str, attr_path: str, payload: str
    ) -> None:
        # A -> B -> A is a change. Retire the previous signature of this
        # source only. Independent GitHub and Repology reports may coexist.
        cur.execute(
            """DELETE FROM payload_history
               WHERE attr_path = ? AND fetcher = ? AND payload != ? RETURNING payload""",
            (attr_path, fetcher, payload),
        )
        for (previous,) in cur.fetchall():
            cur.execute(
                """UPDATE queue SET is_attempted = 0, ready_at = 0
                   WHERE attr_path = ? AND payload = ? AND is_updatescript = 0""",
                (attr_path, previous),
            )

    @_cursor_method(transaction=True)
    def finish(
        self, cur: sqlite3.Cursor, dispatch_id: str, finish_time: int, exit_code: int
    ) -> bool:
        """Consume a live dispatch exactly once, even if its queue file is gone."""
        cur.execute(
            """DELETE FROM dispatches WHERE dispatch_id = ?
               RETURNING attr_path, payload, fetcher""",
            (dispatch_id,),
        )
        job = cur.fetchone()
        if not job:
            return False
        attr_path, payload, fetcher = job
        cur.execute(
            "UPDATE log SET finished = ?, exit_code = ? WHERE attr_path = ?",
            (finish_time, exit_code, attr_path),
        )
        if fetcher == UPDATESCRIPT_FETCHER:
            return True

        fail_count = next_retry_at = 0
        if exit_code != 0:
            cur.execute(
                "SELECT fail_count FROM payload_history WHERE attr_path = ? AND payload = ?",
                (attr_path, payload),
            )
            previous_failure = cur.fetchone()
            fail_count = (previous_failure[0] if previous_failure else 0) + 1
            next_retry_at = finish_time + compute_backoff_seconds(fail_count)
        cur.execute(
            """
            INSERT OR REPLACE INTO payload_history (
                attr_path, payload, fetcher, last_finished, last_exit_code, fail_count, next_retry_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                attr_path,
                payload,
                fetcher,
                finish_time,
                exit_code,
                fail_count,
                next_retry_at,
            ),
        )
        cur.execute(
            """UPDATE queue SET is_attempted = 1, ready_at = ?
               WHERE attr_path = ? AND payload = ? AND is_updatescript = 0""",
            (max(finish_time, next_retry_at), attr_path, payload),
        )
        return True


async def listen_for_workers(storage: Storage, socket_path: pathlib.Path) -> None:
    """Open a Unix stream socket and handle requests from workers."""

    async def worker_connected(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            while True:
                line = await reader.readline()
                if line == b"":
                    break
                fields = line.split()
                completed = None
                match fields:
                    case [b"READY"]:
                        dispatch_id = None
                    case [b"DONE", attr, code] if code.isdigit():
                        dispatch_id = None
                        completed = attr.decode(), int(code)
                    case [b"READY2", request]:
                        dispatch_id = request.decode()
                    case [b"DONE2", previous, code, request] if code.isdigit():
                        dispatch_id = request.decode()
                        completed = previous.decode(), int(code)
                    case _:
                        writer.write(NOJOBS)
                        await writer.drain()
                        break

                entry = storage.dequeue(int(time.time()), dispatch_id, completed)
                if entry:
                    writer.write(
                        JOB + entry[0].encode() + b" " + entry[1].encode() + b"\n"
                    )
                else:
                    writer.write(NOJOBS)
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_unix_server(worker_connected, socket_path)
    # A rollback replaces the socket inode, invalidating the advertisement
    # even if the previous supervisor was killed without cleaning up.
    marker = socket_path.with_name(socket_path.name + ".v2")
    marker.unlink(missing_ok=True)
    marker.hardlink_to(socket_path)
    try:
        await server.serve_forever()
    finally:
        marker.unlink(missing_ok=True)


class FetcherDataWatcher:
    """
    Monitors a directory containing fetcher files and syncs them to
    storage.
    """

    _dir_events = asyncinotify.Mask.CREATE | asyncinotify.Mask.DELETE
    _file_events = asyncinotify.Mask.MODIFY | asyncinotify.Mask.MOVE_SELF

    class _FileDeleted(Exception):
        """A fetcher file was deleted."""

    class _FileMoved(Exception):
        """A fetcher file was moved."""

    def __init__(
        self,
        storage: Storage,
        fetcher_data_path: pathlib.Path,
        inotify: asyncinotify.Inotify,
    ) -> None:
        self._storage = storage
        self._fetcher_data_path = fetcher_data_path
        self._inotify = inotify
        self._gtors: dict[tuple[str, int], Generator[None, None, None]] = {}

    async def watch(self) -> None:
        """Start the watcher."""

        self._inotify.add_watch(self._fetcher_data_path, self._dir_events)

        try:
            known_fetcher_runs = self._storage.get_fetcher_runs()
            for path in self._fetcher_data_path.iterdir():
                if (that := self._parse_fetcher_filename(path.name)) is None:
                    continue
                name, run_started, is_complete = that
                if not known_fetcher_runs.pop((name, run_started), False):
                    self._on_fetcher(path, name, run_started, is_complete)
            self._storage.delete_fetcher_runs(known_fetcher_runs.keys())

            async for event in self._inotify:
                if event.path is None:
                    continue
                if (that := self._parse_fetcher_filename(event.path.name)) is None:
                    continue
                name, run_started, is_complete = that
                with contextlib.suppress(KeyError):
                    match event.mask:
                        case asyncinotify.Mask.CREATE:
                            self._on_fetcher(event.path, name, run_started, is_complete)
                        case asyncinotify.Mask.DELETE:
                            if not is_complete:
                                self._close_fetcher(
                                    name, run_started, self._FileDeleted()
                                )
                            self._storage.delete_fetcher_run(name, run_started)
                        case asyncinotify.Mask.MODIFY:
                            self._gtors[(name, run_started)].send(None)
                        case asyncinotify.Mask.MOVE_SELF:
                            self._close_fetcher(name, run_started, self._FileMoved())
        finally:
            with contextlib.suppress(KeyError):
                while True:
                    self._gtors.popitem()[1].close()

    def _on_fetcher(
        self,
        path: pathlib.Path,
        name: str,
        run_started: int,
        is_complete: bool,
    ) -> None:
        watch = None
        try:
            if not is_complete:
                watch = self._inotify.add_watch(path, self._file_events)
            file = path.open(encoding="utf-8")
        except FileNotFoundError:
            return
        self._storage.upsert_fetcher_run(name, run_started, is_complete)
        gtor = self._read_fetcher_file(file, watch, name, run_started)
        gtor.send(None)
        if is_complete:
            gtor.close()
        else:
            self._gtors[(name, run_started)] = gtor

    def _close_fetcher(self, name: str, run_started: int, ex: Exception) -> None:
        with contextlib.suppress(StopIteration):
            self._gtors.pop((name, run_started)).throw(ex)

    def _parse_fetcher_filename(self, name: str) -> tuple[str, int, bool] | None:
        match name.split("."):
            case [stem, run_started, "txt", "part"]:
                return stem, int(run_started), False
            case [stem, run_started, "txt"]:
                return stem, int(run_started), True
        return None

    def _read_fetcher_file(
        self,
        file: TextIO,
        watch: asyncinotify.Watch | None,
        name: str,
        run_started: int,
    ) -> Generator[None, None, None]:
        with file:
            try:
                while True:
                    self._storage.enqueue(
                        name,
                        run_started,
                        (yield from self._read_fetcher_lines(file)),
                    )
            except self._FileDeleted:
                pass
            except self._FileMoved:
                try:
                    target_path_stat = (
                        self._fetcher_data_path / f"{name}.{run_started}.txt"
                    ).stat()
                except FileNotFoundError:
                    pass
                else:
                    if target_path_stat.st_ino == os.stat(file.fileno()).st_ino:
                        for entries in self._read_fetcher_lines(file):
                            if entries is not None:
                                self._storage.enqueue(name, run_started, entries)
                            break
                        self._storage.upsert_fetcher_run(name, run_started, True)
                        assert watch is not None
                        self._inotify.rm_watch(watch)
                        return
                self._storage.delete_fetcher_run(name, run_started)

    def _read_fetcher_lines(
        self, file: TextIO
    ) -> Generator[None, None, list[tuple[str, str]]]:
        """
        Read all available complete lines from an open fetcher file.

        This is a generator, but not one that yields each line. It will
        *return* all lines as a non-empty list. If no complete lines are
        available, however, it will yield. Calling code should reenter
        the generator when more content becomes available, or use `yield
        from` to pass that responsibility outward.
        """
        entries: list[tuple[str, str]] = []
        while True:
            cookie = file.tell()
            line = file.readline()
            if line == "" or line[-1] != "\n":
                file.seek(cookie)
                if entries:
                    return entries
                yield
                continue
            match line.strip().split(" ", maxsplit=1):
                case [attr_path, payload]:
                    entries.append((attr_path, payload))
                case _:
                    print(f"Unexpected line in {file.name!r}: {line!r}")


async def main(
    db_path: pathlib.Path,
    fetcher_data_path: pathlib.Path,
    socket_path: pathlib.Path,
) -> None:
    """Run all supervisor responsibilities."""
    fetcher_data_path.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(sqlite3.connect(db_path, isolation_level=None)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        storage = Storage(conn)
        storage.upgrade()
        with asyncinotify.Inotify() as inotify:
            watcher = FetcherDataWatcher(storage, fetcher_data_path, inotify)
            await asyncio.gather(
                listen_for_workers(storage, socket_path),
                watcher.watch(),
            )


if __name__ == "__main__":
    asyncio.run(main(*[pathlib.Path(arg) for arg in sys.argv[1:4]]))
