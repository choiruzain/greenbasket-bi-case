# GreenBasket warehouse: the star schema

The warehouse lives in the `dw` schema of the PostgreSQL container.
It is created by [`sql/02_dw_star_schema.sql`](../sql/02_dw_star_schema.sql) and filled by
[`etl/build_warehouse.py`](../etl/build_warehouse.py). Run `python etl/check_warehouse.py` afterwards
to reconcile it with the sources.

Three fact tables share the same (conformed) dimensions, so sales, online orders and fresh stock
can be compared by the same date, store and product.

```mermaid
erDiagram
    dim_date        ||--o{ fact_sales : date_key
    dim_store       ||--o{ fact_sales : store_key
    dim_product     ||--o{ fact_sales : product_key
    dim_customer    ||--o{ fact_sales : customer_key
    dim_channel     ||--o{ fact_sales : channel_key
    dim_promotion   ||--o{ fact_sales : promotion_key
    dim_supplier    ||--o{ dim_product : supplier_key
    dim_date        ||--o{ fact_inventory_daily : date_key
    dim_store       ||--o{ fact_inventory_daily : store_key
    dim_product     ||--o{ fact_inventory_daily : product_key
    dim_date        ||--o{ fact_online_order : date_key
    dim_store       ||--o{ fact_online_order : store_key
    dim_customer    ||--o{ fact_online_order : customer_key
```

`dim_supplier` hangs off `dim_product` (a snowflaked outrigger), because each product has one supplier.

## Fact tables

| Fact | Type | Grain: one row is | Main measures |
|---|---|---|---|
| `fact_sales` | transaction | one product line of one basket, in store or online | `qty`, `unit_price`, `discount_amount`, `net_amount` |
| `fact_inventory_daily` | periodic snapshot | one short-life product in one store on one day | `closing_qty`, `delivered_qty`, `delivered_cost`, `writeoff_qty`, `writeoff_cost` |
| `fact_online_order` | transaction | one click-and-collect order | `items_ordered`, `items_picked`, `items_substituted`, `items_unavailable`, `order_total`, `rating` |

### fact_sales
- Keys: `date_key`, `store_key`, `product_key`, `customer_key`, `channel_key`, `promotion_key`.
- Degenerate dimensions: `basket_id` (till `transaction_no` or app order id) and `line_no`.
- `time_of_day` is kept on the fact (Melbourne local time) instead of a time dimension.
- Flags: `is_refund` (refund lines are negative), `is_substitute` (online item replaced by another product).
- A line can carry more than one promotion. The fact keeps the largest one in `promotion_key`
  and the number of promotions in `promotion_count` (a simple alternative to a bridge table).
- All amount measures are additive. Unavailable online items are not sales, so they are only counted
  in `fact_online_order`.

### fact_inventory_daily
- Keys: `date_key`, `store_key`, `product_key`. Short-life products only (the inventory files cover nothing else).
- `closing_qty` is **semi-additive**: sum it across stores or products, never across days.
- `delivered_*` and `writeoff_*` are additive. Write-offs are valued at the product's average delivered unit cost.
- `is_stockout` is true when closing stock is zero (sales lost to stock-outs are not recorded anywhere else).
- `max_temp_c` and `rainfall_mm` come from the store's weather station that day (two stations are averaged
  where a store has two; missing days stay null).

### fact_online_order
- One row per app order, with order-level measures that do not belong on a product line
  (pick results, bag fee, review rating). `order_id` is the primary key.
- `bag_fee_paid` is null before July 2024 because the field did not exist; `rating` is null if the order was not reviewed.

## Dimensions

| Dimension | One row is | History | Notes |
|---|---|---|---|
| `dim_date` | a day, 1 Jan 2024 to 30 Jun 2026 | n/a | `date_key` is yyyymmdd; promotion week starts Wednesday; Australian fiscal year (July to June); Victorian public holidays |
| `dim_store` | a store under one manager | SCD type 2 on manager | `valid_from`, `valid_to` (9999-12-31 = current), `is_current` |
| `dim_product` | a product | type 1 | current product code, plus `old_product_code` used before 1 July 2025 |
| `dim_supplier` | a supplier | type 1 | official spelling from `inventory/suppliers.csv` |
| `dim_customer` | a GreenPoints member at one postcode | SCD type 2 on postcode | key 0 = "Not a member"; `age_band` is "Unknown" when birth year is missing |
| `dim_channel` | a sales channel | n/a | 1 = In-store, 2 = Click-and-collect |
| `dim_promotion` | a promotion | n/a | key 0 = "No promotion"; `funded_by` GreenBasket or supplier |

Unknown and "not applicable" members map to key 0 instead of null, so every fact row joins to every
dimension (an inner join never drops rows).

## How the ETL handles each data quality issue

The numbers refer to the list in [data_sources.md](data_sources.md#known-data-quality-issues-on-purpose-for-the-etl-tasks).

| # | Issue | What the ETL does | Where |
|---|---|---|---|
| 1 | Duplicate till transactions | keep the first copy of each `transaction_no` | `instore_sales` |
| 2 | Refunds as separate transactions | keep them as negative lines, flagged `is_refund` | `instore_sales` |
| 3 | Product codes changed on 1 July 2025 | map old codes to new ones in sales, promotions and inventory | `instore_sales`, `online_sales`, `inventory_facts` |
| 4 | App times in UTC | convert to Australia/Melbourne (daylight saving included) | `online_sales`, `fact_online_order` |
| 5 | Missing `bag_fee_paid` and loyalty block | keep null; no loyalty block means customer key 0 | `online_sales`, `fact_online_order` |
| 6 | Postcodes overwritten | rebuild postcode history from the change log (SCD type 2) | `build_dim_customer` |
| 7 | Tier history only from 2025 | not modelled yet: `dim_customer` holds the current tier only | open exercise |
| 8 | Missing birth year | age band "Unknown" | `build_dim_customer` |
| 9 | Supplier names spelt several ways | normalise each spelling, match it to the official supplier code, stop if a name is not on the list, and check it against the product's supplier | `normalise_supplier`, `inventory_facts` |
| 10 | Grams from one supplier | convert grams to kilograms | `inventory_facts` |
| 11 | Late stock counts | place each count by its own date, keep the latest count per store, product and day | `inventory_facts` |
| 12 | Missing weather days, two Ballarat stations | average the stations that reported; leave missing days null | `inventory_facts` |
| 13 | Lost sales not recorded | flag zero closing stock as `is_stockout` | `inventory_facts` |

The ETL prints a count for each fix ("Data quality fixes") at the end of every run.

## Checks

`etl/check_warehouse.py` stops with an error if any of these fail:
- in-store net sales equal the de-duplicated POS lines;
- every till transaction becomes exactly one basket;
- every sale line finds its date, store, product and customer;
- each member and each store has exactly one current version;
- the current customer postcode equals the loyalty system's postcode;
- no pre-July 2025 product codes remain in sales;
- every app order is in `fact_online_order`.

## Example queries

Average basket value is not stored: it is calculated from the line-level fact.

```sql
-- Monthly net sales, baskets and average basket value by channel
SELECT d.year, d.month_num, c.channel_name,
       round(sum(f.net_amount), 0)                                AS net_sales,
       count(DISTINCT f.basket_id)                                AS baskets,
       round(sum(f.net_amount) / count(DISTINCT f.basket_id), 2)  AS avg_basket
FROM dw.fact_sales f
JOIN dw.dim_date d    USING (date_key)
JOIN dw.dim_channel c USING (channel_key)
GROUP BY 1, 2, 3
ORDER BY 1, 2, 3;

-- Fresh waste rate by department and fiscal year
SELECT d.fiscal_year, p.department,
       round(sum(f.writeoff_cost) / nullif(sum(f.delivered_cost), 0), 4) AS waste_rate
FROM dw.fact_inventory_daily f
JOIN dw.dim_date d    USING (date_key)
JOIN dw.dim_product p USING (product_key)
GROUP BY 1, 2
ORDER BY 1, 2;

-- Sales by the store manager in charge at the time of the sale (SCD type 2 at work)
SELECT s.store_name, s.manager_name, s.valid_from, s.valid_to, round(sum(f.net_amount), 0) AS net_sales
FROM dw.fact_sales f
JOIN dw.dim_store s USING (store_key)
GROUP BY 1, 2, 3, 4
ORDER BY 1, 3;
```

## Design choices worth discussing

1. **No separate basket fact.** Basket totals come from `fact_sales` with `count(DISTINCT basket_id)`.
   What would a basket-grain fact add, and what would it duplicate?
2. **Largest promotion plus a count, or a bridge table?** The count is simple to query but loses which
   promotions were stacked.
3. **Weather on the inventory fact, or its own dimension?** Exact readings on the fact allow any banding later.
4. **Price on the fact.** `unit_price` is the price actually charged; list price history
   (`pos.product_prices`) is not loaded yet.
5. **Tier history (issue 7).** Rebuild earlier tiers, or treat them as unknown? Either way, how should
   `dim_customer` change?
