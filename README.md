# text-to-sql-eval-harness

An evaluation harness for text-to-SQL agents, run against the
[BIRD](https://bird-bench.github.io/) benchmark.

**The harness is the deliverable; the agent is the specimen.** The agent here is
deliberately simple. What this repo is actually about is measuring one: whether
its SQL is right, whether it looked at the schema before writing, *how* it fails
when it fails, what each answer cost, and what broke when you changed the prompt.

Multi-provider (Anthropic plus at least one other) with model routing and
fallback, so the same suite can be run across models under identical conditions.

> **Status: in progress.** Corpus and scoring first — nothing else is
> trustworthy until execution accuracy provably agrees with BIRD's own scorer.

## What it measures

| | |
|---|---|
| **Execution accuracy** | Predicted SQL run against ground truth, result sets compared. Verified task-for-task against BIRD's official `evaluation.py`. |
| **Tool-call correctness** | Did it retrieve the schema *before* writing SQL? Table precision/recall vs the gold query. Invalid calls, and recovery after an error. |
| **Failure taxonomy** | Every failure gets one label — hallucinated column/table, bad join, syntax error, timeout, wrong aggregation, wrong filter, empty result, no SQL produced, disputed gold. Rule-based and deterministic; no LLM judge in the primary path. |
| **Cost and latency** | Per task and per model call, read from the API response rather than estimated. |
| **Regression gating** | A prompt or model change reports *what broke*, by task ID — not just a delta. |

## Corpus

Two BIRD corpora, used for different things and never conflated:

- **Full dev** (1,534 pairs) — the primary suite. Everything quoted comes from
  here, including the primary `evaluation.py` parity check.
- **Mini-Dev** (500 SELECT-only pairs) — a cheaper secondary parity pass. It is
  harder than full dev (20% challenging vs 9.5%), so it pressures more
  comparison edge cases — but it is *different data*, not a subset, so it
  cannot stand in for parity on full dev.

**The databases are not committed.** `data/` is gitignored; fetch them yourself:

```bash
./scripts/fetch_corpus.sh            # download + extract
./scripts/fetch_corpus.sh --verify-only   # re-check against committed hashes
```

Checksums for every archive and database file live in `corpus-manifest/`, so a
later re-fetch can be verified byte-identical to the one these results were
produced against.

**Read `docs/corpus.md` before comparing any number here to a published one.**
Results get reported as "BIRD dev accuracy" when the underlying run was full
dev, a ~10% per-database sample, Mini-Dev, or an older/cleaned split. Those are
not the same number.

## Suites

Frozen, committed, content-hashed — the loader refuses a manifest whose task
list no longer matches its hash. `make suites` rebuilds them byte-identically.

| suite | n | scorable | role |
|---|---|---|---|
| `holdout` | 300 | **298** | Milestones only; never touched in development ([log](docs/holdout-log.md)) |
| `iter` | 200 | 200 | Day-to-day iteration |
| `smoke` | 30 | 30 | Every code change |
| `parity-full` | 220 | 219 | Primary `evaluation.py` parity check |
| `parity-mini` | 500 | 499 | Secondary parity pass |

`holdout` / `iter` / `smoke` are **mutually disjoint by construction** — cells
are shuffled once and sliced by a cursor, so no task can be issued twice. The
holdout is the structural fix for a flaw project 1 shipped with: its validation
set was used for checkpoint selection, so it never gave a clean generalisation
estimate. Details and per-suite claim limits: [`docs/suites.md`](docs/suites.md).

**Two tasks are excluded from every scorable denominator.** `question_id` 518
and 701 have gold queries needing ~278 s and ~272 s against BIRD's own 30 s
timeout, so *no* system can score 1 on them — including one that emits the gold
SQL verbatim. The full-dev ceiling is 1532/1534 = 99.87%. See
[`docs/parity.md`](docs/parity.md).

## Safety properties

- Databases are opened **read-only**; predicted SQL is **SELECT-only**. A
  predicted `DROP TABLE` is refused, not executed.
- Per-query timeout, so a pathological prediction cannot hang a run.
- Every run declares a **USD ceiling**; the run aborts rather than overspending.

## Layout

```
src/tsql_eval/
  corpus/     load + validate BIRD, build suite manifests
  agent/      the specimen: tool loop, prompts, schema tools, runner
  providers/  provider interface, mock + Anthropic client, replay cache, pricing
  scoring/    execution accuracy, parity with evaluation.py
  taxonomy/   rule-based failure labels + tool-call metrics from stored traces
  report/     run records, traces, static HTML
suites/       committed manifests — frozen question-ID lists
fixtures/     committed mock-provider scenarios (mock_smoke/)
corpus-manifest/  committed checksums (the corpus itself is not)
docs/
```

The agent runs against a **mocked provider** (no API key funded yet) behind the
same interface a live client will use — see [`docs/agent.md`](docs/agent.md).
**No accuracy or cost figure from a mock run may be quoted:** EX is fixed by the
fixtures (`accuracy_source: synthetic-fixtures`) and cost is synthetic
(`usage_source: synthetic-mock`).

The failure taxonomy and tool-call metrics are computed **offline from stored
traces** (no model) — see [`docs/taxonomy.md`](docs/taxonomy.md). The fixtures
drive a **construction/regression** check, not a correctness figure; real
taxonomy validation (≥100 hand-labelled failures) is deferred to the live run.

## Licence

Code: Apache-2.0 *(to be added)*. The BIRD corpus is not redistributed here;
its upstream licence and citation requirements are recorded in
`docs/corpus.md`.
