"""Least-privilege test for the inventory database (SEG2102).

Shows that an application user who may only find, insert and update products
is refused when it tries to create or drop an index, delete products or read
another collection.

Run it against a SEPARATE, EMPTY MongoDB started with --auth on port 27018,
never against the server that holds the benchmark data. See the README for the
command that starts that server. Passwords are random, kept in memory only and
never printed. To run the test again, start the server with a new empty folder.

    python access_control_test.py

Output: access_control_results.csv in the current folder.
"""

import csv
import secrets
import sys

from pymongo import MongoClient
from pymongo.errors import OperationFailure

HOST, PORT = "127.0.0.1", 27018
DB = "inventory_access_test"
UNAUTHORIZED = 13  # MongoDB's error code for "not authorized"


def connect(user=None, password=None):
    login = {"username": user, "password": password, "authSource": "admin"} if user else {}
    return MongoClient(HOST, PORT, serverSelectionTimeoutMS=5000, **login)


def attempt(action):
    """Run one action. Return ('allowed' or 'denied', error code)."""
    try:
        action()
        return "allowed", ""
    except OperationFailure as error:
        if error.code == UNAUTHORIZED:
            return "denied", error.code
        raise


def main():
    admin_password, app_password = secrets.token_urlsafe(24), secrets.token_urlsafe(24)

    # A new --auth server lets a local connection create the first user only.
    try:
        connect().admin.command("createUser", "test_admin", pwd=admin_password, roles=["root"])
    except OperationFailure as error:
        sys.exit(f"Could not create the first user ({error.code}). "
                 "Start the server with a new, empty --dbpath folder and try again.")

    # Prove that authentication is really switched on.
    state, _ = attempt(lambda: connect()[DB].products.find_one())
    if state != "denied":
        sys.exit("The server accepts users who are not logged in. Restart it with --auth.")

    admin = connect("test_admin", admin_password)
    admin[DB].products.insert_one({"_id": 1, "sku": "SKU-1", "stock_quantity": 7})
    admin[DB].staff.insert_one({"_id": 1})
    admin.admin.command(
        "createRole", "stock_app",
        privileges=[{"resource": {"db": DB, "collection": "products"},
                     "actions": ["find", "insert", "update"]}],
        roles=[],
    )
    admin.admin.command("createUser", "stock_user", pwd=app_password, roles=["stock_app"])

    app = connect("stock_user", app_password)[DB]
    tests = [
        ("find low-stock products", "allowed",
         lambda: list(app.products.find({"stock_quantity": {"$lt": 10}}))),
        ("update stock", "allowed",
         lambda: app.products.update_one({"_id": 1}, {"$inc": {"stock_quantity": 5}})),
        ("insert a product", "allowed",
         lambda: app.products.insert_one({"_id": 2, "sku": "SKU-2", "stock_quantity": 3})),
        ("create an index", "denied",
         lambda: app.products.create_index([("stock_quantity", 1)])),
        ("drop all indexes", "denied", lambda: app.products.drop_indexes()),
        ("delete a product", "denied", lambda: app.products.delete_one({"_id": 1})),
        ("read another collection", "denied", lambda: app.staff.find_one()),
    ]

    rows = []
    for name, expected, action in tests:
        actual, code = attempt(action)
        rows.append([name, expected, actual, code, "pass" if actual == expected else "FAIL"])
        print(f"{rows[-1][-1]:4}  {name}: {actual}")

    with open("access_control_results.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["action", "expected", "actual", "error_code", "result"])
        writer.writerows(rows)

    print("MongoDB version:", admin.server_info()["version"])
    if any(row[-1] == "FAIL" for row in rows):
        sys.exit(1)


if __name__ == "__main__":
    main()
