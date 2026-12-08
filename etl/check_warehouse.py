"""Reconcile the warehouse with its sources. Exits with an error if any check fails."""
from __future__ import annotations

import sys

from pymongo import MongoClient

from common import MONGO_DB, MONGO_URI, pg

CHECKS = [
    ("In-store net sales match the de-duplicated POS lines",
     "SELECT round(sum(net_amount),2) FROM dw.fact_sales WHERE channel_key = 1",
     """SELECT round(sum(l.line_amount),2) FROM (SELECT DISTINCT ON (transaction_no, line_no) *
          FROM pos.transaction_lines) l
        JOIN (SELECT DISTINCT transaction_no FROM pos.transactions) t USING (transaction_no)"""),
    ("Every till transaction is one basket",
     "SELECT count(DISTINCT basket_id) FROM dw.fact_sales WHERE channel_key = 1",
     "SELECT count(DISTINCT transaction_no) FROM pos.transactions"),
    ("Every sale line found its store, product, customer and date",
     """SELECT count(*) FROM dw.fact_sales f LEFT JOIN dw.dim_date d USING (date_key)
        WHERE f.store_key IS NULL OR f.product_key IS NULL OR f.customer_key IS NULL OR d.date_key IS NULL""",
     "SELECT 0"),
    ("Each member has exactly one current customer version",
     "SELECT count(*) FROM dw.dim_customer WHERE is_current AND customer_key > 0",
     "SELECT count(*) FROM loyalty.members"),
    ("Current customer postcode equals the loyalty system's postcode",
     """SELECT count(*) FROM dw.dim_customer c JOIN loyalty.members m USING (member_id)
        WHERE c.is_current AND c.postcode = m.postcode""",
     "SELECT count(*) FROM loyalty.members"),
    ("Each store has exactly one current version",
     "SELECT count(*) FROM dw.dim_store WHERE is_current",
     "SELECT count(*) FROM pos.stores"),
    ("No product codes from before July 2025 are left in sales",
     """SELECT count(*) FROM dw.fact_sales f JOIN dw.dim_product p USING (product_key)
        WHERE p.product_code IN (SELECT old_code FROM pos.product_code_changes)""",
     "SELECT 0"),
]


def main() -> None:
    print("\nChecks")
    failed = 0
    with pg() as conn:
        for name, got_sql, want_sql in CHECKS:
            got = conn.execute(got_sql).fetchone()[0]
            want = conn.execute(want_sql).fetchone()[0]
            ok = got == want
            failed += not ok
            print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {got} vs {want}")
        orders_dw = conn.execute("SELECT count(*) FROM dw.fact_online_order").fetchone()[0]
    orders_src = MongoClient(MONGO_URI)[MONGO_DB].orders.count_documents({})
    ok = orders_dw == orders_src
    failed += not ok
    print(f"  [{'PASS' if ok else 'FAIL'}] Every app order is in fact_online_order: {orders_dw} vs {orders_src}")
    if failed:
        sys.exit(f"{failed} check(s) failed")
    print("  All checks passed")


if __name__ == "__main__":
    main()
