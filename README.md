# Freight Market Outlook

[![refresh](https://github.com/BANTON2023/freight-market-outlook/actions/workflows/refresh.yml/badge.svg)](https://github.com/BANTON2023/freight-market-outlook/actions/workflows/refresh.yml)
[![checks](https://github.com/BANTON2023/freight-market-outlook/actions/workflows/checks.yml/badge.svg)](https://github.com/BANTON2023/freight-market-outlook/actions/workflows/checks.yml)

**[Open the live dashboard](https://banton2023.github.io/freight-market-outlook/)**: refreshed automatically every Tuesday.

Forecasts of U.S. diesel prices and freight demand, built from two public APIs, with
an illustrative what-if for **SIJ Logistics & Analytics**, the fictional trucking
company from [SIJ-Logistics-Analytics](https://github.com/BANTON2023/SIJ-Logistics-Analytics).

> **Status:** v1.0.0: weekly pipeline from the EIA and FRED APIs, backtested
> forecasts (including XGBoost), PostgreSQL storage, a live web dashboard and a
> Power BI dashboard. Ideas for later are in the [Roadmap](#roadmap).

## Questions it answers

1. Where are U.S. diesel prices heading over the next 6 months, and how sure can we be?
2. Is U.S. freight demand rising or falling?
3. If diesel follows the forecast, what would SIJ's fuel cost per mile be?

## How it works

```
EIA API  ──► weekly diesel price ──┐
                                   ├─► monthly series ─► backtest 3 models ─► best model
FRED API ──► truck tonnage,       ─┘                     (last 36 months)     forecasts 6 months
             freight services index                                           with a range
                                                                                   │
                                                  SIJ what-if: price ÷ 6.45 MPG ◄──┘
```

- **Data:** [EIA API v2](https://www.eia.gov/opendata/documentation.php) series
  `EMD_EPD2D_PTE_NUS_DPG` (U.S. No 2 diesel retail price, weekly) and
  [FRED](https://fred.stlouisfed.org/docs/api/fred/) series `TRUCKD11` (ATA truck
  tonnage) and `TSIFRGHT` (BTS Freight Transportation Services Index), both monthly.
- **Models:** naive (next month = this month), seasonal naive (same month last year),
  Holt-Winters exponential smoothing with a damped trend, and **XGBoost**
  (gradient-boosted trees on lag features: the last 6 monthly changes, the 12-month
  change, the gap to the 3- and 12-month averages, and the month; one model per
  step ahead, predicting the change from the latest value).
- **Honest testing:** a rolling-origin backtest. For each of the last 36 months, each
  model is fitted only on data before that month and forecasts the next 6. The model
  with the lowest MAPE (average % miss) is used. Every model must beat the naive one
  to be worth anything.
- **Forecast range:** the 10th to 90th percentile of the chosen model's own past
  errors at each step ahead, so 80% of past forecasts landed inside a range this wide.
- **SIJ what-if:** SIJ's data is fictional, so no model is fitted to it. Only its
  fleet fuel economy (6.45 MPG) is used: fuel cost per mile = diesel price ÷ MPG.

## Run it yourself

Needs Python 3.11 or later.

1. **Get your API keys** (free): EIA at [eia.gov/opendata](https://www.eia.gov/opendata/)
   and FRED at [fred.stlouisfed.org/docs/api/api_key.html](https://fred.stlouisfed.org/docs/api/api_key.html).
2. **Set up** in a terminal in this folder:

   ```bash
   python -m venv .venv
   .venv\Scripts\activate        # Windows; on Mac/Linux: source .venv/bin/activate
   pip install -r requirements.txt
   copy .env.example .env        # then paste your two keys into .env
   ```

3. **Run the pipeline:**

   ```bash
   python scripts/fetch_data.py     # download the data into data/
   python scripts/run_forecast.py   # test the models, forecast, write outputs/
   python scripts/load_postgres.py  # optional: write it all to PostgreSQL
   pytest                           # run the tests (no keys needed)
   ```

Your keys stay in `.env`, which Git ignores. They are never written to code or output.

## What the models found

Backtest over the last 36 months (average % miss, lower is better; data to Nov 2026):

| Series | Naive | XGBoost | Holt-Winters | Seasonal naive |
| --- | --- | --- | --- | --- |
| Diesel price | **7.3%** | 7.7% | 8.1% | 13.5% |
| Truck tonnage | **0.9%** | 1.3% | 0.9% | 1.1% |
| Freight activity | **0.8%** | 1.1% | 0.8% | 0.9% |

The simplest model wins everywhere, and XGBoost does not beat it, even with more
cautious settings (7.4% on diesel). This is a common, honest result: from their own
past alone, these series behave close to a random walk. Beating "next month = this
month" needs information the series doesn't contain yet, such as crude oil prices
for diesel. Every model is re-tested each week, so a model that starts winning is
picked automatically.

## Outputs

| File | Contents |
| --- | --- |
| `data/diesel_weekly.csv`, `data/fred_*.csv` | Raw downloads |
| `data/fetch_log.csv` | When each download ran, rows and latest date |
| `outputs/model_scores.csv` | MAPE and MAE per model and series |
| `outputs/backtest.csv` | Every past test forecast with its error |
| `outputs/forecast.csv` | The next 6 months per series, with low and high |
| `outputs/history.csv` | Monthly actuals |
| `outputs/sij_whatif.csv` | SIJ fuel cost per mile under the diesel forecast |
| `outputs/*.png` | One chart per series |

## Dashboard

The [live dashboard](https://banton2023.github.io/freight-market-outlook/) is a single web page (`docs/index.html`) published with
GitHub Pages. It reads the CSV files the weekly refresh commits to `main`, so it
updates on its own. It shows:

- **Pipeline refresh:** when the data was last refreshed, the next scheduled run,
  how recent each source is, and a status (on schedule / overdue / missed).
- **Headline numbers:** latest weekly diesel price, next month's forecast, SIJ fuel
  cost per mile, and the two freight indexes with their year-on-year change.
- **Charts:** history and 6-month forecast with its range for each series (3 years,
  5 years or since 2010).
- **Model scores** and a **refresh history** table.

To preview it locally, run `python -m http.server` in this folder and open
`http://localhost:8000/docs/`.

## Power BI

`powerbi/FreightMarketOutlook.pbip` is the Power BI version of the dashboard, built as
a PBIP project (plain-text TMDL model and PBIR report, so every change shows in Git).
It imports the `fmo` tables from PostgreSQL and has two pages:

- **Outlook:** pipeline status, five headline cards (diesel this week, next month's
  diesel forecast, SIJ fuel cost per mile, truck tonnage, freight activity) with a
  one-line comparison under each, and actual-versus-forecast charts with the 80%
  range for each series.
- **Models & Refresh:** forecast accuracy of every model on every series (the model
  in use is marked ✓), the forecast by month with its range, the pipeline's refresh
  status and latest download per source, and a guide to reading the report.

The report is generated by `scripts/build_powerbi.py`; change the layout or measures
there and run it again rather than editing the files by hand.

To open it:

1. Open `powerbi/FreightMarketOutlook.pbip` in Power BI Desktop.
2. **Transform data > Edit parameters:** set `PgHost` to the host part of your
   `DATABASE_URL` (`ep-....neon.tech`); `PgDatabase` is `neondb`.
3. **Refresh**, and when asked for credentials choose **Database**, then enter the
   user and password from your `DATABASE_URL`.

## Project structure

```
src/fmo/        config.py   settings, series IDs, API keys from .env
                http.py     API calls with timeouts, retries, hidden keys
                eia.py      EIA client (pages through results)
                fred.py     FRED client
                forecast.py models, backtest, scoring, forecast range
                whatif.py   SIJ fuel cost per mile
                db.py       PostgreSQL schema and loader
scripts/        fetch_data.py, run_forecast.py, load_postgres.py, build_powerbi.py
docs/           index.html  the dashboard (GitHub Pages)
powerbi/        FreightMarketOutlook.pbip, the Power BI version (reads PostgreSQL)
tests/          unit tests with saved sample responses (no network)
.github/        checks.yml (tests on every pull request), refresh.yml (weekly update)
```

## Automation

- **checks:** runs the tests on every pull request.
- **refresh:** every Tuesday it downloads new data, re-forecasts, loads PostgreSQL
  and commits the results. It needs the repository secrets `EIA_API_KEY` and
  `FRED_API_KEY`, plus `DATABASE_URL` for the PostgreSQL step (skipped while that
  secret is missing). It commits straight to `main`, so a branch protection rule
  must allow `github-actions[bot]` to push.

## PostgreSQL

`scripts/load_postgres.py` writes everything to the schema `fmo` in the database at
`DATABASE_URL` (in `.env` locally, a repository secret in GitHub Actions). A free
[Neon](https://neon.tech) database works well, because GitHub Actions and Power BI
can both reach it.

| Table | Kind | Contents |
| --- | --- | --- |
| `diesel_weekly`, `fred_monthly` | replaced each run | raw downloads |
| `monthly_history`, `forecast`, `model_scores`, `backtest`, `sij_whatif` | replaced each run | model outputs |
| `refresh_log` | grows | every download: when, file, rows, latest date |
| `forecast_archive` | grows | every forecast by run date, to see how forecasts changed |
| `load_log` | grows | every database load |

The load is one transaction, so a failed run leaves the database unchanged.

## Roadmap

- [x] Pull diesel and freight data from the EIA and FRED APIs
- [x] Baseline and Holt-Winters forecasts with a rolling backtest
- [x] SIJ fuel cost per mile what-if
- [x] Turn on the weekly refresh with repository secrets
- [x] Live dashboard with refresh status (GitHub Pages)
- [x] Machine-learning model (XGBoost with lag features) compared against the naive model
- [ ] Forecast diesel from the latest weekly price, not only monthly averages
- [x] Store the data in PostgreSQL
- [ ] Add drivers such as crude oil prices, to give the models information beyond each series' own past
- [x] Power BI version of the dashboard, reading PostgreSQL

## Contributing

Changes go through pull requests: branch from `main`, use
[Conventional Commits](https://www.conventionalcommits.org/), and the checks must pass.

## License

[MIT](LICENSE). Data: U.S. Energy Information Administration and Federal Reserve
Bank of St. Louis (FRED), both public. This project is not affiliated with either.
