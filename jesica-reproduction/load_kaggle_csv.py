"""Load the Kaggle "Synthetic E-Commerce Dataset (Very Large)" CSV files into MongoDB.

The CSV files use ';' as the separator, which mongoimport does not support,
so this script reads them with Python and inserts them in batches.

Usage (from the folder that holds the unzipped CSV files):
    python load_kaggle_csv.py orderline.csv orderlines
    python load_kaggle_csv.py product.csv products
    python load_kaggle_csv.py orderline.csv orderlines --dry-run   # check parsing only

Set MONGO_URI if your MongoDB is not at mongodb://localhost:27017/.
"""

import argparse
import csv
import os
import sys
import time

# Column types for each file. Anything not listed stays a string.
INT_FIELDS = {
    "order_id", "orderline_id", "product_id", "quantity",
    "stock_quantity", "review_count",
}
FLOAT_FIELDS = {
    "unit_price", "subtotal", "price", "cost", "weight_kg",
    "length_cm", "width_cm", "height_cm", "rating_average",
}


def convert(row: dict) -> dict:
    doc = {}
    for key, value in row.items():
        if key in INT_FIELDS and value != "":
            doc[key] = int(value)
        elif key in FLOAT_FIELDS and value != "":
            doc[key] = float(value)
        else:
            doc[key] = value
    return doc


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("csv_file")
    parser.add_argument("collection")
    parser.add_argument("--db", default="jesica_db")
    parser.add_argument("--batch", type=int, default=10_000)
    parser.add_argument("--dry-run", action="store_true",
                        help="parse the first 5 rows and print them; do not touch MongoDB")
    args = parser.parse_args()

    with open(args.csv_file, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter=";")

        if args.dry_run:
            for i, row in enumerate(reader):
                print(convert(row))
                if i == 4:
                    break
            return

        from pymongo import MongoClient
        uri = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
        coll = MongoClient(uri)[args.db][args.collection]
        coll.drop()  # start clean so a rerun never doubles the data

        batch, total, start = [], 0, time.perf_counter()
        for row in reader:
            batch.append(convert(row))
            if len(batch) >= args.batch:
                coll.insert_many(batch, ordered=True)  # ordered keeps CSV order for $limit subsets
                total += len(batch)
                batch = []
                if total % 500_000 == 0:
                    print(f"{total:,} rows loaded ({time.perf_counter() - start:.0f} s)")
        if batch:
            coll.insert_many(batch, ordered=True)
            total += len(batch)

    print(f"Done: {total:,} rows into {args.db}.{args.collection} "
          f"in {time.perf_counter() - start:.0f} s")
    print(f"Count check: {coll.count_documents({}):,} documents")


if __name__ == "__main__":
    sys.exit(main())
