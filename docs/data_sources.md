# GreenBasket source data: what the generator produces

Run `python generator/generate.py --out data/sources` (about 3 minutes, about 140 MB).
Period: 1 January 2024 to 30 June 2026. Default sample: 800 households
(about 200,000 baskets and 1.2 million sale lines). Use `--households 150` for a quick small version.
The same `--seed` always gives the same data.

All data is synthetic. GreenBasket, its stores, staff, suppliers and customers are fictional.

## pos/ (point-of-sale database, to be loaded into PostgreSQL)
| File | One row is | Notes |
|---|---|---|
| stores.csv | a store | 12 stores, type Express / Family / Country |
| store_managers.csv | a manager's time at a store | valid_from / valid_to, source for SCD type 2 |
| products.csv | a product (current code) | 132 products across 10 departments (42 short-life) |
| product_code_changes.csv | an old-to-new code mapping | long-life products re-numbered on 1 July 2025 |
| product_prices.csv | a list price period | price reviews in January 2025 and January 2026 |
| promotions.csv, promotion_products.csv | a promotion / a product in it | weekly, Wednesday to Tuesday |
| transactions.csv | an in-store till transaction | SALE or REFUND, member_id only if the card was scanned |
| transaction_lines.csv | a product line | qty is kg for loose produce |
| transaction_line_promotions.csv | a promotion applied to a line | a line can have more than one |

## loyalty/ (GreenPoints database, PostgreSQL)
| File | Notes |
|---|---|
| members.csv | current state only: postcode is overwritten when a member moves |
| member_change_log.csv | postcode changes (old and new value, date) |
| member_tier_history.csv | tier periods, but only kept from 1 January 2025 |
| member_cards.csv | tokenised payment cards registered by members |

## app/ (click-and-collect app, MongoDB, JSON Lines)
| File | Notes |
|---|---|
| orders.jsonl | one document per order with nested items; items can be picked, substituted or unavailable; all times in UTC |
| reviews.jsonl | rating 1 to 5 and free-text comment, linked to an order |
| app_users.jsonl | app accounts, some linked to a GreenPoints member |

## inventory/ (monthly files sent by stores, short-life products only)
| File | Notes |
|---|---|
| stock_counts_YYYY_MM.csv | closing stock count per store, product and day |
| deliveries_YYYY_MM.csv | deliveries with supplier name (as typed) and unit cost |
| writeoffs_YYYY_MM.csv | expired stock thrown away |
| suppliers.csv | the official supplier list |

## external/
| File | Notes |
|---|---|
| weather_daily.csv | max temperature and rainfall per weather station |
| store_weather_station.csv | which station each store uses |
| public_holidays_vic.csv | Victorian public holidays in the period |

## Known data quality issues (on purpose, for the ETL tasks)
1. Duplicate till transactions (same transaction_no twice) after till restarts, about 0.3%.
2. Refunds stored as separate REFUND transactions with negative lines.
3. Long-life product codes changed on 1 July 2025: older sales and promotions use old codes.
4. App order times are in UTC; store times are Melbourne local time (with daylight saving).
5. App orders before July 2024 have no bag_fee_paid field; loyalty block only present for members.
6. Members' postcodes are overwritten; history only in the change log.
7. Tier history only from 1 January 2025: earlier tiers must be rebuilt or treated as unknown.
8. 12% of members have no birth year.
9. Supplier names are spelt several ways in delivery files.
10. Sunny Valley Farms reports loose produce in grams (unit "g") from 2025.
11. About 1% of store-days of stock counts arrive late, inside the next month's file.
12. About 2% of weather days are missing; Ballarat has two stations (BAL and BAL2).
13. In-store sales lost to stock-outs are not recorded anywhere (only visible as zero closing stock).
