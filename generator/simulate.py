"""Simulation engine for GreenBasket: households, baskets, lines, loyalty, stock.
"""
from __future__ import annotations

import datetime as dt
from collections import deque

import numpy as np
import pandas as pd

from master_data import (APP_LAUNCH, END, PUBLIC_HOLIDAYS, START, stores_df)

TIME_BANDS = ["Early morning", "Morning", "Lunch", "Afternoon", "Evening"]
BAND_HOURS = [(6, 9), (9, 12), (12, 14), (14, 17), (17, 21)]
INSTORE_BAND_P = {
    "Express": [0.10, 0.15, 0.25, 0.15, 0.35],
    "Family": [0.05, 0.30, 0.15, 0.30, 0.20],
    "Country": [0.05, 0.35, 0.15, 0.30, 0.15],
}
ONLINE_BAND_P = {"big": [0.02, 0.25, 0.13, 0.35, 0.25], "topup": [0.0, 0.05, 0.10, 0.15, 0.70]}
DEPT_FACTOR = {
    "Express": {"Ready Meals": 2.2, "Drinks": 1.5, "Snacks": 1.4, "Bakery": 1.3, "Household": 0.5, "Pantry": 0.7,
                "Frozen": 0.6, "Meat & Seafood": 0.7},
    "Family": {"Pantry": 1.2, "Household": 1.2, "Frozen": 1.2, "Ready Meals": 0.6},
    "Country": {"Pantry": 1.3, "Meat & Seafood": 1.3, "Household": 1.2, "Ready Meals": 0.4, "Fresh Produce": 1.1},
}
TOPUP_DEPTS = {"Dairy": 2.5, "Bakery": 2.5, "Drinks": 2.2, "Snacks": 2.2, "Ready Meals": 2.5, "Fresh Produce": 0.8}
STOCK_BUFFER = {"Express": 0.8, "Family": 1.0, "Country": 1.3}
TIER_THRESHOLDS = (450.0, 1200.0)       # quarterly member spend for Leaf and Tree
TIER_NAMES = ["Sprout", "Leaf", "Tree"]
TIER_VISIT_UPLIFT = np.array([1.0, 1.04, 1.08])
TIER_POINTS = np.array([1.0, 1.25, 1.5])
POSTCODES = {"S01": 3006, "S02": 3053, "S03": 3121, "S04": 3065, "S05": 3141, "S06": 3008, "S07": 3128,
             "S08": 3175, "S09": 3030, "S10": 3072, "S11": 3550, "S12": 3350}


def logistic(x):
    return 1.0 / (1.0 + np.exp(-x))


# --------------------------------------------------------------------------
# Weather
# --------------------------------------------------------------------------
def make_weather(rng, days):
    """Daily max temperature and rain per station. BAL has two stations (data quality issue)."""
    stations = {"MEL": (20.5, 6.0, "Melbourne (city)"), "BEN": (21.0, 7.5, "Bendigo (airport)"),
                "BAL": (18.0, 6.5, "Ballarat (aerodrome)"), "BAL2": (18.4, 6.5, "Ballarat (city)")}
    doy = np.array([d.timetuple().tm_yday for d in days])
    out = {}
    rows = []
    base_noise = np.zeros(len(days))
    for i in range(1, len(days)):
        base_noise[i] = 0.6 * base_noise[i - 1] + rng.normal(0, 3.2)
    # heatwaves: a few 3-5 day spikes each summer
    heat = np.zeros(len(days))
    for year in (2024, 2025, 2026):
        for _ in range(3):
            start = dt.date(year, 1, 1) + dt.timedelta(days=int(rng.integers(0, 70)))
            if start in days:
                i0 = days.index(start)
                heat[i0:i0 + int(rng.integers(3, 6))] += rng.uniform(7, 11)
        start = dt.date(year, 12, 1) + dt.timedelta(days=int(rng.integers(0, 25)))
        if start in days:
            i0 = days.index(start)
            heat[i0:i0 + int(rng.integers(3, 5))] += rng.uniform(6, 9)
    for code, (mean, amp, name) in stations.items():
        t = mean + amp * np.cos(2 * np.pi * (doy - 20) / 365.25) + base_noise + heat + rng.normal(0, 1.0, len(days))
        winter = 0.5 - 0.5 * np.cos(2 * np.pi * (doy - 20) / 365.25)
        rain_p = 0.25 + 0.2 * winter
        rain = np.where(rng.random(len(days)) < rain_p, np.round(rng.exponential(4.5, len(days)), 1), 0.0)
        out[code] = np.round(t, 1)
        for d, tt, r in zip(days, t, rain):
            rows.append((code, name, d, round(float(tt), 1), float(r)))
    weather = pd.DataFrame(rows, columns=["station_id", "station_name", "date", "max_temp_c", "rainfall_mm"])
    # Data quality: ~2% of days missing per station
    weather = weather[rng.random(len(weather)) > 0.02].reset_index(drop=True)
    return out, weather


# --------------------------------------------------------------------------
# Promotions
# --------------------------------------------------------------------------
def make_promotions(rng, products, days):
    """Weekly promotions (Wednesday to Tuesday). Products can be in several at once."""
    rows, links = [], []
    pid = 0
    long_life = products[~products["short_life"]]
    week_starts = [d for d in days if d.weekday() == 2]
    for ws in week_starts:
        we = ws + dt.timedelta(days=6)
        plan = [("Percent off", 8, None, "GreenBasket"), ("Multibuy", 4, long_life, "Supplier"),
                ("Bonus points", 3, None, "GreenBasket")]
        if ws < APP_LAUNCH:
            plan = plan[:2]
        for ptype, n, pool, funder in plan:
            for _ in range(n):
                pid += 1
                pool_df = products if pool is None else pool
                k = int(rng.integers(1, 4))
                prods = rng.choice(pool_df["product_id"].values, k, replace=False)
                if ptype == "Percent off":
                    pct = float(rng.choice([0.10, 0.15, 0.20, 0.25, 0.30]))
                    name = f"{int(pct * 100)}% off selected lines"
                elif ptype == "Multibuy":
                    pct = 0.15
                    name = "Buy 2 save 15%"
                else:
                    pct = 0.0
                    name = "3x GreenPoints"
                rows.append((f"PR{pid:05d}", name, ptype, pct, ws, we, funder))
                for p in prods:
                    links.append((f"PR{pid:05d}", int(p)))
    promos = pd.DataFrame(rows, columns=["promo_code", "promo_name", "promo_type", "discount_pct",
                                         "start_date", "end_date", "funded_by"])
    promo_products = pd.DataFrame(links, columns=["promo_code", "product_id"]).drop_duplicates()
    return promos, promo_products


# --------------------------------------------------------------------------
# Households and members
# --------------------------------------------------------------------------
def make_households(rng, n, stores):
    w = stores["traffic_weight"].values
    home = rng.choice(len(stores), n, p=w / w.sum())
    stype = stores["store_type"].values[home]
    base_freq = np.select([stype == "Express", stype == "Family"], [2.2, 1.3], 1.1)
    online_mult = np.select([stype == "Express", stype == "Family"], [1.4, 1.0], 0.6)
    hh = pd.DataFrame({
        "hh_id": np.arange(n),
        "home_store": home,
        "store_type": stype,
        "spend_rel": rng.lognormal(0, 0.35, n),
        "freq_week": base_freq * rng.lognormal(0, 0.3, n),
        "online_prop": np.clip(rng.beta(2, 5, n) * online_mult, 0, 0.95),
        "card_token": [f"tok_{x:012x}" for x in rng.integers(0, 2**48, n)],
        "pays_by_card": rng.random(n) < 0.85,
    })
    # Membership join dates
    potential = rng.random(n) < 0.70
    delay = rng.exponential(420.0 / hh["spend_rel"].values ** 2.5)
    join = [APP_LAUNCH + dt.timedelta(days=int(d)) if p else None for d, p in zip(delay, potential)]
    hh["join_date"] = [j if j is not None and j <= END else None for j in join]
    hh["member_id"] = [f"GP{100000 + i}" if j is not None else None for i, j in enumerate(hh["join_date"])]
    hh["scan_rate"] = 0.75
    # Some online users are not GreenPoints members
    hh["app_user_id"] = [f"U{200000 + i}" for i in range(n)]
    return hh


# --------------------------------------------------------------------------
# Main daily simulation
# --------------------------------------------------------------------------
def simulate(rng, products, price_hist, promos, promo_products, temps, households):
    stores = stores_df()
    days = [START + dt.timedelta(days=i) for i in range((END - START).days + 1)]
    n_hh = len(households)
    n_prod = len(products)
    hh_store = households["home_store"].values
    hh_type = households["store_type"].values
    spend_rel = households["spend_rel"].values
    freq = households["freq_week"].values
    oprop = households["online_prop"].values
    join_idx = np.array([(j - START).days if j is not None else 10**6 for j in households["join_date"]])
    pop = products["popularity"].values
    dept = products["department"].values
    is_kg = (products["sell_unit"] == "kg").values
    station_of_store = stores["weather_station"].values

    # list price lookup per day: product x day matrix (small enough)
    price_mat = np.zeros((n_prod, len(days)))
    for pid, g in price_hist.groupby("product_id"):
        g = g.sort_values("valid_from")
        for _, r in g.iterrows():
            i0 = (r["valid_from"].date() - START).days
            price_mat[pid - 1, max(i0, 0):] = r["list_price"]

    # promo lookups per day
    promo_full = promo_products.merge(promos, on="promo_code")

    def promos_on(day):
        m = (promo_full["start_date"] <= day) & (promo_full["end_date"] >= day)
        return promo_full[m]

    dept_w = {t: np.array([DEPT_FACTOR[t].get(d, 1.0) for d in dept]) for t in ("Express", "Family", "Country")}
    topup_w = np.array([TOPUP_DEPTS.get(d, 0.5) for d in dept])
    leafy = products["is_leafy"].values
    sub = products["subcategory"].values
    hot_w = np.where(leafy, 1.35, 1.0) * np.where(sub == "Ice Cream", 1.8, 1.0) * \
        np.where(np.isin(sub, ["Water", "Soft Drinks"]), 1.4, 1.0) * np.where(sub == "Soup", 0.5, 1.0)
    cold_w = np.where(sub == "Soup", 1.6, 1.0) * np.where(sub == "Ice Cream", 0.6, 1.0)

    tier = np.zeros(n_hh, dtype=int)            # current tier index for members
    q_spend = np.zeros(n_hh)                    # member-linked spend this quarter
    tier_events = []                            # (hh, date, tier)

    baskets = []    # dicts per basket (vectorised per group)
    line_parts = []
    basket_id = 0

    for di, day in enumerate(days):
        # quarterly tier review
        if day.day == 1 and day.month in (1, 4, 7, 10) and day > APP_LAUNCH:
            new_tier = np.where(q_spend >= TIER_THRESHOLDS[1], 2, np.where(q_spend >= TIER_THRESHOLDS[0], 1, 0))
            members_now = join_idx < di
            changed = members_now & (new_tier != tier)
            for h in np.where(changed)[0]:
                tier_events.append((h, day, TIER_NAMES[new_tier[h]]))
            tier = np.where(members_now, new_tier, 0)
            q_spend[:] = 0
        joined_today = np.where(join_idx == di)[0]
        for h in joined_today:
            tier_events.append((h, day, "Sprout"))

        dow = day.weekday()
        dstr = day.isoformat()
        is_member = join_idx <= di
        months_live = (di - (APP_LAUNCH - START).days) / 30.4
        adoption = logistic((months_live - 12) / 4.0) if day >= APP_LAUNCH else 0.0

        dow_f = np.where(hh_type == "Express", [1.1, 1.1, 1.1, 1.15, 1.1, 0.8, 0.75][dow],
                         [0.85, 0.9, 0.95, 1.05, 1.1, 1.35, 1.1][dow])
        hol = dstr in PUBLIC_HOLIDAYS
        xmas = (day.month == 12 and 15 <= day.day <= 24)
        season = 1.0 + (0.25 if xmas else 0.0) - (0.25 if hol else 0.0)
        mem_uplift = np.where(is_member, 1.04 * TIER_VISIT_UPLIFT[tier], 1.0)
        p_instore = freq / 7 * dow_f * season * (1 - 0.35 * oprop * adoption) * mem_uplift
        online_rate = np.select([hh_type == "Express", hh_type == "Family"], [0.55, 0.25], 0.12)
        p_online = oprop * adoption * online_rate * season * mem_uplift

        visit_in = rng.random(n_hh) < p_instore
        visit_on = rng.random(n_hh) < p_online

        temps_today = {k: v[di] for k, v in temps.items()}
        promo_today = promos_on(day)
        pmult_by_mem = {}
        for mem in (False, True):
            pm = np.ones(n_prod)
            for r in promo_today.itertuples():
                if r.promo_type == "Percent off":
                    pm[r.product_id - 1] *= 1 + 3 * r.discount_pct
                elif r.promo_type == "Multibuy":
                    pm[r.product_id - 1] *= 1.6
                elif mem:
                    pm[r.product_id - 1] *= 1.10
            pmult_by_mem[mem] = pm

        for channel, mask in (("In store", visit_in), ("Click and collect", visit_on)):
            idx = np.where(mask)[0]
            if len(idx) == 0:
                continue
            sidx = hh_store[idx]
            stype = hh_type[idx]
            if channel == "In store":
                kind = np.array(["instore"] * len(idx))
                mean = np.select([stype == "Express", stype == "Family"], [26.0, 55.0], 62.0)
                value = mean * spend_rel[idx] * rng.lognormal(0, 0.5, len(idx))
            else:
                topup_share = np.clip((0.30 + 0.45 * adoption) * np.where(stype == "Express", 1.25, 1.0), 0, 0.9)
                is_topup = rng.random(len(idx)) < topup_share
                kind = np.where(is_topup, "topup", "big")
                mean = np.select([stype == "Express", stype == "Family"], [40.0, 80.0], 90.0)
                value = np.where(is_topup, 12.0 * rng.lognormal(0, 0.4, len(idx)),
                                 mean * spend_rel[idx] * rng.lognormal(0, 0.35, len(idx)))
            value *= np.where(is_member[idx], 1.0 + 0.015 * tier[idx], 1.0)
            n_lines = 1 + rng.poisson(value / 7.0)

            # time band
            bands = np.empty(len(idx), dtype=int)
            for i, (st, kd) in enumerate(zip(stype, kind)):
                p = INSTORE_BAND_P[st] if kd == "instore" else ONLINE_BAND_P[kd]
                bands[i] = rng.choice(5, p=p)
            hours = np.array([rng.integers(*BAND_HOURS[b]) for b in bands])
            minutes = rng.integers(0, 60, len(idx))

            if day >= APP_LAUNCH:
                lk = is_member[idx]
                np.add.at(q_spend, idx[lk], value[lk] * 0.75)   # about 75% of member visits are scanned
            bids = np.arange(basket_id, basket_id + len(idx))
            basket_id += len(idx)
            linked = is_member[idx] & ((channel != "In store") | (rng.random(len(idx)) < 0.75))
            baskets.append(pd.DataFrame({
                "basket_id": bids, "day_idx": di, "hh_id": idx, "store_idx": sidx, "channel": channel,
                "kind": kind, "hour": hours, "minute": minutes, "member_linked": linked,
                "tier": np.where(linked, tier[idx], -1), "subs_allowed": rng.random(len(idx)) < 0.7,
            }))

            # product choice per (store, kind, member) group
            for s in np.unique(sidx):
                st = stores["store_type"].values[s]
                temp = temps_today[station_of_store[s]]
                w_base = pop * dept_w[st] * (hot_w if temp >= 30 else cold_w if temp < 14 else 1.0)
                for kd in np.unique(kind):
                    for mem in (False, True):
                        sel = (sidx == s) & (kind == kd) & (is_member[idx] == mem)
                        if not sel.any():
                            continue
                        w = w_base * (topup_w if kd == "topup" else 1.0)
                        pmult = pmult_by_mem[mem]
                        w = w * pmult
                        w = w / w.sum()
                        nl = n_lines[sel]
                        total = int(nl.sum())
                        prods = rng.choice(n_prod, total, p=w)
                        line_parts.append(pd.DataFrame({
                            "basket_id": np.repeat(bids[sel], nl),
                            "product_idx": prods,
                            "line_order": np.concatenate([np.arange(k) for k in nl]),
                        }))
    baskets = pd.concat(baskets, ignore_index=True)
    lines = pd.concat(line_parts, ignore_index=True)
    return baskets, lines, price_mat, tier_events
