-- Source systems as they arrive: no cleaning, no keys that the raw data would break.
-- (transactions has no primary key on purpose: till restarts create duplicate transaction_no.)

CREATE SCHEMA IF NOT EXISTS pos;
CREATE SCHEMA IF NOT EXISTS loyalty;

-- ---------------- POS (point of sale) ----------------
CREATE TABLE pos.stores (
  store_code  text PRIMARY KEY,
  store_name  text NOT NULL,
  store_type  text NOT NULL,          -- Express / Family / Country
  suburb      text, city text, region text,
  open_date   date
);

CREATE TABLE pos.store_managers (
  store_code   text REFERENCES pos.stores,
  manager_name text NOT NULL,
  valid_from   date NOT NULL,
  valid_to     date                    -- null = current
);

CREATE TABLE pos.products (
  product_id      int PRIMARY KEY,
  product_code    text UNIQUE NOT NULL, -- current code (long-life lines re-numbered 1 July 2025)
  product_name    text NOT NULL,
  brand           text, department text, subcategory text,
  sell_unit       text,                 -- each / kg
  shelf_life_days numeric,
  supplier_code   text
);

CREATE TABLE pos.product_code_changes (
  old_code       text PRIMARY KEY,
  new_code       text NOT NULL,
  effective_date date NOT NULL
);

CREATE TABLE pos.product_prices (
  product_id int REFERENCES pos.products,
  list_price numeric(10,2) NOT NULL,
  valid_from date NOT NULL
);

CREATE TABLE pos.promotions (
  promo_code   text PRIMARY KEY,
  promo_name   text, promo_type text,
  discount_pct numeric(5,3),
  start_date   date, end_date date,
  funded_by    text
);

CREATE TABLE pos.promotion_products (
  promo_code   text REFERENCES pos.promotions,
  product_code text                     -- may be an old code
);

CREATE TABLE pos.transactions (
  transaction_no          text NOT NULL,
  store_code              text,
  till_no                 int,
  txn_datetime            timestamp,    -- Melbourne local time
  txn_type                text,         -- SALE / REFUND
  member_id               text,         -- only when the card was scanned
  card_token              text,
  payment_type            text,
  total_amount            numeric(12,2),
  points_earned           int,
  original_transaction_no text          -- set on refunds
);

CREATE TABLE pos.transaction_lines (
  transaction_no  text NOT NULL,
  line_no         int NOT NULL,
  product_code    text,                 -- may be an old code
  qty             numeric(10,3),        -- kg for loose produce
  unit_price      numeric(10,2),
  discount_amount numeric(10,2),
  line_amount     numeric(12,2)         -- negative on refunds
);

CREATE TABLE pos.transaction_line_promotions (
  transaction_no text, line_no int, promo_code text
);

-- ---------------- Loyalty (GreenPoints) ----------------
CREATE TABLE loyalty.members (
  member_id    text PRIMARY KEY,
  first_name   text, last_name text,
  birth_year   numeric,                 -- 12% missing; exported as 1989.0
  postcode     text,                    -- overwritten when a member moves
  home_store   text,
  join_date    date,
  current_tier text
);

CREATE TABLE loyalty.member_change_log (
  member_id text, field text, old_value text, new_value text, changed_at date
);

CREATE TABLE loyalty.member_tier_history (
  member_id text, tier text, valid_from date   -- only kept from 1 January 2025
);

CREATE TABLE loyalty.member_cards (
  member_id text, card_token text
);
