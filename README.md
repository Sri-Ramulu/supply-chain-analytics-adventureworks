# Microsoft AdventureWorks · Production Planning

**SCOR P4 Plan Transform** · *Which parts must we make or buy, how many and by what date, to build every bike on time?*

Project ③ of three connected supply chain projects: ① Walmart M5 (forecast and range) → ② PwC Bibitor (stock rule) → ③ AdventureWorks (dated make and buy plan).

## Seven stages, seven files

| Stage | File | Tool | Status |
|---|---|---|---|
| 1 · Foundational | `notebooks/03_foundation.ipynb` · Catalog + First Look, `notebooks/04_descriptive.ipynb` · Descriptive, and section 1 of `notebooks/05_diagnostic.ipynb` · Prepare | Notebook (SQL on DuckDB) | ✅ Built |
| 2 · Descriptive | Section 2 of `notebooks/05_diagnostic.ipynb` · North Star + Scorecard, and `dashboards/06_scorecard.xlsx` · Dashboard 1 · Scorecard | Notebook (SQL on DuckDB) · Excel | ✅ Built |
| 3 · Diagnostic | Section 3 of `notebooks/05_diagnostic.ipynb` · Drivers + Root Cause, and `dashboards/07_issue_tree.pbip` · Dashboard 2 · Issue Tree | Notebook (SQL on DuckDB) · Power BI (PBIP project) | ✅ Built |
| 4 · Predictive | `notebooks/08_predictive.ipynb` · Prediction | Notebook (SQL + LightGBM) | ✅ Built |
| 5 · Prescriptive | `notebooks/09_prescriptive.ipynb` · Decision | Notebook (SQL) | ✅ Built |
| 6 · Cognitive | `dashboards/10_closed_loop.twb` · Dashboard 3 · Closed Loop | Tableau (4 extracts) | ✅ Built |
| 7 · Fully Mature | `reports/11_poster.pdf` · Poster | PDF, 24 × 36 in | ✅ Built |

## Stage 1 in one look

| | |
|---|---|
| Design | Data warehouse · snowflake schema |
| Stack | Oracle Autonomous Database on OCI keeps the 14 source tables with Microsoft's keys → the notebooks bring them and build every layer in DuckDB → Snowflake keeps every layer and counts it back (`platform/README.md`) |
| Layers | Extract → Staging (the 14 files as delivered) · Transform (14 typed tables) · Load → Presentation (the snowflake model and 6 KPI tables) |
| Source | 14 of Microsoft's 71 AdventureWorks tables · 310,232 rows · MIT license |
| Model | 6 dimensions · 5 facts · 2 bridges (a 4-level bill of materials and vendor terms) · 13 of 13 tests pass · totals reconcile to the cent |
| Catalog | `data/exports/03_foundation/`: data needs, architecture, source files and columns, install-script columns and keys, collection log, column selection, PII tags, rule checks, model tests, registry |
| Gaps found | 200 parts with no cost · 72 finished goods with no stock record · 7 purchase lines due before their order date · no receipt dates · no pack sizes for parts sold by the carton, case, can or pack |

## Stage 2 in one look

| | |
|---|---|
| North Star | Work orders finished on time: 66.4% in the last 12 complete months, 69.7% in the 12 before |
| Scorecard | Financial · Customer · Process · Growth, two KPIs each; every figure is a formula over Notebook 05's export |
| Situation | 100% of customer orders ship on time and finished stock covers 153 days, while only 66% of work orders finish on time |
| Source | `data/exports/06_scorecard/` (monthly.csv, stock.csv), written by Notebook 05 |
| Checks | 7 of 7 control totals tie to Notebook 05 (Guide sheet) · April 2025 is the last complete month, so the scorecard stops there |

## Stage 3 in one look

| | |
|---|---|
| Issue tree | On-time rate −3.30 pts = mix effect −3.93 + rate effect +0.63, split again by product group (midpoint method; rows and columns both add up) |
| Insight | The plant did not slow down: work orders with production steps grew from 56.1% to 63.0% of all work orders, and only those ever finish late |
| Root cause | Every work order is allowed 11 days; with production steps it never takes fewer (15.6 on average), without steps it always takes 10 |
| Question for Stage 4 | How many days will each work order really take, and which ones will finish late? |
| Source | `data/exports/07_issue_tree/` (work_orders.csv, bridge.csv, days_taken.csv), written by Notebook 05; the data sits inside the report |
| Checks | 5 of 5 figures equal Dashboard 1 (Guide page) · files pass Microsoft's report schemas and model reader · opened and refreshed in Power BI Desktop on 5 December 2026 |

## Stage 4 in one look

| | |
|---|---|
| Question | How many days will each work order really take, and which ones will finish late? |
| Finding | In Microsoft's sample every order started on the same day takes the same days (a fixed rhythm), so the start date is left out of the inputs |
| Model | A table of days taken by route and size beats gradient boosting: Brier score −55.2% against the 11-day plan (boosting −52.5%), AUC 0.8096 |
| Check | 11,515.6 late orders predicted against 11,405 in the test year (+1.0%); 1,563.8 against 1,473 in the live weeks |
| Value at risk | $6,887,294 of the $10,533,964 planned value due in the live weeks |
| Source | `data/exports/08_predictive/` (weekly.csv, model_scores.csv, days_by_segment.csv) |

## Stage 5 in one look

| | |
|---|---|
| Decision | Allow each work order the 85th percentile of its route and size (P85) instead of 11 days for every order |
| Test year | 91.86% on time at 18.04 days on average, against 66.44% at 11 days |
| Live weeks | On time 68.3% → 95.1%: 228 late orders instead of 1,473; value finished late $235,941 instead of $6,796,029 |
| Cost of starting earlier | Work starts 7.4 days earlier on average: $33,069 over the live weeks at a 20% holding cost, $27 for each of the 1,245 late orders avoided ($13 at 10%, $53 at 40%) |
| Capacity | No new overloaded day: Final Assembly stays at 38 of 43 days over, Subassembly falls from 32 to 21; Final Assembly's busiest day rises from 312.0 to 444.0 hours |
| Leveling | 64 work orders start 1 to 2 more days earlier, so no work center has a day busier than its busiest day today (Final Assembly 272.0 hours); $1,847 more holding at 20%, on time stays at 95.1% |
| Timing | 1,151 work orders for made parts would finish after the order that uses them starts; backward-scheduling through the bill of materials starts 1,177 earlier (components 18.8 days on average, sub-assemblies 20.5, up to 43), for $36,731 more holding. With the allowance and leveling, earlier starts cost $71,647: $57.55 for each of the same 1,245 late orders avoided ($26.56 for the allowance alone). No work center gets busier than today |
| Plan | 4,650 work orders to make (235,668 units). The bills need 83 bought parts: stock on hand covers 12, and the other 71 get 473 purchase lines, each with a date. Priced-parts total $3,062,810 (53 of 83 parts, sold by the each, dozen or gallon); the busiest week is $589,842, 1.5% of a year's purchase spend ($39,121,865). The 18 parts sold by the carton, case, can or pack need pack sizes the sample does not record before they can be priced |
| Bill of materials | 7 of 7 checks pass: all 83 bought parts are planned (2,081,305 bill units) and covered in all 628 part-weeks; all 111 made parts have work orders of their own, making 230,775 units for the 229,070 the bills need, and are ready on all 5,248 part-days (each made part on each day a parent starts or one of its own orders finishes) |
| Source | `data/exports/09_prescriptive/` (allowance, allowance curve, before and after, work center load, make and buy plans) |

## Stage 6 in one look

| | |
|---|---|
| North Star | Work orders on time: 66.4% → 91.9% over the test year and 68.3% → 95.1% in the live weeks, with the P85 allowance |
| Prediction against outcome | Late work orders by week due, predicted against actual: +1.0% over the test year, +6.2% in the live weeks |
| Action against outcome | On time in the live weeks: Bikes 48.6% → 92.2%, Components 69.5% → 95.3%, Sub-assemblies 85.9% → 97.6% |
| Model drift | Weekly gap between predicted and actual late orders, test year against the live weeks |
| Checks | Opened in Tableau Public 2026.3 on 5 December 2026: all four tiles draw from the extracts |
| Source | `data/exports/10_closed_loop/` (four Tableau extracts, each with a CSV twin), written by Notebook 09 |

## Stage 7 in one look

| | |
|---|---|
| The answer | Allow each work order the days its route and size really take: on-time work orders rise from 68.3% to 95.1%, and every part gets a make-or-buy date. |
| Story | Answer first, then Situation · Complication · Question, then the three key lines: predict, decide, close the loop |
| Maturity | Level 6 of 7: every stage is built and the loop runs on history. Next: release real work orders with the allowance table, and refit it every month as orders finish. |
| Source | Every figure comes from the notebooks' exports in `data/exports/` |

## How to run

1. Once per computer, connect it to Oracle and Snowflake: the five steps in `platform/README.md`.
2. Open `notebooks/03_foundation.ipynb` and run all cells. It brings the 14 tables from Oracle (a file already intact in `data/raw/` is kept), catalogs them and puts the staging layer and the catalog back into Snowflake, which counts them back.
3. Open `notebooks/04_descriptive.ipynb` and run all cells: it runs the rule checks and puts the catalog back. Then open `notebooks/05_diagnostic.ipynb` and run all cells: it builds the model in `data/warehouse/adventureworks.duckdb` in seconds, writes the KPI tables and the files in `data/exports/06_scorecard/` and `07_issue_tree/`, and puts the transform and presentation layers and the catalog back into Snowflake.
4. Open `dashboards/06_scorecard.xlsx` in Excel. To refresh it after a new notebook run, follow the four steps on its Guide sheet.
5. Open `dashboards/07_issue_tree.pbip` in Power BI Desktop (Windows) and click Refresh (if the first refresh reports an error, click it once more). Keep the `.pbip` file next to its two `07_issue_tree.*` folders in `dashboards/`.
6. Open `notebooks/08_predictive.ipynb` and run all cells after Notebook 05. It fetches `presentation` from Snowflake when the local warehouse lacks it, adds the schema `forecast`, puts it back into Snowflake and writes `data/exports/08_predictive/`.
7. Open `notebooks/09_prescriptive.ipynb` and run all cells after Notebook 08. It puts its four `forecast` tables back into Snowflake and writes `data/exports/09_prescriptive/`.
8. Open `dashboards/10_closed_loop.twb` in Tableau Public or Tableau Desktop. It reads the four extracts Notebook 09 writes to `data/exports/10_closed_loop/` by their full path on this Mac; if the folder moves, point Tableau to the new place when it asks.
