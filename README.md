# text-to-sql-eval-harness

An evaluation harness for text-to-SQL agents, run against the
[BIRD](https://bird-bench.github.io/) benchmark.

**The harness is the deliverable; the agent is the specimen.** The agent here is
deliberately simple. What this repo is actually about is measuring one: whether
its SQL is right, whether it looked at the schema before writing, *how* it fails
when it fails, what each answer cost, and what broke when you changed the prompt.

Built for multiple providers behind one interface. **Only the Anthropic client
exists today** — the second adapter and the routing/fallback work it enables are
not built, and no cross-model comparison is claimed here.

> **Status: the harness runs live and is not finished.** What exists: corpus and
> `evaluation.py` parity, the agent and trace recording, the replay cache, the
> failure taxonomy, and two live runs on Claude Haiku 4.5. What does not: a
> second provider. The 25-trace hand-check is **done**: 25 traces, 125
> comparisons, zero mismatches (`scripts/handcheck_traces.py`). Each is called out below where it belongs —
> **no number that does not exist is implied to be forthcoming.**
>
> **The human-agreement criterion is closed and NOT met — 55/114 = 48.25% against
> a ≥90% bar — and it will not be reopened.** The figure exists and is published;
> it is the *criterion* that failed, on the number and independently on
> provenance. It is closed with a stated basis rather than a redefined metric,
> because agreement collapses where structural faults co-occur and **91.0% of
> structural failures in this corpus carry two or more**. That finding reads no
> labels, and it is reproducible: `scripts/fault_counts.py`. Full record in
> [`docs/taxonomy-agreement.md`](docs/taxonomy-agreement.md). **No further
> labelling pass is planned.**

## What it measures

| | |
|---|---|
| **Execution accuracy** | Predicted SQL run against ground truth, result sets compared. Verified task-for-task against BIRD's official `evaluation.py`. |
| **Tool-call correctness** | Did it retrieve the schema *before* writing SQL? Table precision/recall vs the gold query. Invalid calls, and recovery after an error. |
| **Failure taxonomy** | Every failure gets exactly one of **eleven** labels — hallucinated column/table, bad join, syntax error, timeout, wrong aggregation, wrong filter, wrong projection, empty result, no SQL produced, disputed gold, plus an explicit `unclassified` residual. Rule-based and deterministic; **no LLM judge in the primary path.** |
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
- **Two independent spend guards, neither substituting for the other.** A
  request ceiling counts outbound HTTP calls *including retries* and refuses the
  next one before it is issued — it assumes nothing and bounds a runaway loop. A
  pre-run `count_tokens` estimate (free, no credits) sets a **1.2× spend
  ceiling** checked after each task — it samples after the money is spent, so it
  catches a run that is systematically pricier than modelled, not a runaway one.
  See `src/tsql_eval/providers/spend.py` for why both are needed.
- **Every run record names the harness commit that produced it**, with a
  `-dirty` marker when the tree was modified. A dirty run cannot be reproduced
  from any commit, and that is worth knowing before quoting a number off it.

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

The agent runs against either a **fixture-backed mock** (no key, no network) or
the **real Anthropic API**, behind one interface — see
[`docs/agent.md`](docs/agent.md). Every run record states which, in first-class
fields, because the distinction is the difference between a measurement and a
demonstration:

**No accuracy or cost figure from a mock run may be quoted.** EX is fixed by the
fixtures (`accuracy_source: synthetic-fixtures`), cost is synthetic
(`usage_source: synthetic-mock`), and the record carries `quotable: false` with
the HTML report opening on a NOT-QUOTABLE banner. `quotable` additionally
requires the run to have *completed*: a run that died at task 150 has real
numbers over a truncated, non-random prefix of its suite, which is the shape most
easily mistaken for a result.

The failure taxonomy and tool-call metrics are computed **offline from stored
traces** (no model), so the rules can be rewritten and re-run over every
historical run for $0 — see [`docs/taxonomy.md`](docs/taxonomy.md).

> **Broken and fixed on 2026-07-31.** Making `harness_sha` a required field meant
> `TaskTrace.read` raised on every trace written before it — all 230 in both live
> runs — so this property was false for exactly the runs that produced every
> quotable number. Such a trace now reads as **`no_sha_recorded`**, which is
> deliberately distinct from `"unknown"`: *absent* provenance (nobody ever asked)
> is not *ambiguous* provenance (the field was written and git could not answer).
> **No SHA is backfilled or inferred** — reading is widened, writing is not, so a
> new run cannot acquire the sentinel by omission. See
> [`docs/taxonomy.md`](docs/taxonomy.md#provenance-on-old-traces--no_sha_recorded).

### What the taxonomy has and has not established

- **`unclassified` is 0 of 114** real failures pooled from two live runs, against
  a `<5%` bar. It reached that after two rule extensions driven by real data: an
  engine refusal on a **dialect mismatch** (SQLite has no `YEAR()`) is a syntax
  error, and `wrong_projection` was added as an eleventh label for right-logic /
  wrong-output-shape failures. Both were extensions to the rules, not a widening
  of the residual, and not a relaxation of the bar.
- **The human-agreement criterion is NOT met, and the figure is published anyway.**
  The criterion is ≥100 hand-labelled failures at ≥90% agreement with a committed
  confusion matrix. Measured on the 114 pooled live failures: **55/114 = 48.25%**
  (40.35% before gold-dispute adjudication). The matrix and the full analysis are
  in [`docs/taxonomy-agreement.md`](docs/taxonomy-agreement.md). **Two caveats that
  are part of the result, not footnotes to it:** the labels are *model-drafted and
  human-adjudicated*, not independent hand labels, so they do not satisfy the
  criterion's wording either; and a low figure from a reference of that provenance
  does **not** establish that the rules are wrong — it locates where the two
  disagree and nothing more. **No claim is made that these labels are correct**,
  only that they are deterministic and that a residual you can name is evidence
  where a residual you summarise is not.
- **Why the criterion is closed rather than pursued — and this half reads no
  labels at all.** A *fault* is a difference from gold in joins/tables,
  aggregation, filters or projection, computed from SQL structure alone. Of the
  114 pooled failures, **89 are structural**, and **81 of those 89 (91.0%, 95% CI
  [83.3, 95.4]) carry two or more co-occurring faults**; every *challenging*
  failure carries 2+ and **none carries exactly one**. When a prediction has three
  faults at once, "exactly one primary label" forces a choice that precedence
  makes deterministically and a human makes by salience — and the two need not
  coincide, with neither being wrong. **So this is a design limitation of
  single-primary-label scoring, not a rule-quality problem**, which is why more
  rule work would not close it. Reproduce with `scripts/fault_counts.py`
  (artifact: `evidence/fault-counts.json`). **The metric was not amended and no
  ceiling *number* is claimed** — none was measured; what is stated is the basis.
  *Figures are at `573f5f3`; the same table read 79/89 = 88.8% at `7b5e5e2`,
  because widening the join signature can only turn a false-equal into a
  true-unequal. Both are correct for their own commit.*
  *(Agreement at exactly one fault is 7/8 = 87.5%, 95% CI [52.9, 97.8] — published
  for completeness and **not** evidence of anything at that denominator. The
  ceiling argument rests on the distribution above, not on this cell.)*
- **A by-product worth more than the figure: 9 BIRD gold statements are disputed**
  with per-question reasoning in
  [`corpus-manifest/gold_disputes.json`](corpus-manifest/gold_disputes.json) — a
  wrong date literal, an `A OR B AND C` precedence bug, a `COUNT(CASE … ELSE 0 END)`
  that is identically 1, and an `EXCEPT` returning the complement of what its
  question asked. 12 were nominated, **9 accepted, 1 rejected, 2 left unresolved**;
  declining 3 is what makes the other 9 worth reading.
- The committed fixtures drive a **construction/regression** check, never a
  correctness figure: the same author wrote the mutation and the rule it trips,
  so a green run proves the code matches its author's intent. On a live run the
  check correctly reports *not applicable* rather than inventing a number.

## Licence and what is not in this repo

Code: **Apache-2.0** — see [`LICENSE`](LICENSE).

**The BIRD corpus is not redistributed here, and that is enforced rather than
intended.** BIRD is CC BY-SA 4.0, and ShareAlike attaches to derivatives, so
nothing in this repository contains corpus SQL, questions, or result values:
`data/` is gitignored, `evidence/` holds metadata only (task ids, scores,
timings, reasons), and the hand-label review files — which necessarily do contain
gold SQL — are generated locally into a gitignored `handlabel/` directory. Only
the resulting `task_key -> label` pairs are committed. Upstream terms and the
citation requirement are recorded in [`docs/corpus.md`](docs/corpus.md).

Also deliberately absent, so each reads as a decision rather than an oversight:
**no serving surface** (no API, no container — a CLI and a static HTML report are
the deliverable), **no LLM judge** in the primary scoring or labelling path, and
**no leaderboard attempt** — the agent may be mediocre, which is arguably better,
since a harness that only works on a strong agent measures nothing.
