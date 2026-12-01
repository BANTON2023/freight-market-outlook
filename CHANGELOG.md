# Changelog

All notable changes to this project are recorded here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the
project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.0.0] - 2026-12-01

### Added

- Power BI version of the dashboard (`powerbi/FreightMarketOutlook.pbip`, PBIP with
  TMDL and PBIR): imports the `fmo` tables from PostgreSQL, with refresh status,
  headline cards, actual vs forecast charts, model scores and refresh history.
- The pipeline now runs end to end every Tuesday: EIA and FRED APIs, forecasts,
  PostgreSQL (Neon), the web dashboard and the Power BI model.

## [0.3.0] - 2026-11-29

### Added

- XGBoost model (lag features, one model per step ahead) in the weekly backtest.
  It does not beat the naive model on any series (diesel 7.7% vs 7.3% MAPE).
- PostgreSQL loader (`scripts/load_postgres.py`, schema `fmo`): current tables are
  replaced each run; `refresh_log`, `forecast_archive` and `load_log` keep history.
  The weekly refresh loads it when the `DATABASE_URL` secret is set.
- CI starts a throwaway PostgreSQL to test the loader end to end.
- XGBoost row in the dashboard's model scores.

## [0.2.0] - 2026-11-29

### Added

- Live dashboard (`docs/index.html`, GitHub Pages): refresh status, headline
  numbers, forecast charts with ranges, model scores and refresh history. It reads
  the files the weekly refresh commits, so it updates on its own.
- Weekly refresh turned on with the `EIA_API_KEY` and `FRED_API_KEY` secrets.

### Fixed

- EIA downloads asked for oldest-first sorting and a start date, which made the EIA
  server time out (HTTP 504). Prices now come newest-first in one request and the
  date filter is applied locally.

### Added

- First real data and forecast outputs (data to 2026-11-23).

## [0.1.0] - 2026-11-26

### Added

- EIA client for weekly U.S. diesel prices, with paging, retries and hidden keys.
- FRED client for the ATA truck tonnage index and the BTS Freight Transportation
  Services Index.
- Forecasting: naive, seasonal naive and Holt-Winters models, a 36-month rolling
  backtest, and 6-month forecasts with ranges from past errors.
- SIJ Logistics what-if: fuel cost per mile under the diesel forecast.
- Unit tests that need no network or keys, and GitHub Actions workflows for tests
  and a weekly data refresh.
