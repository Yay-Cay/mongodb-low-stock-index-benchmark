"""Integrity test: an index may change SPEED, never ANSWERS (and never the data).

For every index setup in the configs file the script
  1. makes a fresh copy of the source collection (so every setup starts from identical data),
  2. drops all non-_id indexes and builds the setup's indexes,
  3. runs every query and fingerprints the result ("before_updates"),
  4. optionally applies the SAME random stock updates as the benchmark
     ($inc stock_quantity by -5..50 on a random product) and repeats the queries and a
     fingerprint of the whole collection ("after_updates").
Every setup must return exactly the same as the reference (first setup in the file, normally
no index) AND the same as a full collection scan (hint $natural), which does not use any index.

It also records whether each query used an index (IXSCAN). This shows, for example, that the
partial index is not used by a query outside its filter.

WARNING: it drops and refills the target collection (--coll). Never point --coll at a collection
you need. The source (--source-coll) is only read.

Real run (PowerShell, from the tests folder):
    python scripts/integrity_test.py --uri "mongodb://admin:<password>@localhost:27017/?authSource=admin" `
        --db inventory_bench --source-coll master_100000 --coll products_integrity `
        --configs scripts/inventory_index_configs.json --queries scripts/inventory_queries.json `
        --updates 5000 --out data/integrity_results.csv
"""
import argparse
import csv
import hashlib
import json
import random
import sys


def get_client(uri):
    from pymongo import MongoClient
    return MongoClient(uri)


def to_sort(spec):
    return [(f, int(d)) for f, d in spec]


def apply_config(coll, specs):
    """Drop all non-_id indexes, then build the setup's indexes.
    An index is either [[field, 1|-1], ...] or {"keys": [[field, 1|-1], ...], <createIndex options>}."""
    coll.drop_indexes()
    for spec in specs:
        if isinstance(spec, dict):
            opts = {k: v for k, v in spec.items() if k != "keys"}
            coll.create_index(to_sort(spec["keys"]), **opts)
        else:
            coll.create_index(to_sort(spec))


def resolve(obj, cats):
    """Replace the tokens "@category0", "@category1" ... by real category values."""
    if isinstance(obj, dict):
        return {k: resolve(v, cats) for k, v in obj.items()}
    if isinstance(obj, list):
        return [resolve(v, cats) for v in obj]
    if isinstance(obj, str) and obj.startswith("@category"):
        i = int(obj[len("@category"):])
        if i >= len(cats):
            sys.exit(f"query needs {obj} but the collection has only {len(cats)} categories")
        return cats[i]
    return obj


def run_query(coll, q, filt, scan=False):
    """Matching _id values in a comparable order. scan=True forces a collection scan."""
    cur = coll.find(filt, {"_id": 1})
    if scan:
        cur = cur.hint([("$natural", 1)])
    if "limit" in q:
        sort = to_sort(q.get("sort", []))
        if not any(f == "_id" for f, _ in sort):
            sort.append(("_id", 1))  # tie-break so equal sort values cannot differ
        return [str(d["_id"]) for d in cur.sort(sort).limit(int(q["limit"]))]
    return sorted(str(d["_id"]) for d in cur)


def fingerprint(items):
    return hashlib.sha256("\n".join(items).encode()).hexdigest()


def uses_index(coll, q, filt):
    try:
        cur = coll.find(filt)
        if q.get("sort"):
            cur = cur.sort(to_sort(q["sort"]))
        if "limit" in q:
            cur = cur.limit(int(q["limit"]))
        return "IXSCAN" in json.dumps(cur.explain()["queryPlanner"]["winningPlan"])
    except Exception:
        return ""


def fresh_copy(db, source, target, batch=10000):
    db[target].drop()
    buf, n = [], 0
    for d in db[source].find():
        buf.append(d)
        if len(buf) == batch:
            db[target].insert_many(buf)
            n += len(buf)
            buf = []
    if buf:
        db[target].insert_many(buf)
        n += len(buf)
    return n


def apply_updates(coll, n_updates, seed, max_id):
    """Same rule as the benchmark: random product 1..max_id, change = random int -5..50."""
    rnd = random.Random(seed)
    for _ in range(n_updates):
        coll.update_one({"_id": rnd.randint(1, max_id)}, {"$inc": {"stock_quantity": rnd.randint(-5, 50)}})


def state_hash(coll):
    return fingerprint([f"{d['_id']}:{d.get('stock_quantity')}" for d in coll.find({}, {"stock_quantity": 1}).sort("_id", 1)])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--uri", default="mongodb://localhost:27017")
    ap.add_argument("--db", default="inventory_bench")
    ap.add_argument("--source-coll", required=True, help="collection to copy from, e.g. master_100000 (read only)")
    ap.add_argument("--coll", default="products_integrity", help="working copy that is DROPPED and refilled")
    ap.add_argument("--configs", required=True)
    ap.add_argument("--queries", required=True)
    ap.add_argument("--updates", type=int, default=0, help="number of benchmark-style updates to apply per setup")
    ap.add_argument("--update-seed", type=int, default=7)
    ap.add_argument("--out", default="data/integrity_results.csv")
    a = ap.parse_args()
    if a.source_coll == a.coll:
        sys.exit("--source-coll and --coll must be different collections")

    configs = json.load(open(a.configs))
    queries = json.load(open(a.queries))
    db = get_client(a.uri)[a.db]
    n_src = db[a.source_coll].count_documents({})
    if n_src == 0:
        sys.exit(f"source collection {a.db}.{a.source_coll} is empty or missing")
    cats = sorted(db[a.source_coll].distinct("category"))
    print(f"source {a.db}.{a.source_coll}: {n_src} documents, {len(cats)} categories")

    names = list(configs)
    reference = names[0]
    ref = {}
    rows = []
    for name in names:
        coll = db[a.coll]
        fresh_copy(db, a.source_coll, a.coll)
        apply_config(coll, configs[name])
        phases = [("before_updates", None)]
        if a.updates:
            phases.append(("after_updates", a.updates))
        for phase, n_upd in phases:
            if n_upd:
                apply_updates(coll, n_upd, a.update_seed, n_src)
                sh = state_hash(coll)
                ref.setdefault((phase, "STATE"), sh)
                rows.append({"phase": phase, "query_id": "WHOLE_COLLECTION_STATE", "setup": name,
                             "n_results": coll.count_documents({}), "result_hash": sh[:12],
                             "matches_reference": sh == ref[(phase, "STATE")], "matches_scan": "",
                             "uses_index": ""})
            for q in queries:
                filt = resolve(q.get("filter", {}), cats)
                ids = run_query(coll, q, filt)
                h = fingerprint(ids)
                ref.setdefault((phase, q["id"]), h)
                try:
                    scan = fingerprint(run_query(coll, q, filt, scan=True)) == h
                except Exception:
                    scan = ""
                rows.append({"phase": phase, "query_id": q["id"], "setup": name, "n_results": len(ids),
                             "result_hash": h[:12], "matches_reference": h == ref[(phase, q["id"])],
                             "matches_scan": scan, "uses_index": uses_index(coll, q, filt)})
        print(f"  finished setup {name}")

    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    bad = [r for r in rows if r["matches_reference"] is False or r["matches_scan"] is False]
    print(f"\nreference setup: {reference}; {len(queries)} queries x {len(names)} setups"
          + (f"; {a.updates} updates per setup" if a.updates else "") + f"; wrote {a.out}")
    for q in queries:
        sub = [r for r in rows if r["query_id"] == q["id"] and r["phase"] == "before_updates"]
        print(f"  {q['id']:32s} results={sub[0]['n_results']:>7}  same_for_all={all(r['matches_reference'] for r in sub)}"
              f"  used_index={[(r['setup'][0], r['uses_index']) for r in sub if r['uses_index'] != '']}")
    if bad:
        print(f"\nFAIL: {len(bad)} results differ from the reference or from a collection scan:")
        for r in bad:
            print("  ", r["phase"], r["query_id"], r["setup"])
        sys.exit(1)
    print("\nPASS: every index setup gave identical results (and identical data after updates)")


if __name__ == "__main__":
    main()
