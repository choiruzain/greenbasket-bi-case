"""Generate the GreenBasket source-system extracts.

Usage:
    python generate.py --out ../data/sources [--households 800] [--seed 3003]

Output layout (each folder mimics one operational system):
    pos/        point-of-sale database tables (CSV, loaded into PostgreSQL)
    loyalty/    GreenPoints loyalty database tables (CSV, loaded into PostgreSQL)
    app/        click-and-collect app documents (JSON Lines, loaded into MongoDB)
    inventory/  monthly stock, delivery and write-off files (CSV, as sent by stores)
    external/   weather and public holidays (CSV)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

import master_data as md
from inventory import run_inventory
from simulate import (POSTCODES, TIER_NAMES, TIER_POINTS, TIME_BANDS, logistic, make_households,
                      make_promotions, make_weather, simulate)

TILLS = {"Express": 3, "Family": 6, "Country": 5}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="../data/sources")
    ap.add_argument("--households", type=int, default=800)
    ap.add_argument("--seed", type=int, default=3003)
    args = ap.parse_args()
    out = Path(args.out)
    rng = np.random.default_rng(args.seed)
    t0 = time.time()

    stores = md.stores_df()
    days = [md.START + dt.timedelta(days=i) for i in range((md.END - md.START).days + 1)]
    day_ts = pd.to_datetime(pd.Series(days))
    products = md.products_df(rng)
    price_hist = md.price_history(products, rng)
    managers = md.store_manager_history(rng)
    temps, weather = make_weather(rng, days)
    promos, promo_products = make_promotions(rng, products, days)
    hh = make_households(rng, args.households, stores)

    print(f"[{time.time()-t0:5.1f}s] simulating {len(days)} days for {len(hh)} households ...")
    baskets, lines, price_mat, tier_events = simulate(rng, products, price_hist, promos, promo_products, temps, hh)
    print(f"[{time.time()-t0:5.1f}s] {len(baskets):,} baskets, {len(lines):,} lines before stock check")

    # ---- attach basket info and promotions to lines ----------------------------------
    lines = lines.merge(baskets, on="basket_id", how="left")
    promo_full = promo_products.merge(promos, on="promo_code")
    pr_rows = []
    for r in promo_full.itertuples():
        d0 = (r.start_date - md.START).days
        for d in range(d0, d0 + 7):
            if 0 <= d < len(days):
                pr_rows.append((d, r.product_id - 1, r.promo_code, r.promo_type, r.discount_pct))
    pr = pd.DataFrame(pr_rows, columns=["day_idx", "product_idx", "promo_code", "promo_type", "discount_pct"])
    pct_off = pr[pr.promo_type == "Percent off"].groupby(["day_idx", "product_idx"])["discount_pct"].max()
    multibuy = pr[pr.promo_type == "Multibuy"].groupby(["day_idx", "product_idx"]).size() > 0
    bonus = pr[pr.promo_type == "Bonus points"].groupby(["day_idx", "product_idx"]).size() > 0
    key = pd.MultiIndex.from_arrays([lines["day_idx"], lines["product_idx"]])
    lines["pct_off"] = pct_off.reindex(key).fillna(0).values
    lines["multibuy"] = multibuy.reindex(key).fillna(False).astype(bool).values
    lines["bonus"] = bonus.reindex(key).fillna(False).astype(bool).values & lines["member_linked"].values

    # ---- quantities ----------------------------------------------------------------
    is_kg = (products["sell_unit"].values == "kg")[lines["product_idx"].values]
    each_q = rng.choice([1, 2, 3], len(lines), p=[0.75, 0.18, 0.07]).astype(float)
    each_q = np.where(lines["multibuy"] & (rng.random(len(lines)) < 0.6), np.maximum(each_q, 2), each_q)
    kg_q = np.maximum(0.1, np.round(rng.gamma(2.0, 0.35, len(lines)), 2))
    lines["qty"] = np.where(is_kg, kg_q, each_q)

    # ---- stock simulation (drops lines that hit a stock-out) ---------------------------
    print(f"[{time.time()-t0:5.1f}s] running stock simulation ...")
    keep, snap = run_inventory(lines, products, stores, temps, days)
    lines["dropped"] = ~keep
    print(f"[{time.time()-t0:5.1f}s] {int((~keep).sum()):,} lines hit a stock-out")

    # online substitutions for dropped lines
    online = lines["channel"].values == "Click and collect"
    lines["status"] = np.where(lines["dropped"], "unavailable", "picked")
    lines["sub_product_idx"] = -1
    subcat = products["subcategory"].values
    by_sub = products.groupby("subcategory").indices
    cand = np.where(lines["dropped"].values & online & lines["subs_allowed"].values)[0]
    for i in cand:
        p = lines.at[i, "product_idx"]
        options = [x for x in by_sub[subcat[p]] if x != p]
        if options:
            lines.at[i, "sub_product_idx"] = int(rng.choice(options))
            lines.at[i, "status"] = "substituted"
    instore_lost = lines["dropped"].values & ~online
    lines = lines[~instore_lost].reset_index(drop=True)

    # ---- pricing --------------------------------------------------------------------
    eff_prod = np.where(lines["sub_product_idx"] >= 0, lines["sub_product_idx"], lines["product_idx"])
    lines["eff_product_idx"] = eff_prod
    sold = lines["status"].values != "unavailable"
    list_price = price_mat[eff_prod, lines["day_idx"].values]
    disc_pct = np.where(lines["sub_product_idx"] >= 0, 0.0, lines["pct_off"].values)
    disc_pct = np.maximum(disc_pct, np.where(lines["multibuy"] & (lines["qty"] >= 2), 0.15, 0.0))
    gross = np.round(list_price * lines["qty"].values, 2)
    discount = np.round(gross * disc_pct, 2)
    lines["unit_price"] = list_price
    lines["gross_amount"] = np.where(sold, gross, 0.0)
    lines["discount_amount"] = np.where(sold, discount, 0.0)
    lines["net_amount"] = lines["gross_amount"] - lines["discount_amount"]
    tier_mult = np.where(lines["tier"].values >= 0, TIER_POINTS[np.maximum(lines["tier"].values, 0)], 0.0)
    lines["points"] = np.floor(lines["net_amount"].values * tier_mult * np.where(lines["bonus"], 3, 1)).astype(int)

    # product code valid on the day of sale (long-life codes changed on CODE_CHANGE)
    change_idx = (md.CODE_CHANGE - md.START).days
    old_c, new_c = products["old_code"].values, products["new_code"].values
    lines["product_code"] = np.where(lines["day_idx"] < change_idx, old_c[lines["product_idx"]], new_c[lines["product_idx"]])
    lines["sub_product_code"] = np.where(
        lines["sub_product_idx"] >= 0,
        np.where(lines["day_idx"] < change_idx, old_c[np.maximum(lines["sub_product_idx"], 0)],
                 new_c[np.maximum(lines["sub_product_idx"], 0)]), None)

    # drop baskets that ended up empty (all items lost)
    nonempty = lines.groupby("basket_id")["status"].apply(lambda s: (s != "unavailable").any())
    baskets = baskets[baskets["basket_id"].isin(nonempty[nonempty].index)].reset_index(drop=True)
    lines = lines[lines["basket_id"].isin(baskets["basket_id"])].reset_index(drop=True)

    # timestamps (local Melbourne time)
    baskets["local_ts"] = (day_ts.values[baskets["day_idx"].values]
                           + pd.to_timedelta(baskets["hour"] * 60 + baskets["minute"], unit="m"))
    store_code = stores["store_code"].values
    baskets["store_code"] = store_code[baskets["store_idx"]]
    hh_idx = hh.set_index("hh_id")
    baskets["member_id"] = np.where(baskets["member_linked"], hh_idx.loc[baskets["hh_id"], "member_id"].values, None)

    write_pos(out / "pos", rng, stores, managers, products, price_hist, promos, promo_products, baskets, lines, hh_idx)
    print(f"[{time.time()-t0:5.1f}s] POS written")
    write_app(out / "app", rng, stores, products, baskets, lines, hh_idx, days)
    print(f"[{time.time()-t0:5.1f}s] app written")
    write_loyalty(out / "loyalty", rng, hh, tier_events, stores)
    write_inventory(out / "inventory", rng, snap, products, stores, price_mat, days)
    write_external(out / "external", weather)
    print(f"[{time.time()-t0:5.1f}s] done -> {out}")


# ======================================================================================
def write_pos(d, rng, stores, managers, products, price_hist, promos, promo_products, baskets, lines, hh_idx):
    d.mkdir(parents=True, exist_ok=True)
    stores.drop(columns=["traffic_weight", "weather_station"]).to_csv(d / "stores.csv", index=False)
    managers.to_csv(d / "store_managers.csv", index=False)
    prod_out = products[["product_id", "new_code", "product_name", "brand", "department", "subcategory",
                         "sell_unit", "shelf_life_days", "supplier_code"]].rename(columns={"new_code": "product_code"})
    prod_out.to_csv(d / "products.csv", index=False)
    chg = products[products["old_code"] != products["new_code"]][["old_code", "new_code"]].copy()
    chg["effective_date"] = md.CODE_CHANGE
    chg.to_csv(d / "product_code_changes.csv", index=False)
    ph = price_hist.copy()
    ph["valid_from"] = ph["valid_from"].dt.date
    ph.to_csv(d / "product_prices.csv", index=False)
    promos.to_csv(d / "promotions.csv", index=False)
    pp = promo_products.merge(products[["product_id", "old_code", "new_code"]], on="product_id").merge(
        promos[["promo_code", "start_date"]], on="promo_code")
    pp["product_code"] = np.where(pp["start_date"] < md.CODE_CHANGE, pp["old_code"], pp["new_code"])
    pp[["promo_code", "product_code"]].to_csv(d / "promotion_products.csv", index=False)

    b = baskets[baskets["channel"] == "In store"].copy()
    b = b.sort_values("local_ts").reset_index(drop=True)
    tills = b["store_idx"].map(lambda s: TILLS[stores.at[s, "store_type"]])
    b["till_no"] = (rng.random(len(b)) * tills).astype(int) + 1
    b["seq"] = b.groupby("store_code").cumcount() + 1
    b["transaction_no"] = b["store_code"] + "-" + b["till_no"].astype(str).str.zfill(2) + "-" + b["seq"].astype(str).str.zfill(7)
    pays = hh_idx.loc[b["hh_id"], "pays_by_card"].values
    b["card_token"] = np.where(pays, hh_idx.loc[b["hh_id"], "card_token"].values, None)
    b["payment_type"] = np.where(pays, "CARD", "CASH")

    l = lines[lines["channel"] == "In store"].merge(b[["basket_id", "transaction_no"]], on="basket_id")
    l = l.sort_values(["transaction_no", "line_order"])
    l["line_no"] = l.groupby("transaction_no").cumcount() + 1
    l["line_amount"] = l["net_amount"].round(2)
    totals = l.groupby("transaction_no")["line_amount"].sum().round(2)
    b["total_amount"] = b["transaction_no"].map(totals)
    b["txn_type"] = "SALE"
    b["original_transaction_no"] = None
    b["points_earned"] = b["transaction_no"].map(l.groupby("transaction_no")["points"].sum()).fillna(0).astype(int)
    txn_cols = ["transaction_no", "store_code", "till_no", "local_ts", "txn_type", "member_id", "card_token",
                "payment_type", "total_amount", "points_earned", "original_transaction_no"]
    txn = b[txn_cols].rename(columns={"local_ts": "txn_datetime"})
    line_cols = ["transaction_no", "line_no", "product_code", "qty", "unit_price", "discount_amount", "line_amount"]
    tl = l[line_cols].copy()

    # promotions applied per line (several per line possible -> bridge in the warehouse)
    lp = l[["transaction_no", "line_no", "day_idx", "product_idx", "member_linked", "qty"]].merge(
        _promo_days(promos, promo_products), on=["day_idx", "product_idx"])
    lp = lp[(lp["promo_type"] != "Bonus points") | lp["member_linked"]]
    lp = lp[(lp["promo_type"] != "Multibuy") | (lp["qty"] >= 2)]
    lp[["transaction_no", "line_no", "promo_code"]].to_csv(d / "transaction_line_promotions.csv", index=False)

    # --- data quality issue 1: refunds as separate negative transactions
    ref_lines = tl.sample(frac=0.004, random_state=int(rng.integers(1e9)))
    ref_txn = txn.set_index("transaction_no").loc[ref_lines["transaction_no"].unique()].reset_index()
    ref_txn["original_transaction_no"] = ref_txn["transaction_no"]
    ref_txn["transaction_no"] = ref_txn["transaction_no"].str.replace(r"-(\d+)$", lambda m: "-R" + m.group(1), regex=True)
    ref_txn["txn_datetime"] = ref_txn["txn_datetime"] + pd.to_timedelta(rng.integers(1, 8, len(ref_txn)), unit="D")
    ref_txn = ref_txn[ref_txn["txn_datetime"] <= pd.Timestamp(md.END) + pd.Timedelta(hours=23)]
    ref_txn["txn_type"] = "REFUND"
    ref_l = ref_lines[ref_lines["transaction_no"].isin(ref_txn["original_transaction_no"])].copy()
    ref_l["transaction_no"] = ref_l["transaction_no"].str.replace(r"-(\d+)$", lambda m: "-R" + m.group(1), regex=True)
    ref_l["qty"] = -ref_l["qty"]
    ref_l["discount_amount"] = -ref_l["discount_amount"]
    ref_l["line_amount"] = -ref_l["line_amount"]
    ref_l["line_no"] = ref_l.groupby("transaction_no").cumcount() + 1
    ref_txn["total_amount"] = ref_txn["transaction_no"].map(ref_l.groupby("transaction_no")["line_amount"].sum()).round(2)
    ref_txn["points_earned"] = 0
    # --- data quality issue 2: duplicate transactions after till restarts
    dup = txn.sample(frac=0.003, random_state=int(rng.integers(1e9)))
    dup_l = tl[tl["transaction_no"].isin(dup["transaction_no"])]

    out_cols = list(txn.columns)
    txn_all = pd.concat([txn, ref_txn[out_cols], dup], ignore_index=True).sort_values("txn_datetime")
    tl_all = pd.concat([tl, ref_l[line_cols], dup_l], ignore_index=True)
    txn_all.to_csv(d / "transactions.csv", index=False)
    tl_all.to_csv(d / "transaction_lines.csv", index=False)


def _promo_days(promos, promo_products):
    full = promo_products.merge(promos, on="promo_code")
    rows = []
    for r in full.itertuples():
        d0 = (r.start_date - md.START).days
        for dd in range(d0, d0 + 7):
            rows.append((dd, r.product_id - 1, r.promo_code, r.promo_type))
    return pd.DataFrame(rows, columns=["day_idx", "product_idx", "promo_code", "promo_type"])


def write_app(d, rng, stores, products, baskets, lines, hh_idx, days):
    d.mkdir(parents=True, exist_ok=True)
    b = baskets[baskets["channel"] == "Click and collect"].copy().sort_values("local_ts").reset_index(drop=True)
    b["order_id"] = ["GBO-" + str(700000 + i) for i in range(len(b))]
    stype = stores["store_type"].values[b["store_idx"]]
    months_live = (b["day_idx"] - (md.APP_LAUNCH - md.START).days) / 30.4
    adoption = logistic((months_live - 12) / 4.0)
    evening = b["hour"] >= 17
    wait = 3 + rng.gamma(2.0, 1.5, len(b)) + np.where((stype == "Express") & evening, 9 * adoption, 0) \
        + np.where(stype == "Family", 2 * adoption, 0)
    b["wait_min"] = np.round(wait, 1)
    slot_start = b["local_ts"].dt.floor("h")
    slot_utc = slot_start.dt.tz_localize("Australia/Melbourne", ambiguous="NaT", nonexistent="shift_forward").dt.tz_convert("UTC")
    placed = slot_utc - pd.to_timedelta(rng.uniform(1, 20, len(b)), unit="h")
    collected = slot_utc + pd.to_timedelta(rng.uniform(0, 100, len(b)) + b["wait_min"].values, unit="m")
    pnames = products["product_name"].values
    l = lines[lines["channel"] == "Click and collect"]
    items_by = {k: g for k, g in l.groupby("basket_id")}
    reviews = []
    with open(d / "orders.jsonl", "w") as f:
        for i, r in enumerate(b.itertuples()):
            g = items_by[r.basket_id]
            items = []
            for x in g.itertuples():
                it = {"product_code": x.product_code, "name": pnames[x.product_idx], "qty": float(x.qty),
                      "status": x.status}
                if x.status == "picked":
                    it.update(unit_price=round(float(x.unit_price), 2), discount=round(float(x.discount_amount), 2))
                elif x.status == "substituted":
                    it["substitute"] = {"product_code": x.sub_product_code, "name": pnames[x.sub_product_idx],
                                        "qty": float(x.qty), "unit_price": round(float(x.unit_price), 2)}
                items.append(it)
            doc = {"_id": r.order_id, "app_user_id": hh_idx.at[r.hh_id, "app_user_id"], "store_code": r.store_code,
                   "placed_at": placed.iat[i].isoformat() if pd.notna(placed.iat[i]) else None,
                   "collection_slot": {"start": slot_utc.iat[i].isoformat() if pd.notna(slot_utc.iat[i]) else None,
                                       "hours": 2},
                   "collected_at": collected.iat[i].isoformat() if pd.notna(collected.iat[i]) else None,
                   "substitutions_allowed": bool(r.subs_allowed), "items": items,
                   "order_total": round(float(g["net_amount"].sum()), 2),
                   "points_earned": int(g["points"].sum())}
            if r.member_id is not None:
                doc["loyalty"] = {"member_id": r.member_id}
            if r.local_ts >= pd.Timestamp("2024-07-01"):     # field added in a later app version
                doc["bag_fee_paid"] = bool(rng.random() < 0.55)
            f.write(json.dumps(doc) + "\n")
            # reviews
            n_unav = sum(1 for x in items if x["status"] == "unavailable")
            n_sub = sum(1 for x in items if x["status"] == "substituted")
            if rng.random() < 0.07:
                score = 4.5 - 0.9 * n_unav - 0.3 * n_sub - 0.08 * max(0, r.wait_min - 8) + rng.normal(0, 0.6)
                rating = int(np.clip(round(score), 1, 5))
                reviews.append({"order_id": r.order_id, "store_code": r.store_code,
                                "created_at": (collected.iat[i] + pd.Timedelta(hours=float(rng.uniform(1, 48)))).isoformat()
                                if pd.notna(collected.iat[i]) else None,
                                "rating": rating, "text": _review_text(rng, rating, n_unav, n_sub, r.wait_min)})
    with open(d / "reviews.jsonl", "w") as f:
        for rv in reviews:
            f.write(json.dumps(rv) + "\n")
    users = hh_idx[hh_idx.index.isin(b["hh_id"])]
    first = b.groupby("hh_id")["local_ts"].min()
    with open(d / "app_users.jsonl", "w") as f:
        for h, u in users.iterrows():
            doc = {"_id": u["app_user_id"], "created_at": (first[h] - pd.Timedelta(days=int(rng.integers(0, 30)))).date().isoformat(),
                   "preferred_store": stores["store_code"].values[u["home_store"]]}
            if u["member_id"] is not None:
                doc["member_id"] = u["member_id"]
            f.write(json.dumps(doc) + "\n")


def _review_text(rng, rating, n_unav, n_sub, wait):
    parts = []
    if n_unav:
        parts.append(rng.choice(["Some items were out of stock.", "Half my salad stuff was unavailable again.",
                                 "Missing items, had to go to another shop."]))
    if n_sub:
        parts.append(rng.choice(["Substitutions were okay.", "Got a weird substitute for my spinach.",
                                 "Swapped brand without asking, not happy."]))
    if wait > 12:
        parts.append(rng.choice(["Waited ages at the collection desk.", "Long queue at pickup in the evening.",
                                 "Collection took over 15 minutes."]))
    if rating >= 4 and not parts:
        parts.append(rng.choice(["Quick and easy, fresh produce.", "Great service, ready on time.",
                                 "Love the app, saves me time.", "Fresh and well packed."]))
    elif not parts:
        parts.append(rng.choice(["It was fine.", "Average experience.", "Okay but could be faster."]))
    return " ".join(parts)


def write_loyalty(d, rng, hh, tier_events, stores):
    d.mkdir(parents=True, exist_ok=True)
    m = hh[hh["member_id"].notna()].copy()
    m["first_name"] = rng.choice(md.FIRST_NAMES, len(m))
    m["last_name"] = rng.choice(md.LAST_NAMES, len(m))
    by = rng.integers(1945, 2005, len(m)).astype(float)
    by[rng.random(len(m)) < 0.12] = np.nan                     # data quality: missing birth years
    m["birth_year"] = by
    m["home_store"] = stores["store_code"].values[m["home_store"]]
    m["postcode"] = m["home_store"].map(POSTCODES)
    ev = pd.DataFrame(tier_events, columns=["hh_id", "valid_from", "tier"])
    ev = ev.sort_values(["hh_id", "valid_from"])
    ev["member_id"] = ev["hh_id"].map(hh.set_index("hh_id")["member_id"])
    current = ev.groupby("hh_id")["tier"].last()
    m["current_tier"] = m["hh_id"].map(current).fillna("Sprout")
    # data quality: postcode changes overwrite the member record, log kept separately
    movers = m.sample(frac=0.08, random_state=int(rng.integers(1e9)))
    log = []
    all_pc = list(POSTCODES.values())
    for idx, r in movers.iterrows():
        newpc = int(rng.choice([p for p in all_pc if p != r["postcode"]]))
        when = r["join_date"] + dt.timedelta(days=int(rng.integers(30, 500)))
        if when <= md.END:
            log.append((r["member_id"], "postcode", r["postcode"], newpc, when))
            m.at[idx, "postcode"] = newpc
    m[["member_id", "first_name", "last_name", "birth_year", "postcode", "home_store", "join_date", "current_tier"]] \
        .to_csv(d / "members.csv", index=False)
    pd.DataFrame(log, columns=["member_id", "field", "old_value", "new_value", "changed_at"]) \
        .to_csv(d / "member_change_log.csv", index=False)
    # data quality: tier history was only kept from 2025-01-01
    cut = md.TIER_HISTORY_FROM
    snap = ev[ev["valid_from"] < cut].groupby("member_id").last().reset_index()
    snap["valid_from"] = cut
    hist = pd.concat([snap[["member_id", "tier", "valid_from"]], ev[ev["valid_from"] >= cut][["member_id", "tier", "valid_from"]]])
    hist.sort_values(["member_id", "valid_from"]).to_csv(d / "member_tier_history.csv", index=False)
    m[m["pays_by_card"]][["member_id", "card_token"]].to_csv(d / "member_cards.csv", index=False)


def write_inventory(d, rng, snap, products, stores, price_mat, days):
    d.mkdir(parents=True, exist_ok=True)
    snap = snap.copy()
    snap["date"] = np.array(days)[snap["day_idx"]]
    snap["store_code"] = stores["store_code"].values[snap["store_idx"]]
    snap["product_code"] = products["old_code"].values[snap["product_idx"]]
    snap["unit"] = products["sell_unit"].values[snap["product_idx"]]
    sup = products["supplier_code"].values[snap["product_idx"]]
    variants = {c: v for c, _, v in md.SUPPLIERS}
    snap["month"] = pd.to_datetime(snap["date"]).dt.strftime("%Y_%m")
    cost = price_mat[snap["product_idx"], snap["day_idx"]] * products["margin"].values[snap["product_idx"]]

    deliv = snap[snap["received_qty"] > 0].copy()
    dsup = sup[snap["received_qty"].values > 0]
    deliv["supplier_name"] = [rng.choice(variants[s]) for s in dsup]
    deliv["unit_cost"] = np.round(cost[snap["received_qty"].values > 0], 2)
    deliv["qty"] = deliv["received_qty"]
    # data quality: Sunny Valley Farms reports loose produce in grams from 2025
    gram = (dsup == "SUP01") & (deliv["unit"].values == "kg") & (pd.to_datetime(deliv["date"]) >= "2025-01-01").values
    deliv.loc[gram, "qty"] = deliv.loc[gram, "qty"] * 1000
    deliv.loc[gram, "unit"] = "g"
    wo = snap[snap["written_off_qty"] > 0].copy()
    wo["reason"] = "Expired"

    # data quality: about 1% of store-days arrive late, in the next month's stock file
    sd = snap[["store_code", "date"]].drop_duplicates()
    late = sd.sample(frac=0.01, random_state=int(rng.integers(1e9)))
    late_key = set(zip(late["store_code"], late["date"]))
    is_late = np.array([(s, x) in late_key for s, x in zip(snap["store_code"], snap["date"])])
    nxt = (pd.to_datetime(snap["date"]) + pd.offsets.MonthBegin(1)).dt.strftime("%Y_%m")
    snap["file_month"] = np.where(is_late, nxt, snap["month"])
    snap["counted_at"] = pd.to_datetime(snap["date"]) + pd.Timedelta(hours=21, minutes=30)

    for mo, g in snap.groupby("file_month"):
        g[["date", "store_code", "product_code", "closing_qty", "unit", "counted_at"]].to_csv(
            d / f"stock_counts_{mo}.csv", index=False)
    for mo, g in deliv.groupby("month"):
        g[["date", "store_code", "product_code", "supplier_name", "qty", "unit", "unit_cost"]].to_csv(
            d / f"deliveries_{mo}.csv", index=False)
    for mo, g in wo.groupby("month"):
        g[["date", "store_code", "product_code", "written_off_qty", "unit", "reason"]].rename(
            columns={"written_off_qty": "qty"}).to_csv(d / f"writeoffs_{mo}.csv", index=False)
    pd.DataFrame([(c, n) for c, n, _ in md.SUPPLIERS], columns=["supplier_code", "supplier_name"]).to_csv(
        d / "suppliers.csv", index=False)


def write_external(d, weather):
    d.mkdir(parents=True, exist_ok=True)
    weather.to_csv(d / "weather_daily.csv", index=False)
    stores = md.stores_df()
    m = stores[["store_code", "weather_station"]].copy()
    m.to_csv(d / "store_weather_station.csv", index=False)
    pd.DataFrame(list(md.PUBLIC_HOLIDAYS.items()), columns=["date", "holiday_name"]).to_csv(
        d / "public_holidays_vic.csv", index=False)


if __name__ == "__main__":
    main()
