"""Seeded product generator for the inventory (low-stock) extension.

The same (size, seed) always produces the same documents. Standard library only.

stock_quantity: each product is low stock with probability 0.05 (uniform 0..9),
otherwise uniform 10..500, so about 5% of products match stock_quantity < 10.
"""
import random
from datetime import datetime, timedelta

SEED = 42
LOW_STOCK_SHARE = 0.05
THRESHOLD = 10
MAX_STOCK = 500
CATEGORIES = [
    "Electronics", "Computers", "Phones", "Audio", "Cameras", "Gaming", "Home",
    "Kitchen", "Furniture", "Garden", "Tools", "Automotive", "Sports", "Outdoors",
    "Toys", "Books", "Stationery", "Clothing", "Shoes", "Beauty",
]
WAREHOUSES = ["WH-1", "WH-2", "WH-3", "WH-4", "WH-5"]
BASE_DATE = datetime(2026, 1, 1)


def products(size, seed=SEED):
    rng = random.Random(seed)
    for i in range(1, size + 1):
        if rng.random() < LOW_STOCK_SHARE:
            stock = rng.randint(0, THRESHOLD - 1)
        else:
            stock = rng.randint(THRESHOLD, MAX_STOCK)
        category = rng.choice(CATEGORIES)
        yield {
            "_id": i,
            "sku": f"SKU-{i:08d}",
            "name": f"{category} item {i}",
            "category": category,
            "price": round(rng.uniform(1, 2000), 2),
            "stock_quantity": stock,
            "reorder_level": rng.randint(10, 50),
            "warehouse": rng.choice(WAREHOUSES),
            "updated_at": BASE_DATE + timedelta(seconds=rng.randrange(180 * 86400)),
        }
