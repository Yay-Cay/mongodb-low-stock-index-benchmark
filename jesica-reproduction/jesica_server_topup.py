"""Top-up for the JESICA reproduction: 30 server-side timings per cell.

The paper's text says its times come from explain(), i.e. MongoDB's executionTimeMillis.
jesica_benchmark.py saved 30 client-side timings but only one server-side reading per
cell. This script repeats the same procedure (same sizes, setups, queries, 3 warm-ups,
30 runs) and records executionTimeMillis every time. It writes new files only:
results/jesica_server_raw.csv and results/jesica_server_summary.csv. Finished cells are
skipped on rerun. It removes only the indexes it created itself.

    python jesica_server_topup.py

Do not run it at the same time as the inventory benchmark.
"""
import csv
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

from pymongo import MongoClient

from jesica_benchmark import (DB_NAME, QUERIES, SETUPS, SIZES, append_rows, done_keys,
                              explain_query, index_stats_mb)

HERE = Path(__file__).resolve().parent
WARMUPS = 3
RUNS = 30
RAW = ["size", "setup", "query", "run", "server_ms"]
SUMMARY = ["size", "setup", "query", "plan", "n_runs", "mean_ms", "median_ms", "stdev_ms",
           "min_ms", "max_ms", "docs_examined", "n_returned", "index_build_s",
           "total_index_mb", "timestamp"]


def say(text):
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {text}", flush=True)


def topup(db, out):
    out.mkdir(exist_ok=True)
    raw = out / "jesica_server_raw.csv"
    summary = out / "jesica_server_summary.csv"
    finished = done_keys(summary)
    for name, expected in SIZES.values():
        extra = set(db[name].index_information()) - {"_id_"}
        if extra:
            sys.exit(f"STOPPED: {name} already has indexes {extra}; not touching them")
        if db[name].estimated_document_count() != expected:
            sys.exit(f"STOPPED: {name} does not have {expected} documents")
    say("TOPUP START")
    for size, (name, _) in SIZES.items():
        coll = db[name]
        for setup, keys in SETUPS.items():
            todo = [q for q in QUERIES if (size, setup, q) not in finished]
            if not todo:
                continue
            index, build = None, 0.0
            try:
                if keys:
                    t0 = time.perf_counter()
                    index = coll.create_index(keys)
                    build = time.perf_counter() - t0
                index_mb, _ = index_stats_mb(db, name)
                for q in todo:
                    for _ in range(WARMUPS):
                        list(coll.find(QUERIES[q]))
                    readings = [explain_query(db, name, QUERIES[q]) for _ in range(RUNS)]
                    ms = [r[1] for r in readings]
                    plan, _, examined, returned = readings[-1]
                    append_rows(raw, RAW, [
                        {"size": size, "setup": setup, "query": q, "run": i, "server_ms": t}
                        for i, t in enumerate(ms, 1)])
                    append_rows(summary, SUMMARY, [{
                        "size": size, "setup": setup, "query": q, "plan": plan,
                        "n_runs": len(ms), "mean_ms": f"{statistics.fmean(ms):.2f}",
                        "median_ms": statistics.median(ms),
                        "stdev_ms": f"{statistics.stdev(ms):.2f}",
                        "min_ms": min(ms), "max_ms": max(ms),
                        "docs_examined": examined, "n_returned": returned,
                        "index_build_s": f"{build:.2f}", "total_index_mb": f"{index_mb:.1f}",
                        "timestamp": datetime.now().isoformat(timespec="seconds")}])
                    say(f"[{size}] {setup} {q}: {plan}, mean {statistics.fmean(ms):.2f} ms")
            finally:
                if index:
                    coll.drop_index(index)
    say("TOPUP COMPLETE")


def main():
    client = MongoClient("mongodb://localhost:27017/", serverSelectionTimeoutMS=30000)
    topup(client[DB_NAME], HERE / "results")


if __name__ == "__main__":
    main()
