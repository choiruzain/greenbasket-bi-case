"""Shared settings and helpers for the GreenBasket ETL."""
from __future__ import annotations

import io
import os
from pathlib import Path

import pandas as pd
import psycopg

ROOT = Path(__file__).resolve().parent.parent
SOURCES = Path(os.environ.get("GB_SOURCES", ROOT / "data" / "sources"))
PG_DSN = os.environ.get("PG_DSN", "postgresql://gb:gb@localhost:55432/greenbasket")
MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:57017")
MONGO_DB = "greenbasket_app"
TZ = "Australia/Melbourne"


def pg() -> psycopg.Connection:
    return psycopg.connect(PG_DSN)


def query(conn: psycopg.Connection, sql: str) -> pd.DataFrame:
    """Run a query and return a DataFrame (column names from the cursor)."""
    with conn.cursor() as cur:
        cur.execute(sql)
        cols = [d.name for d in cur.description]
        return pd.DataFrame(cur.fetchall(), columns=cols)


def copy_df(conn: psycopg.Connection, table: str, df: pd.DataFrame) -> int:
    """Bulk-load a DataFrame with COPY. Empty cells become NULL."""
    buf = io.StringIO()
    df.to_csv(buf, index=False, header=False, na_rep="")
    cols = ", ".join(df.columns)
    with conn.cursor() as cur, cur.copy(f"COPY {table} ({cols}) FROM STDIN WITH (FORMAT csv)") as cp:
        cp.write(buf.getvalue())
    return len(df)


def copy_csv_file(conn: psycopg.Connection, table: str, path: Path) -> int:
    """Load a source CSV file as-is, using its header row as the column list."""
    with open(path) as f:
        header = f.readline().strip()
        body = f.read()
    with conn.cursor() as cur, cur.copy(f"COPY {table} ({header}) FROM STDIN WITH (FORMAT csv)") as cp:
        cp.write(body)
    return body.count("\n")
