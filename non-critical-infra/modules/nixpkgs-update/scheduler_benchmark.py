"""Verify rollback and measure dequeue on disposable copies of a v2 snapshot."""

import argparse
import contextlib
import cProfile
import shutil
import sqlite3
import statistics
import tempfile
import time
from collections import defaultdict, deque
from pathlib import Path

import supervisor
from scheduler_replay import load_baseline

import metrics


@contextlib.contextmanager
def copy_database(snapshot):
    with tempfile.TemporaryDirectory() as directory:
        path = shutil.copyfile(snapshot, Path(directory) / "copy.db")
        with contextlib.closing(sqlite3.connect(path, isolation_level=None)) as db:
            db.execute("PRAGMA foreign_keys = ON")
            yield db


def check_rollback(db, baseline, now):
    def counts():
        return db.execute(
            "SELECT count(*), sum(is_dequeued = 0), (SELECT count(*) FROM log) FROM queue"
        ).fetchone()

    before = counts()
    current = supervisor.Storage(db)
    current.upgrade()
    current.upgrade()
    assert counts() == before
    assert "nixpkgs_update_queue_length" in metrics.render(db, now)

    legacy = baseline(db)
    legacy.upgrade()
    assert db.execute("PRAGMA user_version").fetchone() == (2,)
    legacy.upsert_fetcher_run("updatescript", now, True)
    legacy.enqueue("updatescript", now, [("rollback-probe", "0 1")])
    job = legacy.dequeue(now)
    assert job
    legacy.finish(job[0], now + 1, 0)
    current.upgrade()
    assert db.execute("PRAGMA user_version").fetchone() == (3,)
    assert db.execute(
        "SELECT is_updatescript FROM queue WHERE attr_path='rollback-probe'"
    ).fetchone() == (1,)
    assert current.dequeue(now + 2, "probe")
    assert current.finish("probe", now + 3, 0)
    assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert not db.execute("PRAGMA foreign_key_check").fetchall()
    print("v2 -> v3 -> v2 -> v3 passed. Original rows, pending, log", before)


def measure(db, cls, now):
    storage = cls(db)
    storage.upgrade()
    active = deque()
    busy = set()
    elapsed = []
    (before,) = db.execute(
        "SELECT count(*) FROM queue WHERE is_dequeued = 1"
    ).fetchone()

    def complete():
        attr, token = active.popleft()
        busy.remove(attr)
        result = storage.finish(token, now, 1)
        if cls is supervisor.Storage:
            assert result

    for i in range(520):
        token = str(i)
        now += 1
        start = time.perf_counter_ns()
        job = (
            storage.dequeue(now, token)
            if cls is supervisor.Storage
            else storage.dequeue(now)
        )
        elapsed.append((time.perf_counter_ns() - start) / 1e6)
        assert job
        attr, _ = job
        assert attr not in busy
        busy.add(attr)
        active.append((attr, token if cls is supervisor.Storage else attr))
        if len(active) == 6:
            complete()
    while active:
        complete()
    (after,) = db.execute("SELECT count(*) FROM queue WHERE is_dequeued = 1").fetchone()
    assert after - before >= len(elapsed)
    return statistics.mean(elapsed[20:])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("baseline", type=Path, help="trusted copy of v2 supervisor.py")
    parser.add_argument("--profile", action="store_true")
    args = parser.parse_args()
    baseline = load_baseline(args.baseline)
    with copy_database(args.snapshot) as db:
        now = db.execute("SELECT max(started) + 1 FROM log").fetchone()[0]
        check_rollback(db, baseline, now)

    if args.profile:
        with copy_database(args.snapshot) as db:
            profiler = cProfile.Profile()
            profiler.runcall(measure, db, supervisor.Storage, now)
            profiler.print_stats("tottime")
        return

    means = defaultdict(list)
    for _ in range(5):
        for name, cls in (("FIFO", baseline), ("tiered", supervisor.Storage)):
            with copy_database(args.snapshot) as db:
                means[name].append(measure(db, cls, now))
    for name, runs in means.items():
        print(
            name,
            "mean ms/dequeue",
            [round(x, 3) for x in runs],
            "median",
            round(statistics.median(runs), 3),
        )


if __name__ == "__main__":
    main()
