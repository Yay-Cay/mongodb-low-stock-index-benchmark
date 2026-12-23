"""Reproduce the JESICA base paper's MongoDB indexing experiment.

Base paper: K. Inayati and U. Chotijah, "Performance-Storage Trade-Off Analysis of
MongoDB Indexing Strategies Using Large-Scale E-Commerce Data", JESICA, vol. 3, no. 2, 2026.

What it does, for each collection size and each index setup:
  1. drop every index except _id, create the index and time the build,
  2. for Q1 and Q2: 3 warm-up runs, then 30 timed runs of list(collection.find(query)),
     timed on the client with time.perf_counter (milliseconds),
  3. ask MongoDB explain("executionStats") for the plan (COLLSCAN or IXSCAN) and the
     server-side executionTimeMillis,
  4. read the total index size from $collStats.

Prerequisites: the collections already exist in MongoDB (see load_kaggle_csv.py and
--make-subsets below). Collections: orderlines_1m, orderlines_5m, orderlines_10m and
orderlines (the full 13M).

Examples:
    python jesica_benchmark.py --make-subsets             # build 1M/5M/10M from orderlines
    python jesica_benchmark.py --quick                    # smoke test: 1M only, 3 runs
    python jesica_benchmark.py --sizes 1m,5m              # partial run
    python jesica_benchmark.py                            # full run, resumable

Set MONGO_URI if MongoDB is not at mongodb://localhost:27017/.
The full run is slow: unindexed queries on 13M documents take about 30 s each.
It is resumable: finished (size, setup, query) combinations are skipped on rerun.
"""

import argparse
import csv
import os
import platform
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

DB_NAME = "jesica_db"
FULL_COLLECTION = "orderlines"

# size label -> (collection name, number of documents expected)
SIZES = {
    "1m": ("orderlines_1m", 1_000_000),
    "5m": ("orderlines_5m", 5_000_000),
    "10m": ("orderlines_10m", 10_000_000),
    "13m": (FULL_COLLECTION, 13_000_000),
}

QUERIES = {
    "Q1": {"product_id": 6399},
    "Q2": {"product_id": 6399, "status": "fulfilled"},
}

# setup name -> index keys (None means no secondary index)
SETUPS = {
    "no_index": None,
    "single_index": [("product_id", 1)],
    "compound_index": [("product_id", 1), ("status", 1)],
}

SUMMARY_COLUMNS = [
    "size", "setup", "query", "plan", "n_runs", "mean_ms", "median_ms", "stdev_ms",
    "min_ms", "max_ms", "server_exec_ms", "docs_examined", "n_returned",
    "index_build_s", "total_index_mb", "storage_mb", "timestamp",
]
RAW_COLUMNS = ["size", "setup", "query", "run", "client_ms"]


def find_stage(node):
    """Return 'COLLSCAN' or 'IXSCAN' from an explain winningPlan, else 'OTHER'.

    Looks through nested dicts and lists, but skips the slot-based-plan text
    that newer MongoDB versions add next to the readable plan.
    """
    if isinstance(node, dict):
        stage = node.get("stage")
        if stage in ("COLLSCAN", "IXSCAN"):
            return stage
        for key, value in node.items():
            if key == "slotBasedPlan":
                continue
            found = find_stage(value)
            if found:
                return found
    elif isinstance(node, list):
        for item in node:
            found = find_stage(item)
            if found:
                return found
    return None


def summarise(times):
    return {
        "mean_ms": statistics.fmean(times),
        "median_ms": statistics.median(times),
        "stdev_ms": statistics.stdev(times) if len(times) > 1 else 0.0,
        "min_ms": min(times),
        "max_ms": max(times),
    }


def done_keys(summary_path):
    if not summary_path.exists():
        return set()
    with summary_path.open(newline="", encoding="utf-8") as f:
        return {(r["size"], r["setup"], r["query"]) for r in csv.DictReader(f)}


def append_rows(path, columns, rows):
    new_file = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        if new_file:
            writer.writeheader()
        writer.writerows(rows)


def make_subsets(db):
    """Create orderlines_1m/5m/10m from the first N documents of orderlines.

    $limit without a sort returns documents in natural (insertion) order, which is the
    CSV order because the loader inserts in order. The paper does not say how its subsets
    were picked, so record this as a choice in your Methodology.
    """
    for label in ("1m", "5m", "10m"):
        name, count = SIZES[label]
        if name in db.list_collection_names():
            print(f"{name} already exists, skipping")
            continue
        print(f"Creating {name} ({count:,} documents) ...")
        start = time.perf_counter()
        db[FULL_COLLECTION].aggregate(
            [{"$limit": count}, {"$out": name}], allowDiskUse=True
        )
        print(f"  done in {time.perf_counter() - start:.0f} s, "
              f"count = {db[name].count_documents({}):,}")


def index_stats_mb(db, coll_name):
    stats = next(db[coll_name].aggregate([{"$collStats": {"storageStats": {}}}]))
    storage = stats["storageStats"]
    mb = 1024 * 1024
    return storage["totalIndexSize"] / mb, storage["storageSize"] / mb


def explain_query(db, coll_name, query):
    result = db.command(
        {"explain": {"find": coll_name, "filter": query}, "verbosity": "executionStats"}
    )
    plan = find_stage(result.get("queryPlanner", {}).get("winningPlan", {})) or "OTHER"
    stats = result.get("executionStats", {})
    return (
        plan,
        stats.get("executionTimeMillis"),
        stats.get("totalDocsExamined"),
        stats.get("nReturned"),
    )


def write_environment(client, out_dir):
    import pymongo
    lines = [
        f"date: {datetime.now().isoformat(timespec='seconds')}",
        f"python: {sys.version}",
        f"pymongo: {pymongo.version}",
        f"mongodb server: {client.server_info()['version']}",
        f"os: {platform.platform()}",
        f"processor: {platform.processor()}",
        "RAM, CPU model and disk type: add by hand (Task Manager -> Performance)",
    ]
    (out_dir / "environment_jesica.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--sizes", default="1m,5m,10m,13m", help="comma-separated: 1m,5m,10m,13m")
    parser.add_argument("--runs", type=int, default=30, help="timed runs per query (paper: 30)")
    parser.add_argument("--warmup", type=int, default=3, help="untimed warm-up runs (paper: 3)")
    parser.add_argument("--out", default="results", help="output folder")
    parser.add_argument("--db", default=DB_NAME)
    parser.add_argument("--quick", action="store_true", help="smoke test: 1m only, 3 runs, 1 warm-up, separate files")
    parser.add_argument("--make-subsets", action="store_true", help="create the 1m/5m/10m collections and exit")
    args = parser.parse_args()

    from pymongo import MongoClient
    client = MongoClient(os.getenv("MONGO_URI", "mongodb://localhost:27017/"),
                         serverSelectionTimeoutMS=5000)
    client.admin.command("ping")  # fail fast if MongoDB is not running
    db = client[args.db]

    if args.make_subsets:
        make_subsets(db)
        return

    sizes = ["1m"] if args.quick else [s.strip() for s in args.sizes.split(",")]
    runs, warmup = (3, 1) if args.quick else (args.runs, args.warmup)
    tag = "_quick" if args.quick else ""

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / f"jesica_summary{tag}.csv"
    raw_path = out_dir / f"jesica_raw{tag}.csv"
    write_environment(client, out_dir)
    finished = done_keys(summary_path)

    for size in sizes:
        coll_name, expected = SIZES[size]
        coll = db[coll_name]
        # estimated_document_count reads metadata, so it is instant on 13M documents
        actual = coll.estimated_document_count()
        if actual != expected:
            print(f"WARNING: {coll_name} has {actual:,} documents, expected {expected:,}")

        for setup, keys in SETUPS.items():
            todo = [q for q in QUERIES if (size, setup, q) not in finished]
            if not todo:
                print(f"[{size}] {setup}: already done, skipping")
                continue

            coll.drop_indexes()  # removes every index except _id
            build_s = 0.0
            if keys:
                start = time.perf_counter()
                coll.create_index(keys)
                build_s = time.perf_counter() - start
                print(f"[{size}] {setup}: index built in {build_s:.2f} s")
            index_mb, storage_mb = index_stats_mb(db, coll_name)

            for qname in todo:
                query = QUERIES[qname]
                for _ in range(warmup):
                    list(coll.find(query))
                times = []
                for _ in range(runs):
                    t0 = time.perf_counter()
                    list(coll.find(query))
                    times.append((time.perf_counter() - t0) * 1000.0)

                plan, server_ms, examined, returned = explain_query(db, coll_name, query)
                stats = summarise(times)
                print(f"[{size}] {setup} {qname}: mean {stats['mean_ms']:.2f} ms "
                      f"(sd {stats['stdev_ms']:.2f}), plan {plan}, "
                      f"examined {examined}, returned {returned}")

                append_rows(raw_path, RAW_COLUMNS, [
                    {"size": size, "setup": setup, "query": qname,
                     "run": i + 1, "client_ms": f"{t:.4f}"}
                    for i, t in enumerate(times)
                ])
                append_rows(summary_path, SUMMARY_COLUMNS, [{
                    "size": size, "setup": setup, "query": qname, "plan": plan,
                    "n_runs": runs,
                    **{k: f"{v:.4f}" for k, v in stats.items()},
                    "server_exec_ms": server_ms, "docs_examined": examined,
                    "n_returned": returned, "index_build_s": f"{build_s:.2f}",
                    "total_index_mb": f"{index_mb:.1f}", "storage_mb": f"{storage_mb:.1f}",
                    "timestamp": datetime.now().isoformat(timespec="seconds"),
                }])

        coll.drop_indexes()  # leave the collection clean

    print(f"\nFinished. Results in {summary_path} and {raw_path}")


if __name__ == "__main__":
    main()
