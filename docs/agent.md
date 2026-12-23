# The specimen agent, traces, and the replay cache

**The harness is the deliverable; the agent is the specimen.** This document
covers Now #2: the deliberately simple text-to-SQL agent, the recording layer
that makes scoring and taxonomy iteration free, and — most importantly — the
guards that stop a mock run from being mistaken for a measurement.

## Mock runs by default, live runs with a key

> **Corrected 2026-12-23.** This section said there was no funded API key. That has
> been false since 2026-07-29 (`e2ea0ef`), and live runs have been made since.

The harness is demonstrable end-to-end without an API key. By default the agent
runs against a **mocked provider** that returns canned assistant
turns. Everything the mock touches is deliberately narrow: it fabricates *only
the model's decisions* (which tools it calls, what SQL it submits). Every tool
result and every score is produced by the **real** executor and the **real**
scorer:

- `describe_tables` runs against the real SQLite database → real DDL + real BIRD
  descriptions in the trace;
- a hallucinated table name is rejected by the real tool → the recovery is
  genuine, not scripted;
- `submit_sql` output is scored by the real `scoring/execute.py` against the
  real gold database → malformed / hallucinated-column errors come from the real
  scorer, never a fabricated string.

Swapping in a live key is a **runner flag**, `--provider anthropic`. The agent
loop, traces, scorers, taxonomy rules, cost accounting, and report code are all
unchanged — that part always held.

> **Corrected 2026-07-28.** This section previously called the swap "a config
> change, not a rewrite". **There was no config for it.** `agent/run.py`
> hardcoded `MockProvider()`, and the per-task `provider.bind(scenario)` call —
> fixture binding that only the mock has — sat unguarded in the run loop, so the
> live path could not have executed. Closing that took provider selection, a
> mock-only guard on the bind, and making the scenario map and fixtures
> optional. Small, but build work on the path that produces every number, not a
> flag flip.
>
> The claim was written when the live path had never run and was never checked
> against the code. Recorded rather than quietly edited, because "the swap is
> trivial" is exactly the kind of assurance that stops anyone from testing it.

## ⚠️ No mock-run figure may be quoted. Anywhere.

A mock run measures **nothing about any model**. Two figures come out of it and
both are synthetic:

- **EX (execution accuracy)** is determined entirely by the SQL authored in the
  fixtures. With the 30 smoke tasks spread across eleven scenarios it lands at
  **10/30 = 0.333** — a number with nothing behind it. Guarded by
  `accuracy_source: synthetic-fixtures`. *(Corrected 2026-07-29: said "seven
  scenarios … near 0.47". Verified against `runs/smoke/run.json`.)*
- **Cost** is real *plumbing* over synthetic token counts. Guarded by
  `usage_source: synthetic-mock`.

Both guards are first-class fields on every run record, and the HTML report
opens with a full-width **SYNTHETIC RUN — NOT QUOTABLE** banner *before* any
number. This is the same discipline project 1 needed and lacked: its validation
set doubled as a test set, so a headline number was quietly unearned. Here the
run record carries `"quotable": false` and a `guard_note`, and no accuracy or
cost figure from a mock run may appear in a README, a slide, an issue, or a
commit message. On a live run, `usage_source` is `live-api` and
`accuracy_source` is `live-model`; only then is a figure
quotable — and even then EX is a **no-thinking floor** (thinking is disabled).

## The agent (the specimen)

A minimal tool loop. Tools are chosen so the failure taxonomy is measurable from
the trace — "did it look at the schema before writing SQL, and which tables did
it pull?" is only answerable if schema inspection is a tool *call*.

- `list_tables()` — table names + row counts.
- `describe_tables(tables)` — DDL + BIRD column descriptions and value encodings,
  fetched per-table on demand. A bad table name returns `is_error`.
- `submit_sql(sql)` — terminal; the agent's answer. SELECT-only is *not*
  enforced — a mutating prediction is recorded and scored 0 by the read-only
  scorer, keeping refusal-vs-execution observable.

There is deliberately **no exploratory `run_sql` tool** in this minimal
specimen — it would blur "did it look before writing" and add turns/cost. It is
the first planned variant once cost is calibrated. The loop is capped at **6**
model calls; exhausting the cap without submitting is a real, classifiable
failure (`stop_condition: turn_cap`, no SQL), not an error.

Baseline config: model `claude-sonnet-5` (nominal), **thinking disabled** (a
predictable no-thinking floor), prompt cached on the stable `tools`+`system`
prefix. See `agent/prompts.py` — the system prompt is frozen and content-hashed,
so a prompt change is an attributable diff on every trace.

## Recording — three artifacts, separated by what changes when

```
cache/replay/<provider>/<sha256>.json  content-addressed model I/O (per provider)
runs/<run_id>/tasks/<key>.json         per-task trace              (self-contained)
runs/<run_id>/tasks.jsonl              one row per task, appended as it completes
runs/<run_id>/run.json                 run header + aggregates
runs/<run_id>/report.html              static report (synthetic banner)
```

**A run is durable per task, not per run** (added 2026-07-29). Both the trace
and a `tasks.jsonl` row are written and flushed the moment a task finishes, and
`run.json` is assembled in a `finally`, so a failure at task 150 leaves 149 real
records plus a `termination` block saying what stopped it. Previously only
`RequestBudgetExceeded` was handled and any other exception unwound the run,
leaving orphaned traces with no index and no reason — at 2 tasks that costs
nothing, at 200 it discards paid work.

**This is deliberately not a wider `except`.** The exception is re-raised
unchanged, so a caller sees exactly what it saw before; the only difference is
that the reason lands on disk first. `BaseException` is caught rather than
`Exception` so a Ctrl-C mid-suite is equally recoverable. `tasks.jsonl` exists
alongside `run.json` because `finally` does not run if the process is killed
outright, and a flushed line has already landed.

`termination.reason` is one of `completed`, `request_budget_exceeded`, `error`,
or `in_progress`. **`quotable` requires `completed`** — a run that died partway
has real numbers over a truncated, non-random prefix of the suite, which is the
shape most easily mistaken for a result.

**Replay cache** (`providers/cache.py`). Every model call is keyed by a SHA-256
over the canonical request (`model`, `system`, `tools`, `messages`, params).
Because the key is the *entire* prefix, replay is step-exact: same prefix →
same recorded assistant turn → same tool call → same next prefix. The whole
trajectory replays without calling the provider. We replay recorded *outputs*
rather than re-sampling because even temperature-0 sampling is non-deterministic
— the only way a re-run is reproducible is to return what was recorded. A task
re-run with an identical prompt is a pure cache hit ($0). `CachingProvider`
wraps *any* provider and does not know whether the inner one is real or mock —
which is why nothing downstream of it changed when the live path was wired up.
Only successful responses are
cached (a 429 is not a function of the request).

**Per-task trace** (`report/trace.py`). Self-contained: identity, the frozen
config that produced it, the full transcript, per-step records, and the derived
fields the taxonomy reads (`final_sql`, `tool_call_sequence`, `tables_requested`,
`stop_condition`). This is why scoring and taxonomy are **free**: *scoring* needs
only `final_sql` + gold + db; *taxonomy* needs only the tool sequence + final SQL
+ the execution outcome — neither calls a model. Iterating on the taxonomy is
re-reading these files. Scoring is attached by the runner as a `scoring` block,
so re-scoring rewrites that block against the same immutable transcript.

**Failed calls, rate limits, retries** are first-class in the trace — a
per-step `attempts[]` list (see `Attempt` in `providers/base.py`). Retries show
as multiple attempts on one step; usage is billed only from `ok` attempts (we
are non-streaming, so a failed call bills nothing). This was decided up front
because it is cheap now and expensive to retrofit into every stored trace. On
replay the list collapses to a single `ok` — the cache stores only the
successful response, so replay reproduces the outcome, not the transient
failures the recording run happened to hit.

## Cost accounting

`providers/pricing.py` reads usage straight from the trace — the same code path
whether the numbers are the mock's synthetic ones now or the real API's later.
Prices are dated: Sonnet 5's introductory rate ends **2026-08-31**, so every run
record snapshots both the `pricing_epoch` label and the resolved rate. Cache
reads/writes are priced at their published multipliers (0.1× read, 1.25× write
of the input rate).

## The eleven fixture scenarios

> **Corrected 2026-07-29 (number audit).** This section said *seven* scenarios
> and listed a seven-row table whose last three rows (`malformed-sql`,
> `wrong-but-valid`, and an absent set of structural cases) no longer matched
> any fixture on disk. The fixture set was widened to eleven during the Now #3
> taxonomy work — it had to be, to exercise eight of the ten labels — and this
> doc was not updated with it. The table below is **generated from the run
> record and the taxonomy record**, not retyped: `scenario_counts` in
> `runs/<id>/run.json` and `expected_label` in `taxonomy.json`.

`scripts/build_fixtures.py` generates `fixtures/mock_smoke/*.json` +
`scenario_map.json`, derived correct-by-construction from the real schema and
gold SQL and committed. All 30 smoke tasks are spread across eleven scenarios so
every taxonomy branch exists as durable data (and EX is self-evidently
synthetic — **10/30 = 0.333**, not a flattering 0.8):

| scenario | n | trajectory | EX | expected label |
|---|---:|---|---|---|
| `correct` | 4 | describe → submit(gold) | 1 | — |
| `rate-limit-retry` | 3 | gold, first call 429-then-ok | 1 | — |
| `hallucinated-table-recovered` | 3 | bad table → real `is_error` → gold | 1 | — |
| `hallucinated-column` | 4 | submit SQL with a fake column | 0 | `hallucinated_column` |
| `hallucinated-table` | 3 | submit SQL against a table that isn't there | 0 | `hallucinated_table` |
| `syntax-error` | 3 | dangling `WHERE`, engine rejects it | 0 | `syntax_error` |
| `empty-result` | 3 | valid SQL, over-restricted, 0 rows | 0 | `empty_result` |
| `bad-join` | 2 | gold with a join edge dropped | 0 | `bad_join` |
| `wrong-aggregation` | 1 | gold with MIN/MAX swapped | 0 | `wrong_aggregation` |
| `wrong-filter` | 1 | gold with a filter operator flipped | 0 | `wrong_filter` |
| `turn-cap` | 3 | keeps describing, never submits | 0 | `no_sql_produced` |

Totals: **30 tasks, EX 10** (4 + 3 + 3 correct-by-construction). The two labels
not covered here — `timeout` and `gold_disputed` — are unit/registry-tested
only, for the reasons in `docs/taxonomy.md`.

## Running it

```bash
make fixtures       # regenerate the committed fixtures (deterministic)
make agent-smoke    # run the specimen over the smoke suite (mock provider)
```

The first run writes the replay cache; a second identical run is **all cache
hits** ($0). Output is `runs/<run_id>/` with per-task traces, `run.json`, and
`report.html`.

### Switching to a live model later

Construct `AnthropicClient` instead of `MockProvider` (both satisfy the same
`Provider` protocol) and wrap it in the same `CachingProvider`. Drop the fixture
binding. Set `usage_source: anthropic-api`. Nothing else changes — the smoke
cost estimate becomes a real calculation from the same trace fields, and EX
becomes a real (no-thinking-floor) measurement.
