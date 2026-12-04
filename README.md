# Data Workbench

[![CI](https://github.com/King3000-data/data-workbench/actions/workflows/ci.yml/badge.svg)](https://github.com/King3000-data/data-workbench/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.13-blue)
![Tests](https://img.shields.io/badge/tests-540%2B%20passing-brightgreen)
![Runs locally](https://img.shields.io/badge/data-never%20leaves%20your%20PC-6f42c1)

**A local analytics studio that turns messy spreadsheets into clean tables, plain-English insights and explainable predictions, without any data leaving the computer.**

I built it to replace a pile of one-off Python scripts used for recurring university reporting. It became a general tool: open any CSV or Excel export (school, healthcare, finance, retail, HR, SaaS, logistics), and it cleans, connects, explains, forecasts and reports on it.

![Insights briefing](docs/screenshots/03-insights.webp)

> **This is the public edition.** It contains only made-up sample data. The university-specific reporting workflow that the tool was originally built around, and all institutional data, scripts and file names, have been removed.

## What it does

| | |
| --- | --- |
| **Clean everything** | One click detects what every column holds (names, IDs, emails, phones, dates, money, states, ZIP codes, yes/no, categories) from its *values*, not its header, and standardizes it. Values typed in the wrong column are moved, gaps are filled from a related table, and exact duplicate rows are removed. It's one undoable step, and every change is previewed first. |
| **Insights briefing** | A plain-English briefing: what changed, which groups stand out and by how much, what is still waiting on an outcome, and what to do first. It ignores seasonal swings and changes too small to be more than chance. |
| **Predict** | Who is most at risk of an outcome (churn, readmission, default, not returning), why, and how far to trust it. **Regularized logistic regression written from scratch in NumPy**, with 5-fold cross-validation, AUC, calibration, automatic leakage detection and fairness checks across groups. It also predicts each record's next-period number (spend, score, GPA). |
| **Analyze and forecast** | Any measure by any group or month, with forecasts. Amounts display as money and rates as percentages. |
| **SQL** | Query and join every open table with DuckDB. |
| **Connect tables** | Match two tables by ID, email or name, and see match rates and who is missing. Includes fuzzy name lookup ("SMITH, JANE" ↔ "Jane A Smith"). |
| **Reports** | An Excel workbook with native charts and a PDF with the briefing and model results. |
| **Plugins** | Drop a Python file into the plugins folder and it shows up as a tool, with its own preview and undo. |

Sample data for eight industries is built in. Press **Try sample data** on the home screen.

<table>
  <tr>
    <td><img src="docs/screenshots/01-home.webp" alt="Home screen"></td>
    <td><img src="docs/screenshots/04-predict.webp" alt="Predict"></td>
  </tr>
</table>

## How it's built

```
Browser UI (vanilla JS, no framework)  ──HTTP + per-session token──►  Local server (127.0.0.1 only)
                                                                         │
                       ┌─────────────────────────┬───────────────────────┼─────────────────────┐
                 core/smartclean            core/briefing          core/predict              core/sql
             type detection, fixes      groups, trends, chance   NumPy logistic regression   DuckDB
                       └──────────── pandas DataFrames, versioned workspace with undo ────────┘
```

- **Python 3.11+, pandas, NumPy, DuckDB, openpyxl/XlsxWriter.** No web framework: the server is the standard library's `ThreadingHTTPServer`. Read-only requests run concurrently, and every change is serialized and undoable.
- **The UI is about 4,700 lines of plain JavaScript and CSS**, with no build step and no external requests.
- **Privacy by design:** the server binds to 127.0.0.1, every request needs a per-session token, formulas that reach the network (`WEBSERVICE`, `RTD` and similar) are blocked, and nothing is uploaded.
- **Tested:** 540+ unit and integration tests, including a test that runs every registered tool through the HTTP API against its own schema.

## Try it in your browser

**[Live demo](https://data-workbench-demo.onrender.com)**: the full app, running only on the built-in made-up sample data. Uploads are switched off, every visitor gets a private workspace that is cleared after 30 minutes without use, and nothing is kept. The free host sleeps when nobody is using it, so the first visit can take about a minute to wake up.

To run the same demo yourself: `python -m workbench.demo` (listens on `$PORT`, default 8000). [`render.yaml`](render.yaml) deploys it to Render's free plan.

## Run it

Windows: install Python 3.11+, then double-click **Start Data Workbench.bat**. The first start installs the packages, and later starts open straight away.

Any OS:

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt -r requirements-optional.txt
python -m workbench.studio            # opens http://127.0.0.1:<port>/ in your browser
```

## Tests

```bash
pip install -r requirements-dev.txt -r requirements-optional.txt
python -m unittest discover -s tests
```

## Project layout

```
workbench/core/      data logic: cleaning, matching, insights, analysis, prediction, SQL, reports
workbench/studio/    local HTTP server and the browser UI (web/)
workbench/demo.py    public web demo: one private studio per visitor, sample data only
start.py             launcher: one-time setup, then opens the app
tests/               unittest suite (synthetic data only)
GUIDE.md             full user guide
```

## Author

**Jared King**: [portfolio](https://portfolio-jk-xi.vercel.app) · [LinkedIn](https://www.linkedin.com/in/jarednking/)
