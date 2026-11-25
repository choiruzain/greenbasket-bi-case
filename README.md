# GreenBasket BI Case

An original, open business intelligence and data warehousing teaching case.
GreenBasket is a fictional Melbourne grocery chain with 12 stores and a click-and-collect app.
Students design and build a data warehouse across several source systems to answer real board questions:
falling basket value, fresh produce waste, and whether a loyalty program pays off.

Status: work in progress (step 1 of 6: synthetic data generator).

## Roadmap
1. Synthetic multi-source data generator with realistic data quality issues (done)
2. Source systems in Docker: PostgreSQL (POS, loyalty), MongoDB (app), CSV files (inventory)
3. ETL into a star schema warehouse (PostgreSQL)
4. OLAP and analytical SQL answering the board's questions
5. Dashboard (Streamlit), then Power BI
6. Cloud version on AWS (S3, Glue, Athena)

## Quick start
```bash
pip install -r requirements.txt
cd generator
python generate.py --out ../data/sources          # about 3 minutes
```
See [docs/data_sources.md](docs/data_sources.md) for every file and the known data quality issues.

All data is synthetic and all names are fictional. Licence to be decided.
