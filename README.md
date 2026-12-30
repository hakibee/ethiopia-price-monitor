# Ethiopian Market Price Monitor

**CS2030 Database Systems - Term Project, Fall 2026 - Shaggar Institute of Technology**
**Section B, Group 2**

PostgreSQL 16 database + Python 3 (psycopg 3) command-line application that supports a
food-security analyst team preparing monthly Ethiopian market price reports, with a
review workflow for observations that need checking.

| Group assignment | Value |
|---|---|
| Commodity (series) | Onions, unit 1 KG, Retail, ETB (`commodity_id` 173) |
| Markets | Asayta (1831) and Shahigubi (9129), Afar region |
| Months / price flag | 2025-01 .. 2025-12, `priceflag = actual` (excludes `actual,aggregate`) |
| Group rule | Rank the two markets by the number of months with a qualifying price; equal counts share the same rank — implemented in the **Coverage** report with `RANK()` |
| Review threshold | month-over-month change of +/- 10% or more |

## Repository layout

```
sql/01_schema.sql              tables, keys, CHECKs, partial unique index, queue index
sql/02_roles.sql               least-privilege grants for the three application roles
sql/03_views_triggers.sql      reporting view, materialized summary, audit trigger
sql/reports/01..04(+04b).sql   the four reports (documented, parameterized)
app/setup_db.py                creates monitor_db + roles from an empty instance
app/importer.py                repeatable, validating, idempotent snapshot import
app/reports.py                 report + workflow functions (bound parameters only)
app/cli.py                     analyst / reviewer command-line sessions
app/seed_cases.py              opens the assignment-required "evidence for a case"
tests/run_all_tests.py         verification suite, writes evidence to docs/verification/
docs/report.pdf / .docx        the project report (same content, two formats)
docs/er_diagram.png (+ .html) ER diagram with one-to-many cardinality labels (open the
                               .html in a browser to edit, print it to PNG to regenerate)
docs/verification/*.log        evidence logs T01-T12 + import reports
data/                          course snapshot (unmodified WFP course copies)
```

## Quick start (empty database -> working monitor)

Prerequisites: PostgreSQL 16 reachable locally, Python 3.10+, `pip install -r requirements.txt`.

```bash
export PGHOST=localhost PGPORT=5432 PGUSER=postgres   # or your superuser/credentials
export MONITOR_DB=monitor_db

python -m app.setup_db --reset        # create roles, database, schema, views, triggers
python -m app.importer --verify-checksums   # load snapshot; refreshes mv_monthly_summary
python -m app.seed_cases              # required evidence case + queue demo case
python -m tests.run_all_tests         # 74 checks, evidence -> docs/verification/
python -m app.cli                     # analyst and reviewer sessions
```

`python -m app.cli` menus: analysts run the four reports, drill down to the source
observations behind any result and see case status/decisions; reviewers work the queue
(high priority first, oldest first within a priority), file cases and resolve them with
**Keep / Follow up / Insufficient evidence**. Production deployments assign passwords via
`ALTER ROLE ... PASSWORD` (kept outside the repository).

## The four reports and where the SQL features live

| Report | Required technique | Group rule / threshold |
|---|---|---|
| Price history | recursive CTE (all 12 months incl. missing) | - |
| Market comparison | set operation `EXCEPT` for excluded months | - |
| Changes to review | window function `LAG` + consecutive-month adjacency test | +/-10% threshold |
| Coverage | `LEFT JOIN` so zero-coverage markets appear; per-flag counts when >1 flag | **group rule: `RANK()`, ties share rank** |

Across the reports: joins, aggregation, subquery, window function, recursive query, set
operation, view, materialized view (refreshed after each import), relational algebra for
market comparison. Result on the assigned data: **April 2025 missing at both markets;
coverage 11 = 11 -> rank 1, rank 1 (tie)**; edge case T06 shows a 3/3/2 tie -> ranks 1, 1, 3.

## Verification evidence (docs/verification/)

| Log | Proves (grading criterion) |
|---|---|
| import_report*.txt, T01, T03, T04 | repeatable import, validation, provenance; idempotent re-import preserves review history |
| T05 | missing optional fields stored as NULL (market 3060 Bichena) |
| T06 | group-rule edge case: tie shares rank 1; test rows distinguishable |
| T02, T07, T08 | one-open-case rule, queue order, atomic resolution + trigger audit, concurrency (1 commit, 1 audit), rollback |
| T09 | analyst/reviewer/importer privilege matrix (real logins) |
| T10 | EXPLAIN ANALYZE before/after index; identical results; join method identified |
| T11 | pg_dump -> pg_restore verified (row counts, review history, audit trail) |
| T12 | scripted CLI workflow demo (analyst + reviewer) |

## Member contributions

| Member | Database contribution | Test evidence |
|---|---|---|
| Beemnet Yitayh Endalew | Schema design, ER diagram, constraints (`sql/01_schema.sql`) | T01 counts, T05 NULLs |
| Bereket Legesse Haile | Importer, provenance, materialized view (`app/importer.py`) | T03 idempotency, T04 rejections |
| Meron Wordwosen Kebede | Price-history & market-comparison reports, relational algebra (`sql/reports/01`, `sql/reports/02`) | T12 CLI workflow demo |
| Ramadan Genemo Ararso | Changes-to-review & coverage reports, group rule (`sql/reports/03`, `sql/reports/04`) | T06 edge-case tie, T10 plan comparison |
| Tamiralesh Eshetu | Views, triggers, audit trail, review workflow (`sql/03_views_triggers.sql`) | T02 workflow, T07 concurrency, T08 rollback |
| Eyosiyas Belete Demozie | Roles & access control, CLI application (`sql/02_roles.sql`, `app/cli.py`) | T09 access control, T11 restore |

## Data credit (required license)

World Food Programme (WFP) Price Database via the Humanitarian Data Exchange (HDX),
<https://data.humdata.org/dataset/wfp-food-prices-for-ethiopia>, license
Creative Commons Attribution 3.0 IGO (CC BY 3.0 IGO). Course copies are unmodified
files retrieved on 2026-11-28; checksums verified by the importer against `Data_Source.txt`:

- `wfp_food_prices_eth.csv` SHA-256 `22df31f0f8feeb960baff7aa8addb97c349fe20568f997e12ae660780ae4fc5f`
- `wfp_markets_eth.csv` SHA-256 `29fa06eb154939881f9e84990fbad54b15bebd75b55b36c62bcb68393e39880e`
