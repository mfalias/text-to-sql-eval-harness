# Corpus: what we use, and what a reported number means

Two BIRD corpora are fetched. **They are not interchangeable, and no accuracy
figure produced by this harness is ever reported without naming which one it
came from.**

## The two suites

| | **Full dev** | **Mini-Dev** |
|---|---|---|
| Role | **Primary / headline suite** | **Parity fixture only** |
| Size | 1,534 question–SQL pairs | 500 SELECT-only pairs (11 databases) |
| Source | `dev.zip` from bird-bench.github.io | `birdsql/bird_mini_dev` (HF) / `bird-bench/mini_dev` (GitHub) |
| Used for | Any number quoted anywhere | Checking this harness against `evaluation.py` |
| Suite ID | `full` (and `smoke` / `iter` / `holdout` drawn from it) | `mini-dev` |

**Why full dev is primary.** Comparability with published leaderboard numbers
is a core reason for choosing BIRD at all. Full dev plays the role an external
reference number should: it says whether the pipeline is broadly right,
independently of anything this repo self-reports.

**Why Mini-Dev is only a fixture.** It is an *official* 500-item subset, which
is the whole point — a self-drawn sample proves nothing about a scorer's edge
cases, because the same code chose the tasks and scored them. Mini-Dev lets the
parity check against `evaluation.py` run cheaply and repeatedly without a full
run each time.

## Rules that keep the two apart

1. Every run record carries `suite_id` and the manifest hash. **No reported
   number is suite-ambiguous.**
2. `mini-dev` is never merged into `full`, and never folded into an accuracy
   claim without the label attached.
3. Mini-Dev ships **SQLite, MySQL and PostgreSQL variants with different gold
   SQL**. Use the **SQLite** variant only (`mini_dev_sqlite.json` +
   `mini_dev_sqlite_gold.sql`) and record which one. Scoring against another
   variant's gold is precisely the class of silent error the parity work exists
   to catch.
4. Mini-Dev **v2 adds 270 CRUD (INSERT/UPDATE/DELETE) instances**, for 780
   total. This harness is **SELECT-only and opens databases read-only**, so the
   CRUD instances are **out of scope** and are excluded at load time by an
   explicit filter — not by assuming the file contains only SELECTs. The
   `mini-dev` suite is the **500 SELECT-only** instances.

## Comparing against a published number

**Check what the paper actually ran before claiming a comparison.** Results get
reported as "BIRD dev accuracy" when the underlying run was any of:

- full dev (1,534)
- **a ~10% per-database sample** — common, and it changes the number materially
- Mini-Dev (500)
- an older dev release, or a repaired/cleaned gold set (see below)

Confirm the other side's **suite, split, sampling and release** before putting a
comparison in the README or on a CV. A number that is close is not the same as
a comparison that is earned.

## Release identity — what we actually downloaded

Fetched **2026-07-23** from `https://bird-bench.oss-cn-beijing.aliyuncs.com/dev.zip`.

**The archive unpacks to a directory named `dev_20240627`** — the 27 June 2024
dev release. Recorded because it is *not* the newest split BIRD describes: the
project site references a further-cleaned `bird-sql-dev-1106` that the
leaderboard asks submitters to mark separately, and the canonical `dev.zip` URL
does **not** serve it. Two consequences:

1. **Our number is a `dev_20240627` number.** Any comparison against a result
   produced on a different release is not like-for-like, regardless of how the
   other side labels it.
2. If a later re-fetch of the same URL yields different bytes, the checksum
   mismatch is the signal that upstream re-cut the split. That is what
   `corpus-manifest/` is for — it is not bookkeeping, it is the tripwire.

Verified contents of `dev_20240627`:

| | |
|---|---|
| `dev.json` | **1,534** records — keys `question_id`, `db_id`, `question`, `evidence`, `SQL`, `difficulty` |
| `dev.sql` | 1,534 gold statements |
| `dev_tables.json` | schema for 11 databases |
| `dev_databases/` | **11** SQLite databases, **1.4 GB** extracted |
| difficulty | simple **925** · moderate **464** · challenging **145** |

Per-database question counts: `card_games` 191, `codebase_community` 186,
`formula_1` 174, `thrombosis_prediction` 163, `student_club` 158,
`toxicology` 145, `european_football_2` 129, `superhero` 129, `financial` 106,
`california_schools` 89, `debit_card_specializing` 64.

The class imbalance matters for suite design: **60% of dev is `simple`**, and
`challenging` is only 145 items across 11 databases. A proportionally stratified
200-task sample carries ~19 challenging items — too few to say anything
per-database about the hard tier. Stratify deliberately and state the per-cell
counts rather than quoting one aggregate number.

`european_football_2` (570 MB) and `codebase_community` (459 MB) are two thirds
of the corpus by size — relevant to per-query timeouts, not to accuracy.

## Licence and attribution

**BIRD is CC BY-SA 4.0** (stated on the Mini-Dev repository). ShareAlike, so
redistribution carries obligations — which this repo avoids entirely by **not
redistributing the corpus**: `data/` is gitignored and the README documents the
fetch instead. Nothing is trained here, so no weights inherit the terms; the
[project-1 lesson](https://github.com/mfalias/unet-segmentation) about licence
terms flowing into trained artefacts does not bite this project.

Record the required citation (the BIRD paper, arXiv:2305.03111) in the README
before the repo goes public.
