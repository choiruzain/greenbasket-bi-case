"""Step 3: extract from the three source types, transform, and load the dw star schema.

Extract
    PostgreSQL pos.*      stores, managers, products, promotions, till transactions
    PostgreSQL loyalty.*  members and their postcode change log
    MongoDB app           click-and-collect orders and reviews
    CSV landing folder    inventory (stock counts, deliveries, write-offs), weather, holidays
Transform
    every known data quality issue is fixed in one named function (see docs/star_schema.md)
Load
    dw.dim_* first, then dw.fact_*, with COPY

Comments marked DQ-n refer to the numbered issues in docs/data_sources.md.
"""
from __future__ import annotations

import re
import time

import numpy as np
import pandas as pd
from pymongo import MongoClient

from common import MONGO_DB, MONGO_URI, SOURCES, TZ, copy_df, pg, query

END_OF_TIME = pd.Timestamp("9999-12-31")
START_OF_TIME = pd.Timestamp("1900-01-01")
CHANNEL_INSTORE, CHANNEL_ONLINE = 1, 2


def log(msg: str, t0=[time.time()]) -> None:
    print(f"  [{time.time() - t0[0]:5.1f}s] {msg}")


# =====================================================================================
# Helpers
# =====================================================================================
def date_key(s: pd.Series) -> pd.Series:
    return (s.dt.year * 10000 + s.dt.month * 100 + s.dt.day).astype("int64")


def scd2_lookup(facts: pd.DataFrame, dim: pd.DataFrame, code: str, when: str, key: str) -> pd.Series:
    """Find the dimension version that was valid on each fact's date (SCD type 2 lookup)."""
    f = facts[[code, when]].reset_index()
    m = f.merge(dim[[code, "valid_from", "valid_to", key]], on=code, how="left")
    ok = (m[when] >= m.valid_from) & (m[when] <= m.valid_to)
    hit = m[ok].drop_duplicates("index").set_index("index")[key]
    return hit.reindex(facts.index)


def close_periods(df: pd.DataFrame, code: str) -> pd.DataFrame:
    """Make SCD periods contiguous: each version ends the day before the next starts."""
    df = df.sort_values([code, "valid_from"]).copy()
    nxt = df.groupby(code).valid_from.shift(-1)
    df["valid_to"] = (nxt - pd.Timedelta(days=1)).fillna(END_OF_TIME)
    first = df.groupby(code).cumcount() == 0
    df.loc[first, "valid_from"] = START_OF_TIME      # cover facts before the first recorded change
    df["is_current"] = df.valid_to == END_OF_TIME
    return df


def normalise_supplier(name: str) -> str:
    """DQ-9: 'SUNNY VALLEY FARMS', 'Sunny Valley Farms Pty Ltd' -> 'sunny valley'."""
    s = re.sub(r"[^a-z ]", " ", str(name).lower())
    s = re.sub(r"\b(pty|ltd|co|collective|farms?|bakers?|bakery|orchards?|meats|seafood)\b", " ", s)
    s = s.replace(" w ", " western ")
    s = re.sub(r"^w ", "western ", s.strip())
    return " ".join(s.split())


# =====================================================================================
# Dimensions
# =====================================================================================
def build_dim_date() -> pd.DataFrame:
    days = pd.date_range("2024-01-01", "2026-06-30", freq="D")
    hol = pd.read_csv(SOURCES / "external/public_holidays_vic.csv", parse_dates=["date"])
    d = pd.DataFrame({"full_date": days})
    d["date_key"] = date_key(d.full_date)
    d["day_name"] = d.full_date.dt.day_name()
    d["day_of_week"] = d.full_date.dt.day_of_week + 1
    d["is_weekend"] = d.day_of_week >= 6
    d["week_start"] = d.full_date - pd.to_timedelta((d.full_date.dt.day_of_week - 2) % 7, unit="D")
    d["month_num"] = d.full_date.dt.month
    d["month_name"] = d.full_date.dt.month_name()
    d["quarter"] = d.full_date.dt.year.astype(str) + "-Q" + d.full_date.dt.quarter.astype(str)
    d["year"] = d.full_date.dt.year
    d["fiscal_year"] = "FY" + (d.full_date.dt.year + (d.full_date.dt.month >= 7)).astype(str)
    d = d.merge(hol.rename(columns={"date": "full_date"}), on="full_date", how="left")
    d["is_public_holiday"] = d.holiday_name.notna()
    return d


def build_dim_store(conn) -> pd.DataFrame:
    stores = query(conn, "SELECT * FROM pos.stores")
    mgr = query(conn, "SELECT store_code, manager_name, valid_from FROM pos.store_managers")
    stations = pd.read_csv(SOURCES / "external/store_weather_station.csv")
    stations = stations.groupby("store_code").weather_station.agg(lambda s: "/".join(sorted(s)))
    mgr["valid_from"] = pd.to_datetime(mgr.valid_from)
    d = close_periods(mgr, "store_code").merge(stores, on="store_code")
    d["weather_station"] = d.store_code.map(stations)
    d = d.sort_values(["store_code", "valid_from"]).reset_index(drop=True)
    d["store_key"] = np.arange(1, len(d) + 1)
    return d


def build_dim_supplier() -> pd.DataFrame:
    s = pd.read_csv(SOURCES / "inventory/suppliers.csv")
    s["supplier_key"] = np.arange(1, len(s) + 1)
    return s


def build_dim_product(conn, suppliers: pd.DataFrame, short_life_codes: set) -> pd.DataFrame:
    p = query(conn, "SELECT * FROM pos.products")
    changes = query(conn, "SELECT old_code, new_code FROM pos.product_code_changes")
    p = p.merge(changes.rename(columns={"new_code": "product_code", "old_code": "old_product_code"}),
                on="product_code", how="left")
    p = p.merge(suppliers[["supplier_code", "supplier_key"]], on="supplier_code", how="left")
    p["is_short_life"] = p.product_code.isin(short_life_codes)
    p["product_key"] = p.product_id
    return p


def build_dim_customer(conn) -> pd.DataFrame:
    """SCD2 on postcode. DQ-6: members.postcode is overwritten, so history is rebuilt
    from the change log: the first version holds the oldest postcode."""
    m = query(conn, "SELECT * FROM loyalty.members")
    log_ = query(conn, "SELECT member_id, old_value, new_value, changed_at FROM loyalty.member_change_log "
                       "WHERE field = 'postcode' ORDER BY member_id, changed_at")
    log_["changed_at"] = pd.to_datetime(log_.changed_at)
    first_old = log_.groupby("member_id").old_value.first()
    v0 = m[["member_id"]].assign(postcode=m.member_id.map(first_old).fillna(m.postcode),
                                 valid_from=pd.Timestamp("1900-01-01"))
    later = log_.rename(columns={"new_value": "postcode", "changed_at": "valid_from"})[
        ["member_id", "postcode", "valid_from"]]
    v = close_periods(pd.concat([v0, later]), "member_id")
    v = v.merge(m.drop(columns="postcode"), on="member_id")
    # DQ-8: birth year missing for about 12% of members -> age band 'Unknown'
    v["birth_year"] = pd.to_numeric(v.birth_year).round().astype("Int64")
    age = 2026 - v.birth_year.astype("float")
    bins = [0, 25, 35, 45, 55, 65, 200]
    labels = ["Under 25", "25-34", "35-44", "45-54", "55-64", "65+"]
    v["age_band"] = pd.cut(age, bins=bins, labels=labels, right=False).astype(str).replace("nan", "Unknown")
    v = v.sort_values(["member_id", "valid_from"]).reset_index(drop=True)
    v["customer_key"] = np.arange(1, len(v) + 1)
    none = pd.DataFrame([{"customer_key": 0, "member_id": None, "age_band": "Not a member",
                          "valid_from": START_OF_TIME, "valid_to": END_OF_TIME, "is_current": True}])
    return pd.concat([none, v], ignore_index=True)


def build_dim_promotion(conn) -> pd.DataFrame:
    p = query(conn, "SELECT * FROM pos.promotions ORDER BY promo_code")
    p["promotion_key"] = np.arange(1, len(p) + 1)
    none = pd.DataFrame([{"promotion_key": 0, "promo_code": "NONE", "promo_name": "No promotion",
                          "promo_type": "None", "discount_pct": 0}])
    return pd.concat([none, p], ignore_index=True)


# =====================================================================================
# Facts
# =====================================================================================
def instore_sales(conn, code_map: dict, promos: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    dq = {}
    txn = query(conn, "SELECT transaction_no, store_code, txn_datetime, txn_type, member_id "
                      "FROM pos.transactions")
    # DQ-1: duplicate till transactions after till restarts -> keep the first copy
    dq["duplicate_transactions_removed"] = int(txn.transaction_no.duplicated().sum())
    txn = txn.drop_duplicates("transaction_no")
    log("in-store: transactions read")
    lines = query(conn, "SELECT DISTINCT * FROM pos.transaction_lines")
    lines = lines.drop_duplicates(["transaction_no", "line_no"])
    log("in-store: lines read")
    # DQ-3: old product codes before 1 July 2025 -> current codes
    dq["sale_lines_old_codes_remapped"] = int(lines.product_code.isin(code_map).sum())
    lines["product_code"] = lines.product_code.replace(code_map)
    log("in-store: codes remapped")

    # promotions: a line can carry several, keep the largest and count them
    lp = query(conn, "SELECT DISTINCT * FROM pos.transaction_line_promotions")
    lp = lp.merge(promos[["promo_code", "promotion_key", "discount_pct"]], on="promo_code")
    lp = lp.sort_values("discount_pct", ascending=False)
    log("in-store: line promotions read")
    cnt = lp.groupby(["transaction_no", "line_no"]).size().rename("promotion_count")
    top = lp.drop_duplicates(["transaction_no", "line_no"]).set_index(["transaction_no", "line_no"]).promotion_key
    f = lines.merge(txn, on="transaction_no")
    idx = pd.MultiIndex.from_frame(f[["transaction_no", "line_no"]])
    f["promotion_key"] = top.reindex(idx).fillna(0).astype(int).values
    f["promotion_count"] = cnt.reindex(idx).fillna(0).astype(int).values
    log("in-store: promotions attached")
    # DQ-2: refunds are separate REFUND transactions with negative lines -> flag them
    f["is_refund"] = f.txn_type == "REFUND"
    dq["refund_transactions"] = int((txn.txn_type == "REFUND").sum())
    f["ts"] = pd.to_datetime(f.txn_datetime)
    return pd.DataFrame({
        "ts": f.ts, "store_code": f.store_code, "product_code": f.product_code,
        "member_id": f.member_id, "channel_key": CHANNEL_INSTORE,
        "promotion_key": f.promotion_key, "promotion_count": f.promotion_count,
        "basket_id": f.transaction_no, "line_no": f.line_no,
        "is_refund": f.is_refund, "is_substitute": False,
        "qty": f.qty.astype(float), "unit_price": f.unit_price.astype(float),
        "discount_amount": f.discount_amount.astype(float), "net_amount": f.line_amount.astype(float),
    }), dq


def extract_orders() -> tuple[list[dict], dict]:
    db = MongoClient(MONGO_URI)[MONGO_DB]
    orders = list(db.orders.find({}))
    ratings = {r["order_id"]: r["rating"] for r in db.reviews.find({}, {"order_id": 1, "rating": 1})}
    return orders, ratings


def online_sales(orders: list[dict], code_map: dict, promo_window: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    rows = []
    for o in orders:
        member = (o.get("loyalty") or {}).get("member_id")   # DQ-5: loyalty block only for members
        for n, it in enumerate(o["items"], start=1):
            if it["status"] == "unavailable":
                continue                                        # not sold; counted in fact_online_order
            sub = it["status"] == "substituted"
            src = it["substitute"] if sub else it
            rows.append((o["placed_at"], o["store_code"], src["product_code"], member, o["_id"], n, sub,
                         float(src["qty"]), float(src["unit_price"]), 0.0 if sub else float(it.get("discount", 0))))
    f = pd.DataFrame(rows, columns=["placed_at", "store_code", "product_code", "member_id", "basket_id",
                                    "line_no", "is_substitute", "qty", "unit_price", "discount_amount"])
    # DQ-4: app times are UTC -> Melbourne local time (daylight saving handled by the time zone)
    f["ts"] = pd.to_datetime(f.placed_at, utc=True, format="ISO8601").dt.tz_convert(TZ).dt.tz_localize(None)
    f["product_code"] = f.product_code.replace(code_map)
    f["net_amount"] = (f.qty * f.unit_price - f.discount_amount).round(2)
    # online lines carry no promo code: attach the largest promotion running that day, if discounted
    f["d"] = f.ts.dt.normalize()
    cand = f[f.discount_amount > 0].reset_index().merge(promo_window, on="product_code")
    cand = cand[(cand.d >= cand.start_date) & (cand.d <= cand.end_date)]
    cand = cand.sort_values("discount_pct", ascending=False)
    f["promotion_count"] = cand.groupby("index").size().reindex(f.index).fillna(0).astype(int)
    f["promotion_key"] = cand.drop_duplicates("index").set_index("index").promotion_key.reindex(f.index).fillna(0).astype(int)
    f["channel_key"] = CHANNEL_ONLINE
    f["is_refund"] = False
    return f.drop(columns=["placed_at", "d"]), {"app_orders_converted_from_utc": len(orders)}


def fact_online_order(orders: list[dict], ratings: dict) -> pd.DataFrame:
    rows = []
    for o in orders:
        st = [i["status"] for i in o["items"]]
        rows.append((o["_id"], o["placed_at"], o["store_code"], (o.get("loyalty") or {}).get("member_id"),
                     len(st), st.count("picked"), st.count("substituted"), st.count("unavailable"),
                     o["order_total"], o.get("bag_fee_paid"), ratings.get(o["_id"])))
    f = pd.DataFrame(rows, columns=["order_id", "placed_at", "store_code", "member_id", "items_ordered",
                                    "items_picked", "items_substituted", "items_unavailable",
                                    "order_total", "bag_fee_paid", "rating"])
    f["ts"] = pd.to_datetime(f.placed_at, utc=True, format="ISO8601").dt.tz_convert(TZ).dt.tz_localize(None)
    f["rating"] = f.rating.astype("Int64")
    return f


def inventory_facts(code_map: dict) -> tuple[pd.DataFrame, dict]:
    dq = {}
    inv = SOURCES / "inventory"

    def read_all(prefix: str) -> pd.DataFrame:
        parts = []
        for p in sorted(inv.glob(f"{prefix}_*.csv")):
            df = pd.read_csv(p)
            df["file_month"] = p.stem[-7:].replace("_", "-")
            parts.append(df)
        return pd.concat(parts, ignore_index=True)

    stock, deliv, woff = read_all("stock_counts"), read_all("deliveries"), read_all("writeoffs")
    # DQ-11: late stock counts arrive inside the next month's file -> placed by their own date
    dq["late_stock_counts_reassigned"] = int((stock.date.str[:7] != stock.file_month).sum())
    stock = stock.sort_values("counted_at").drop_duplicates(["date", "store_code", "product_code"], keep="last")
    # DQ-10: Sunny Valley Farms reports loose produce in grams from 2025 -> kilograms
    g_rows = 0
    for df in (stock, deliv, woff):
        g = df.unit == "g"
        g_rows += int(g.sum())
        qty_col = "closing_qty" if "closing_qty" in df else "qty"
        df.loc[g, qty_col] = df.loc[g, qty_col] / 1000.0
        df.loc[g, "unit"] = "kg"
    dq["gram_rows_converted_to_kg"] = g_rows
    for df in (stock, deliv, woff):
        df["product_code"] = df.product_code.replace(code_map)

    # DQ-9: supplier names typed several ways -> match each spelling to the official supplier code,
    # then check each delivery against the supplier recorded for its product
    official = pd.read_csv(inv / "suppliers.csv")
    official_by_norm = dict(zip(official.supplier_name.map(normalise_supplier), official.supplier_code))
    deliv["supplier_code"] = deliv.supplier_name.map(normalise_supplier).map(official_by_norm)
    unmatched = sorted(deliv.loc[deliv.supplier_code.isna(), "supplier_name"].unique())
    if unmatched:
        raise SystemExit(f"Supplier names not in suppliers.csv: {unmatched}")
    products = pd.read_csv(SOURCES / "pos/products.csv").set_index("product_code").supplier_code
    dq["supplier_name_spellings"] = int(deliv.supplier_name.nunique())
    dq["suppliers_after_matching"] = int(deliv.supplier_code.nunique())
    dq["deliveries_not_from_product_supplier"] = int((deliv.supplier_code != deliv.product_code.map(products)).sum())

    deliv["cost"] = deliv.qty * deliv.unit_cost
    unit_cost = deliv.groupby("product_code").cost.sum() / deliv.groupby("product_code").qty.sum()
    woff["cost"] = woff.qty * woff.product_code.map(unit_cost)     # write-offs valued at average cost
    keys = ["date", "store_code", "product_code"]
    d_agg = deliv.groupby(keys).agg(delivered_qty=("qty", "sum"), delivered_cost=("cost", "sum"))
    w_agg = woff.groupby(keys).agg(writeoff_qty=("qty", "sum"), writeoff_cost=("cost", "sum"))
    f = (stock.set_index(keys)[["closing_qty"]].join(d_agg, how="outer").join(w_agg, how="outer")
         .reset_index())
    f[["delivered_qty", "delivered_cost", "writeoff_qty", "writeoff_cost"]] = \
        f[["delivered_qty", "delivered_cost", "writeoff_qty", "writeoff_cost"]].fillna(0)
    f["is_stockout"] = f.closing_qty == 0                 # DQ-13: lost sales only visible as zero stock

    # weather: DQ-12 about 2% of days missing; Ballarat has two stations -> average what exists
    w = pd.read_csv(SOURCES / "external/weather_daily.csv")
    st = pd.read_csv(SOURCES / "external/store_weather_station.csv")
    ws = st.merge(w, left_on="weather_station", right_on="station_id")
    ws = ws.groupby(["store_code", "date"])[["max_temp_c", "rainfall_mm"]].mean().reset_index()
    f = f.merge(ws, on=["store_code", "date"], how="left")
    dq["store_days_missing_weather"] = int(f.drop_duplicates(["store_code", "date"]).max_temp_c.isna().sum())
    f["ts"] = pd.to_datetime(f.date)
    return f, dq


# =====================================================================================
# Main
# =====================================================================================
def main() -> None:
    print("Building the dw star schema")
    conn = pg()
    for t in ["fact_sales", "fact_inventory_daily", "fact_online_order", "dim_customer", "dim_promotion",
              "dim_product", "dim_supplier", "dim_store", "dim_channel", "dim_date"]:
        conn.execute(f"TRUNCATE dw.{t} CASCADE")

    code_map = dict(query(conn, "SELECT old_code, new_code FROM pos.product_code_changes").values)
    inv, dq_inv = inventory_facts(code_map)
    log("extracted inventory files")

    dim_date = build_dim_date()
    dim_store = build_dim_store(conn)
    dim_supplier = build_dim_supplier()
    dim_product = build_dim_product(conn, dim_supplier, set(inv.product_code))
    dim_customer = build_dim_customer(conn)
    dim_promotion = build_dim_promotion(conn)
    dim_channel = pd.DataFrame({"channel_key": [CHANNEL_INSTORE, CHANNEL_ONLINE],
                                "channel_name": ["In-store", "Click-and-collect"]})
    log("built dimensions")

    pp = query(conn, "SELECT promo_code, product_code FROM pos.promotion_products")
    pp["product_code"] = pp.product_code.replace(code_map)
    promo_window = pp.merge(dim_promotion[["promo_code", "promotion_key", "discount_pct", "start_date", "end_date"]],
                            on="promo_code")
    promo_window[["start_date", "end_date"]] = promo_window[["start_date", "end_date"]].apply(pd.to_datetime)

    s_in, dq_in = instore_sales(conn, code_map, dim_promotion)
    orders, ratings = extract_orders()
    s_on, dq_on = online_sales(orders, code_map, promo_window)
    sales = pd.concat([s_in, s_on], ignore_index=True)
    log(f"extracted sales: {len(s_in):,} in-store lines, {len(s_on):,} online lines")

    # surrogate key lookups
    sales["d"] = sales.ts.dt.normalize()
    sales["date_key"] = date_key(sales.ts)
    sales["time_of_day"] = sales.ts.dt.strftime("%H:%M:%S")
    sales["store_key"] = scd2_lookup(sales, dim_store, "store_code", "d", "store_key").astype(int)
    sales["product_key"] = sales.product_code.map(dim_product.set_index("product_code").product_key)
    cust = dim_customer[dim_customer.customer_key > 0]
    sales["customer_key"] = scd2_lookup(sales, cust, "member_id", "d", "customer_key").fillna(0).astype(int)
    unmatched = int(sales.product_key.isna().sum())
    if unmatched:
        raise SystemExit(f"{unmatched} sale lines have an unknown product code")
    sales["product_key"] = sales.product_key.astype(int)
    log("looked up surrogate keys for sales")

    oo = fact_online_order(orders, ratings)
    oo["d"] = oo.ts.dt.normalize()
    oo["date_key"] = date_key(oo.ts)
    oo["time_of_day"] = oo.ts.dt.strftime("%H:%M:%S")
    oo["store_key"] = scd2_lookup(oo, dim_store, "store_code", "d", "store_key").astype(int)
    oo["customer_key"] = scd2_lookup(oo, cust, "member_id", "d", "customer_key").fillna(0).astype(int)

    inv["date_key"] = date_key(inv.ts)
    inv["store_key"] = scd2_lookup(inv, dim_store, "store_code", "ts", "store_key").astype(int)
    inv["product_key"] = inv.product_code.map(dim_product.set_index("product_code").product_key).astype(int)
    inv = inv[inv.ts <= "2026-06-30"]

    # ---------------- load ----------------
    out = lambda df, cols: df[cols]
    n = {}
    n["dim_date"] = copy_df(conn, "dw.dim_date", out(dim_date, [
        "date_key", "full_date", "day_name", "day_of_week", "is_weekend", "week_start", "month_num",
        "month_name", "quarter", "year", "fiscal_year", "is_public_holiday", "holiday_name"]))
    n["dim_store"] = copy_df(conn, "dw.dim_store", out(dim_store, [
        "store_key", "store_code", "store_name", "store_type", "suburb", "city", "region", "weather_station",
        "manager_name", "valid_from", "valid_to", "is_current"]))
    n["dim_supplier"] = copy_df(conn, "dw.dim_supplier", out(dim_supplier, ["supplier_key", "supplier_code", "supplier_name"]))
    n["dim_product"] = copy_df(conn, "dw.dim_product", out(dim_product, [
        "product_key", "product_code", "old_product_code", "product_name", "brand", "department",
        "subcategory", "sell_unit", "shelf_life_days", "is_short_life", "supplier_key"]))
    n["dim_customer"] = copy_df(conn, "dw.dim_customer", out(dim_customer, [
        "customer_key", "member_id", "birth_year", "age_band", "postcode", "home_store", "join_date",
        "current_tier", "valid_from", "valid_to", "is_current"]))
    n["dim_channel"] = copy_df(conn, "dw.dim_channel", dim_channel)
    n["dim_promotion"] = copy_df(conn, "dw.dim_promotion", out(dim_promotion, [
        "promotion_key", "promo_code", "promo_name", "promo_type", "discount_pct", "start_date", "end_date",
        "funded_by"]))
    for t, k in [("dim_store", "store_key"), ("dim_supplier", "supplier_key"), ("dim_product", "product_key"),
                 ("dim_customer", "customer_key"), ("dim_promotion", "promotion_key")]:
        conn.execute(f"SELECT setval(pg_get_serial_sequence('dw.{t}', '{k}'), (SELECT max({k}) FROM dw.{t}))")
    log("loaded dimensions")
    n["fact_sales"] = copy_df(conn, "dw.fact_sales", out(sales, [
        "date_key", "time_of_day", "store_key", "product_key", "customer_key", "channel_key", "promotion_key",
        "promotion_count", "basket_id", "line_no", "is_refund", "is_substitute", "qty", "unit_price",
        "discount_amount", "net_amount"]))
    n["fact_inventory_daily"] = copy_df(conn, "dw.fact_inventory_daily", out(inv, [
        "date_key", "store_key", "product_key", "closing_qty", "is_stockout", "delivered_qty", "delivered_cost",
        "writeoff_qty", "writeoff_cost", "max_temp_c", "rainfall_mm"]).round(3))
    n["fact_online_order"] = copy_df(conn, "dw.fact_online_order", out(oo, [
        "order_id", "date_key", "time_of_day", "store_key", "customer_key", "items_ordered", "items_picked",
        "items_substituted", "items_unavailable", "order_total", "bag_fee_paid", "rating"]))
    conn.commit()
    log("loaded facts")

    print("\nRows loaded")
    for t, c in n.items():
        print(f"  dw.{t:<22} {c:>10,}")
    print("\nData quality fixes")
    for k, v in {**dq_in, **dq_on, **dq_inv}.items():
        print(f"  {k:<36} {v:>10,}")
    conn.close()


if __name__ == "__main__":
    main()
