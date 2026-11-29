"""Step 3 of the pipeline: write the data and forecasts to PostgreSQL.

Run from the project folder, after scripts/run_forecast.py:
    python scripts/load_postgres.py

Needs DATABASE_URL in .env (or as an environment variable), for example the
connection string of a free Neon database. See README, "PostgreSQL".
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import psycopg  # noqa: E402

from fmo import config, db  # noqa: E402


def main() -> None:
    frames = db.read_inputs(config.ROOT, list(config.FRED_SERIES))
    with psycopg.connect(config.api_key("DATABASE_URL"), connect_timeout=30) as conn:
        counts = db.load(conn, frames)
    for table, n in counts.items():
        print(f"  fmo.{table}: {n:,} rows")
    print("PostgreSQL load done.")


if __name__ == "__main__":
    main()
