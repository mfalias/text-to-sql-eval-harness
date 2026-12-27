# Parity with BIRD's `evaluation_ex.py`

A scorer that disagrees with the official one is not measuring the benchmark.
This document records what parity was established against, how, and what it
turned up.

## Where parity is checked

**Primary — `parity-full`:** a 220-task stratified sample of **full dev**
(`dev_20240627`). Full dev is the suite the headline number is quoted from, so
parity has to hold *there*. Agreement anywhere else says nothing about the
figure actually being reported.

**Secondary — `parity-mini`:** all 500 Mini-Dev records. Cheaper, and
materially harder (20% challenging against full dev's 9.5%), so it puts more
pressure on the comparison edge cases. It **cannot** substitute for the primary
check: the two corpora ship different databases for 5 of 11 `db_id`s and
different gold for 13 of 500 shared `question_id`s, so agreement there is
agreement about different data.

Manifests are frozen and content-hashed (`suites/parity-*.json`); the loader
refuses a manifest whose hash does not match its contents.

### Why the sample is stratified with a floor, not proportional

Parity is about exercising the metric's decision boundaries, not about
reproducing dev's difficulty mix. Dev is 60% `simple`, and simple queries
exercise the comparison least. The sampler therefore takes **≥4 from every
(db_id × difficulty) cell** and allocates the remainder proportionally — all 33
cells covered, and 52 `challenging` tasks instead of the ~21 proportional
allocation would give.

## How predictions are generated

There is no agent yet, so predictions are **deterministic perturbations of the
gold**. For parity this is *stronger* than model output: model output wanders
the space at random, whereas perturbations sit exactly on the boundaries the
metric is defined by.

| perturbation | probes |
|---|---|
| `identity` | the floor — gold against itself |
| `whitespace` | leading/trailing padding (**not** interior — that rewrites string literals) |
| `order_drop` | row-order insensitivity |
| `wrap_star` | `SELECT * FROM (gold)` — same rows, different plan |
| `union_dup` | duplicate-row collapse |
| `distinct` | redundant DISTINCT |
| `limit_1` | truncated result |
| `empty` | empty result set |
| `null_row` | NULL handling |
| `extra_col` | column-count mismatch |
| `syntax_error` | prediction that fails to parse |
| `missing_table` | prediction that fails at execution |
| `slow` | timeout path |

> **Safety.** The official scorer opens the database **read-write** and executes
> whatever it is handed — a mutating prediction would be run against the corpus.
> No perturbation emits anything but a SELECT. The read-only divergence is
> tested separately against a throwaway copy (`tests/test_readonly.py`).

## What the metric actually does

Established by reading `evaluation_ex.py` / `evaluation_utils.py`, and pinned by
tests so a later refactor cannot drift:

    set(predicted_rows) == set(gold_rows)

* **Row order is ignored** — `set` discards it, ORDER BY or not.
* **Duplicate rows collapse.** `[(1,), (1,)]` equals `[(1,)]`; a missing
  DISTINCT is invisible to the metric.
* **Column order and count matter** — tuples are ordered.
* **Ints and floats compare equal.** `1 == 1.0` and `hash(1) == hash(1.0)` in
  Python, so a CAST that changes only storage class does not change the score.
* **Float tolerance is zero.** `0.1 + 0.2` ≠ `0.3`.
* **NaN never equals itself**, so a NaN makes even gold-vs-gold score 0.
* Both queries run against the **gold's** database.
* Any exception scores 0.

## Two deliberate divergences, and one behaviour we replicate

**1. Read-only.** We open `file:...?mode=ro` plus a SQLite authorizer that
rejects any non-read action. Unobservable on SELECTs; on a mutating prediction
the official script would modify the corpus.

**2. Shared timeout budget — replicated, not diverged.** The official
`func_timeout(30, execute_sql, ...)` wraps *both* queries in one budget. Scoring
each with its own 30s would rate a 20s+20s pair as a match where the official
times out. We share one deadline across the pair.

> Implementing that surfaced a real bug, caught by
> `test_timeout_budget_is_shared_across_the_pair`: SQLite's progress handler
> only runs every N VM instructions, so a *fast* gold query completed even after
> the deadline had passed — silently un-sharing the budget. `run_query` now
> refuses before executing if the budget is already spent.

**3. Size cap.** `connect_readonly` makes SQLite refuse any value over
10,000,000 bytes, and any row over that size which SQLite has to build as one
record, such as a row it sorts. The query fails with `DataError: string or blob
too big` and scores 0. The cap applies to the gold as well as the prediction,
so a pair the official script would score 1 can score 0 here. It does not bound
a result made of many rows that are each under the cap. The tests cover the
value case, not the row case.

## Result

| run | tasks | agreement | official EX | ours EX |
|---|---|---|---|---|
| **`parity-full` (primary)** | 220 | **220/220 — 100%** | 135 | 135 |
| `parity-mini` (secondary) | 500 | **500/500 — 100%** | 310 | 310 |

Records: `runs/parity-parity-full.json`, `runs/parity-parity-mini.json`.

Both runs were repeated after the shared-budget fix below; the numbers above
are post-fix.

## Finding: two gold queries are automatic zeros for every system

`identity` scored **47/48** on the primary run and **107/108** on the
secondary — a gold query compared against *itself* scored 0, in **both**
scorers.

Not a scorer bug. Sweeping **all 1,534 full-dev gold queries** against BIRD's
own 30s default (`scripts/sweep_gold_runtime.py`,
`runs/gold-runtime-sweep.json`) found:

| | |
|---|---|
| gold queries that **exceed the 30s budget** | **2** |
| other execution failures | 0 |
| median gold runtime | 2 ms |
| p95 | 1.18 s |

| question_id | database | difficulty | actual runtime |
|---|---|---|---|
| 518 | `card_games` | moderate | **278 s** |
| 701 | `codebase_community` | challenging | **272 s** |

Both complete and return valid answers given enough time — 701 returns
`0.6644518272425249` — but at ~9× the default budget they always time out under
the official script.

**No system can score 1 on either task at default settings, including one that
emits the gold SQL verbatim.** The effective ceiling on full-dev EX is therefore
**1532/1534 = 99.87%**, not 100%. That is a property of the benchmark rather
than of any model, and it belongs in the report rather than buried inside a
model's error bar. It is precisely what the `gold_disputed` taxonomy label
exists to carry.

Practical consequence: **the harness pre-marks these two tasks** rather than
rediscovering them per run, so a model is never charged for a task no model can
pass.

### Measurement caveat

These timings were taken on a machine also running an unrelated training job at
~25% CPU. The margin is large enough (9×) that the conclusion is unaffected —
these are structural, not marginal — but treat 278 s and 272 s as
order-of-magnitude, not as clean benchmarks. The 30s pass/fail classification of
the other 1,532 queries has more headroom still: p95 is 1.18 s, so nothing else
is anywhere near the boundary.
