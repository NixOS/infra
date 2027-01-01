"""Offline comparison on archived fetcher files and worker logs.

Run against a copy of the evidence directory. Each scheduler starts cold,
with the last complete file per source before the window. File timestamps
are fetch start times. Per-line arrival times are unavailable. The input
stream is fixed, so simulated successes do not alter future fetches.
"""

import argparse
import heapq
import importlib.util
import sqlite3
from collections import Counter, defaultdict, deque
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from statistics import median
from zlib import crc32

import supervisor

DAY = 86400
WORKERS = 6
SOURCES = ("github", "repology", "updatescript")
POLL = "0 1"
PR_PREFIX = "https://api.github.com/repos/NixOS/nixpkgs/pulls/"


def load_baseline(path):
    spec = importlib.util.spec_from_file_location("fifo", path)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Storage


def fetches(directory, start, end):
    events = []
    for name in SOURCES:
        runs = sorted(
            (int(path.name.split(".")[1]), path)
            for path in directory.glob(f"{name}.*.txt")
            if path.name.split(".")[1].isdigit()
        )
        initial = max(t for t, _ in runs if t < start)
        events.extend((t, name, path) for t, path in runs if initial <= t < end)
    return sorted(events)


def outcomes(directory, days):
    # stderr's xtrace gives the exact input and exit status. Follow each
    # worker across midnight. Do not turn a truncated attempt into a success.
    results = defaultdict(list)
    created, updated = set(), set()
    links = defaultdict(deque)
    state = {}
    for day in days:
        for worker in range(1, WORKERS + 1):
            job, prev, last = state.get(worker, (None, "", ""))
            stem = f"{day}-worker{worker}"
            with (directory / f"{stem}.stderr.log").open(errors="replace") as lines:
                for line in lines:
                    if line.startswith("+ timeout 6h "):
                        job = line.rstrip().rsplit(" '", 1)[-1].removesuffix("'")
                    elif job and (
                        line.startswith("+ exit_code=") or line.strip() == "+ set +x"
                    ):
                        results[tuple(job.split(" ", 1))].append(
                            int(line.split("=")[1]) if "=" in line else 0
                        )
                        job = None
            with (directory / f"{stem}.stdout.log").open(errors="replace") as lines:
                for line in lines:
                    if line.startswith("[result] Success updating "):
                        text = line.strip().removeprefix("[result] Success updating ")
                        key = tuple(text.replace(" -> ", " ", 1).split(" ", 1))
                        pr = None
                        if (
                            last.startswith(PR_PREFIX)
                            and last.removeprefix(PR_PREFIX).isdigit()
                        ):
                            if prev == "Updated existing PR":
                                updated.add(last)
                            else:
                                created.add(last)
                                pr = last
                        links[key].append(pr)
                    prev, last = last, line.strip()
            state[worker] = job, prev, last
    print(
        "Observed worker logs",
        {
            "completed": sum(map(len, results.values())),
            "exit_zero": sum(v.count(0) for v in results.values()),
            "distinct_new_pr_ids": len(created),
            "distinct_updated_pr_ids": len(updated),
        },
    )
    return results, links


def durations(database, day):
    # v2 has only the most recent attempt per attr. Sample the chosen day's
    # observed service times by result, without inferring a version from log.
    samples = defaultdict(list)
    with sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True) as conn:
        for seconds, failed in conn.execute(
            """SELECT finished - started, exit_code != 0 FROM log
               WHERE started >= unixepoch(?) AND finished < unixepoch(?) + 86400
               AND finished >= started ORDER BY attr_path""",
            (day.isoformat(), day.isoformat()),
        ):
            samples[failed].append(max(1, seconds))
    conn.close()
    print("Duration samples", day, {k: len(v) for k, v in samples.items()})
    return samples


def replay(storage_cls, start, end, *, files, results, links, samples):
    # Use the actual SQLite implementations, with in-memory writes in both.
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.execute("PRAGMA foreign_keys = ON")
    storage = storage_cls(conn)
    storage.upgrade()
    baseline = storage_cls is not supervisor.Storage
    runs, catalog, pending = {}, {}, {}
    seen = set()
    waits = []
    counts = Counter()
    attempts = Counter()
    ids = set()
    failed = set()
    repeat_seconds = 0
    idle = list(range(WORKERS))
    events = [(max(t, start), 0, (t, name, path)) for t, name, path in files]
    heapq.heapify(events)
    while events and events[0][0] < end:
        now = events[0][0]
        # Apply simultaneous arrivals and completions before scheduling.
        while events and events[0][0] == now:
            _, kind, data = heapq.heappop(events)
            if kind == 0:
                t, name, path = data
                rows = dict(
                    line.strip().split(" ", 1)
                    for line in path.read_text().splitlines()
                    if " " in line.strip()
                )
                if name != "updatescript":
                    # Track only the first observed arrival of each versioned
                    # signature. A replacement ends its wait, even if a later
                    # refresh eventually brings the same signature back.
                    for attr, payload in catalog.get(name, {}).items():
                        key = (name, attr, payload)
                        if key in pending and rows.get(attr) != payload:
                            del pending[key]
                            counts["superseded" if attr in rows else "withdrawn"] += 1
                    for attr, payload in rows.items():
                        key = (name, attr, payload)
                        if key not in seen and t >= start:
                            pending[key] = now
                            counts["arrived"] += 1
                        seen.add(key)
                storage.upsert_fetcher_run(name, t, True)
                storage.enqueue(name, t, list(rows.items()))
                if name in runs:
                    storage.delete_fetcher_run(name, runs[name])
                catalog[name], runs[name] = rows, t
            else:
                worker, token, ec, pr = data
                storage.finish(token, now, ec)
                idle.append(worker)
                if ec == 0:
                    counts["exit_zero"] += 1
                    if pr:
                        ids.add(pr)
        while idle:
            token = str(counts["started"] + 1)
            job = storage.dequeue(now) if baseline else storage.dequeue(now, token)
            if job is None:
                break
            attr, payload = job
            if baseline:
                token = attr
            counts["started"] += 1
            if payload == POLL:
                counts["polls"] += 1
            else:
                for name in ("github", "repology"):
                    arrival = pending.pop((name, attr, payload), None)
                    if arrival is not None:
                        waits.append(now - arrival)
            i = attempts[job]
            attempts[job] += 1
            observed = results.get(job, ())
            # Explicit pessimistic assumption for unknown attempts. The
            # corresponding repeat cost is a model output, not a saving.
            if i >= len(observed):
                ec = 1
                counts["unknown"] += 1
            else:
                ec = observed[i]
            pr = links[job].popleft() if ec == 0 and links.get(job) else None
            pool = samples[ec != 0]
            seconds = pool[crc32(f"{attr} {payload} {i}".encode()) % len(pool)]
            if payload != POLL and ec:
                if job in failed:
                    repeat_seconds += min(seconds, end - now)
                failed.add(job)
            else:
                failed.discard(job)
            heapq.heappush(events, (now + seconds, 1, (idle.pop(), token, ec, pr)))
    conn.close()
    counts["dispatched"] = len(waits)
    counts["pending"] = len(pending)
    assert counts["arrived"] == sum(
        counts[k] for k in ("dispatched", "superseded", "withdrawn", "pending")
    )
    return (
        counts,
        sorted(waits),
        ids,
        {
            "repeat_seconds": repeat_seconds,
            "poll_count": len(catalog.get("updatescript", {})),
        },
    )


def report(name, days, outcome):
    counts, waits, ids, stats = outcome
    print(name, dict(counts))
    print(
        "Dispatched waits in hours (p50, p95, max)",
        [
            round(v / 3600, 2)
            for v in (median(waits), waits[int(0.95 * len(waits))], max(waits))
        ]
        if waits
        else None,
    )
    print("Matched distinct new PR IDs (coverage only)", len(ids))
    print("Matched IDs/hour (coverage only)", round(len(ids) / (24 * days), 2))
    print(
        "Modeled repeat failure worker-hours/day",
        round(stats["repeat_seconds"] / 3600 / days, 2),
    )
    print(
        "Implied poll cycle days",
        round(stats["poll_count"] * days / counts["polls"], 2)
        if counts["polls"]
        else None,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "directory",
        type=Path,
        help="copy containing second.db, ~workers and ~fetchers_history",
    )
    parser.add_argument("baseline", type=Path, help="trusted copy of v2 supervisor.py")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 12, 2))
    args = parser.parse_args()
    root = args.directory.resolve()
    days = [args.start + timedelta(days=i) for i in range(14)]
    start = int(datetime.combine(args.start, datetime.min.time(), UTC).timestamp())
    end = start + 14 * DAY
    files = fetches(root / "~fetchers_history", start, end)
    print(
        "Complete snapshots including initial files",
        Counter(name for _, name, _ in files),
    )
    results, links = outcomes(root / "~workers", days)
    samples = durations(root / "second.db", days[12])
    for name, cls in (
        ("FIFO", load_baseline(args.baseline)),
        ("Tiered", supervisor.Storage),
    ):
        outcome = replay(
            cls,
            start,
            end,
            files=files,
            results=results,
            links={k: v.copy() for k, v in links.items()},
            samples=samples,
        )
        report(name, len(days), outcome)


if __name__ == "__main__":
    main()
