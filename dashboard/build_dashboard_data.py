"""Build the public "board view" dashboard data for the GreenBasket BI case.

Usage:
    python build_dashboard_data.py ../data/sources ../../personal-site/public/greenbasket/data.json

Reads the raw source extracts, applies the cleaning steps the case asks for
(duplicates, refunds, code changes, UTC times, supplier names, gram units),
and writes small company-wide aggregates as JSON.

On purpose this shows only what the board already sees: company-wide symptoms.
It does NOT break results down by store type, hour, weather or member cohort,
because those breakdowns are what students must discover.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pandas as pd

TZ = "Australia/Melbourne"


def month(s: pd.Series) -> pd.Series:
    return s.dt.to_period("M").astype(str)


def normalise_supplier(name: str) -> str:
    """Same rule as etl/build_warehouse.py: 'SUNNY VALLEY FARMS', 'Sunny Valley Farms Pty Ltd' -> 'sunny valley'."""
    s = re.sub(r"[^a-z ]", " ", str(name).lower())
    s = re.sub(r"\b(pty|ltd|co|collective|farms?|bakers?|bakery|orchards?|meats|seafood)\b", " ", s)
    s = s.replace(" w ", " western ")
    s = re.sub(r"^w ", "western ", s.strip())
    return " ".join(s.split())


def main(src: Path, out: Path) -> None:
    dq = {}

    # ---------------- reference data ----------------
    stores = pd.read_csv(src / "pos/stores.csv")
    products = pd.read_csv(src / "pos/products.csv")
    code_map = pd.read_csv(src / "pos/product_code_changes.csv")
    old_to_new = dict(zip(code_map.old_code, code_map.new_code))
    dept = dict(zip(products.product_code, products.department))

    # ---------------- in-store sales (POS) ----------------
    txn = pd.read_csv(src / "pos/transactions.csv", parse_dates=["txn_datetime"])
    lines = pd.read_csv(src / "pos/transaction_lines.csv")

    dup = txn.duplicated(subset="transaction_no", keep="first")
    dq["duplicate_transactions_removed"] = int(dup.sum())
    txn = txn[~dup]
    lines = lines.drop_duplicates(subset=["transaction_no", "line_no"])
    dq["refund_transactions_netted"] = int((txn.txn_type == "REFUND").sum())

    remapped = lines.product_code.isin(old_to_new)
    dq["sale_lines_with_old_product_codes_remapped"] = int(remapped.sum())
    lines["product_code"] = lines.product_code.replace(old_to_new)
    lines["department"] = lines.product_code.map(dept)

    lines = lines.merge(txn[["transaction_no", "store_code", "txn_datetime", "txn_type"]],
                        on="transaction_no", how="inner")
    lines["month"] = month(lines.txn_datetime)
    sales = txn[txn.txn_type == "SALE"].copy()
    sales["month"] = month(sales.txn_datetime)
    sales["member"] = sales.member_id.notna()

    store_m = lines.groupby("month").line_amount.sum()          # net of refunds
    store_b = sales.groupby("month").size()
    member_share = (sales[sales.member].groupby("month").total_amount.sum()
                    / sales.groupby("month").total_amount.sum())

    # ---------------- online orders (app, UTC -> Melbourne) ----------------
    orders, items = [], []
    with open(src / "app/orders.jsonl") as f:
        for raw in f:
            d = json.loads(raw)
            orders.append((d["_id"], d["store_code"], d["placed_at"], d["order_total"]))
            for it in d["items"]:
                items.append((d["_id"], it["status"]))
    orders = pd.DataFrame(orders, columns=["order_id", "store_code", "placed_at", "total"])
    orders["placed_at"] = pd.to_datetime(orders.placed_at, utc=True, format="ISO8601").dt.tz_convert(TZ)
    orders["month"] = month(orders.placed_at.dt.tz_localize(None))
    items = pd.DataFrame(items, columns=["order_id", "status"])
    dq["app_orders_converted_from_utc"] = len(orders)

    online_m = orders.groupby("month").total.sum()
    online_b = orders.groupby("month").size()
    items = items.merge(orders[["order_id", "month"]], on="order_id")
    not_picked = (items[items.status != "picked"].groupby("month").size()
                  / items.groupby("month").size())

    reviews = pd.read_json(src / "app/reviews.jsonl", lines=True)
    reviews["month"] = month(pd.to_datetime(reviews.created_at, utc=True, format="ISO8601")
                             .dt.tz_convert(TZ).dt.tz_localize(None))
    rating_m = reviews.groupby("month").rating.mean()

    # ---------------- fresh waste (inventory files) ----------------
    inv = src / "inventory"
    deliv = pd.concat(pd.read_csv(p) for p in sorted(inv.glob("deliveries_*.csv")))
    woff = pd.concat(pd.read_csv(p) for p in sorted(inv.glob("writeoffs_*.csv")))
    suppliers = pd.read_csv(inv / "suppliers.csv")
    official_by_norm = dict(zip(suppliers.supplier_name.map(normalise_supplier), suppliers.supplier_code))
    matched = deliv.supplier_name.map(normalise_supplier).map(official_by_norm)
    if matched.isna().any():
        sys.exit(f"Supplier names not in suppliers.csv: {sorted(deliv.supplier_name[matched.isna()].unique())}")
    dq["supplier_name_spellings"] = int(deliv.supplier_name.nunique())
    dq["suppliers_after_matching"] = int(matched.nunique())
    dq["official_suppliers"] = len(suppliers)
    for df in (deliv, woff):
        g = df.unit == "g"
        df.loc[g, "qty"] = df.loc[g, "qty"] / 1000.0
        df.loc[g, "unit"] = "kg"
    dq["gram_rows_converted_to_kg"] = int(sum((pd.read_csv(p).unit == "g").sum()
                                              for p in sorted(inv.glob("*_20*.csv"))
                                              if "stock_counts" not in p.name))
    unit_cost = deliv.groupby("product_code").unit_cost.mean()
    deliv["cost"] = deliv.qty * deliv.unit_cost
    woff["cost"] = woff.qty * woff.product_code.map(unit_cost)
    deliv["month"] = deliv.date.str[:7]
    woff["month"] = woff.date.str[:7]
    waste_rate = woff.groupby("month").cost.sum() / deliv.groupby("month").cost.sum()

    # ---------------- assemble ----------------
    months = sorted(set(store_m.index) | set(online_m.index))
    months = [m for m in months if "2024-01" <= m <= "2026-06"]

    def series(s, nd=2):
        return [None if pd.isna(s.get(m)) else round(float(s.get(m)), nd) for m in months]

    total_rev = store_m.add(online_m, fill_value=0)
    total_b = store_b.add(online_b, fill_value=0)

    by_dept = lines.groupby("department").line_amount.sum().sort_values(ascending=False)
    by_store = (lines.groupby("store_code").line_amount.sum()
                .add(orders.groupby("store_code").total.sum(), fill_value=0))
    by_store = (stores.set_index("store_code").store_name.str.replace("GreenBasket ", "")
                .to_frame().join(by_store.rename("revenue")).sort_values("revenue", ascending=False))

    def fy(m0, m1):
        sel = [m for m in months if m0 <= m <= m1]
        rev = float(total_rev[sel].sum())
        bk = float(total_b[sel].sum())
        return {"revenue": round(rev), "baskets": int(bk), "avg_basket": round(rev / bk, 2),
                "online_share": round(float(online_m.reindex(sel).sum()) / rev, 4),
                "waste_rate": round(float(woff[woff.month.isin(sel)].cost.sum()
                                          / deliv[deliv.month.isin(sel)].cost.sum()), 4)}

    data = {
        "note": "All data is synthetic. GreenBasket and its stores are fictional.",
        "period": [months[0], months[-1]],
        "kpis": {"FY2025": fy("2024-07", "2025-06"), "FY2026": fy("2025-07", "2026-06")},
        "months": months,
        "revenue_instore": series(store_m, 0),
        "revenue_online": series(online_m, 0),
        "avg_basket": series(total_rev / total_b),
        "baskets": series(total_b, 0),
        "waste_rate": series(waste_rate, 4),
        "member_share": series(member_share, 4),
        "online_not_picked": series(not_picked, 4),
        "app_rating": series(rating_m, 2),
        "departments": [{"name": k, "revenue": round(float(v))} for k, v in by_dept.items()],
        "stores": [{"name": r.store_name, "revenue": round(float(r.revenue))}
                   for r in by_store.itertuples()],
        "data_quality": dq,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, separators=(",", ":")))
    print(f"wrote {out} ({out.stat().st_size / 1024:.1f} KB)")
    print(json.dumps({"kpis": data["kpis"], "data_quality": dq}, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
