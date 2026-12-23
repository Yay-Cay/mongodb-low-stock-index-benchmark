"""MongoDB index benchmark for the inventory low-stock problem (local server only).

    python benchmark.py load              load one seeded master collection per size
    python benchmark.py validate          same results under all setups + explain plans
    python benchmark.py pilot             time single operations, estimate the full run
    python benchmark.py run --ops 1000    full run; repeat the command to resume

One run = copy the master collection to `products` (fresh identical data), build the
setup's index, fsync, warm up (10% of ops, discarded), then time each operation.
The operation sequence depends only on (size, workload, run), so all four setups get
the same operations. Repetition is the outermost loop, so slow drift (heat, background
load) is spread over all setups, and stopping early still leaves complete repetitions.
Setup and workload order is shuffled with a fixed seed inside each repetition and size.
"""
import argparse
import csv
import ctypes
import gzip
import hashlib
import json
import math
import platform
import random
import statistics
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pymongo
from pymongo import InsertOne, MongoClient

from generate import SEED, THRESHOLD, products

URI = "mongodb://localhost:27017/"
DB_NAME = "inventory_bench"
SIZES = [100_000, 500_000, 1_000_000]
SETUPS = {
    "A_none": None,
    "B_single": ([("stock_quantity", 1)], {}),
    "C_compound": ([("category", 1), ("stock_quantity", 1)], {}),
    "D_partial": ([("stock_quantity", 1)],
                  {"partialFilterExpression": {"stock_quantity": {"$lt": THRESHOLD}}}),
}
WORKLOADS = {"read_heavy": 0.95, "balanced": 0.50, "write_heavy": 0.05}
REPS = 5
CLIENTS = 1
QUERY = {"stock_quantity": {"$lt": THRESHOLD}}
SUSPECT_OP_S = 60  # an operation this slow means the laptop slept: redo the run

OUT = Path(__file__).resolve().parent / "results"
RUNS_CSV = OUT / "inventory_runs.csv"
LOG_CSV = OUT / "inventory_run_log.csv"
CONFIG = OUT / "run_config.json"
COLUMNS = ["method", "dataset_size", "clients", "run", "workload", "op_type", "seed",
           "mean_ms", "p95_ms", "throughput", "index_mb"]
LOG_COLUMNS = ["method", "dataset_size", "workload", "run", "started", "finished",
               "ops", "warmup_ops", "n_reads", "n_writes", "prepare_s", "index_build_s",
               "measured_s", "max_op_ms", "secondary_index_mb", "docs_returned",
               "low_stock_after", "stock_sum_after", "on_ac_power"]


def say(text):
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {text}", flush=True)


def master(size):
    return f"master_{size}"


def on_ac():
    class Status(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_byte), ("flag", ctypes.c_byte), ("pct", ctypes.c_byte),
                    ("sys", ctypes.c_byte), ("life", ctypes.c_ulong), ("full", ctypes.c_ulong)]
    s = Status()
    ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s))
    return int(s.ac == 1)


def percentile(values, p):
    """Linear interpolation between closest ranks (NumPy's default)."""
    v = sorted(values)
    k = (len(v) - 1) * p
    lo, hi = math.floor(k), math.ceil(k)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def load(db):
    for size in SIZES:
        name = master(size)
        if db[name].estimated_document_count() == size:
            say(f"{name} already loaded")
            continue
        db[name].drop()
        t0 = time.perf_counter()
        batch = []
        for doc in products(size):
            batch.append(InsertOne(doc))
            if len(batch) == 10_000:
                db[name].bulk_write(batch, ordered=False)
                batch = []
        if batch:
            db[name].bulk_write(batch, ordered=False)
        low = db[name].count_documents(QUERY)
        say(f"{name}: loaded in {time.perf_counter() - t0:.0f} s, "
            f"low stock {low} ({100 * low / size:.2f}%)")


def prepare(db, size, setup):
    """Fresh copy of the master data plus the setup's index. Returns index build seconds."""
    db.products.drop()
    db[master(size)].aggregate([{"$out": "products"}])
    n = db.products.estimated_document_count()
    if n != size:
        raise RuntimeError(f"copy has {n} documents, expected {size}")
    build = 0.0
    if SETUPS[setup]:
        keys, options = SETUPS[setup]
        t0 = time.perf_counter()
        db.products.create_index(keys, **options)
        build = time.perf_counter() - t0
    db.client.admin.command("fsync")
    return build


def index_mb(db):
    stats = next(db.products.aggregate([{"$collStats": {"storageStats": {}}}]))["storageStats"]
    total = stats["totalIndexSize"]
    return total / 2**20, (total - stats["indexSizes"]["_id_"]) / 2**20


def stages(node):
    found = []
    if isinstance(node, dict):
        if isinstance(node.get("stage"), str):
            found.append(node["stage"])
        for key, value in node.items():
            if key != "slotBasedPlan":
                found += stages(value)
    elif isinstance(node, list):
        for item in node:
            found += stages(item)
    return found


def explain(db, query):
    r = db.command({"explain": {"find": "products", "filter": query},
                    "verbosity": "executionStats"})
    e = r["executionStats"]
    return {"stages": stages(r["queryPlanner"]["winningPlan"]),
            "docs_examined": e["totalDocsExamined"], "keys_examined": e["totalKeysExamined"],
            "returned": e["nReturned"], "server_ms": e["executionTimeMillis"]}, r


def validate(db):
    folder = OUT / "validation"
    folder.mkdir(parents=True, exist_ok=True)
    rows, ok = [], True
    for size in SIZES:
        reference = None
        for setup in SETUPS:
            prepare(db, size, setup)
            ids = sorted(d["_id"] for d in db.products.find(QUERY))
            digest = hashlib.sha256(",".join(map(str, ids)).encode()).hexdigest()
            reference = reference or digest
            plan, full = explain(db, QUERY)
            wider, _ = explain(db, {"stock_quantity": {"$lt": 30}})
            same = digest == reference
            if setup in ("B_single", "D_partial") and "IXSCAN" not in plan["stages"]:
                ok = False
            ok = ok and same
            rows.append({"size": size, "setup": setup, "result_count": len(ids),
                         "ids_sha256": digest, "matches_A": same, "lt10": plan,
                         "lt30_stages": wider["stages"]})
            (folder / f"explain_{size}_{setup}.json").write_text(
                json.dumps(full, default=str, indent=1), encoding="utf-8")
            say(f"{size} {setup}: {len(ids)} ids, match={same}, {plan}, <30: {wider['stages']}")
    (folder / "validation.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    say("VALIDATION " + ("PASSED" if ok else "FAILED"))
    return ok


def operations(size, workload, seed, ops):
    """Exact read/write counts in seeded random order. None = read, tuple = write."""
    rng = random.Random(seed)
    n_reads = round(ops * WORKLOADS[workload])
    plan = [None] * n_reads
    plan += [(rng.randint(1, size), rng.randint(-5, 50)) for _ in range(ops - n_reads)]
    rng.shuffle(plan)
    return plan


def execute(coll, plan):
    """Run the operations one by one. Returns ns per operation, total seconds, docs read."""
    clock = time.perf_counter_ns
    times, returned = [], 0
    start = clock()
    for op in plan:
        if op is None:
            t0 = clock()
            for _ in coll.find(QUERY):
                returned += 1
            times.append(clock() - t0)
        else:
            t0 = clock()
            coll.update_one({"_id": op[0]}, {"$inc": {"stock_quantity": op[1]}})
            times.append(clock() - t0)
    return times, (clock() - start) / 1e9, returned


def pilot(db, ops_options):
    totals = {n: 0.0 for n in ops_options}
    rows = []
    for size in SIZES:
        for setup in SETUPS:
            t0 = time.perf_counter()
            prepare(db, size, setup)
            prep = time.perf_counter() - t0
            execute(db.products, [None] * 3)
            reads = [t / 1e6 for t in execute(db.products, [None] * 8)[0]]
            rng = random.Random(1)
            writes = [t / 1e6 for t in execute(db.products, [
                (rng.randint(1, size), rng.randint(-5, 50)) for _ in range(300)])[0]]
            r, w = statistics.fmean(reads), statistics.fmean(writes)
            rows.append({"size": size, "setup": setup, "prepare_s": prep,
                         "read_ms": r, "write_ms": w})
            for n in ops_options:
                for share in WORKLOADS.values():
                    totals[n] += REPS * (prep + 1.1 * n * (share * r + (1 - share) * w) / 1000)
            say(f"{size} {setup}: prepare {prep:.1f} s, read {r:.1f} ms, write {w:.3f} ms")
    (OUT / "pilot.json").write_text(json.dumps(
        {"rows": rows, "estimated_hours": {n: t / 3600 for n, t in totals.items()}},
        indent=1), encoding="utf-8")
    for n, t in totals.items():
        say(f"estimate for {n} ops per run: {t / 3600:.1f} h")


def append(path, columns, rows):
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        if new:
            w.writeheader()
        w.writerows(rows)


def finished_runs():
    if not RUNS_CSV.exists():
        return set()
    with RUNS_CSV.open(newline="", encoding="utf-8") as f:
        return {(int(r["run"]), int(r["dataset_size"]), r["method"], r["workload"])
                for r in csv.DictReader(f)}


def schedule():
    for rep in range(1, REPS + 1):
        for size in SIZES:
            combos = [(s, w) for s in SETUPS for w in WORKLOADS]
            random.Random(rep * 10_000_000 + size).shuffle(combos)
            for setup, workload in combos:
                yield rep, size, setup, workload


def one_run(db, rep, size, setup, workload, ops):
    seed = rep * 1000 + SIZES.index(size) * 10 + list(WORKLOADS).index(workload)
    warmup = max(20, ops // 10)
    started = datetime.now()
    t0 = time.perf_counter()
    build = prepare(db, size, setup)
    prep = time.perf_counter() - t0
    execute(db.products, operations(size, workload, seed + 500_000, warmup))
    ac_before = on_ac()
    plan = operations(size, workload, seed, ops)
    times, wall, returned = execute(db.products, plan)
    ac = int(ac_before and on_ac())
    if max(times) / 1e9 > SUSPECT_OP_S:
        return None
    total_mb, secondary_mb = index_mb(db)
    after = next(db.products.aggregate([{"$group": {
        "_id": None, "sum": {"$sum": "$stock_quantity"},
        "low": {"$sum": {"$cond": [{"$lt": ["$stock_quantity", THRESHOLD]}, 1, 0]}}}}]))
    ms = {"read": [t / 1e6 for t, op in zip(times, plan) if op is None],
          "write": [t / 1e6 for t, op in zip(times, plan) if op is not None]}
    ms["all"] = [t / 1e6 for t in times]
    raw = OUT / "raw_latencies" / f"{setup}_{size}_{workload}_run{rep}.csv.gz"
    raw.parent.mkdir(exist_ok=True)
    with gzip.open(raw, "wt", encoding="utf-8") as f:
        f.write("op_index,op_type,ms\n")
        f.writelines(f"{i},{'read' if op is None else 'write'},{t / 1e6:.4f}\n"
                     for i, (t, op) in enumerate(zip(times, plan)))
    append(LOG_CSV, LOG_COLUMNS, [{
        "method": setup, "dataset_size": size, "workload": workload, "run": rep,
        "started": started.isoformat(timespec="seconds"),
        "finished": datetime.now().isoformat(timespec="seconds"),
        "ops": ops, "warmup_ops": warmup, "n_reads": len(ms["read"]),
        "n_writes": len(ms["write"]), "prepare_s": f"{prep:.2f}",
        "index_build_s": f"{build:.2f}", "measured_s": f"{wall:.3f}",
        "max_op_ms": f"{max(ms['all']):.3f}", "secondary_index_mb": f"{secondary_mb:.3f}",
        "docs_returned": returned, "low_stock_after": after["low"],
        "stock_sum_after": after["sum"], "on_ac_power": ac}])
    # Written last: a run counts as finished only when these rows exist.
    append(RUNS_CSV, COLUMNS, [{
        "method": setup, "dataset_size": size, "clients": CLIENTS, "run": rep,
        "workload": workload, "op_type": kind, "seed": seed,
        "mean_ms": f"{statistics.fmean(v):.4f}", "p95_ms": f"{percentile(v, 0.95):.4f}",
        "throughput": f"{len(v) / wall:.3f}", "index_mb": f"{total_mb:.3f}"}
        for kind, v in ms.items()])
    return wall, prep


def write_environment(client, ops):
    ps = ("$c=Get-CimInstance Win32_Processor;$o=Get-CimInstance Win32_OperatingSystem;"
          "$m=Get-CimInstance Win32_ComputerSystem;$d=Get-PhysicalDisk|Select -First 1;"
          "\"CPU: $($c.Name), $($c.NumberOfCores) cores, $($c.NumberOfLogicalProcessors) threads\";"
          "\"RAM: $([math]::Round($m.TotalPhysicalMemory/1GB,1)) GB\";"
          "\"Disk: $($d.FriendlyName) ($($d.MediaType))\";"
          "\"OS: $($o.Caption) $($o.Version)\"")
    hw = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                        capture_output=True, text=True).stdout.strip().splitlines()
    cache = client.admin.command("serverStatus")["wiredTiger"]["cache"]
    lines = ["# Environment for the inventory benchmark", "",
             f"Recorded: {datetime.now():%Y-%m-%d %H:%M}", ""] + hw + [
        f"MongoDB: {client.server_info()['version']}, native Windows service, standalone, no Docker limits",
        f"WiredTiger cache limit: {cache['maximum bytes configured'] / 2**30:.1f} GB (default)",
        "Write concern: standalone default (w:1)",
        f"Python: {platform.python_version()}, PyMongo: {pymongo.version}", "",
        f"Sizes: {SIZES}; clients: {CLIENTS}; repetitions: {REPS}",
        f"Measured operations per run: {ops}; warm-up: {max(20, ops // 10)} (discarded)",
        f"Data seed: {SEED}; the operation seed is in inventory_runs.csv",
        "throughput = operations of that op_type / wall time of the whole mixed run",
        "index_mb = all indexes including _id; secondary_index_mb is in inventory_run_log.csv"]
    (OUT / "environment.md").write_text("  \n".join(lines) + "\n", encoding="utf-8")


def run(client, db, ops, limit):
    if CONFIG.exists():
        saved = json.loads(CONFIG.read_text())["ops"]
        if saved != ops:
            sys.exit(f"Earlier results used --ops {saved}; do not mix with {ops}")
    else:
        CONFIG.write_text(json.dumps({"ops": ops}))
        write_environment(client, ops)
    todo = list(schedule())
    done = finished_runs()
    say(f"RUN START ops={ops}, {len(done)}/{len(todo)} already done")
    count = 0
    for key in todo:
        if key in done:
            continue
        for attempt in range(3):
            result = one_run(db, *key, ops)
            if result:
                break
            say(f"REDO {key}: an operation took over {SUSPECT_OP_S} s")
        else:
            sys.exit(f"FAILED {key}: three suspect attempts")
        done.add(key)
        count += 1
        say(f"[{len(done)}/{len(todo)}] {key}: measured {result[0]:.1f} s, prepare {result[1]:.1f} s")
        if limit and count >= limit:
            say("LIMIT REACHED")
            return
    say("ALL RUNS COMPLETE")


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["load", "validate", "pilot", "run"])
    p.add_argument("--ops", type=int, default=1000)
    p.add_argument("--limit", type=int, default=0, help="stop after this many runs")
    a = p.parse_args()
    OUT.mkdir(exist_ok=True)
    client = MongoClient(URI, serverSelectionTimeoutMS=5000)
    client.admin.command("ping")
    db = client[DB_NAME]
    if a.command == "load":
        load(db)
    elif a.command == "validate":
        sys.exit(0 if validate(db) else 1)
    elif a.command == "pilot":
        pilot(db, [1000, 700, 500, 300, 200])
    else:
        run(client, db, a.ops, a.limit)


if __name__ == "__main__":
    main()
