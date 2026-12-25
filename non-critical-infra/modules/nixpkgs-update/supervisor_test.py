#!/usr/bin/env python3

"""
In-process unit and integration tests for supervisor.py. Uses temporary
directories and memory for all state; cleans up after itself; has no
dependencies beyond what's in the nix-shell directive above and
supervisor.py itself. Run with confidence.
"""

import asyncio
import contextlib
import pathlib
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
from collections import deque
from threading import Thread
from unittest.mock import patch

import scheduler_replay
import supervisor


def mkdtemp():
    return pathlib.Path(
        tempfile.mkdtemp(prefix="nix-community-infra-build02-supervisor-test-")
    )


class UsesFetchers:
    def fetcher(self, name):
        return self.fetchers_path / name

    def write_fetcher(self, name, text):
        if name.endswith(".txt"):
            # A complete file must already contain its data on CREATE.
            with tempfile.NamedTemporaryFile(
                dir=self.fetchers_path.parent, mode="w"
            ) as f:
                f.write(text)
                f.flush()
                self.fetcher(name).hardlink_to(f.name)
            return
        with self.fetcher(name).open("a") as f:
            f.write(text)
            f.flush()

    def finish_fetcher(self, name):
        self.fetcher(name).rename(self.fetcher(name.removesuffix(".part")))


class UsesDatabase:
    def connect(self):
        return contextlib.closing(sqlite3.connect(self.db_path, isolation_level=None))


class StorageTestCase(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:", isolation_level=None)
        self.enterContext(contextlib.closing(self.conn))
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.storage = supervisor.Storage(self.conn)
        self.storage.upgrade()

        self.jobs = {}
        self.next_id = 0

    def dequeue(self, now):
        self.next_id += 1
        token = str(self.next_id)
        job = self.storage.dequeue(now, token)
        if job is not None:
            self.jobs[job[0]] = token
        return job

    def finish(self, attr, now, exit_code):
        self.assertTrue(self.storage.finish(self.jobs.pop(attr), now, exit_code))

    def execute(self, *args):
        return self.conn.execute(*args)

    def assertDBContents(self, query, expected):
        self.assertEqual(set(self.execute(query).fetchall()), expected)

    def test_upsert_same_fetcher(self):
        self.storage.upsert_fetcher_run("f1", 100, False)
        self.storage.enqueue("f1", 100, [("alpha", "0 1")])
        self.storage.upsert_fetcher_run("f1", 100, True)
        self.assertDBContents(
            "SELECT `fetcher_id`, `attr_path`, `payload` from `queue`",
            {(1, "alpha", "0 1")},
        )

    def test_upsert_new_fetcher_generation(self):
        self.storage.upsert_fetcher_run("f1", 100, False)
        self.storage.enqueue("f1", 100, [("alpha", "0.1 1.0")])
        self.storage.upsert_fetcher_run("f1", 101, False)
        self.storage.enqueue("f1", 101, [("alpha", "0.1 1.1")])
        self.assertDBContents(
            "SELECT `fetcher_id`, `fetcher_run_started`, `attr_path`, `payload` from `queue`",
            {(1, 100, "alpha", "0.1 1.0"), (1, 101, "alpha", "0.1 1.1")},
        )

    def test_queue_insert_started(self):
        self.execute(
            """
            INSERT INTO `log` (`attr_path`, `started`)
            VALUES
                ('alpha', 103),
                ('charlie', 100)
            """
        )

        self.storage.upsert_fetcher_run("f1", 101, False)
        self.storage.upsert_fetcher_run("f2", 102, False)
        self.storage.enqueue("f1", 101, [("alpha", "0 1"), ("bravo", "0 1")])
        self.storage.enqueue("f2", 102, [("alpha", "1.2.3 1.2.4")])

        self.assertDBContents(
            "SELECT `attr_path`, `payload`, `last_started` FROM `queue`",
            {
                ("alpha", "0 1", 103),
                ("alpha", "1.2.3 1.2.4", 103),
                ("bravo", "0 1", None),
            },
        )

    def test_log_insert_started(self):
        self.storage.upsert_fetcher_run("f1", 100, False)
        self.storage.enqueue("f1", 100, [("alpha", "0 1"), ("bravo", "0 1")])

        self.execute("INSERT INTO `log` (`attr_path`, `started`) VALUES ('alpha', 101)")

        self.assertDBContents(
            "SELECT `attr_path`, `payload`, `last_started` FROM `queue`",
            {("alpha", "0 1", 101), ("bravo", "0 1", None)},
        )

    def test_log_update_started(self):
        self.execute("INSERT INTO `log` (`attr_path`, `started`) VALUES ('alpha', 100)")

        self.storage.upsert_fetcher_run("f1", 101, False)
        self.storage.upsert_fetcher_run("f2", 102, False)
        self.storage.enqueue("f1", 101, [("alpha", "0 1"), ("bravo", "0 1")])
        self.storage.enqueue("f2", 102, [("alpha", "1.2.3 1.2.4")])

        self.execute("UPDATE `log` SET `started` = 103 WHERE `attr_path` == 'alpha'")

        self.assertDBContents(
            "SELECT `attr_path`, `payload`, `last_started` FROM `queue`",
            {
                ("alpha", "0 1", 103),
                ("alpha", "1.2.3 1.2.4", 103),
                ("bravo", "0 1", None),
            },
        )

    def test_delete_fetcher_run_cleans_queue(self):
        self.storage.upsert_fetcher_run("f1", 100, False)
        self.storage.upsert_fetcher_run("f2", 101, False)
        self.storage.enqueue("f1", 100, [("alpha", "0 1")])
        self.storage.enqueue(
            "f2", 101, [("alpha", "1.2.3 1.2.4"), ("bravo", "0.1 0.1.1")]
        )
        self.storage.enqueue("f1", 100, [("charlie", "0 1")])

        self.storage.delete_fetcher_run("f1", 100)

        self.assertDBContents(
            "SELECT `fetcher_id`, `fetcher_run_started`, `attr_path`, `payload` FROM `queue`",
            {(2, 101, "alpha", "1.2.3 1.2.4"), (2, 101, "bravo", "0.1 0.1.1")},
        )

    def test_dequeue_and_finish(self):
        self.storage.upsert_fetcher_run("f1", 100, False)
        self.storage.upsert_fetcher_run("f2", 101, False)
        self.storage.enqueue("f1", 100, [("alpha", "0 1"), ("bravo", "0 1")])
        self.storage.enqueue(
            "f2", 101, [("alpha", "1.2.3 1.2.4"), ("charlie", "0.1 0.1.1")]
        )

        dequeued = {
            self.dequeue(102)[0],
            self.dequeue(103)[0],
            self.dequeue(104)[0],
        }
        self.assertEqual(dequeued, {"alpha", "bravo", "charlie"})
        self.assertEqual(
            self.dequeue(105), None
        )  # alpha is excluded because it's in flight
        self.finish("alpha", 105, 0)
        self.assertEqual(self.dequeue(105)[0], "alpha")
        self.assertEqual(self.dequeue(106), None)  # queue is truly empty

        self.storage.delete_fetcher_run("f2", 101)
        self.storage.upsert_fetcher_run("f2", 106, False)
        self.storage.enqueue(
            "f2", 106, [("alpha", "1.2.3 1.2.5"), ("bravo", "0.25 0.27")]
        )
        self.storage.enqueue("f1", 100, [("delta", "0 1")])

        self.assertEqual(self.dequeue(107), ("delta", "0 1"))
        self.assertEqual(self.dequeue(108), None)  # bravo is excluded
        self.finish("bravo", 108, 0)
        self.finish("charlie", 108, 0)
        self.finish("delta", 108, 0)
        self.assertEqual(self.dequeue(108), ("bravo", "0.25 0.27"))
        self.finish("alpha", 109, 0)
        self.assertEqual(self.dequeue(109), ("alpha", "1.2.3 1.2.5"))
        self.assertEqual(self.dequeue(110), None)

        self.storage.upsert_fetcher_run("f2", 106, True)
        self.storage.upsert_fetcher_run("f2", 110, False)
        self.storage.enqueue(
            "f2",
            110,
            [("alpha", "1.2.3 1.2.5"), ("bravo", "0.25 0.27"), ("charlie", "0.1 0.2")],
        )

        self.assertEqual(self.dequeue(111), ("charlie", "0.1 0.2"))
        self.assertEqual(self.dequeue(112), None)

    def test_exclusion_period(self):
        self.storage.upsert_fetcher_run("f1", 10000, False)
        self.storage.upsert_fetcher_run("f2", 10000, False)
        self.storage.enqueue("f1", 10000, [("alpha", "0 1")])
        self.storage.enqueue("f2", 10000, [("alpha", "1.0 1.1")])

        payloads = set()
        dequeued = self.dequeue(10000)
        self.assertEqual(dequeued[0], "alpha")
        payloads.add(dequeued[1])
        self.assertEqual(self.dequeue(10000), None)
        # Even though alpha hasn't finished, after enough time let the other
        # alpha task run anyway.
        dequeued = self.dequeue(60000)
        self.assertEqual(dequeued[0], "alpha")
        payloads.add(dequeued[1])
        self.assertEqual(payloads, {"0 1", "1.0 1.1"})

    def test_continue_old_fetcher(self):
        self.execute(
            """
            INSERT INTO `log` (`attr_path`, `started`, `finished`, `exit_code`)
            VALUES
                ('alpha', 103, 105, 0),
                ('bravo', 101, 106, 0),
                ('charlie', 102, 107, 0)
            """
        )
        self.storage.upsert_fetcher_run("f1", 110, False)
        self.storage.enqueue(
            "f1",
            110,
            [
                ("alpha", "0.1 0.2"),
                ("bravo", "0.1 0.2"),
                ("charlie", "0.1 0.2"),
                ("delta", "0.1 0.2"),
            ],
        )
        self.assertEqual(self.dequeue(111), ("delta", "0.1 0.2"))
        self.finish("delta", 111, 0)
        self.assertEqual(self.dequeue(112), ("bravo", "0.1 0.2"))
        self.finish("bravo", 111, 0)
        self.storage.upsert_fetcher_run("f1", 113, False)
        self.storage.enqueue(
            "f1",
            113,
            [
                ("alpha", "0.1 0.3"),
                ("bravo", "0.1 0.3"),
                ("delta", "0.1 0.3"),
            ],
        )
        self.assertEqual(self.dequeue(114), ("charlie", "0.1 0.2"))
        self.finish("charlie", 114, 0)
        self.assertEqual(self.dequeue(115), ("alpha", "0.1 0.3"))
        self.finish("alpha", 115, 0)
        self.assertEqual(self.dequeue(116), ("delta", "0.1 0.3"))
        self.finish("delta", 116, 0)
        self.assertEqual(self.dequeue(117), ("bravo", "0.1 0.3"))
        self.finish("bravo", 117, 0)
        self.assertEqual(self.dequeue(118), None)

    def test_tier1_fresh_release_jumps_ahead_of_stale_updatescript(self):
        # Seed stale updatescript packages (including one never started) and
        # a recently-started package that now has a fresh github release.
        self.execute(
            """
            INSERT INTO `log` (`attr_path`, `started`, `finished`, `exit_code`)
            VALUES
                ('stale-us', 100, 105, 0),
                ('fresh-gh', 9000, 9005, 0)
            """
        )
        self.storage.upsert_fetcher_run("updatescript", 10000, True)
        self.storage.upsert_fetcher_run("github", 10000, True)
        self.storage.enqueue(
            "updatescript",
            10000,
            [("never-run-us", "0 1"), ("stale-us", "0 1")],
        )
        self.storage.enqueue(
            "github",
            10000,
            [("fresh-gh", "1.0 1.1 https://github.com/org/pkg/releases")],
        )

        # Fresh versioned candidate must jump ahead of both never-run and stale
        # updatescript rows despite having a much newer last_started.
        self.assertEqual(
            self.dequeue(10100),
            ("fresh-gh", "1.0 1.1 https://github.com/org/pkg/releases"),
        )
        self.finish("fresh-gh", 10110, 0)
        # Once Tier 1 is empty, updatescript runs in last_started order.
        self.assertEqual(self.dequeue(10120), ("never-run-us", "0 1"))
        self.finish("never-run-us", 10130, 0)
        self.assertEqual(self.dequeue(10140), ("stale-us", "0 1"))

    def test_fair_share_prevents_updatescript_starvation(self):
        self.storage.upsert_fetcher_run("github", 1000, True)
        self.storage.upsert_fetcher_run("updatescript", 1000, True)
        self.storage.enqueue(
            "github",
            1000,
            [(f"gh-{i:02d}", f"1.0 1.{i} https://example.com/{i}") for i in range(12)],
        )
        self.storage.enqueue(
            "updatescript",
            1000,
            [(f"us-{i:02d}", "0 1") for i in range(5)],
        )

        dispatched = []
        now = 2000
        for _ in range(10):
            job = self.dequeue(now)
            self.assertIsNotNone(job)
            dispatched.append(job)
            self.finish(job[0], now + 1, 0)
            now += 2

        # With no retries, the pattern is 4 Tier 1 + 1 US
        # repeating: indices 4 and 9 must be updatescript.
        is_us = [payload == "0 1" for _, payload in dispatched]
        self.assertEqual(
            is_us,
            [False, False, False, False, True, False, False, False, False, True],
        )

    def test_exact_signature_exponential_backoff_cap_and_recovery(self):
        day = 86400
        payload = "1.0 1.1 https://github.com/org/pkg/releases"
        t = 1_000_000

        # Expected backoff steps: 10d -> 20d -> 40d -> 60d (capped) -> 60d
        expected_delays = [10 * day, 20 * day, 40 * day, 60 * day, 60 * day]
        for step, delay in enumerate(expected_delays, start=1):
            run_ts = t
            self.storage.upsert_fetcher_run("github", run_ts, True)
            self.storage.enqueue("github", run_ts, [("pkg", payload)])

            self.assertEqual(self.dequeue(t), ("pkg", payload))
            finish_t = t + 10
            self.finish("pkg", finish_t, 1)

            # Re-enqueue exact same payload in a new fetcher run right away.
            self.storage.upsert_fetcher_run("github", finish_t + 100, True)
            self.storage.enqueue("github", finish_t + 100, [("pkg", payload)])

            # Still in backoff just before the deadline.
            self.assertIsNone(
                self.dequeue(finish_t + delay - 1),
                f"step {step} should still be backed off",
            )
            # Eligible once the backoff expires (never permanently dropped).
            t = finish_t + delay

        # Retry succeeds at t: backoff resets to 0.
        self.assertEqual(self.dequeue(t), ("pkg", payload))
        self.finish("pkg", t + 10, 0)
        hist = self.execute(
            "SELECT `fail_count`, `next_retry_at` FROM `payload_history` WHERE `attr_path` = 'pkg' AND `payload` = ?",
            (payload,),
        ).fetchone()
        self.assertEqual(hist, (0, 0))

        # Re-enqueued unchanged payload after success is eligible in Tier 2
        # without failure backoff.
        self.storage.upsert_fetcher_run("github", t + 20, True)
        self.storage.enqueue("github", t + 20, [("pkg", payload)])
        self.assertEqual(self.dequeue(t + 30), ("pkg", payload))

    def test_payload_change_immediately_resets_backoff_to_tier1(self):
        day = 86400
        old_payload = "1.0 1.1 https://github.com/org/pkg/releases"
        new_payload = "1.0 1.2 https://github.com/org/pkg/releases"
        t = 1_000_000

        self.storage.upsert_fetcher_run("github", t, True)
        self.storage.enqueue("github", t, [("pkg", old_payload)])
        self.assertEqual(self.dequeue(t), ("pkg", old_payload))
        self.finish("pkg", t + 10, 1)

        # Confirm old payload is backed off for 10 days.
        self.storage.upsert_fetcher_run("github", t + 100, True)
        self.storage.enqueue("github", t + 100, [("pkg", old_payload)])
        self.assertIsNone(self.dequeue(t + day))

        # Now also add a stale updatescript row AND a new payload for pkg.
        self.storage.upsert_fetcher_run("updatescript", t + 200, True)
        self.storage.enqueue("updatescript", t + 200, [("other-us", "0 1")])
        self.storage.upsert_fetcher_run("github", t + 200, True)
        self.storage.enqueue("github", t + 200, [("pkg", new_payload)])

        # Changed payload immediately jumps to Tier 1 with zero backoff.
        self.assertEqual(self.dequeue(t + 250), ("pkg", new_payload))

    def test_updatescript_failures_do_not_trigger_backoff(self):
        t = 1_000_000
        self.storage.upsert_fetcher_run("updatescript", t, True)
        self.storage.enqueue("updatescript", t, [("pkg", "0 1")])
        self.assertEqual(self.dequeue(t), ("pkg", "0 1"))
        self.finish("pkg", t + 10, 1)

        # No payload_history row is created for updatescript.
        self.assertDBContents("SELECT * FROM `payload_history`", set())

        # Re-enqueued updatescript is immediately eligible on next cycle.
        self.storage.upsert_fetcher_run("updatescript", t + 100, True)
        self.storage.enqueue("updatescript", t + 100, [("pkg", "0 1")])
        self.assertEqual(self.dequeue(t + 200), ("pkg", "0 1"))

    def test_versioned_fetcher_beats_updatescript_regardless_of_fetcher_id(self):
        # Register updatescript FIRST so it gets a lower fetcher_id (1) than
        # repology (2), reproducing production where updatescript(3) < repology(1458).
        self.storage.upsert_fetcher_run("updatescript", 1000, True)
        self.storage.upsert_fetcher_run("repology", 1000, True)
        fids = dict(self.execute("SELECT `name`, `fetcher_id` FROM `fetchers`"))
        self.assertLess(fids["updatescript"], fids["repology"])

        # Case 1: Tier 1 tie (fresh repology vs updatescript).
        self.storage.enqueue("updatescript", 1000, [("pkg", "0 1")])
        self.storage.enqueue(
            "repology",
            1000,
            [("pkg", "1.0 1.1 https://repology.org/project/pkg/versions")],
        )
        self.assertEqual(
            self.dequeue(1010),
            ("pkg", "1.0 1.1 https://repology.org/project/pkg/versions"),
        )
        self.finish("pkg", 1020, 0)

        # Case 2: Tier 2 tie (both already attempted / same last_started).
        self.storage.upsert_fetcher_run("updatescript", 2000, True)
        self.storage.upsert_fetcher_run("repology", 2000, True)
        self.storage.enqueue("updatescript", 2000, [("pkg", "0 1")])
        self.storage.enqueue(
            "repology",
            2000,
            [("pkg", "1.0 1.1 https://repology.org/project/pkg/versions")],
        )
        self.assertEqual(
            self.dequeue(2010),
            ("pkg", "1.0 1.1 https://repology.org/project/pkg/versions"),
        )

    def test_crashed_worker_does_not_apply_backoff_and_respects_exclusion(self):
        payload = "1.0 1.1 https://github.com/org/pkg/releases"
        t = 1_000_000
        self.storage.upsert_fetcher_run("github", t, True)
        self.storage.enqueue("github", t, [("pkg", payload)])

        # Worker dequeues pkg and crashes (never sends DONE -> finished IS NULL).
        self.assertEqual(self.dequeue(t), ("pkg", payload))

        # New fetcher run re-enqueues the same payload 6 hours later.
        self.storage.upsert_fetcher_run("github", t + 21600, True)
        self.storage.enqueue("github", t + 21600, [("pkg", payload)])

        # Excluded during 12-hour in-flight window.
        self.assertIsNone(self.dequeue(t + 43200))
        # No false backoff recorded in payload_history.
        self.assertDBContents("SELECT * FROM `payload_history`", set())

        # Eligible again right after 12-hour exclusion window expires.
        self.assertEqual(self.dequeue(t + 43201), ("pkg", payload))

    def test_superseded_fetcher_run_not_dispatched(self):
        old_payload = "1.0 1.1 https://github.com/org/pkg/releases"
        backed_off_payload = "1.0 1.0.5 https://github.com/org/pkg/releases"
        t = 1_000_000

        # Put backed_off_payload into backoff first.
        self.storage.upsert_fetcher_run("github", t, True)
        self.storage.enqueue("github", t, [("pkg", backed_off_payload)])
        self.assertEqual(self.dequeue(t), ("pkg", backed_off_payload))
        self.finish("pkg", t + 5, 1)

        # Enqueue an older run with fresh payload, then a newer run from the
        # SAME fetcher that reverts to backed_off_payload.
        self.storage.upsert_fetcher_run("github", t + 100, True)
        self.storage.enqueue("github", t + 100, [("pkg", old_payload)])
        self.storage.upsert_fetcher_run("github", t + 200, True)
        self.storage.enqueue("github", t + 200, [("pkg", backed_off_payload)])

        # Superseded run (t+100) must NOT be dispatched because run t+200 is latest.
        self.assertIsNone(self.dequeue(t + 300))

        # Deleting the newer run restores run t+100 as latest.
        self.storage.delete_fetcher_run("github", t + 200)
        self.assertEqual(self.dequeue(t + 300), ("pkg", old_payload))

    def test_upgrade_from_v2_preserves_data_and_is_idempotent(self):
        conn = sqlite3.connect(":memory:", isolation_level=None)
        self.enterContext(contextlib.closing(conn))
        conn.execute("PRAGMA foreign_keys = ON")
        storage = supervisor.Storage(conn)
        storage.upgrade(version=2)

        # Populate v2 tables directly.
        conn.execute(
            "INSERT INTO `fetchers` (`fetcher_id`, `name`) VALUES (1, 'github'), (3, 'updatescript'), (1458, 'repology')"
        )
        conn.execute(
            "INSERT INTO `fetcher_runs` (`fetcher_id`, `run_started`, `is_complete`) VALUES (1, 500, 1), (3, 500, 1), (1458, 500, 1)"
        )
        conn.execute(
            "INSERT INTO `log` (`attr_path`, `started`, `finished`, `exit_code`) VALUES ('alpha', 100, 110, 1), ('beta', 200, 210, 0)"
        )
        conn.execute(
            """
            INSERT INTO `queue` (`fetcher_id`, `fetcher_run_started`, `attr_path`, `payload`, `is_dequeued`, `order_jitter`)
            VALUES
                (3, 500, 'alpha', '0 1', 0, 10),
                (1458, 500, 'beta', '1.0 1.1 https://repology.org/project/beta/versions', 0, 20),
                (1, 500, 'gamma', '2.0 2.1 https://github.com/org/gamma/releases', 0, 30)
            """
        )

        # Upgrade to v3 and verify idempotency.
        storage.upgrade()
        storage.upgrade()
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 3)
        self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")

        # All queue and log rows preserved, with is_updatescript backfilled.
        self.assertEqual(
            set(
                conn.execute(
                    "SELECT `attr_path`, `is_updatescript`, `last_started`, `ready_at` FROM `queue`"
                ).fetchall()
            ),
            {
                ("alpha", 1, 100, 0),
                ("beta", 0, 200, 0),
                ("gamma", 0, None, 0),
            },
        )
        self.assertEqual(conn.execute("SELECT count(*) FROM `log`").fetchone()[0], 2)

        # Fresh versioned rows jump ahead of updatescript immediately after upgrade.
        self.assertEqual(
            storage.dequeue(1000, "req0"),
            ("gamma", "2.0 2.1 https://github.com/org/gamma/releases"),
        )
        self.assertEqual(
            storage.dequeue(1001, "req1"),
            ("beta", "1.0 1.1 https://repology.org/project/beta/versions"),
        )
        self.assertEqual(storage.dequeue(1002, "req2"), ("alpha", "0 1"))

    def test_same_run_change_survives_completion_and_repeated_input(self):
        self.storage.upsert_fetcher_run("github", 1, False)
        self.storage.enqueue("github", 1, [("pkg", "1 2")])
        self.assertEqual(self.storage.dequeue(10, "first"), ("pkg", "1 2"))
        self.storage.enqueue("github", 1, [("pkg", "1 3")])
        self.assertIsNone(self.storage.dequeue(11, "busy"))
        self.assertEqual(
            self.storage.dequeue(12, "second", ("first", 1)), ("pkg", "1 3")
        )
        self.storage.finish("second", 13, 0)
        self.storage.enqueue("github", 1, [("pkg", "1 3")])
        self.assertIsNone(self.storage.dequeue(14, "repeat"))
        self.storage.enqueue("github", 1, [("pkg", "2 3")])
        self.assertEqual(self.storage.dequeue(15, "changed"), ("pkg", "2 3"))

    def test_reverted_version_is_fresh_after_intervening_attempt(self):
        for now, payload in enumerate(("1 2", "1 3", "1 2"), 1):
            self.storage.upsert_fetcher_run("github", now, True)
            self.storage.enqueue("github", now, [("pkg", payload)])
            self.assertEqual(self.dequeue(now), ("pkg", payload))
            self.finish("pkg", now, 1)
        self.assertDBContents(
            "SELECT payload, fail_count FROM payload_history", {("1 2", 1)}
        )

    def test_other_sources_and_blind_polls_do_not_clear_a_failure(self):
        for name, payload in (
            ("github", "1 2 url"),
            ("repology", "1 2 other"),
            ("updatescript", "0 1"),
        ):
            self.storage.upsert_fetcher_run(name, 1, True)
            self.storage.enqueue(name, 1, [("pkg", payload)])
            self.assertEqual(self.dequeue(10), ("pkg", payload))
            self.finish("pkg", 11, 1)
        self.storage.upsert_fetcher_run("github", 2, True)
        self.storage.enqueue("github", 2, [("pkg", "1 2 url")])
        self.assertIsNone(self.dequeue(12))

    def test_stale_completion_after_exclusion_cannot_finish_new_job(self):
        self.storage.upsert_fetcher_run("github", 1, True)
        self.storage.enqueue("github", 1, [("pkg", "1 2")])
        self.assertEqual(self.storage.dequeue(10, "old"), ("pkg", "1 2"))
        self.storage.upsert_fetcher_run("github", 2, True)
        self.storage.enqueue("github", 2, [("pkg", "1 3")])
        self.assertEqual(self.storage.dequeue(43211, "new"), ("pkg", "1 3"))
        self.assertIsNone(self.storage.dequeue(43212, "stale", ("old", 1)))
        self.assertDBContents("SELECT finished FROM log", {(None,)})
        self.assertDBContents("SELECT * FROM payload_history", set())
        self.assertTrue(self.storage.finish("new", 43213, 0))
        self.assertFalse(self.storage.finish("new", 43214, 1))
        self.assertDBContents(
            "SELECT payload, fail_count FROM payload_history", {("1 3", 0)}
        )

    def test_poll_slot_does_not_block_same_attribute_retry(self):
        self.storage.upsert_fetcher_run("github", 1, True)
        self.storage.enqueue("github", 1, [("pkg", "1 2")])
        self.dequeue(10)
        self.finish("pkg", 20, 1)
        self.storage.upsert_fetcher_run("github", 2, True)
        self.storage.enqueue("github", 2, [("pkg", "1 2"), ("fresh", "2 3")])
        self.storage.upsert_fetcher_run("updatescript", 2, True)
        self.storage.enqueue("updatescript", 2, [("pkg", "0 1")])
        self.execute("UPDATE scheduler_state SET slot = 4")
        self.assertEqual(self.dequeue(20 + 10 * 86400), ("pkg", "1 2"))

    def test_poll_reservation_skips_the_head_retry_when_another_poll_can_run(self):
        self.storage.upsert_fetcher_run("github", 1, True)
        self.storage.enqueue("github", 1, [("pkg", "1 2")])
        self.dequeue(10)
        self.finish("pkg", 20, 1)
        self.storage.upsert_fetcher_run("github", 2, True)
        self.storage.enqueue("github", 2, [("pkg", "1 2")])
        self.execute(
            "INSERT INTO log (attr_path, started, finished) VALUES ('other', 30, 31)"
        )
        self.storage.upsert_fetcher_run("updatescript", 2, True)
        self.storage.enqueue("updatescript", 2, [("pkg", "0 1"), ("other", "0 1")])
        self.execute("UPDATE scheduler_state SET slot = 4")
        due = 20 + 10 * 86400
        self.assertEqual(self.dequeue(due), ("other", "0 1"))
        self.assertEqual(self.dequeue(due), ("pkg", "1 2"))

    def enqueue_due_retries(self):
        for now, attr in [(10, "earlier"), (20, "shared")]:
            self.storage.upsert_fetcher_run("repology", now, True)
            self.storage.enqueue("repology", now, [(attr, "1 2")])
            self.assertEqual(self.dequeue(now), (attr, "1 2"))
            self.finish(attr, now + 1, 1)
        self.storage.upsert_fetcher_run("repology", 30, True)
        self.storage.enqueue("repology", 30, [("earlier", "1 2"), ("shared", "1 2")])
        self.storage.upsert_fetcher_run("updatescript", 30, True)
        return 10 * 86400 + 60

    def test_poll_cannot_pass_a_non_head_retry(self):
        due = self.enqueue_due_retries()
        self.storage.enqueue("updatescript", 30, [("shared", "0 1")])
        self.assertEqual(self.dequeue(due), ("earlier", "1 2"))
        self.assertEqual(self.dequeue(due), ("shared", "1 2"))
        self.assertIsNone(self.dequeue(due))
        self.finish("shared", due + 1, 0)
        self.assertEqual(self.dequeue(due + 1), ("shared", "0 1"))

    def test_reserved_slots_skip_all_conflicting_polls(self):
        due = self.enqueue_due_retries()
        self.storage.enqueue("repology", 30, [("fresh", "1 3")])
        self.storage.enqueue(
            "updatescript",
            30,
            [(attr, "0 1") for attr in ("earlier", "shared", "fresh", "free", "later")],
        )
        self.execute("UPDATE queue SET last_started = 40 WHERE attr_path = 'free'")
        self.execute("UPDATE queue SET last_started = 50 WHERE attr_path = 'later'")
        for slot, attr in [(4, "free"), (9, "later")]:
            self.execute("UPDATE scheduler_state SET slot = ?", (slot,))
            self.assertEqual(self.dequeue(due), (attr, "0 1"))

    def test_cooldown_does_not_block_poll_for_same_attr(self):
        due = self.enqueue_due_retries()
        self.storage.enqueue("updatescript", 30, [("shared", "0 1")])
        self.assertEqual(self.dequeue(due - 40), ("shared", "0 1"))

    def test_due_retry_wins_over_poll_for_same_package(self):
        for run in (1, 2):
            self.storage.upsert_fetcher_run("repology", run, True)
            self.storage.enqueue("repology", run, [("pkg", "1 2")])
            if run == 1:
                self.dequeue(10)
                self.finish("pkg", 20, 1)
        self.storage.upsert_fetcher_run("updatescript", 2, True)
        self.storage.enqueue("updatescript", 2, [("pkg", "0 1")])
        self.assertEqual(self.dequeue(20 + 10 * 86400), ("pkg", "1 2"))

    def test_due_retries_and_polls_get_slots_across_refreshes(self):
        self.storage.upsert_fetcher_run("github", 1, True)
        self.storage.enqueue("github", 1, [("pkg", "1 2")])
        self.dequeue(10)
        self.finish("pkg", 20, 1)
        chosen = []
        for cycle in range(2):
            now = 20 + 10 * 86400 + cycle * 43200
            self.storage.upsert_fetcher_run("github", now, True)
            self.storage.enqueue(
                "github",
                now,
                [("pkg", "1 2")] + [(f"fresh-{i}", f"1 {now}") for i in range(10)],
            )
            self.storage.upsert_fetcher_run("updatescript", now, True)
            self.storage.enqueue("updatescript", now, [("poll", "0 1")])
            for name, run in self.storage.get_fetcher_runs():
                if run < now:
                    self.storage.delete_fetcher_run(name, run)
            for i in range(5):
                attr, _ = self.dequeue(now + i)
                chosen.append(attr)
                self.finish(attr, now + i, 0)
        self.assertEqual(chosen.count("poll"), 2)
        self.assertEqual(chosen.count("pkg"), 1)

    def test_rollback_and_reupgrade_with_legacy_writes(self):
        self.storage.upsert_fetcher_run("github", 1, True)
        self.storage.enqueue("github", 1, [("pkg", "1 2")])
        self.dequeue(10)
        self.finish("pkg", 11, 1)

        # v2 resets user_version and supplies no scheduling fields on insert.
        self.execute("PRAGMA user_version = 2")
        self.storage.upsert_fetcher_run("updatescript", 2, True)
        self.storage.upsert_fetcher_run("github", 2, True)
        self.execute("""
            INSERT INTO queue (fetcher_id, fetcher_run_started, attr_path, payload, order_jitter)
            SELECT fetcher_id, 2, 'pkg', '1 2', 2 FROM fetchers WHERE name = 'github'
            UNION ALL SELECT fetcher_id, 2, 'poll', '0 1', 1 FROM fetchers WHERE name = 'updatescript'
        """)
        # Keep the original unqualified projection. A log.payload column breaks it.
        result = self.execute("""
            SELECT fetcher_id, attr_path, payload FROM queue LEFT JOIN log USING (attr_path)
            GROUP BY last_started, order_jitter, attr_path, fetcher_id
            HAVING is_dequeued = 0 AND (TRUE OR max(fetcher_run_started))
            ORDER BY last_started, order_jitter, attr_path, fetcher_id LIMIT 1
        """).fetchone()
        self.assertEqual(result[1:], ("poll", "0 1"))
        self.execute("UPDATE queue SET is_dequeued = 1 WHERE attr_path = 'poll'")
        self.execute(
            "INSERT INTO log (attr_path, started, finished, exit_code) VALUES ('poll', 12, 13, 0)"
        )
        self.storage.upgrade()
        self.storage.upgrade()
        self.assertDBContents(
            "SELECT is_updatescript, is_dequeued FROM queue WHERE attr_path = 'poll'",
            {(1, 1)},
        )
        self.assertIsNone(self.dequeue(14))
        self.assertEqual(self.dequeue(11 + 10 * 86400), ("pkg", "1 2"))
        self.assertEqual(self.execute("PRAGMA integrity_check").fetchone(), ("ok",))

    def test_concurrent_six_workers_wal(self):
        # Verify 6 concurrent worker threads sharing a SQLite WAL database
        # never receive overlapping in-flight attr_paths or SQLITE_BUSY errors.
        with tempfile.TemporaryDirectory() as td:
            db_path = pathlib.Path(td) / "wal.db"
            init_conn = sqlite3.connect(db_path, isolation_level=None)
            init_conn.execute("PRAGMA journal_mode = WAL")
            init_conn.execute("PRAGMA foreign_keys = ON")
            init_conn.execute("PRAGMA busy_timeout = 5000")
            init_storage = supervisor.Storage(init_conn)
            init_storage.upgrade()
            init_storage.upsert_fetcher_run("github", 1000, True)
            init_storage.upsert_fetcher_run("updatescript", 1000, True)
            init_storage.enqueue(
                "github",
                1000,
                [
                    (f"pkg-{i:03d}", f"1.0 1.{i} https://example.com/{i}")
                    for i in range(60)
                ],
            )
            init_storage.enqueue(
                "updatescript",
                1000,
                [(f"us-{i:03d}", "0 1") for i in range(60)],
            )
            init_conn.close()

            in_flight: set[str] = set()
            seen: list[tuple[str, str]] = []
            errors: list[BaseException] = []
            lock = threading.Lock()

            def worker_loop(worker_id: int) -> None:
                try:
                    conn = sqlite3.connect(db_path, isolation_level=None)
                    conn.execute("PRAGMA foreign_keys = ON")
                    conn.execute("PRAGMA busy_timeout = 5000")
                    storage = supervisor.Storage(conn)
                    now = 2000 + worker_id
                    while True:
                        dispatch_id = f"{worker_id}-{now}"
                        job = storage.dequeue(now, dispatch_id)
                        if job is None:
                            break
                        attr_path, _payload = job
                        with lock:
                            self.assertNotIn(attr_path, in_flight)
                            in_flight.add(attr_path)
                            seen.append(job)
                        time.sleep(0.001)
                        exit_code = (
                            1
                            if attr_path.startswith("pkg-")
                            and int(attr_path[-1]) % 2 == 0
                            else 0
                        )
                        with lock:
                            in_flight.remove(attr_path)
                        self.assertTrue(storage.finish(dispatch_id, now + 1, exit_code))
                        now += 10
                    conn.close()
                except (sqlite3.Error, AssertionError) as exc:  # pragma: no cover
                    with lock:
                        errors.append(exc)

            threads = [Thread(target=worker_loop, args=(i,)) for i in range(6)]
            for th in threads:
                th.start()
            for th in threads:
                th.join()

            self.assertEqual(errors, [])
            self.assertEqual(len(seen), 120)
            self.assertEqual(len(set(seen)), 120)


class SupervisorTestCase(unittest.TestCase, UsesDatabase, UsesFetchers):
    def setUp(self):
        self.playground = mkdtemp()
        self.fetchers_path = self.playground / "~fetchers"
        self.db_path = self.playground / "state.db"
        self.socket_path = self.playground / "work.sock"
        self.marker = 0

    def sync(self):
        # inotify delivers events in order. Wait until the watcher reads a
        # marker after our writes, without creating an extra fetcher run.
        self.marker += 1
        self.processed = threading.Event()
        self.fetcher(f"sync-{self.marker}").touch()
        self.assertTrue(self.processed.wait(5), "watcher did not reach marker")

    def tearDown(self):
        shutil.rmtree(self.playground)

    def assertDBContents(self, query, expected):
        with self.connect() as conn:
            self.assertEqual(set(conn.execute(query).fetchall()), expected)

    def worker_request(self, msg):
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(5)
            sock.connect(str(self.socket_path))
            sock.send(msg)
            sock.shutdown(socket.SHUT_WR)
            return sock.recv(4096)

    @contextlib.contextmanager
    def supervisor(self):
        parse = supervisor.FetcherDataWatcher._parse_fetcher_filename  # noqa: SLF001

        def observe(watcher, name):
            if name == f"sync-{self.marker}":
                # The marker may be seen midway through the startup scan.
                # Signal only after that scan has yielded to the event loop.
                asyncio.get_running_loop().call_soon(self.processed.set)
            return parse(watcher, name)

        self.socket_path.unlink(missing_ok=True)
        with (
            patch.object(
                supervisor.FetcherDataWatcher, "_parse_fetcher_filename", observe
            ),
            contextlib.closing(asyncio.new_event_loop()) as event_loop,
        ):

            def thread_target():
                asyncio.set_event_loop(event_loop)
                with contextlib.suppress(asyncio.CancelledError):
                    event_loop.run_until_complete(
                        supervisor.main(
                            self.db_path, self.fetchers_path, self.socket_path
                        )
                    )

            supervisor_thread = Thread(target=thread_target)
            supervisor_thread.start()

            def cancel_all():
                for task in asyncio.all_tasks():
                    task.cancel()

            try:
                deadline = time.monotonic() + 5.0
                while not self.socket_path.exists() and time.monotonic() < deadline:
                    time.sleep(0.005)
                self.assertTrue(self.socket_path.exists())
                self.sync()
                yield
                self.sync()
            finally:
                event_loop.call_soon_threadsafe(cancel_all)
                supervisor_thread.join()

    def test_enqueue_from_nothing(self):
        with self.supervisor():
            self.write_fetcher("f1.100.txt.part", "alpha 0 1\n")
            self.sync()
            self.write_fetcher("f1.100.txt.part", "bravo 0 1\n")

        self.assertDBContents(
            "SELECT `fetcher_id`, `attr_path`, `payload` FROM `queue`",
            {(1, "alpha", "0 1"), (1, "bravo", "0 1")},
        )

    def test_enqueue_from_existing_files(self):
        self.fetchers_path.mkdir()
        self.write_fetcher("f1.100.txt", "alpha 0 1\n")
        with self.supervisor():
            pass

        self.assertDBContents(
            "SELECT `fetcher_id`, `attr_path`, `payload` FROM `queue`",
            {(1, "alpha", "0 1")},
        )

    def test_delete_existing_files(self):
        self.fetchers_path.mkdir()
        self.write_fetcher("f1.100.txt", "alpha 0 1\n")
        with self.supervisor():
            self.fetcher("f1.100.txt").unlink()

        self.assertDBContents("SELECT * FROM `queue`", set())

    def test_append_existing_files(self):
        self.fetchers_path.mkdir()
        self.write_fetcher("f1.100.txt.part", "alpha 0 1\n")
        with self.supervisor():
            self.assertDBContents(
                "SELECT `fetcher_id`, `attr_path`, `payload` FROM `queue`",
                {(1, "alpha", "0 1")},
            )
            self.write_fetcher("f1.100.txt.part", "bravo 0 1\n")

        self.assertDBContents(
            "SELECT `fetcher_id`, `attr_path`, `payload` FROM `queue`",
            {(1, "alpha", "0 1"), (1, "bravo", "0 1")},
        )

    def test_replace_existing_files(self):
        self.fetchers_path.mkdir()
        self.write_fetcher("f1.100.txt.part", "alpha 0 1\n")
        self.write_fetcher("f2.101.txt.part", "bravo 0 1\n")
        with self.supervisor():
            self.assertDBContents(
                "SELECT `attr_path` FROM `queue`", {("alpha",), ("bravo",)}
            )
            self.finish_fetcher("f1.100.txt.part")
            self.write_fetcher("f1.102.txt.part", "charlie 0 1\n")
            self.sync()
            self.assertDBContents(
                "SELECT `attr_path` FROM `queue`",
                {("alpha",), ("bravo",), ("charlie",)},
            )

            self.fetcher("f1.100.txt").unlink()

        self.assertDBContents(
            "SELECT `attr_path` FROM `queue`", {("bravo",), ("charlie",)}
        )

    def test_append_partial_chunks(self):
        self.fetchers_path.mkdir()
        self.write_fetcher("f1.100.txt.part", "al")
        with self.supervisor():
            self.write_fetcher("f1.100.txt.part", "pha 0 1\n")
            self.sync()
            self.assertDBContents(
                "SELECT `fetcher_id`, `attr_path`, `payload` FROM `queue`",
                {(1, "alpha", "0 1")},
            )
            self.write_fetcher("f1.100.txt.part", "bra")
            self.sync()
            self.write_fetcher("f1.100.txt.part", "vo ")
            self.sync()
            self.write_fetcher("f1.100.txt.part", "0 1")
            self.sync()
            self.assertDBContents(
                "SELECT `fetcher_id`, `attr_path`, `payload` FROM `queue`",
                {(1, "alpha", "0 1")},
            )
            self.write_fetcher("f1.100.txt.part", "\n")

        self.assertDBContents(
            "SELECT `fetcher_id`, `attr_path`, `payload` FROM `queue`",
            {(1, "alpha", "0 1"), (1, "bravo", "0 1")},
        )

    def test_delete_between_runs(self):
        with self.supervisor():
            self.write_fetcher("f1.100.txt", "alpha 0 1\n")
            self.write_fetcher("f2.101.txt", "bravo 0 1\n")

        self.fetcher("f1.100.txt").unlink()

        with self.supervisor():
            pass

        self.assertDBContents(
            "SELECT `fetcher_id`, `attr_path`, `payload` FROM `queue`",
            {(2, "bravo", "0 1")},
        )

    def test_replace_between_runs(self):
        with self.supervisor():
            self.write_fetcher("f1.100.txt", "alpha 0 1\n")
            self.sync()
            self.write_fetcher("f2.101.txt", "bravo 0 1\n")

        self.fetcher("f1.100.txt").unlink()
        self.write_fetcher("f1.102.txt", "charlie 0 1\n")

        with self.supervisor():
            pass

        self.assertDBContents(
            "SELECT `fetcher_id`, `fetcher_run_started`, `attr_path`, `payload` FROM `queue`",
            {(2, 101, "bravo", "0 1"), (1, 102, "charlie", "0 1")},
        )

    def test_append_between_runs(self):
        with self.supervisor():
            self.write_fetcher("f1.100.txt.part", "alpha 0 1\n")

        self.write_fetcher("f1.100.txt.part", "bravo 0 1\n")

        with self.supervisor():
            pass

        self.assertDBContents(
            "SELECT `fetcher_id`, `attr_path`, `payload` FROM `queue`",
            {(1, "alpha", "0 1"), (1, "bravo", "0 1")},
        )

    def test_worker_empty(self):
        with self.supervisor():
            msg = self.worker_request(b"READY2 empty\n")
            self.assertEqual(msg, supervisor.NOJOBS)

    def test_worker(self):
        self.fetchers_path.mkdir()
        self.write_fetcher(
            "f1.100.txt.part", "\n".join(["alpha 0 1", "bravo 0 1", "charlie 0 1", ""])
        )
        self.write_fetcher(
            "f2.100.txt.part",
            "\n".join(["alpha 0.1 1.0", "charlie 3.0 3.1", "delta 0.2 0.2.1", ""]),
        )

        with self.supervisor():
            with self.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO `log` (`attr_path`, `started`, `finished`, `exit_code`)
                    VALUES
                        ('alpha', 100, 105, 0),
                        ('bravo', 120, 125, 0),
                        ('charlie', 110, 115, 1)
                    """
                )
            msg = self.worker_request(b"READY2 d\n")
            self.assertEqual(msg, supervisor.JOB + b"delta 0.2 0.2.1\n")
            msg = self.worker_request(b"READY2 a\n")
            self.assertTrue(msg.startswith(supervisor.JOB + b"alpha "))
            msg = self.worker_request(b"READY2 c\n")
            self.assertTrue(msg.startswith(supervisor.JOB + b"charlie "))
            msg = self.worker_request(b"DONE2 d 1 b\n")
            self.assertTrue(msg.startswith(supervisor.JOB + b"bravo "))
            msg = self.worker_request(b"DONE2 c 0 c2\n")
            self.assertTrue(msg.startswith(supervisor.JOB + b"charlie "))
            msg = self.worker_request(b"DONE2 b 0 idle\n")
            self.assertEqual(msg, supervisor.NOJOBS)
            self.write_fetcher("f1.100.txt.part", "echo 0 1\n")
            self.sync()
            msg = self.worker_request(b"DONE2 c2 0 e\n")
            self.assertEqual(msg, supervisor.JOB + b"echo 0 1\n")

        self.assertDBContents(
            "SELECT `attr_path`, `exit_code` FROM `log`",
            {
                ("alpha", None),
                ("bravo", 0),
                ("charlie", 0),
                ("delta", 1),
                ("echo", None),
            },
        )

    def test_partial_file_replay_keeps_last_duplicate_completed(self):
        self.fetchers_path.mkdir()
        self.write_fetcher("github.100.txt.part", "pkg 1 2\npkg 1 3\n")
        with self.supervisor():
            self.assertEqual(self.worker_request(b"READY2 one\n"), b"JOB pkg 1 3\n")
            self.assertEqual(
                self.worker_request(b"DONE2 one 0 two\n"), supervisor.NOJOBS
            )
        with self.supervisor():
            self.assertEqual(self.worker_request(b"READY2 three\n"), supervisor.NOJOBS)

    def test_legacy_worker_during_upgrade(self):
        self.fetchers_path.mkdir()
        self.write_fetcher("github.100.txt", "pkg 1 2\n")
        with self.supervisor():
            self.assertTrue(self.socket_path.samefile(self.playground / "work.sock.v2"))
            self.assertEqual(self.worker_request(b"READY\n"), b"JOB pkg 1 2\n")
            self.write_fetcher("github.200.txt", "pkg 1 3\n")
            self.sync()
            self.assertEqual(self.worker_request(b"READY2 other\n"), supervisor.NOJOBS)
        with self.supervisor():
            self.assertEqual(self.worker_request(b"DONE pkg 1\n"), b"JOB pkg 1 3\n")
            self.assertEqual(self.worker_request(b"DONE pkg 0\n"), supervisor.NOJOBS)
            self.assertDBContents("SELECT exit_code FROM log", {(0,)})
            self.assertDBContents("SELECT * FROM payload_history", set())

    @unittest.skipUnless(shutil.which("socat"), "requires socat")
    def test_bash_worker_negotiates_live_socket_only(self):
        # Simulate rollback with a stale advertisement pointing at a
        # different inode. Exercise the worker's actual socket transport.
        self.fetchers_path.mkdir()
        self.write_fetcher("github.100.txt", "old 1 2\n")
        with self.supervisor():
            marker = self.playground / "work.sock.v2"
            marker.unlink()
            marker.touch()
            self.run_worker()
            self.assertDBContents("SELECT attr_path, exit_code FROM log", {("old", 1)})
            self.assertDBContents("SELECT * FROM payload_history", set())
            marker.unlink()
            marker.hardlink_to(self.socket_path)
            self.write_fetcher("github.200.txt", "new 1 2\n")
            self.sync()
            self.run_worker()
            self.assertDBContents(
                "SELECT attr_path, fail_count FROM payload_history", {("new", 1)}
            )

    def run_worker(self):
        worker = pathlib.Path(__file__).with_name("worker.bash").read_text()
        worker = worker.replace(
            "/run/nixpkgs-update-supervisor/work.sock", '"$PWD/work.sock"'
        )
        stub = """
            set -eu
            LOGS_DIRECTORY=$PWD WORKER_NAME=test XDG_CACHE_HOME=$PWD NIXPKGS_UPDATE_BIN=false
            rotatelogs() { cat >&3; }
            sleep() { if [[ $1 == 60 ]]; then exit 0; else exit 1; fi; }
            exec 3>&2
        """
        subprocess.run(
            ["bash", "-c", stub + worker], cwd=self.playground, check=True, timeout=10
        )

    def test_replayed_completion_recovers_lost_reply_after_restart(self):
        self.fetchers_path.mkdir()
        self.write_fetcher("github.100.txt", "pkg 1 2\n")
        with self.supervisor():
            self.assertEqual(self.worker_request(b"READY2 one\n"), b"JOB pkg 1 2\n")
            self.assertEqual(self.worker_request(b"READY2 one\n"), b"JOB pkg 1 2\n")
            self.write_fetcher("github.200.txt", "pkg 1 3\n")
            self.sync()
            # Discard the reply as though socat timed out after commit.
            self.assertEqual(
                self.worker_request(b"DONE2 one 1 two\n"), b"JOB pkg 1 3\n"
            )
        with self.supervisor():
            self.assertEqual(
                self.worker_request(b"DONE2 one 1 two\n"), b"JOB pkg 1 3\n"
            )
            self.assertEqual(
                self.worker_request(b"DONE2 one 1 stale\n"), supervisor.NOJOBS
            )
            self.assertEqual(self.worker_request(b"DONE pkg 1\n"), supervisor.NOJOBS)
            self.assertDBContents("SELECT finished FROM log", {(None,)})
            # The new version retired the old signature at dispatch. No
            # failure should be recorded against this still-running version.
            self.assertDBContents("SELECT * FROM payload_history", set())
            self.assertDBContents("SELECT slot FROM scheduler_state", {(2,)})
            self.assertEqual(
                self.worker_request(b"DONE2 two 0 three\n"), supervisor.NOJOBS
            )
            self.assertEqual(
                self.worker_request(b"DONE2 two 1 three\n"), supervisor.NOJOBS
            )
            self.assertDBContents(
                "SELECT payload, fail_count FROM payload_history", {("1 3", 0)}
            )

    def test_worker_socket_backoff_and_payload_reset(self):
        self.fetchers_path.mkdir()
        self.write_fetcher(
            "github.100.txt",
            "alpha 1.0 1.1 https://github.com/org/alpha/releases\n",
        )
        self.write_fetcher("updatescript.100.txt", "beta 0 1\n")

        with self.supervisor():
            # Tier 1 github jumps ahead of updatescript.
            msg = self.worker_request(b"READY2 a\n")
            self.assertEqual(
                msg,
                supervisor.JOB
                + b"alpha 1.0 1.1 https://github.com/org/alpha/releases\n",
            )
            # alpha fails -> enters 10d backoff; worker gets beta next.
            msg = self.worker_request(b"DONE2 a 1 b\n")
            self.assertEqual(msg, supervisor.JOB + b"beta 0 1\n")
            self.assertEqual(self.worker_request(b"DONE2 a 1 b\n"), msg)
            self.assertDBContents(
                "SELECT fail_count, next_retry_at - last_finished FROM payload_history",
                {(1, 10 * 86400)},
            )
            msg = self.worker_request(b"DONE2 b 0 idle\n")
            self.assertEqual(msg, supervisor.NOJOBS)

            # New github run with identical failed payload stays backed off.
            self.write_fetcher(
                "github.200.txt",
                "alpha 1.0 1.1 https://github.com/org/alpha/releases\n",
            )
            self.sync()
            msg = self.worker_request(b"READY2 same\n")
            self.assertEqual(msg, supervisor.NOJOBS)

            # New github run with changed payload immediately resets to Tier 1.
            self.write_fetcher(
                "github.300.txt",
                "alpha 1.0 1.2 https://github.com/org/alpha/releases\n",
            )
            self.sync()
            msg = self.worker_request(b"READY2 new\n")
            self.assertEqual(
                msg,
                supervisor.JOB
                + b"alpha 1.0 1.2 https://github.com/org/alpha/releases\n",
            )


class ReplayTestCase(unittest.TestCase):
    def test_distinguishes_dispatched_superseded_withdrawn_and_pending(self):
        directory = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        files = []

        def refresh(t, entries):
            path = directory / f"github.{t}.txt"
            path.write_text(entries)
            files.append((t, "github", path))

        refresh(0, "".join(f"busy{i} 1 2\n" for i in range(6)))
        refresh(2, "a 1 2\nb 1 2\n")
        refresh(3, "a 1 3\n")
        refresh(12, "a 1 3\nc 1 2\n")
        # Keep all workers occupied until t=11, and assign only one
        # worker after that by using a shorter sample for a selected job.
        counts, waits, ids, _ = scheduler_replay.replay(
            supervisor.Storage,
            1,
            13,
            files=files,
            results={("busy0", "1 2"): [0]},
            links={("busy0", "1 2"): deque(["one"])},
            samples={True: [20], False: [10]},
        )
        self.assertEqual(counts["arrived"], 4)
        for state in ("dispatched", "superseded", "withdrawn", "pending"):
            self.assertEqual(counts[state], 1)
        self.assertEqual(waits, [8])
        self.assertEqual(ids, {"one"})

    def test_existing_pr_and_incomplete_attempt_are_not_new_prs(self):
        directory = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        for worker in range(1, 7):
            for stream in ("stdout", "stderr"):
                (directory / f"day-worker{worker}.{stream}.log").touch()
        (directory / "day-worker1.stderr.log").write_text(
            "+ timeout 6h updater 'a 1 2'\n+ set +x\n"
            "+ timeout 6h updater 'b 1 2'\n+ set +x\n"
            "+ timeout 6h updater 'incomplete 1 2'\n"
        )
        (directory / "day-worker1.stdout.log").write_text(
            f"{scheduler_replay.PR_PREFIX}42\n[result] Success updating a 1 -> 2\n"
            f"Updated existing PR\n{scheduler_replay.PR_PREFIX}42\n[result] Success updating b 1 -> 2\n"
        )
        results, links = scheduler_replay.outcomes(directory, ["day"])
        self.assertEqual(results, {("a", "1 2"): [0], ("b", "1 2"): [0]})
        self.assertEqual(links[("a", "1 2")].pop(), scheduler_replay.PR_PREFIX + "42")
        self.assertIsNone(links[("b", "1 2")].pop())


if __name__ == "__main__":
    unittest.main()
