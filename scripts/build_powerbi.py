"""Build the Power BI report (powerbi/FreightMarketOutlook.pbip) from code.

The report is a PBIP project: a TMDL semantic model that imports the `fmo` tables
from PostgreSQL, and a two-page PBIR report (Outlook; Models & Refresh). Generating
it from this script keeps every measure and visual reviewable in Git.

Usage, from the project folder:
    python scripts/build_powerbi.py

The PostgreSQL host comes from DATABASE_URL in .env. Without it, a placeholder is
written and you set the PgHost parameter in Power BI Desktop instead.
"""
import json
import os
import sys
import uuid
from pathlib import Path
from urllib.parse import urlparse

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
from fmo import config  # noqa: E402  (loads .env)

_url = os.getenv("DATABASE_URL", "").strip()
PG_HOST = urlparse(_url).hostname if _url else "your-neon-host.neon.tech"
NAME = "FreightMarketOutlook"
OUT = REPO / "powerbi"
SM = OUT / f"{NAME}.SemanticModel"
RP = OUT / f"{NAME}.Report"
BASE_THEME = "CY26SU07"  # Power BI's built-in base theme, kept in StaticResources

# Files are overwritten in place (OneDrive can lock folders against deletion).


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def wjson(path: Path, obj) -> None:
    write(path, json.dumps(obj, indent=2) + "\n")


# ---------------------------------------------------------------- semantic model
TABLES = {
    # table: [(column, tmdl dataType, PQ type, format)]
    "diesel_weekly": [("date", "dateTime", "date", "yyyy-mm-dd"), ("price", "double", "number", r"\$#,0.000")],
    "monthly_history": [("series", "string", "text", None), ("date", "dateTime", "date", "mmm yyyy"),
                        ("value", "double", "number", "#,0.00")],
    "forecast": [("series", "string", "text", None), ("date", "dateTime", "date", "mmm yyyy"),
                 ("model", "string", "text", None), ("forecast", "double", "number", "#,0.00"),
                 ("low", "double", "number", "#,0.00"), ("high", "double", "number", "#,0.00")],
    "forecast_archive": [("run_date", "dateTime", "date", "yyyy-mm-dd"), ("series", "string", "text", None),
                         ("date", "dateTime", "date", "mmm yyyy"), ("model", "string", "text", None),
                         ("forecast", "double", "number", "#,0.00"), ("low", "double", "number", "#,0.00"),
                         ("high", "double", "number", "#,0.00")],
    "model_scores": [("series", "string", "text", None), ("model", "string", "text", None),
                     ("mape", "double", "number", "0.0"), ("mae", "double", "number", "0.000"),
                     ("forecasts", "int64", "Int64.Type", "0")],
    "sij_whatif": [("date", "dateTime", "date", "mmm yyyy"), ("diesel_price", "double", "number", r"\$0.000"),
                   ("diesel_low", "double", "number", r"\$0.000"), ("diesel_high", "double", "number", r"\$0.000"),
                   ("mpg", "double", "number", "0.00"),
                   ("fuel_cost_per_mile", "double", "number", r"\$0.000"),
                   ("fuel_cost_per_mile_low", "double", "number", r"\$0.000"),
                   ("fuel_cost_per_mile_high", "double", "number", r"\$0.000")],
    "refresh_log": [("fetched_at", "dateTime", "datetime", "yyyy-mm-dd hh:nn"), ("file", "string", "text", None),
                    ("rows", "int64", "Int64.Type", "#,0"), ("latest_date", "dateTime", "date", "yyyy-mm-dd")],
    "load_log": [("loaded_at", "dateTime", "datetime", "yyyy-mm-dd hh:nn"), ("run_date", "dateTime", "date", "yyyy-mm-dd"),
                 ("rows", "int64", "Int64.Type", "#,0")],
}
DESCRIPTIONS = {
    "diesel_weekly": "Weekly U.S. No 2 diesel retail price from EIA, $/gallon.",
    "monthly_history": "Monthly actuals each forecast starts from (series: diesel, TRUCKD11, TSIFRGHT).",
    "forecast": "The next 6 months per series from the best backtested model, with an 80% range.",
    "forecast_archive": "Every forecast ever made, by run date: shows how forecasts changed week to week.",
    "model_scores": "Backtest accuracy per model and series: MAPE (%) and MAE.",
    "sij_whatif": "Fictional SIJ fleet fuel cost per mile = diesel forecast / 6.45 MPG.",
    "refresh_log": "One row per file downloaded by the pipeline: when, rows, latest date (UTC).",
    "load_log": "One row per PostgreSQL load (UTC).",
}


def column_tmdl(name, dtype, fmt, source=None, summarize="none", hidden=False):
    lines = [f"\tcolumn {name}", f"\t\tdataType: {dtype}"]
    if fmt:
        lines.append(f"\t\tformatString: {fmt}")
    if hidden:
        lines.append("\t\tisHidden")
    lines += [f"\t\tsummarizeBy: {summarize}", f"\t\tsourceColumn: {source or name}", "",
              "\t\tannotation SummarizationSetBy = Automatic", ""]
    if dtype == "dateTime" and fmt and "hh" not in fmt:
        lines += ["\t\tannotation UnderlyingDateTimeDataType = Date", ""]
    return "\n".join(lines)


for table, cols in TABLES.items():
    types = ", ".join(f'{{"{c}", type {t}}}' if not t.endswith(".Type") else f'{{"{c}", {t}}}'
                      for c, _, t, _ in cols if t != "datetime")
    utc_cols = [c for c, _, t, _ in cols if t == "datetime"]
    # timestamptz arrives as datetimezone: keep it in UTC, then drop the zone
    utc_step = ", ".join(f'{{"{c}", each DateTimeZone.RemoveZone(DateTimeZone.ToUtc(DateTimeZone.From(_))), type datetime}}'
                         for c in utc_cols)
    body = [f"/// {DESCRIPTIONS[table]}", f"table {table}", ""]
    for c, dtype, _, fmt in cols:
        hidden = table in ("monthly_history", "forecast", "model_scores", "forecast_archive") and c == "series"
        body.append(column_tmdl(c, dtype, fmt, hidden=False))
    if table == "model_scores":
        body.append("""\tcolumn 'Model name' =
\t\t\tSWITCH (
\t\t\t    model_scores[model],
\t\t\t    "naive", "Naive (next = last month)",
\t\t\t    "seasonal_naive", "Seasonal naive",
\t\t\t    "holt_winters", "Holt-Winters",
\t\t\t    "xgboost", "XGBoost (machine learning)",
\t\t\t    model_scores[model]
\t\t\t)
\t\tdataType: string
\t\tsummarizeBy: none
""")
    if table == "refresh_log":
        body.append("""\tcolumn Source =
\t\t\tSWITCH (
\t\t\t    refresh_log[file],
\t\t\t    "diesel_weekly.csv", "EIA diesel price (weekly)",
\t\t\t    "fred_TRUCKD11.csv", "FRED truck tonnage (monthly)",
\t\t\t    "fred_TSIFRGHT.csv", "FRED freight activity (monthly)",
\t\t\t    refresh_log[file]
\t\t\t)
\t\tdataType: string
\t\tsummarizeBy: none
""")
    body.append(f"""\tpartition {table} = m
\t\tmode: import
\t\tsource =
\t\t\t\tlet
\t\t\t\t    Source = PostgreSQL.Database(PgHost, PgDatabase),
\t\t\t\t    Data = Source{{[Schema = "fmo", Item = "{table}"]}}[Data],
\t\t\t\t    Utc = {f"Table.TransformColumns(Data, {{{utc_step}}})" if utc_cols else "Data"},
\t\t\t\t    Typed = Table.TransformColumnTypes(Utc, {{{types}}})
\t\t\t\tin
\t\t\t\t    Typed

\tannotation PBI_ResultType = Table
""")
    write(SM / "definition" / "tables" / f"{table}.tmdl", "\n".join(body))

# Series: one row per series, with a readable label and sort order.
write(SM / "definition/tables/Series.tmdl", """/// One row per forecast series, with a readable name.
table Series

\tcolumn series
\t\tdataType: string
\t\tisHidden
\t\tsummarizeBy: none
\t\tisNameInferred
\t\tsourceColumn: [series]

\tcolumn Name
\t\tdataType: string
\t\tsummarizeBy: none
\t\tisNameInferred
\t\tsourceColumn: [Name]
\t\tsortByColumn: Order

\tcolumn Order
\t\tdataType: int64
\t\tisHidden
\t\tformatString: 0
\t\tsummarizeBy: none
\t\tisNameInferred
\t\tsourceColumn: [Order]

\tpartition Series = calculated
\t\tmode: import
\t\tsource =
\t\t\t\tDATATABLE (
\t\t\t\t    "series", STRING, "Name", STRING, "Order", INTEGER,
\t\t\t\t    { { "diesel", "Diesel price", 1 }, { "TRUCKD11", "Truck tonnage", 2 }, { "TSIFRGHT", "Freight activity", 3 } }
\t\t\t\t)

\tannotation PBI_Id = series
""")

# Month: the last 5 years of history plus the forecast months, for chart axes.
write(SM / "definition/tables/Months.tmdl", """/// Months on the chart axis: the last 5 years of history plus the forecast months.
table Months

\tcolumn Date
\t\tdataType: dateTime
\t\tformatString: mmm yyyy
\t\tsummarizeBy: none
\t\tisNameInferred
\t\tsourceColumn: [Date]

\t\tannotation UnderlyingDateTimeDataType = Date

\tpartition Months = calculated
\t\tmode: import
\t\tsource =
\t\t\t\tVAR LastActual = MAX ( monthly_history[date] )
\t\t\t\tVAR FirstMonth = DATE ( YEAR ( LastActual ) - 5, MONTH ( LastActual ), 1 )
\t\t\t\tVAR LastMonth = MAX ( forecast[date] )
\t\t\t\tRETURN
\t\t\t\t    FILTER ( CALENDAR ( FirstMonth, LastMonth ), DAY ( [Date] ) = 1 )
""")

MEASURES = []


def measure(name, expr, fmt=None, folder=None, desc=None):
    MEASURES.append((name, expr, fmt, folder, desc))


# Refresh status
measure("Last Refreshed (UTC)", "MAX ( refresh_log[fetched_at] )", "dd mmm yyyy hh:nn", "Refresh",
        "When the pipeline last downloaded data (UTC).")
measure("Last Database Load (UTC)", "MAX ( load_log[loaded_at] )", "dd mmm yyyy hh:nn", "Refresh")
measure("Next Scheduled Refresh (UTC)", """
VAR NowUtc = UTCNOW ()
VAR Today0 = DATE ( YEAR ( NowUtc ), MONTH ( NowUtc ), DAY ( NowUtc ) )
VAR DaysToTuesday = MOD ( 2 - WEEKDAY ( Today0, 2 ) + 7, 7 )
VAR Candidate = Today0 + DaysToTuesday + TIME ( 14, 0, 0 )
RETURN IF ( Candidate <= NowUtc, Candidate + 7, Candidate )""", "dd mmm yyyy hh:nn", "Refresh",
        "The weekly refresh runs every Tuesday at 14:00 UTC.")
measure("Days Since Refresh", "DIVIDE ( DATEDIFF ( [Last Refreshed (UTC)], UTCNOW (), MINUTE ), 1440 )", "0.0",
        "Refresh")
measure("Refresh Status", """
VAR Age = [Days Since Refresh]
RETURN
    SWITCH (
        TRUE (),
        ISBLANK ( Age ), "No refresh yet",
        Age > 15, "✕ Missed 2+ refreshes",
        Age > 8, "⚠ Refresh overdue",
        "✓ On schedule"
    )""", None, "Refresh", "On schedule within 8 days of the last refresh; overdue after 8; missed after 15.")
measure("Diesel Data Through", "MAX ( diesel_weekly[date] )", "dd mmm yyyy", "Refresh")
measure("Freight Data Through", """CALCULATE ( MAX ( refresh_log[latest_date] ), refresh_log[file] = "fred_TRUCKD11.csv" )""",
        "mmm yyyy", "Refresh")

# Headline numbers
measure("Diesel Latest Week", """
VAR LatestDate = MAX ( diesel_weekly[date] )
RETURN CALCULATE ( MAX ( diesel_weekly[price] ), diesel_weekly[date] = LatestDate )""", r"\$#,0.000", "Headline")
measure("Diesel Prior Week", """
VAR LatestDate = MAX ( diesel_weekly[date] )
VAR PriorDate = CALCULATE ( MAX ( diesel_weekly[date] ), diesel_weekly[date] < LatestDate )
RETURN CALCULATE ( MAX ( diesel_weekly[price] ), diesel_weekly[date] = PriorDate )""", r"\$#,0.000", "Headline")
measure("Diesel Weekly Change", "[Diesel Latest Week] - [Diesel Prior Week]", r"+\$0.000;-\$0.000;\$0.000", "Headline")
measure("Diesel Next Month Forecast", """
VAR FirstMonth = CALCULATE ( MIN ( forecast[date] ), forecast[series] = "diesel" )
RETURN CALCULATE ( MAX ( forecast[forecast] ), forecast[series] = "diesel", forecast[date] = FirstMonth )""",
        r"\$#,0.00", "Headline")
measure("SIJ Fuel Cost per Mile", """
VAR FirstMonth = MIN ( sij_whatif[date] )
RETURN CALCULATE ( MAX ( sij_whatif[fuel_cost_per_mile] ), sij_whatif[date] = FirstMonth )""",
        r"\$#,0.00", "Headline", "Fictional SIJ fleet: next month's diesel forecast / 6.45 MPG.")
for sid, label in [("TRUCKD11", "Truck Tonnage"), ("TSIFRGHT", "Freight Activity")]:
    measure(f"{label} Latest", f"""
VAR LatestDate = CALCULATE ( MAX ( monthly_history[date] ), monthly_history[series] = "{sid}" )
RETURN CALCULATE ( MAX ( monthly_history[value] ), monthly_history[series] = "{sid}", monthly_history[date] = LatestDate )""",
            "#,0.0", "Headline")
    measure(f"{label} YoY %", f"""
VAR LatestDate = CALCULATE ( MAX ( monthly_history[date] ), monthly_history[series] = "{sid}" )
VAR YearAgo = CALCULATE ( MAX ( monthly_history[value] ), monthly_history[series] = "{sid}", monthly_history[date] = EDATE ( LatestDate, -12 ) )
RETURN DIVIDE ( [{label} Latest], YearAgo ) - 1""", "+0.0%;-0.0%;0.0%", "Headline")

# Chart measures per series: actual, forecast (joined to the last actual), low, high
for sid, label in [("diesel", "Diesel"), ("TRUCKD11", "Tonnage"), ("TSIFRGHT", "Freight")]:
    fmt = r"\$#,0.00" if sid == "diesel" else "#,0.0"
    measure(f"{label} Actual", f"""CALCULATE ( SUM ( monthly_history[value] ), monthly_history[series] = "{sid}" )""",
            fmt, "Charts")
    measure(f"{label} Forecast", f"""
VAR Fc = CALCULATE ( SUM ( forecast[forecast] ), forecast[series] = "{sid}" )
VAR LastActual = CALCULATE ( MAX ( monthly_history[date] ), monthly_history[series] = "{sid}", ALL ( Months ) )
RETURN IF ( ISBLANK ( Fc ) && MAX ( Months[Date] ) = LastActual, [{label} Actual], Fc )""", fmt, "Charts",
            "Forecast, joined to the last actual month so the lines meet.")
    measure(f"{label} Low", f"""CALCULATE ( SUM ( forecast[low] ), forecast[series] = "{sid}" )""", fmt, "Charts")
    measure(f"{label} High", f"""CALCULATE ( SUM ( forecast[high] ), forecast[series] = "{sid}" )""", fmt, "Charts")

measure("MAPE %", "DIVIDE ( AVERAGE ( model_scores[mape] ), 100 )", "0.0%", "Models",
        "Average % miss in the 36-month backtest. Lower is better.")
measure("Model Used", """
VAR ThisSeries = SELECTEDVALUE ( model_scores[series] )
VAR ThisModel = SELECTEDVALUE ( model_scores[model] )
VAR Best = CALCULATE ( MIN ( model_scores[mape] ), ALL ( model_scores ), model_scores[series] = ThisSeries )
VAR Mine = CALCULATE ( MIN ( model_scores[mape] ), ALL ( model_scores ), model_scores[series] = ThisSeries, model_scores[model] = ThisModel )
RETURN IF ( NOT ISBLANK ( ThisModel ) && Mine = Best, "✓ used", BLANK () )""", None, "Models")

# Captions under the headline cards, and the one-line pipeline status
for which, col in [("Low", "low"), ("High", "high")]:
    measure(f"Diesel Next Month {which}", f"""
VAR FirstMonth = CALCULATE ( MIN ( forecast[date] ), forecast[series] = "diesel" )
RETURN CALCULATE ( MAX ( forecast[{col}] ), forecast[series] = "diesel", forecast[date] = FirstMonth )""",
            r"\$#,0.00", "Headline")
measure("Caption Diesel Latest", """
VAR Change = [Diesel Weekly Change]
RETURN
    FORMAT ( Change, "+$0.000;-$0.000;$0.000" ) & " vs prior week\"""", None, "Captions")
measure("Caption Diesel Forecast", """
VAR FirstMonth = CALCULATE ( MIN ( forecast[date] ), forecast[series] = "diesel" )
RETURN
    FORMAT ( FirstMonth, "mmm yyyy" ) & " · range " & FORMAT ( [Diesel Next Month Low], "$0.00" ) & "–"
        & FORMAT ( [Diesel Next Month High], "$0.00" )""", None, "Captions")
measure("Caption SIJ", """
VAR FirstMonth = MIN ( sij_whatif[date] )
VAR Lo = CALCULATE ( MAX ( sij_whatif[fuel_cost_per_mile_low] ), sij_whatif[date] = FirstMonth )
VAR Hi = CALCULATE ( MAX ( sij_whatif[fuel_cost_per_mile_high] ), sij_whatif[date] = FirstMonth )
RETURN "6.45 MPG · range " & FORMAT ( Lo, "$0.00" ) & "–" & FORMAT ( Hi, "$0.00" )""", None, "Captions")
for sid, label in [("TRUCKD11", "Truck Tonnage"), ("TSIFRGHT", "Freight Activity")]:
    measure(f"Caption {label}", f"""
VAR LatestDate = CALCULATE ( MAX ( monthly_history[date] ), monthly_history[series] = "{sid}" )
RETURN
    FORMAT ( [{label} YoY %], "+0.0%;-0.0%;0.0%" ) & " year on year · "
        & FORMAT ( LatestDate, "mmm yyyy" )""", None, "Captions")
measure("Pipeline Status Line", """
[Refresh Status] & "  ·  refreshed " & FORMAT ( [Last Refreshed (UTC)], "d mmm, hh:nn" ) & " UTC\"""",
        None, "Refresh")

measure("Source Last Download", "MAX ( refresh_log[fetched_at] )", "d mmm yyyy hh:nn", "Refresh")
measure("Source Rows", """
VAR LatestRun = MAX ( refresh_log[fetched_at] )
RETURN CALCULATE ( MAX ( refresh_log[rows] ), refresh_log[fetched_at] = LatestRun )""", "#,0", "Refresh")
measure("Source Data Through", "MAX ( refresh_log[latest_date] )", "d mmm yyyy", "Refresh")

# Page 2 tables, pivoted so each fits without scrolling: one row per model, one row per month
for sid, label in [("diesel", "Diesel"), ("TRUCKD11", "Tonnage"), ("TSIFRGHT", "Freight")]:
    measure(f"Error {label}", f"""
VAR Mine = CALCULATE ( AVERAGE ( model_scores[mape] ), model_scores[series] = "{sid}" )
VAR Best = CALCULATE ( MIN ( model_scores[mape] ), ALL ( model_scores ), model_scores[series] = "{sid}" )
RETURN
    IF ( ISBLANK ( Mine ), BLANK (),
        FORMAT ( Mine / 100, "0.0%" ) & IF ( Mine = Best, "  ✓", "" ) )""", None, "Models",
            "Backtest error of this model for one series; the lowest one is marked as in use.")
    dollars = sid == "diesel"
    num = "$0.00" if dollars else "0.0"
    measure(f"Table {label} Forecast", f"""
VAR Fc = CALCULATE ( SUM ( forecast[forecast] ), forecast[series] = "{sid}" )
RETURN IF ( ISBLANK ( Fc ), BLANK (), FORMAT ( Fc, "{num}" ) )""", None, "Tables")
    measure(f"Table {label} Range", f"""
VAR Lo = CALCULATE ( SUM ( forecast[low] ), forecast[series] = "{sid}" )
VAR Hi = CALCULATE ( SUM ( forecast[high] ), forecast[series] = "{sid}" )
RETURN IF ( ISBLANK ( Lo ), BLANK (), FORMAT ( Lo, "{num}" ) & "–" & FORMAT ( Hi, "{num}" ) )""", None, "Tables")


def measure_tmdl(name, expr, fmt, folder, desc):
    out = []
    if desc:
        out.append(f"\t/// {desc}")
    expr = expr.strip("\n")
    if "\n" in expr:
        body = "\n".join("\t\t\t" + line for line in expr.split("\n"))
        out.append(f"\tmeasure '{name}' =\n{body}")
    else:
        out.append(f"\tmeasure '{name}' = {expr}")
    if fmt:
        out.append(f"\t\tformatString: {fmt}")
    if folder:
        out.append(f"\t\tdisplayFolder: {folder}")
    return "\n".join(out) + "\n"


write(SM / "definition/tables/_Measures.tmdl",
      "/// Home table for all report measures.\ntable _Measures\n\n"
      + "\n".join(measure_tmdl(*m) for m in MEASURES)
      + """
\tcolumn Value
\t\tdataType: string
\t\tisHidden
\t\tsummarizeBy: none
\t\tisNameInferred
\t\tsourceColumn: [Value]

\tpartition _Measures = calculated
\t\tmode: import
\t\tsource = ROW ( "Value", BLANK () )
""")

rels = [("monthly_history", "date", "Months", "Date"), ("forecast", "date", "Months", "Date"),
        ("monthly_history", "series", "Series", "series"), ("forecast", "series", "Series", "series"),
        ("model_scores", "series", "Series", "series"), ("forecast_archive", "series", "Series", "series")]
write(SM / "definition/relationships.tmdl", "\n".join(
    f"relationship {ft}_{fc}_{tt}\n\tfromColumn: {ft}.{fc}\n\ttoColumn: {tt}.{tc}\n" for ft, fc, tt, tc in rels))

write(SM / "definition/expressions.tmdl", f"""/// PostgreSQL server: the host part of your Neon connection string (ep-....neon.tech).
expression PgHost = "{PG_HOST}" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]

\tannotation PBI_ResultType = Text

/// PostgreSQL database name (Neon's default is neondb).
expression PgDatabase = "neondb" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]

\tannotation PBI_ResultType = Text
""")

all_tables = list(TABLES) + ["Series", "Months", "_Measures"]
write(SM / "definition/model.tmdl", "model Model\n\tculture: en-US\n\tdefaultPowerBIDataSourceVersion: powerBI_V3\n"
      "\tsourceQueryCulture: en-US\n\tdataAccessOptions\n\t\tlegacyRedirects\n\t\treturnErrorValuesAsNull\n\n"
      "annotation __PBI_TimeIntelligenceEnabled = 0\n\n"
      f"annotation PBI_QueryOrder = {json.dumps(['PgHost', 'PgDatabase'] + list(TABLES))}\n\n"
      + "".join(f"ref table {t}\n" for t in all_tables))
write(SM / "definition/database.tmdl", "database\n\tcompatibilityLevel: 1606\n")
wjson(SM / "definition.pbism", {"version": "4.2", "settings": {}})
wjson(SM / ".platform", {
    "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
    "metadata": {"type": "SemanticModel", "displayName": NAME},
    "config": {"version": "2.0", "logicalId": str(uuid.uuid5(uuid.NAMESPACE_URL, f"fmo/{NAME}/model"))}})

# ---------------------------------------------------------------- report
VC = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/visualContainer/2.4.0/schema.json"
INK, INK2, MUTED, BLUE, ORANGE, GRID = "#0B0B0B", "#52514E", "#898781", "#2A78D6", "#EB6834", "#C3C2B7"


def lit(v):
    return {"expr": {"Literal": {"Value": v}}}


def color(hex_):
    return {"solid": {"color": lit(f"'{hex_}'")}}


def mref(name):
    return {"field": {"Measure": {"Expression": {"SourceRef": {"Entity": "_Measures"}}, "Property": name}},
            "queryRef": f"_Measures.{name}", "nativeQueryRef": name}


def cref(table, col, active=False):
    d = {"field": {"Column": {"Expression": {"SourceRef": {"Entity": table}}, "Property": col}},
         "queryRef": f"{table}.{col}", "nativeQueryRef": col}
    if active:
        d["active"] = True
    return d


def container(title=None, background=True):
    obj = {"title": [{"properties": {"show": lit("true" if title else "false"),
                                     **({"text": lit(f"'{title}'"), "fontColor": color(INK2),
                                         "fontSize": lit("10D")} if title else {})}}],
           "background": [{"properties": {"show": lit("true" if background else "false"),
                                          **({"color": color("#FFFFFF")} if background else {})}}],
           "border": [{"properties": {"show": lit("true" if background else "false"),
                                      **({"color": color("#E1E0D9")} if background else {})}}],
           "dropShadow": [{"properties": {"show": lit("false")}}]}
    return obj


PAGES = {}  # page name -> list of visuals
CURRENT = [None]
Z = [1000]


def page(name):
    CURRENT[0] = name
    PAGES.setdefault(name, [])


def visual(name, x, y, w, h, body, title=None, background=True):
    Z[0] += 1000
    PAGES[CURRENT[0]].append({"$schema": VC, "name": name,
                              "position": {"x": x, "y": y, "z": Z[0], "width": w, "height": h, "tabOrder": Z[0]},
                              "visual": {**body, "visualContainerObjects": container(title, background),
                                         "drillFilterOtherVisuals": True}})


def textbox(name, x, y, w, h, paragraphs):
    """paragraphs: (text, size, colour, bold) or a list of such runs for one paragraph."""
    paras = []
    for para in paragraphs:
        runs = para if isinstance(para, list) else [para]
        paras.append({"textRuns": [{"value": text, "textStyle": {
            "fontFamily": "Segoe UI", "fontSize": size, "color": col, **({"fontWeight": "bold"} if bold else {})}}
            for text, size, col, bold in runs]})
    visual(name, x, y, w, h, {"visualType": "textbox", "objects": {"general": [{"properties": {"paragraphs": paras}}]}},
           background=False)


def card(name, x, y, w, h, measure_name, title=None, size="24D", bold=True, background=True, colour=INK):
    visual(name, x, y, w, h, {"visualType": "card",
                              "query": {"queryState": {"Values": {"projections": [mref(measure_name)]}}},
                              "objects": {"labels": [{"properties": {"fontSize": lit(size), "color": color(colour)}}],
                                          "categoryLabels": [{"properties": {"show": lit("false")}}]}},
           title=title, background=background)


def caption(name, x, y, w, h, measure_name):
    """A small line of text under a headline card (a card with no border)."""
    card(name, x, y, w, h, measure_name, size="10D", bold=False, background=False, colour=INK2)


def line_chart(name, x, y, w, h, title, label):
    names = {f"{label} Actual": "Actual", f"{label} Forecast": "Forecast",
             f"{label} Low": "Range low (10th pct)", f"{label} High": "Range high (90th pct)"}
    colors = {f"{label} Actual": BLUE, f"{label} Forecast": ORANGE,
              f"{label} Low": "#F4C2AC", f"{label} High": "#F4C2AC"}
    projections = []
    for m, shown in names.items():
        proj = mref(m)
        proj["displayName"] = shown
        projections.append(proj)
    objects = {
        "dataPoint": [{"properties": {"fill": color(c)}, "selector": {"metadata": f"_Measures.{m}"}}
                      for m, c in colors.items()],
        "lineStyles": [{"properties": {"strokeWidth": lit("2D")}}],
        "legend": [{"properties": {"show": lit("true"), "position": lit("'TopCenter'"), "fontSize": lit("9D")}}],
        "categoryAxis": [{"properties": {"showAxisTitle": lit("false"), "gridlineShow": lit("false"),
                                         "fontSize": lit("9D")}}],
        "valueAxis": [{"properties": {"showAxisTitle": lit("false"), "gridlineColor": color("#E1E0D9"),
                                      "fontSize": lit("9D")}}],
    }
    visual(name, x, y, w, h, {"visualType": "lineChart", "query": {"queryState": {
        "Category": {"projections": [cref("Months", "Date", active=True)]},
        "Y": {"projections": projections}}}, "objects": objects}, title=title)


def table_visual(name, x, y, w, h, title, projections, sort=None):
    query = {"queryState": {"Values": {"projections": projections}}}
    if sort:
        table, col, direction = sort
        query["sortDefinition"] = {"sort": [{"field": {"Column": {"Expression": {"SourceRef": {"Entity": table}},
                                                                  "Property": col}},
                                             "direction": direction}]}
    visual(name, x, y, w, h, {"visualType": "tableEx", "query": query,
                              "objects": {"grid": [{"properties": {"gridHorizontalColor": color("#E1E0D9"),
                                                                   "rowPadding": lit("6D"), "textSize": lit("10D")}}],
                                          "columnHeaders": [{"properties": {"fontColor": color(INK2),
                                                                            "fontSize": lit("10D")}}],
                                          "values": [{"properties": {"fontSize": lit("10D")}}],
                                          "total": [{"properties": {"totals": lit("false")}}]}},
           title=title)


def renamed(proj, shown):
    proj["displayName"] = shown
    return proj


# ---------------- Page 1: Outlook
page("outlook")
textbox("title", 24, 12, 820, 70, [
    ("Freight Market Outlook", "20pt", INK, True),
    ("U.S. diesel prices and freight demand, with a six-month forecast. Refreshed every Tuesday.", "10pt", INK2, False)])
card("status", 856, 22, 400, 52, "Pipeline Status Line", size="10D", bold=False, colour=INK)

TILE_W, GAP, X0 = 232, 16, 24
tiles = [("Diesel Latest Week", "Diesel price, latest week ($/gal)", "Caption Diesel Latest"),
         ("Diesel Next Month Forecast", "Diesel forecast, next month", "Caption Diesel Forecast"),
         ("SIJ Fuel Cost per Mile", "SIJ fuel cost per mile", "Caption SIJ"),
         ("Truck Tonnage Latest", "Truck tonnage index", "Caption Truck Tonnage"),
         ("Freight Activity Latest", "Freight activity index", "Caption Freight Activity")]
for i, (m, t, cap) in enumerate(tiles):
    x = X0 + i * (TILE_W + GAP)
    card(f"kpi{i}", x, 94, TILE_W, 100, m, t, size="26D")
    caption(f"kpi{i}_caption", x, 196, TILE_W, 40, cap)

line_chart("chartDiesel", 24, 248, 616, 432, "U.S. diesel price, $ per gallon (monthly average)", "Diesel")
line_chart("chartTonnage", 656, 248, 600, 208, "Truck tonnage index (ATA, 2015 = 100)", "Tonnage")
line_chart("chartFreight", 656, 472, 600, 208, "Freight activity index (BTS TSI, 2000 = 100)", "Freight")
textbox("footnote", 24, 686, 1232, 28, [(
    "Sources: U.S. Energy Information Administration (EIA) and Federal Reserve Economic Data (FRED). "
    "Model accuracy, refresh details and a reading guide are on the Models & Refresh page.", "9pt", MUTED, False)])

# ---------------- Page 2: Models & Refresh
page("models")
textbox("title2", 24, 12, 900, 70, [
    ("Models & Refresh", "20pt", INK, True),
    ("How accurate each forecasting model has been, the forecast values, and the health of the weekly pipeline.",
     "10pt", INK2, False)])

table_visual("scores", 24, 94, 600, 210,
             "Forecast accuracy: average % error in a 36-month backtest (✓ = model in use)",
             [renamed(cref("model_scores", "Model name"), "Model"), renamed(mref("Error Diesel"), "Diesel price"),
              renamed(mref("Error Tonnage"), "Truck tonnage"), renamed(mref("Error Freight"), "Freight activity")])
table_visual("forecastTable", 24, 320, 600, 360, "Forecast by month, with the 80% range (diesel in $ per gallon)",
             [renamed(cref("Months", "Date"), "Month"),
              renamed(mref("Table Diesel Forecast"), "Diesel"), renamed(mref("Table Diesel Range"), "Range"),
              renamed(mref("Table Tonnage Forecast"), "Tonnage"), renamed(mref("Table Tonnage Range"), "Range "),
              renamed(mref("Table Freight Forecast"), "Freight"), renamed(mref("Table Freight Range"), "Range  ")])

textbox("refreshTitle", 648, 88, 608, 30, [("Pipeline refresh", "13pt", INK, True)])
refresh = [("Refresh Status", "Status"), ("Last Refreshed (UTC)", "Last refreshed (UTC)"),
           ("Next Scheduled Refresh (UTC)", "Next scheduled run (UTC)"),
           ("Diesel Data Through", "EIA diesel data through"), ("Freight Data Through", "FRED freight data through"),
           ("Last Database Load (UTC)", "Last database load (UTC)")]
for i, (m, t) in enumerate(refresh):
    col, row = i % 3, i // 3
    card(f"refresh{i}", 648 + col * 208, 122 + row * 84, 192, 76, m, t, size="12D")

table_visual("runs", 648, 296, 608, 170, "Latest download from each source (UTC)",
             [renamed(cref("refresh_log", "Source"), "Source"), renamed(mref("Source Last Download"), "Downloaded"),
              renamed(mref("Source Rows"), "Rows"), renamed(mref("Source Data Through"), "Data through")])

N = "9pt"
textbox("guide", 648, 478, 608, 236, [
    ("How to read this report", "12pt", INK, True),
    [("Actual (blue): ", N, INK, True), ("the published monthly average for each series.", N, INK2, False)],
    [("Forecast (orange): ", N, INK, True),
     ("a six-month projection from the model with the lowest error in a 36-month rolling backtest; "
      "each model is re-tested every week.", N, INK2, False)],
    [("Range (light orange): ", N, INK, True),
     ("the 10th to 90th percentile of that model's own past forecast errors. Eight in ten past forecasts "
      "fell inside a range this wide.", N, INK2, False)],
    [("Publication lag: ", N, INK, True),
     ("FRED freight indices are released about three months after the month they describe, so the first "
      "forecast months may already have passed.", N, INK2, False)],
    [("SIJ Logistics & Analytics ", N, INK, True),
     ("is a fictional company used for illustration. Fuel cost per mile = diesel price ÷ 6.45 MPG.", N, INK2, False)],
    [("Data flow: ", N, INK, True),
     ("EIA and FRED APIs → Python pipeline on GitHub Actions (Tuesdays, 14:00 UTC) → PostgreSQL (Neon) "
      "→ this report.", N, INK2, False)]])

PAGE_NAMES = {"outlook": "Outlook", "models": "Models & Refresh"}
for name, visuals in PAGES.items():
    pdir = RP / "definition/pages" / name
    wjson(pdir / "page.json", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/page/2.1.0/schema.json",
        "name": name, "displayName": PAGE_NAMES[name], "displayOption": "FitToPage", "height": 720, "width": 1280,
        "objects": {"background": [{"properties": {"color": color("#F9F9F7"), "transparency": lit("0D")}}]}})
    keep = {v["name"] for v in visuals}
    vdir = pdir / "visuals"
    if vdir.exists():  # drop visuals that no longer exist on this page
        for old in vdir.iterdir():
            if old.name not in keep:
                for f in old.glob("*"):
                    f.unlink()
                try:
                    old.rmdir()
                except PermissionError:  # OneDrive can hold folders; left empty, removed later
                    print("could not remove", old)
    for v in visuals:
        wjson(vdir / v["name"] / "visual.json", v)
wjson(RP / "definition/pages/pages.json", {
    "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/pagesMetadata/1.1.0/schema.json",
    "pageOrder": list(PAGES), "activePageName": "outlook"})
wjson(RP / "definition/version.json", {
    "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/versionMetadata/1.0.0/schema.json",
    "version": "2.0.0"})

VERSIONS = {"visual": "2.11.0", "report": "3.4.0", "page": "2.3.1"}
wjson(RP / "definition/report.json", {
    "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/report/3.3.0/schema.json",
    "themeCollection": {
        "baseTheme": {"name": BASE_THEME, "reportVersionAtImport": VERSIONS, "type": "SharedResources"},
        "customTheme": {"name": "FMO_Theme.json", "reportVersionAtImport": VERSIONS, "type": "RegisteredResources"}},
    "objects": {"outspacePane": [{"properties": {"expanded": lit("false")}}]},
    "resourcePackages": [
        {"name": "SharedResources", "type": "SharedResources",
         "items": [{"name": BASE_THEME, "path": f"BaseThemes/{BASE_THEME}.json", "type": "BaseTheme"}]},
        {"name": "RegisteredResources", "type": "RegisteredResources",
         "items": [{"name": "FMO_Theme.json", "path": "FMO_Theme.json", "type": "CustomTheme"}]}],
    "settings": {"useStylableVisualContainerHeader": True, "exportDataMode": "AllowSummarized",
                 "defaultDrillFilterOtherVisuals": True, "allowChangeFilterTypes": True,
                 "useEnhancedTooltips": True, "useDefaultAggregateDisplayName": True}})
wjson(RP / "StaticResources/RegisteredResources/FMO_Theme.json", {
    "name": "Freight Market Outlook",
    "dataColors": [BLUE, ORANGE, "#1BAF7A", "#EDA100", "#E87BA4", "#008300", "#6250D6", "#E34948"],
    "background": "#FFFFFF", "foreground": INK, "tableAccent": BLUE,
    "textClasses": {"label": {"fontFace": "Segoe UI", "color": INK2},
                    "title": {"fontFace": "Segoe UI Semibold", "color": INK2}}})
wjson(RP / "definition.pbir", {"version": "4.0", "datasetReference": {"byPath": {"path": f"../{NAME}.SemanticModel"}}})
wjson(RP / ".platform", {
    "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
    "metadata": {"type": "Report", "displayName": NAME},
    "config": {"version": "2.0", "logicalId": str(uuid.uuid5(uuid.NAMESPACE_URL, f"fmo/{NAME}/report"))}})
wjson(OUT / f"{NAME}.pbip", {"version": "1.0", "artifacts": [{"report": {"path": f"{NAME}.Report"}}],
                             "settings": {"enableAutoRecovery": True}})
write(OUT / ".gitignore", "**/.pbi/localSettings.json\n**/.pbi/cache.abf\n*.pbix\n")
print("wrote", sum(1 for _ in OUT.rglob("*") if _.is_file()), "files;", len(MEASURES), "measures;",
      sum(len(v) for v in PAGES.values()), "visuals on", len(PAGES), "pages")
