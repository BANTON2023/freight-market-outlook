"""Write the pipeline's data and forecasts to PostgreSQL (schema `fmo`).

Two kinds of table:
  * Current tables are replaced on every load, so they always match the latest
    run: raw data, monthly history, forecast, model scores, backtest, SIJ what-if.
  * History tables only grow: `refresh_log` (every download) and
    `forecast_archive` (every forecast ever made, by run date), so Power BI can
    show how forecasts changed from week to week.

Everything happens in one transaction: a failed load leaves the database as it was.
"""
from datetime import datetime, timezone

import pandas as pd

SCHEMA_SQL = """
CREATE SCHEMA IF NOT EXISTS fmo;

CREATE TABLE IF NOT EXISTS fmo.diesel_weekly (
    date  date PRIMARY KEY,
    price numeric(6,3) NOT NULL
);
CREATE TABLE IF NOT EXISTS fmo.fred_monthly (
    series_id text NOT NULL,
    date      date NOT NULL,
    value     numeric(10,4) NOT NULL,
    PRIMARY KEY (series_id, date)
);
CREATE TABLE IF NOT EXISTS fmo.monthly_history (
    series text NOT NULL,
    date   date NOT NULL,
    value  numeric(10,4) NOT NULL,
    PRIMARY KEY (series, date)
);
CREATE TABLE IF NOT EXISTS fmo.forecast (
    series   text NOT NULL,
    date     date NOT NULL,
    model    text NOT NULL,
    forecast numeric(10,4) NOT NULL,
    low      numeric(10,4) NOT NULL,
    high     numeric(10,4) NOT NULL,
    PRIMARY KEY (series, date)
);
CREATE TABLE IF NOT EXISTS fmo.forecast_archive (
    run_date date NOT NULL,
    series   text NOT NULL,
    date     date NOT NULL,
    model    text NOT NULL,
    forecast numeric(10,4) NOT NULL,
    low      numeric(10,4) NOT NULL,
    high     numeric(10,4) NOT NULL,
    PRIMARY KEY (run_date, series, date)
);
CREATE TABLE IF NOT EXISTS fmo.model_scores (
    series    text NOT NULL,
    model     text NOT NULL,
    mape      numeric(8,4) NOT NULL,
    mae       numeric(10,4) NOT NULL,
    forecasts integer NOT NULL,
    PRIMARY KEY (series, model)
);
CREATE TABLE IF NOT EXISTS fmo.backtest (
    series    text NOT NULL,
    model     text NOT NULL,
    origin    date NOT NULL,
    step      integer NOT NULL,
    date      date NOT NULL,
    actual    numeric(10,4) NOT NULL,
    forecast  numeric(10,4) NOT NULL,
    error     numeric(10,4) NOT NULL,
    pct_error numeric(10,4) NOT NULL,
    PRIMARY KEY (series, model, origin, step)
);
CREATE TABLE IF NOT EXISTS fmo.sij_whatif (
    date                    date PRIMARY KEY,
    diesel_price            numeric(6,3) NOT NULL,
    diesel_low              numeric(6,3) NOT NULL,
    diesel_high             numeric(6,3) NOT NULL,
    mpg                     numeric(5,2) NOT NULL,
    fuel_cost_per_mile      numeric(6,4) NOT NULL,
    fuel_cost_per_mile_low  numeric(6,4) NOT NULL,
    fuel_cost_per_mile_high numeric(6,4) NOT NULL
);
CREATE TABLE IF NOT EXISTS fmo.refresh_log (
    fetched_at  timestamptz NOT NULL,
    file        text NOT NULL,
    rows        integer NOT NULL,
    latest_date date NOT NULL,
    PRIMARY KEY (fetched_at, file)
);
CREATE TABLE IF NOT EXISTS fmo.load_log (
    loaded_at timestamptz PRIMARY KEY,
    run_date  date NOT NULL,
    rows      integer NOT NULL
);
"""

# Current tables: file to load from, and its columns in table order.
CURRENT_TABLES = {
    "diesel_weekly": ("data/diesel_weekly.csv", ["date", "price"]),
    "monthly_history": ("outputs/history.csv", ["series", "date", "value"]),
    "forecast": ("outputs/forecast.csv", ["series", "date", "model", "forecast", "low", "high"]),
    "model_scores": ("outputs/model_scores.csv", ["series", "model", "mape", "mae", "forecasts"]),
    "backtest": ("outputs/backtest.csv", ["series", "model", "origin", "step", "date",
                                          "actual", "forecast", "error", "pct_error"]),
    "sij_whatif": ("outputs/sij_whatif.csv", ["date", "diesel_price", "diesel_low", "diesel_high", "mpg",
                                             "fuel_cost_per_mile", "fuel_cost_per_mile_low",
                                             "fuel_cost_per_mile_high"]),
}


def rows_of(df: pd.DataFrame, columns: list[str]) -> list[tuple]:
    """Table rows as plain Python values, with missing values as NULL."""
    df = df[columns].astype(object).where(df[columns].notna(), None)
    return [tuple(r) for r in df.itertuples(index=False, name=None)]


def read_inputs(root, fred_series: list[str]) -> dict[str, pd.DataFrame]:
    """Read every file the loader needs from the project folder."""
    frames = {name: pd.read_csv(root / path) for name, (path, _) in CURRENT_TABLES.items()}
    frames["fred_monthly"] = pd.concat(
        pd.read_csv(root / f"data/fred_{sid}.csv").assign(series_id=sid) for sid in fred_series
    )
    frames["refresh_log"] = pd.read_csv(root / "data/fetch_log.csv")
    return frames


def load(conn, frames: dict[str, pd.DataFrame]) -> dict[str, int]:
    """Create the schema if needed and load all tables in one transaction.

    Returns the number of rows written per table.
    """
    log = frames["refresh_log"]
    run_date = pd.to_datetime(log["fetched_at"], utc=True).max().date()
    counts = {}
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(SCHEMA_SQL)

        current = {**CURRENT_TABLES, "fred_monthly": (None, ["series_id", "date", "value"])}
        for table, (_, columns) in current.items():
            rows = rows_of(frames[table], columns)
            cur.execute(f"DELETE FROM fmo.{table}")
            with cur.copy(f"COPY fmo.{table} ({', '.join(columns)}) FROM STDIN") as copy:
                for row in rows:
                    copy.write_row(row)
            counts[table] = len(rows)

        log_rows = rows_of(log, ["fetched_at", "file", "rows", "latest_date"])
        cur.executemany(
            "INSERT INTO fmo.refresh_log (fetched_at, file, rows, latest_date) "
            "VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING", log_rows)
        counts["refresh_log"] = len(log_rows)

        fc_rows = rows_of(frames["forecast"], ["series", "date", "model", "forecast", "low", "high"])
        cur.executemany(
            "INSERT INTO fmo.forecast_archive (run_date, series, date, model, forecast, low, high) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (run_date, series, date) DO UPDATE "
            "SET model = EXCLUDED.model, forecast = EXCLUDED.forecast, "
            "low = EXCLUDED.low, high = EXCLUDED.high",
            [(run_date, *r) for r in fc_rows])
        counts["forecast_archive"] = len(fc_rows)

        cur.execute("INSERT INTO fmo.load_log (loaded_at, run_date, rows) VALUES (%s, %s, %s)",
                    (datetime.now(timezone.utc), run_date, sum(counts.values())))
    return counts
