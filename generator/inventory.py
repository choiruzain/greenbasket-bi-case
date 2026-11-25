"""Daily stock simulation for short-life products.

Stores order each morning (no deliveries on Sunday) to cover about 1.3 days of
forecast demand times a store-type buffer. Stock is sold first-in first-out
and written off when it passes its shelf life. Customers who arrive after a
product runs out cannot buy it: in store the sale is simply lost, online the
item is substituted or marked unavailable.
"""
from __future__ import annotations

from collections import deque

import numpy as np
import pandas as pd

from simulate import STOCK_BUFFER


def run_inventory(lines, products, stores, temps, days):
    short_ids = np.where(products["short_life"].values)[0]          # product_idx values
    short_pos = {p: i for i, p in enumerate(short_ids)}
    n_s, n_p, n_d = len(stores), len(short_ids), len(days)

    is_short = np.isin(lines["product_idx"].values, short_ids)
    sl = lines[is_short]
    s_arr = sl["store_idx"].values
    p_arr = np.array([short_pos[p] for p in sl["product_idx"].values])
    d_arr = sl["day_idx"].values
    t_arr = sl["hour"].values * 60 + sl["minute"].values
    q_arr = sl["qty"].values
    order = np.lexsort((t_arr, d_arr, p_arr, s_arr))
    key = ((s_arr * n_p + p_arr) * n_d + d_arr)[order]
    uniq, start = np.unique(key, return_index=True)
    end = np.append(start[1:], len(key))
    bounds = dict(zip(uniq.tolist(), zip(start.tolist(), end.tolist())))
    q_sorted = q_arr[order]
    orig_index = sl.index.values[order]

    demand = np.zeros((n_s, n_p, n_d))
    np.add.at(demand, (s_arr, p_arr, d_arr), q_arr)

    keep = np.ones(len(lines), dtype=bool)
    snap_rows, deliv_rows, wo_rows = [], [], []
    weekday = np.array([d.weekday() for d in days])
    stype = stores["store_type"].values
    station = stores["weather_station"].values

    for s in range(n_s):
        buffer = STOCK_BUFFER[stype[s]]
        temp = temps[station[s]]
        for j, pidx in enumerate(short_ids):
            prod = products.iloc[pidx]
            life = int(prod["shelf_life_days"])
            kg = prod["sell_unit"] == "kg"
            leafy = bool(prod["is_leafy"])
            forecast = max(demand[s, j, :28].mean(), 0.3)
            batches = deque()
            if forecast > 0:
                batches.append([round(forecast, 1) if kg else float(np.ceil(forecast)), life - 1])
            for d in range(n_d):
                opening = sum(b[0] for b in batches)
                received = 0.0
                if weekday[d] != 6:
                    cover = 2.3 if weekday[d] == 5 else 1.3   # Saturday order covers Sunday too
                    target = forecast * cover * buffer
                    qty = max(0.0, target - opening)
                    qty = round(qty * 2) / 2 if kg else float(np.ceil(qty))
                    if qty > 0:
                        eff_life = life
                        if leafy and stype[s] == "Country" and temp[d] >= 28:
                            eff_life = max(1, life - 2)
                        batches.append([qty, d + eff_life - 1])
                        received = qty
                available = opening + received
                sold = 0.0
                stockout = 0
                b = bounds.get((s * n_p + j) * n_d + d)
                if b is not None:
                    qs = q_sorted[b[0]:b[1]]
                    cum = np.cumsum(qs)
                    ok = cum <= available + 1e-9
                    if not ok.all():
                        stockout = 1
                        first_bad = int(np.argmin(ok))
                        ok[first_bad:] = False
                        keep[orig_index[b[0]:b[1]][~ok]] = False
                    sold = float(qs[ok].sum())
                # FIFO consumption
                remaining = sold
                while remaining > 1e-9 and batches:
                    take = min(batches[0][0], remaining)
                    batches[0][0] -= take
                    remaining -= take
                    if batches[0][0] <= 1e-9:
                        batches.popleft()
                written_off = 0.0
                while batches and batches[0][1] <= d:
                    written_off += batches.popleft()[0]
                # batches expire independently
                still = deque()
                for bt in batches:
                    if bt[1] <= d:
                        written_off += bt[0]
                    else:
                        still.append(bt)
                batches = still
                closing = sum(bt[0] for bt in batches)
                forecast = 0.8 * forecast + 0.2 * demand[s, j, d]
                snap_rows.append((s, pidx, d, round(opening, 2), round(received, 2), round(sold, 2),
                                  round(written_off, 2), round(closing, 2), stockout))
    snap = pd.DataFrame(snap_rows, columns=["store_idx", "product_idx", "day_idx", "opening_qty", "received_qty",
                                            "sold_qty", "written_off_qty", "closing_qty", "stockout_flag"])
    return keep, snap
