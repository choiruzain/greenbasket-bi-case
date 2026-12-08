# GreenBasket BI Case

An original, open business intelligence and data warehousing teaching case.

GreenBasket is a fictional Melbourne grocery chain with 12 stores and a click-and-collect app.
Its board has three questions: why is basket value falling, why is fresh produce waste so high,
and does the GreenPoints loyalty program pay off? Students answer them by building a data warehouse
from several messy source systems.

**Live board dashboard:** [choiruzain.github.io/greenbasket](https://choiruzain.github.io/greenbasket/)
(company-wide view only, built by [`dashboard/build_dashboard_data.py`](dashboard/build_dashboard_data.py)).

All data is synthetic. GreenBasket, its stores, staff, suppliers and customers are fictional.

## What is in the case

| Layer | Technology | Contents |
|---|---|---|
| Sources | PostgreSQL | point-of-sale (`pos`) and GreenPoints loyalty (`loyalty`) databases |
| | MongoDB | click-and-collect app orders and reviews |
| | CSV landing folder | monthly inventory files from stores, weather, public holidays |
| Warehouse | PostgreSQL (`dw`) | star schema: 3 facts, 7 dimensions, SCD type 2 on store manager and customer postcode |
| Dashboard | HTML + JSON | board view of monthly revenue, basket value, waste rate, membership and app service |

Period: 1 January 2024 to 30 June 2026, about 200,000 baskets and 1.2 million sale lines.
The sources contain 13 realistic data quality problems on purpose (duplicates, code changes, time zones,
misspelt supplier names, gram units and more), so the ETL has real work to do.

## Quick start (Docker)

```bash
docker compose up -d postgres mongo   # start the source databases
docker compose run --rm etl           # generate data, load sources, build and check the warehouse
```

The first run generates the data (1 to 3 minutes) and ends with a list of row counts,
data quality fixes and reconciliation checks. Connect to the warehouse with any SQL client:

| | Host | Port | Database | User / password |
|---|---|---|---|---|
| PostgreSQL | localhost | 55432 | greenbasket | gb / gb |
| MongoDB | localhost | 57017 | greenbasket_app | none |

## Without Docker

You still need PostgreSQL and MongoDB running (set `PG_DSN` and `MONGO_URI` if they are not on the ports above).

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python generator/generate.py --out data/sources     # or --households 150 for a quick small version
python etl/run_all.py
```

## Repository layout

```
generator/   synthetic data generator (same --seed, same data)
sql/         01 source system tables, 02 the dw star schema
etl/         load_sources.py -> build_warehouse.py -> check_warehouse.py (run_all.py runs all three)
dashboard/   builds the board dashboard's data.json from the sources
docs/        data_sources.md (every file and data quality issue), star_schema.md (the warehouse design)
```

## Documentation

- [docs/data_sources.md](docs/data_sources.md): every source file, and the 13 known data quality issues
- [docs/star_schema.md](docs/star_schema.md): facts, grains, dimensions, how each issue is fixed, checks and example queries

## Roadmap

1. Synthetic multi-source data generator with realistic data quality issues (done)
2. Source systems in Docker: PostgreSQL (POS, loyalty), MongoDB (app), CSV files (inventory) (done)
3. ETL into a star schema warehouse with reconciliation checks (done)
4. OLAP and analytical SQL answering the board's questions (next)
5. Dashboards: public board view (done), then a full analytical dashboard
6. Cloud version on AWS (S3, Glue, Athena)

## Author

Created by [Choiru Zain](https://github.com/choiruzain) for teaching business intelligence and data warehousing.
Licence to be decided.
