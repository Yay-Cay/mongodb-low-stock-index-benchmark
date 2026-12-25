"""Access-control test: a limited database user must not be able to create or
drop indexes (or write data) unless its role allows it.

It creates three roles and one user per role, tries five operations with each
user (plus one connection with no login), and compares what happened with what
should happen. A denied operation must fail with MongoDB error code 13
("Unauthorized").

MongoDB must be started WITH access control (a root user, e.g. the
MONGO_INITDB_ROOT_USERNAME / MONGO_INITDB_ROOT_PASSWORD Docker variables).
Use a test database. The script creates and deletes users, roles and the test
collection. Do not commit passwords to GitHub.

Usage:
    python scripts/access_control_test.py \
        --admin-uri "mongodb://admin:<root password>@localhost:27017/?authSource=admin" \
        --host localhost:27017 --db index_test --out data/access_control_results.csv
"""
import argparse
import csv
import os
import sys

from pymongo import MongoClient
from pymongo.errors import OperationFailure

UNAUTHORIZED = 13

# role name -> MongoDB privilege actions on the test collection
ROLES = {
    "ac_reader": ["find", "listIndexes"],
    "ac_tuner": ["find", "listIndexes", "createIndex", "dropIndex"],
    "ac_app": ["find", "insert", "update", "remove"],
}
OPERATIONS = ["find", "listIndexes", "createIndex", "dropIndex", "insert"]
EXPECTED = {
    "ac_reader": dict(find=True, listIndexes=True, createIndex=False, dropIndex=False, insert=False),
    "ac_tuner": dict(find=True, listIndexes=True, createIndex=True, dropIndex=True, insert=False),
    "ac_app": dict(find=True, listIndexes=False, createIndex=False, dropIndex=False, insert=True),
    "anonymous": dict(find=False, listIndexes=False, createIndex=False, dropIndex=False, insert=False),
}


def attempt(coll, op):
    """Run one operation. Returns 'allowed', 'denied' or 'error: ...'."""
    try:
        if op == "find":
            list(coll.find().limit(1))
        elif op == "listIndexes":
            list(coll.list_indexes())
        elif op == "createIndex":
            coll.create_index("ac_probe")
        elif op == "dropIndex":
            coll.drop_index("ac_drop_1")
        elif op == "insert":
            coll.insert_one({"ac_marker": True})
        return "allowed"
    except OperationFailure as e:
        if e.code == UNAUTHORIZED:
            return "denied"
        return f"error: code {e.code} {str(e)[:80]}"
    except Exception as e:  # connection problems etc.
        return f"error: {type(e).__name__} {str(e)[:80]}"


def prepare(admin_coll):
    """Admin puts the collection in a known state before each role is tested."""
    for name in ("ac_probe_1",):
        try:
            admin_coll.drop_index(name)
        except Exception:
            pass
    admin_coll.create_index("ac_drop")  # creates index 'ac_drop_1'
    admin_coll.delete_many({"ac_marker": True})


def evaluate(role, make_coll, admin_coll):
    results = []
    for op in OPERATIONS:
        prepare(admin_coll)  # fresh state so every operation is a fair test
        actual = attempt(make_coll(), op)
        expected = "allowed" if EXPECTED[role][op] else "denied"
        results.append(dict(role=role, operation=op, expected=expected,
                            actual=actual, passed=(actual == expected)))
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--admin-uri", required=True)
    ap.add_argument("--host", default="localhost:27017", help="host:port used for the test users")
    ap.add_argument("--db", default="index_test")
    ap.add_argument("--coll", default="ac_products")
    ap.add_argument("--out", default="data/access_control_results.csv")
    ap.add_argument("--keep", action="store_true", help="do not delete test users/roles afterwards")
    args = ap.parse_args()

    pwd = os.environ.get("AC_TEST_PASSWORD", "ChangeMe_Test1")
    admin = MongoClient(args.admin_uri)
    admin_db = admin["admin"]
    admin_coll = admin[args.db][args.coll]

    admin_coll.drop()
    admin_coll.insert_many([{"ac_field": i, "ac_probe": i, "ac_drop": i} for i in range(10)])

    for role, actions in ROLES.items():
        user = role + "_user"
        for cmd, name in (("dropUser", user), ("dropRole", role)):
            try:
                admin_db.command(cmd, name)
            except OperationFailure:
                pass  # did not exist yet
        admin_db.command("createRole", role, roles=[], privileges=[
            {"resource": {"db": args.db, "collection": args.coll}, "actions": actions}])
        admin_db.command("createUser", user, pwd=pwd, roles=[{"role": role, "db": "admin"}])

    rows = []
    for role in ROLES:
        def make_coll(role=role):
            c = MongoClient(args.host, username=role + "_user", password=pwd, authSource="admin")
            return c[args.db][args.coll]
        rows += evaluate(role, make_coll, admin_coll)
    rows += evaluate("anonymous", lambda: MongoClient(args.host)[args.db][args.coll], admin_coll)

    if not args.keep:
        for role in ROLES:
            for cmd, name in (("dropUser", role + "_user"), ("dropRole", role)):
                try:
                    admin_db.command(cmd, name)
                except OperationFailure:
                    pass
        admin_coll.drop()

    with open(args.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    print(f"{'role':10} {'operation':12} {'expected':9} {'actual':9} pass")
    for r in rows:
        print(f"{r['role']:10} {r['operation']:12} {r['expected']:9} {r['actual'][:9]:9} {'yes' if r['passed'] else 'NO'}")
    failed = [r for r in rows if not r["passed"]]
    print(f"\nwrote {args.out}: {len(rows) - len(failed)}/{len(rows)} checks passed")
    if any(r["role"] == "anonymous" and r["actual"] == "allowed" for r in rows):
        print("NOTE: the anonymous connection was allowed. MongoDB is probably running WITHOUT access control.")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
