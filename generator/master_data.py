"""Master data for the fictional GreenBasket grocery chain.

Everything here is invented for teaching. Store names use real Victorian
suburbs only as locations; GreenBasket, its staff, suppliers and customers
do not exist.
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

START = dt.date(2024, 1, 1)
END = dt.date(2026, 6, 30)
APP_LAUNCH = dt.date(2024, 3, 1)       # click-and-collect app and GreenPoints launch
CODE_CHANGE = dt.date(2025, 7, 1)      # long-life product codes re-numbered
TIER_HISTORY_FROM = dt.date(2025, 1, 1)  # loyalty system only kept tier history from here

# --------------------------------------------------------------------------
# Stores
# --------------------------------------------------------------------------
STORES = [
    # code, name, type, suburb, city, region, station, open_date, weight
    ("S01", "GreenBasket Southbank", "Express", "Southbank", "Melbourne", "Inner Melbourne", "MEL", "2016-04-01", 1.0),
    ("S02", "GreenBasket Carlton", "Express", "Carlton", "Melbourne", "Inner Melbourne", "MEL", "2015-09-01", 1.0),
    ("S03", "GreenBasket Richmond", "Express", "Richmond", "Melbourne", "Inner Melbourne", "MEL", "2017-02-01", 1.0),
    ("S04", "GreenBasket Fitzroy", "Express", "Fitzroy", "Melbourne", "Inner Melbourne", "MEL", "2018-06-01", 0.9),
    ("S05", "GreenBasket South Yarra", "Express", "South Yarra", "Melbourne", "Inner Melbourne", "MEL", "2019-03-01", 1.0),
    ("S06", "GreenBasket Docklands", "Express", "Docklands", "Melbourne", "Inner Melbourne", "MEL", "2021-10-01", 0.8),
    ("S07", "GreenBasket Box Hill", "Family", "Box Hill", "Melbourne", "Eastern Suburbs", "MEL", "2012-05-01", 1.5),
    ("S08", "GreenBasket Dandenong", "Family", "Dandenong", "Melbourne", "South East Suburbs", "MEL", "2013-08-01", 1.4),
    ("S09", "GreenBasket Werribee", "Family", "Werribee", "Melbourne", "Western Suburbs", "MEL", "2014-11-01", 1.3),
    ("S10", "GreenBasket Preston", "Family", "Preston", "Melbourne", "Northern Suburbs", "MEL", "2011-03-01", 1.4),
    ("S11", "GreenBasket Bendigo", "Country", "Bendigo", "Bendigo", "Regional Victoria", "BEN", "2010-07-01", 1.2),
    ("S12", "GreenBasket Ballarat", "Country", "Ballarat Central", "Ballarat", "Regional Victoria", "BAL", "2010-10-01", 1.1),
]

FIRST_NAMES = ["Alex", "Sam", "Jordan", "Taylor", "Morgan", "Jamie", "Casey", "Riley", "Avery",
               "Quinn", "Harper", "Rowan", "Kai", "Noor", "Mei", "Arjun", "Lina", "Tomas", "Ayla", "Ravi"]
LAST_NAMES = ["Nguyen", "Smith", "Patel", "Kelly", "Rossi", "Chen", "Walker", "Haddad", "Singh",
              "Murphy", "Tran", "O'Brien", "Silva", "Ahmed", "Brown", "Kowalski", "Lee", "Fraser"]


def stores_df() -> pd.DataFrame:
    df = pd.DataFrame(STORES, columns=["store_code", "store_name", "store_type", "suburb", "city",
                                       "region", "weather_station", "open_date", "traffic_weight"])
    return df


def store_manager_history(rng: np.random.Generator) -> pd.DataFrame:
    """Store managers change over time: source for an SCD type 2 attribute."""
    rows = []
    used = set()

    def new_name():
        while True:
            n = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
            if n not in used:
                used.add(n)
                return n

    for code, *_ in STORES:
        start = dt.date(2022, 1, 1)
        n_changes = rng.choice([0, 1, 1, 2])
        change_dates = sorted(START + dt.timedelta(days=int(d))
                              for d in rng.choice(np.arange(60, (END - START).days - 60), n_changes, replace=False))
        bounds = [start] + change_dates
        for i, b in enumerate(bounds):
            end = bounds[i + 1] - dt.timedelta(days=1) if i + 1 < len(bounds) else None
            rows.append((code, new_name(), b, end))
    return pd.DataFrame(rows, columns=["store_code", "manager_name", "valid_from", "valid_to"])


# --------------------------------------------------------------------------
# Suppliers (with inconsistent spellings used in delivery files)
# --------------------------------------------------------------------------
SUPPLIERS = [
    ("SUP01", "Sunny Valley Farms", ["Sunny Valley Farms", "SUNNY VALLEY FARMS", "Sunny Valley Farms Pty Ltd"]),
    ("SUP02", "Goulburn Greens Co", ["Goulburn Greens Co", "Goulburn Greens Co.", "Goulburn Greens"]),
    ("SUP03", "Mallee Orchards", ["Mallee Orchards", "Mallee Orchard"]),
    ("SUP04", "Otway Dairy Collective", ["Otway Dairy Collective", "Otway Dairy"]),
    ("SUP05", "Yarra Artisan Bakers", ["Yarra Artisan Bakers", "Yarra Artisan Bakery"]),
    ("SUP06", "Western Plains Meats", ["Western Plains Meats", "W. Plains Meats"]),
    ("SUP07", "Bay Catch Seafood", ["Bay Catch Seafood"]),
    ("SUP08", "Southern Pantry Wholesale", ["Southern Pantry Wholesale", "Sth Pantry Wholesale"]),
    ("SUP09", "Coldchain Frozen Foods", ["Coldchain Frozen Foods"]),
    ("SUP10", "CleanHome Distributors", ["CleanHome Distributors", "Clean Home Distributors"]),
    ("SUP11", "Riverina Beverages", ["Riverina Beverages"]),
    ("SUP12", "Crunch & Co Snacks", ["Crunch & Co Snacks", "Crunch and Co Snacks"]),
]

# --------------------------------------------------------------------------
# Products: (department, subcategory, base item, unit, base price, shelf life days, supplier, popularity)
# shelf life None = long-life (not in the daily stock snapshot)
# --------------------------------------------------------------------------
BASE_ITEMS = [
    # Fresh Produce
    ("Fresh Produce", "Leafy Greens", "Baby Spinach 120g", "each", 3.50, 5, "SUP02", 1.2),
    ("Fresh Produce", "Leafy Greens", "Cos Lettuce", "each", 2.90, 6, "SUP02", 1.0),
    ("Fresh Produce", "Leafy Greens", "Mixed Salad Leaves 150g", "each", 4.00, 5, "SUP02", 1.1),
    ("Fresh Produce", "Leafy Greens", "Rocket 100g", "each", 3.50, 4, "SUP02", 0.7),
    ("Fresh Produce", "Leafy Greens", "Kale Bunch", "each", 3.90, 6, "SUP01", 0.5),
    ("Fresh Produce", "Herbs", "Coriander Bunch", "each", 2.50, 4, "SUP01", 0.6),
    ("Fresh Produce", "Herbs", "Basil Bunch", "each", 2.90, 4, "SUP01", 0.5),
    ("Fresh Produce", "Herbs", "Mint Bunch", "each", 2.50, 5, "SUP01", 0.4),
    ("Fresh Produce", "Vegetables", "Truss Tomatoes", "kg", 7.90, 7, "SUP01", 1.2),
    ("Fresh Produce", "Vegetables", "Lebanese Cucumber", "each", 1.20, 8, "SUP01", 1.0),
    ("Fresh Produce", "Vegetables", "Brown Onions 1kg", "each", 2.90, 30, "SUP01", 1.0),
    ("Fresh Produce", "Vegetables", "Washed Potatoes 2kg", "each", 4.50, 25, "SUP01", 1.0),
    ("Fresh Produce", "Vegetables", "Carrots 1kg", "each", 2.20, 18, "SUP01", 1.0),
    ("Fresh Produce", "Vegetables", "Broccoli", "kg", 6.90, 7, "SUP02", 0.9),
    ("Fresh Produce", "Vegetables", "Avocado", "each", 2.50, 6, "SUP03", 1.1),
    ("Fresh Produce", "Fruit", "Bananas", "kg", 3.90, 6, "SUP01", 1.6),
    ("Fresh Produce", "Fruit", "Pink Lady Apples", "kg", 5.90, 21, "SUP03", 1.2),
    ("Fresh Produce", "Fruit", "Navel Oranges", "kg", 4.50, 21, "SUP03", 0.9),
    ("Fresh Produce", "Fruit", "Strawberries 250g", "each", 4.50, 4, "SUP03", 1.0),
    ("Fresh Produce", "Fruit", "Blueberries 125g", "each", 5.50, 6, "SUP03", 0.8),
    ("Fresh Produce", "Fruit", "Mandarins", "kg", 4.90, 14, "SUP03", 0.8),
    # Bakery
    ("Bakery", "Bread", "Sourdough Loaf", "each", 6.50, 3, "SUP05", 1.1),
    ("Bakery", "Bread", "Wholemeal Sandwich Loaf", "each", 4.20, 4, "SUP05", 1.2),
    ("Bakery", "Bread", "Bread Rolls 6pk", "each", 3.80, 3, "SUP05", 0.8),
    ("Bakery", "Sweet Bakery", "Croissants 4pk", "each", 5.50, 2, "SUP05", 0.7),
    ("Bakery", "Sweet Bakery", "Banana Bread Slice", "each", 3.50, 3, "SUP05", 0.6),
    # Dairy
    ("Dairy", "Milk", "Full Cream Milk 2L", "each", 3.60, 10, "SUP04", 1.8),
    ("Dairy", "Milk", "Light Milk 2L", "each", 3.60, 10, "SUP04", 1.0),
    ("Dairy", "Milk", "Oat Milk 1L", "each", 3.90, 30, "SUP04", 0.7),
    ("Dairy", "Yoghurt", "Greek Yoghurt 1kg", "each", 6.50, 21, "SUP04", 0.9),
    ("Dairy", "Cheese", "Tasty Cheese Block 500g", "each", 7.90, 45, "SUP04", 0.9),
    ("Dairy", "Eggs", "Free Range Eggs 12pk", "each", 7.20, 28, "SUP04", 1.2),
    ("Dairy", "Butter", "Salted Butter 250g", "each", 4.80, 60, "SUP04", 0.7),
    # Meat & Seafood
    ("Meat & Seafood", "Poultry", "Chicken Breast Fillets", "kg", 13.50, 4, "SUP06", 1.2),
    ("Meat & Seafood", "Poultry", "Chicken Thigh Fillets", "kg", 14.00, 4, "SUP06", 1.0),
    ("Meat & Seafood", "Beef", "Beef Mince 500g", "each", 8.00, 4, "SUP06", 1.1),
    ("Meat & Seafood", "Beef", "Scotch Fillet Steak", "kg", 42.00, 5, "SUP06", 0.4),
    ("Meat & Seafood", "Lamb", "Lamb Cutlets", "kg", 38.00, 5, "SUP06", 0.3),
    ("Meat & Seafood", "Seafood", "Atlantic Salmon Portions", "kg", 34.00, 3, "SUP07", 0.5),
    # Ready meals (short life)
    ("Ready Meals", "Ready Meals", "Chicken Caesar Salad Bowl", "each", 9.50, 3, "SUP02", 0.7),
    ("Ready Meals", "Ready Meals", "Butter Chicken & Rice", "each", 10.50, 4, "SUP06", 0.6),
    ("Ready Meals", "Ready Meals", "Sushi Pack", "each", 8.50, 1, "SUP07", 0.6),
    # Pantry (long life)
    ("Pantry", "Pasta & Rice", "Spaghetti 500g", "each", 2.20, None, "SUP08", 1.0),
    ("Pantry", "Pasta & Rice", "Jasmine Rice 5kg", "each", 13.00, None, "SUP08", 0.6),
    ("Pantry", "Pasta & Rice", "Penne 500g", "each", 2.20, None, "SUP08", 0.8),
    ("Pantry", "Canned", "Diced Tomatoes 400g", "each", 1.20, None, "SUP08", 1.1),
    ("Pantry", "Canned", "Chickpeas 400g", "each", 1.30, None, "SUP08", 0.7),
    ("Pantry", "Canned", "Tuna in Oil 185g", "each", 3.20, None, "SUP08", 0.7),
    ("Pantry", "Breakfast", "Rolled Oats 750g", "each", 3.50, None, "SUP08", 0.7),
    ("Pantry", "Breakfast", "Muesli 750g", "each", 6.50, None, "SUP08", 0.5),
    ("Pantry", "Sauces", "Pasta Sauce 500g", "each", 3.80, None, "SUP08", 0.8),
    ("Pantry", "Sauces", "Soy Sauce 250ml", "each", 3.00, None, "SUP08", 0.4),
    ("Pantry", "Spreads", "Peanut Butter 375g", "each", 4.50, None, "SUP08", 0.5),
    ("Pantry", "Soup", "Pumpkin Soup 500g", "each", 4.20, None, "SUP08", 0.5),
    ("Pantry", "Baking", "Plain Flour 1kg", "each", 1.80, None, "SUP08", 0.4),
    # Frozen
    ("Frozen", "Frozen Vegetables", "Frozen Peas 1kg", "each", 3.50, None, "SUP09", 0.6),
    ("Frozen", "Frozen Meals", "Frozen Pizza", "each", 6.50, None, "SUP09", 0.6),
    ("Frozen", "Ice Cream", "Vanilla Ice Cream 2L", "each", 7.50, None, "SUP09", 0.6),
    ("Frozen", "Ice Cream", "Ice Cream Sticks 6pk", "each", 8.00, None, "SUP09", 0.4),
    # Drinks
    ("Drinks", "Water", "Sparkling Water 1.25L", "each", 1.60, None, "SUP11", 0.8),
    ("Drinks", "Soft Drinks", "Cola 1.25L", "each", 3.20, None, "SUP11", 0.8),
    ("Drinks", "Juice", "Orange Juice 2L", "each", 5.50, None, "SUP11", 0.7),
    ("Drinks", "Coffee & Tea", "Ground Coffee 200g", "each", 9.00, None, "SUP11", 0.6),
    ("Drinks", "Coffee & Tea", "Black Tea 100pk", "each", 4.50, None, "SUP11", 0.4),
    # Snacks
    ("Snacks", "Chips", "Salted Potato Chips 175g", "each", 4.00, None, "SUP12", 0.8),
    ("Snacks", "Chocolate", "Milk Chocolate Block 180g", "each", 5.00, None, "SUP12", 0.8),
    ("Snacks", "Biscuits", "Chocolate Chip Cookies", "each", 3.50, None, "SUP12", 0.6),
    ("Snacks", "Health Snacks", "Muesli Bars 6pk", "each", 4.20, None, "SUP12", 0.5),
    # Household
    ("Household", "Cleaning", "Dishwashing Liquid 500ml", "each", 3.50, None, "SUP10", 0.4),
    ("Household", "Paper", "Toilet Paper 12pk", "each", 9.00, None, "SUP10", 0.5),
    ("Household", "Laundry", "Laundry Liquid 2L", "each", 12.00, None, "SUP10", 0.3),
    ("Household", "Cleaning", "Kitchen Spray 500ml", "each", 4.50, None, "SUP10", 0.3),
]

# Brand variants for long-life items. Fresh items are sold as "GreenBasket" only.
BRANDS = [("GreenBasket", 0.82, 1.0), ("Harvest Lane", 1.0, 0.8), ("Premium Pick", 1.35, 0.4)]

DEPT_MARGIN = {  # cost as share of list price
    "Fresh Produce": 0.62, "Bakery": 0.55, "Dairy": 0.72, "Meat & Seafood": 0.68, "Ready Meals": 0.58,
    "Pantry": 0.70, "Frozen": 0.68, "Drinks": 0.62, "Snacks": 0.60, "Household": 0.66,
}
SHORT_LIFE_DEPTS = {"Fresh Produce", "Bakery", "Dairy", "Meat & Seafood", "Ready Meals"}


def products_df(rng: np.random.Generator) -> pd.DataFrame:
    rows = []
    pid = 0
    for dept, sub, item, unit, price, life, sup, pop in BASE_ITEMS:
        brands = [("GreenBasket", 1.0, 1.0)] if life is not None else BRANDS
        for brand, pmult, bpop in brands:
            pid += 1
            name = item if brand == "GreenBasket" and life is not None else f"{brand} {item}"
            rows.append(dict(
                product_id=pid,
                old_code=f"P{pid:05d}",
                product_name=name, brand=brand, department=dept, subcategory=sub,
                sell_unit=unit, shelf_life_days=life,
                short_life=dept in SHORT_LIFE_DEPTS,
                supplier_code=sup,
                base_price=round(price * pmult, 2),
                popularity=pop * bpop * rng.uniform(0.8, 1.2),
                avg_unit_kg=round(rng.uniform(0.25, 1.2), 2) if unit == "kg" else None,
            ))
    df = pd.DataFrame(rows)
    # Long-life products were re-numbered on CODE_CHANGE (data quality issue for ETL)
    long_life = ~df["short_life"]
    df["new_code"] = df["old_code"]
    df.loc[long_life, "new_code"] = [f"GB-{rng.integers(1000, 9999)}-{i % 10}" for i in range(long_life.sum())]
    df["margin"] = df["department"].map(DEPT_MARGIN)
    df["is_leafy"] = df["subcategory"].isin(["Leafy Greens", "Herbs"])
    return df


def price_history(products: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """List prices change at annual price reviews (source for SCD type 2 on list price)."""
    rows = []
    for p in products.itertuples():
        price = p.base_price
        rows.append((p.product_id, price, START))
        for review in (dt.date(2025, 1, 6), dt.date(2026, 1, 5)):
            if rng.random() < 0.7:
                price = round(price * rng.uniform(1.01, 1.05), 2)
                rows.append((p.product_id, price, review))
    df = pd.DataFrame(rows, columns=["product_id", "list_price", "valid_from"])
    df["valid_from"] = pd.to_datetime(df["valid_from"])
    return df


# --------------------------------------------------------------------------
# Victorian public holidays (used for demand and later for DIM_DATE)
# --------------------------------------------------------------------------
PUBLIC_HOLIDAYS = {
    "2024-01-01": "New Year's Day", "2024-01-26": "Australia Day", "2024-03-11": "Labour Day",
    "2024-03-29": "Good Friday", "2024-03-30": "Easter Saturday", "2024-03-31": "Easter Sunday",
    "2024-04-01": "Easter Monday", "2024-04-25": "Anzac Day", "2024-06-10": "King's Birthday",
    "2024-09-27": "AFL Grand Final Friday", "2024-11-05": "Melbourne Cup", "2024-12-25": "Christmas Day",
    "2024-12-26": "Boxing Day",
    "2025-01-01": "New Year's Day", "2025-01-27": "Australia Day (observed)", "2025-03-10": "Labour Day",
    "2025-04-18": "Good Friday", "2025-04-19": "Easter Saturday", "2025-04-20": "Easter Sunday",
    "2025-04-21": "Easter Monday", "2025-04-25": "Anzac Day", "2025-06-09": "King's Birthday",
    "2025-09-26": "AFL Grand Final Friday", "2025-11-04": "Melbourne Cup", "2025-12-25": "Christmas Day",
    "2025-12-26": "Boxing Day",
    "2026-01-01": "New Year's Day", "2026-01-26": "Australia Day", "2026-03-09": "Labour Day",
    "2026-04-03": "Good Friday", "2026-04-04": "Easter Saturday", "2026-04-05": "Easter Sunday",
    "2026-04-06": "Easter Monday", "2026-04-25": "Anzac Day", "2026-06-08": "King's Birthday",
}
