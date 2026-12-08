"""Step 2: load the generated extracts into their source systems.

    pos/*.csv      -> PostgreSQL schema pos       (point-of-sale database)
    loyalty/*.csv  -> PostgreSQL schema loyalty   (GreenPoints database)
    app/*.jsonl    -> MongoDB database greenbasket_app (click-and-collect app)
    inventory/, external/ stay as CSV files in the landing folder

No cleaning happens here: the sources keep every data quality issue,
so the warehouse ETL has something real to fix.
"""
from __future__ import annotations

import json
import math

from pymongo import MongoClient

from common import MONGO_DB, MONGO_URI, SOURCES, copy_csv_file, pg

POS_TABLES = ["stores", "store_managers", "products", "product_code_changes", "product_prices",
              "promotions", "promotion_products", "transactions", "transaction_lines",
              "transaction_line_promotions"]
LOYALTY_TABLES = ["members", "member_change_log", "member_tier_history", "member_cards"]


def clean_nan(doc):
    """JSON from the generator can hold NaN, which MongoDB should not store.
    An empty loyalty block means 'not a member', so it is dropped (as the case describes)."""
    if isinstance(doc, dict):
        out = {}
        for k, v in doc.items():
            v = clean_nan(v)
            if v is None or (isinstance(v, float) and math.isnan(v)):
                continue
            if k == "loyalty" and not v:
                continue
            out[k] = v
        return out
    if isinstance(doc, list):
        return [clean_nan(v) for v in doc]
    return doc


def load_postgres() -> None:
    with pg() as conn:
        for schema, tables in (("pos", POS_TABLES), ("loyalty", LOYALTY_TABLES)):
            for t in reversed(tables):
                conn.execute(f"TRUNCATE {schema}.{t} CASCADE")
            for t in tables:
                n = copy_csv_file(conn, f"{schema}.{t}", SOURCES / schema / f"{t}.csv")
                print(f"  postgres {schema}.{t:<28} {n:>10,} rows")


def load_mongo() -> None:
    db = MongoClient(MONGO_URI)[MONGO_DB]
    for name in ("orders", "reviews", "app_users"):
        db[name].drop()
        with open(SOURCES / "app" / f"{name}.jsonl") as f:
            docs = [clean_nan(json.loads(line)) for line in f]
        db[name].insert_many(docs)
        print(f"  mongodb  {MONGO_DB}.{name:<20} {len(docs):>10,} documents")
    db.orders.create_index("store_code")
    db.reviews.create_index("order_id")


def main() -> None:
    print("Loading source systems")
    load_postgres()
    load_mongo()
    files = sorted((SOURCES / "inventory").glob("*.csv")) + sorted((SOURCES / "external").glob("*.csv"))
    print(f"  files    inventory/ and external/      {len(files):>10,} CSV files left in the landing folder")


if __name__ == "__main__":
    main()
