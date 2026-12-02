"""PostgreSQL loader. The full load runs only when TEST_DATABASE_URL points at a
throwaway database (GitHub Actions starts one); locally it is skipped."""
import os

import pandas as pd
import pytest

from fmo import config, db


def test_missing_values_become_null():
    df = pd.DataFrame({"a": [1.5, None], "b": ["x", "y"]})
    assert db.rows_of(df, ["a", "b"]) == [(1.5, "x"), (None, "y")]


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="needs a test PostgreSQL")
def test_load_writes_every_table_and_can_run_twice():
    psycopg = pytest.importorskip("psycopg")
    frames = db.read_inputs(config.ROOT, list(config.FRED_SERIES))
    with psycopg.connect(os.environ["TEST_DATABASE_URL"]) as conn:
        first = db.load(conn, frames)
        second = db.load(conn, frames)  # a re-run replaces, never duplicates
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM fmo.forecast")
            assert cur.fetchone()[0] == len(frames["forecast"])
            cur.execute("SELECT count(*) FROM fmo.forecast_archive")
            assert cur.fetchone()[0] == len(frames["forecast"])
            cur.execute("SELECT count(*) FROM fmo.load_log")
            assert cur.fetchone()[0] == 2
    assert first == second
    assert first["diesel_weekly"] == len(frames["diesel_weekly"])
