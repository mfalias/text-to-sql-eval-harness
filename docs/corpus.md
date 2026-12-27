# Corpus: what we use, and what a reported number means

Two BIRD corpora are fetched. **They are not interchangeable, and no accuracy
figure produced by this harness is ever reported without naming which one it
came from.**

## The two suites

| | **Full dev** | **Mini-Dev** |
|---|---|---|
| Role | **Primary / headline suite** | **Secondary check** |
| Size | 1,534 question–SQL pairs | 500 SELECT-only pairs (11 databases) |
| Source | `dev.zip` from bird-bench.github.io | `minidev.zip` / `bird-bench/mini_dev` (GitHub) |
| Used for | Any number quoted anywhere; **primary `evaluation_ex.py` parity** | Cheaper secondary parity pass; edge-case pressure |
| Suite ID | `full` (and `smoke` / `iter` / `holdout` / `parity` drawn from it) | `mini-dev` |

**Why full dev is primary.** Comparability with published leaderboard numbers
is a core reason for choosing BIRD at all. Full dev plays the role an external
reference number should: it says whether the pipeline is broadly right,
independently of anything this repo self-reports.

## Where the parity check runs, and why

**Primary: a ≥200-task stratified sample of full dev.** Parity has to hold on
the suite the number is quoted from. A scorer that agrees with `evaluation_ex.py`
on some other data has demonstrated nothing about the figure actually being
reported.

**Secondary: Mini-Dev.** Cheap, and *usefully harder* — 20% challenging against
full dev's 9.5% — so it puts more pressure on exactly the places a result-set
comparison breaks: multi-column aggregates, NULL ordering, float tolerance,
duplicate rows.

**Secondary cannot substitute for primary.** Mini-Dev is not a subset view of
full dev; it is different data (see below — different databases for 5 of 11
IDs, different gold for 13 of 500 shared `question_id`s). Passing Mini-Dev and
failing full dev is a live possibility, and full dev is the one that would be
wrong. Run both; gate on full dev.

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
4. Mini-Dev **V2 adds 270 CRUD instances**, for 780 total. This harness is
   SELECT-only and opens databases read-only, so CRUD instances are **out of
   scope**, excluded at load time by an explicit filter — not by assuming the
   file contains only SELECTs. (The `minidev.zip` archive we fetched is **V1,
   500 SELECT-only**, verified: leading verbs are 494 `SELECT` + 6 `WITH`, no
   CRUD. The filter stays anyway — V2 is what the URL will eventually serve.)
5. **Never resolve a database by name across suites.** See below — five of the
   eleven database *files* differ between the two corpora.

## ⚠️ The two corpora are not the same data

Measured on the downloads recorded below, not assumed from documentation.

**(a) Five of eleven databases differ, byte-for-byte, under identical
filenames:** `california_schools`, `european_football_2`, `formula_1`,
`thrombosis_prediction`, `toxicology`. The other six are identical.

This is not a packaging artefact. `toxicology` has the **same schema but
materially less data** in Mini-Dev:

| table | full dev | Mini-Dev |
|---|---|---|
| `atom` | 12,333 | 9,111 |
| `bond` | 12,379 | 9,156 |
| `connected` | 24,758 | 18,312 |

So the *same question* run against the *same-named database* returns a
*different answer* depending on which corpus supplied the file. Mini-Dev's gold
was written against Mini-Dev's databases.

**Consequence for the harness: database identity is bound to the suite.** A
task carries a `(suite_id, db_id)` pair, and the database path is resolved from
both. A single by-name database pool is a silent-wrong-answer bug, not a
convenience.

**(b) 13 of 500 gold statements differ from full dev's gold for the same
`question_id`** (2.6%). A mix of cosmetic whitespace, dialect-portability edits
(`SUBSTR` → `SUBSTRING`), and genuine semantic rewrites. **Score Mini-Dev
predictions against Mini-Dev gold**, never against full dev's.

**(c) `question_id` is not a unique key in Mini-Dev.** 500 records, **498
unique IDs** — `question_id` 137 and 138 each appear twice (duplicate questions
in `financial`). Keying a run by `question_id` silently drops two tasks and
makes the denominator wrong. Key by `(suite_id, row_index)`; treat
`question_id` as a foreign key into full dev, not as an identity.

**(d) Mini-Dev is deliberately much harder than full dev.** It is not a random
sample:

| | simple | moderate | challenging |
|---|---|---|---|
| full dev (1,534) | 925 (60%) | 464 (30%) | 145 (9.5%) |
| Mini-Dev (500) | 148 (30%) | 250 (50%) | 102 (20%) |

Mini-Dev holds **70% of all `challenging` items in dev** (102 of 145). **A
Mini-Dev accuracy figure will read substantially lower than a full-dev figure
for the same system**, purely from mix. Anyone who quotes one as the other is
reporting a wrong number, and the error is large and one-directional. This is
the concrete reason for rule 1.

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

**Mini-Dev** fetched the same day from
`https://bird-bench.oss-cn-beijing.aliyuncs.com/minidev.zip` (763 MB). Unpacks
to `minidev/MINIDEV/` dated **June 2024** — i.e. the URL serves **V1 (500
SELECT-only)**, not the V2 (780, +270 CRUD, +18 databases) announced in the
repository for July 2025. The archive also carries `MINIDEV_mysql/` and
`MINIDEV_postgresql/` variants, which this project does not use.

The `mini_dev` clone, which holds the official scorer, is pinned in
`corpus-manifest/mini_dev.commit` and checked by `scripts/check_mini_dev.sh`.

*Fetch note:* the Aliyun origin dropped the connection at 96% after ~20
minutes. `scripts/fetch_corpus.sh` uses `curl -C - --retry-all-errors` so a
retry resumes rather than restarting; the resumed archive passed `unzip -t`
(all CRCs valid) before being checksummed.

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
redistribution carries obligations. The corpus itself is **not redistributed**:
`data/` is gitignored and the README documents the fetch instead. **The exception
is `fixtures/mock_smoke/`**, which holds BIRD reference SQL, some of it changed.
That folder is CC BY-SA 4.0, not Apache-2.0; see its
[`NOTICE.md`](../fixtures/mock_smoke/NOTICE.md). `corpus-manifest/gold_disputes.json`
and `docs/taxonomy-agreement.md` quote BIRD, and that text stays CC BY-SA 4.0.
Nothing is trained here, so no weights inherit the terms; the
[project-1 lesson](https://github.com/mfalias/unet-segmentation) about licence
terms flowing into trained artefacts does not bite this project.

The required citation is the BIRD paper, arXiv:2305.03111. The README carries it.

> **Corrected 2026-12-23.** This section said the repo avoided redistribution
> entirely. That missed the fixtures and the two files that quote BIRD.
