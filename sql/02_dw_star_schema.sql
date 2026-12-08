-- GreenBasket data warehouse: one star schema in the dw schema.
-- Filled by etl/build_warehouse.py from PostgreSQL (pos, loyalty), MongoDB (app)
-- and the CSV landing folder (inventory, external). See docs/star_schema.md.

CREATE SCHEMA IF NOT EXISTS dw;

-- ---------------- Dimensions ----------------
CREATE TABLE dw.dim_date (
  date_key       int PRIMARY KEY,       -- yyyymmdd
  full_date      date UNIQUE NOT NULL,
  day_name       text, day_of_week int, -- 1 = Monday
  is_weekend     boolean,
  week_start     date,                  -- promotion week runs Wednesday to Tuesday
  month_num      int, month_name text,
  quarter        text,                  -- e.g. 2025-Q3
  year           int,
  fiscal_year    text,                  -- Australian FY, July to June, e.g. FY2026
  is_public_holiday boolean,
  holiday_name   text
);

CREATE TABLE dw.dim_store (               -- SCD type 2 on manager
  store_key      serial PRIMARY KEY,
  store_code     text NOT NULL,
  store_name     text, store_type text,
  suburb         text, city text, region text,
  weather_station text,
  manager_name   text,
  valid_from     date NOT NULL,
  valid_to       date NOT NULL,           -- 9999-12-31 = current
  is_current     boolean NOT NULL
);

CREATE TABLE dw.dim_supplier (
  supplier_key   serial PRIMARY KEY,
  supplier_code  text UNIQUE NOT NULL,
  supplier_name  text NOT NULL            -- official spelling
);

CREATE TABLE dw.dim_product (             -- type 1: one row per product, current code
  product_key    serial PRIMARY KEY,
  product_code   text UNIQUE NOT NULL,
  old_product_code text,                  -- code used before 1 July 2025, if any
  product_name   text, brand text,
  department     text, subcategory text,
  sell_unit      text,
  shelf_life_days numeric,
  is_short_life  boolean,
  supplier_key   int REFERENCES dw.dim_supplier
);

CREATE TABLE dw.dim_customer (            -- SCD type 2 on postcode; key 0 = not a member
  customer_key   serial PRIMARY KEY,
  member_id      text,
  birth_year     int,
  age_band       text,                    -- 'Unknown' when birth year missing
  postcode       text,
  home_store     text,
  join_date      date,
  current_tier   text,
  valid_from     date NOT NULL,
  valid_to       date NOT NULL,
  is_current     boolean NOT NULL
);

CREATE TABLE dw.dim_channel (
  channel_key    int PRIMARY KEY,
  channel_name   text NOT NULL            -- In-store / Click-and-collect
);

CREATE TABLE dw.dim_promotion (           -- key 0 = no promotion
  promotion_key  serial PRIMARY KEY,
  promo_code     text UNIQUE NOT NULL,
  promo_name     text, promo_type text,
  discount_pct   numeric(5,3),
  start_date     date, end_date date,
  funded_by      text
);

-- ---------------- Facts ----------------
-- Grain: one product line of one basket, in-store or online.
CREATE TABLE dw.fact_sales (
  date_key       int REFERENCES dw.dim_date,
  time_of_day    time,                    -- Melbourne local time
  store_key      int REFERENCES dw.dim_store,
  product_key    int REFERENCES dw.dim_product,
  customer_key   int REFERENCES dw.dim_customer,
  channel_key    int REFERENCES dw.dim_channel,
  promotion_key  int REFERENCES dw.dim_promotion,  -- largest promotion on the line
  promotion_count int,                    -- a line can carry more than one promotion
  basket_id      text NOT NULL,           -- degenerate: transaction_no or order id
  line_no        int,
  is_refund      boolean NOT NULL,
  is_substitute  boolean NOT NULL,        -- online item replaced by another product
  qty            numeric(10,3),
  unit_price     numeric(10,2),
  discount_amount numeric(10,2),
  net_amount     numeric(12,2)            -- negative for refunds
);

-- Grain: one short-life product in one store on one day.
CREATE TABLE dw.fact_inventory_daily (
  date_key       int REFERENCES dw.dim_date,
  store_key      int REFERENCES dw.dim_store,
  product_key    int REFERENCES dw.dim_product,
  closing_qty    numeric(10,3),
  is_stockout    boolean,                 -- closing stock of zero
  delivered_qty  numeric(10,3),
  delivered_cost numeric(12,2),
  writeoff_qty   numeric(10,3),
  writeoff_cost  numeric(12,2),
  max_temp_c     numeric(4,1),            -- store's weather station that day
  rainfall_mm    numeric(5,1)
);

-- Grain: one click-and-collect order.
CREATE TABLE dw.fact_online_order (
  order_id       text PRIMARY KEY,
  date_key       int REFERENCES dw.dim_date,
  time_of_day    time,
  store_key      int REFERENCES dw.dim_store,
  customer_key   int REFERENCES dw.dim_customer,
  items_ordered  int, items_picked int, items_substituted int, items_unavailable int,
  order_total    numeric(12,2),
  bag_fee_paid   boolean,                 -- null before July 2024 (field did not exist)
  rating         int                      -- review score, null if not reviewed
);
