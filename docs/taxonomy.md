# Failure taxonomy + tool-call correctness

Now #3 turns stored traces into the harness's diagnostic output: one rule-based
failure label per failed task, plus tool-call correctness metrics. Everything is
derived **offline** — no model, no LLM judge — so the taxonomy can be rewritten
and re-run over every historical run for **$0** (`scripts/run_taxonomy.py --run
<id>` reads `runs/<id>/tasks/*.json` and never calls out).

### Provenance on old traces — `no_sha_recorded`

> **Broken 2026-07-31, fixed the same day.** Making `TaskTrace.harness_sha` a
> **required** field meant `TaskTrace.read` raised `TypeError` on every trace
> written before it — **0 of 230 across both live runs** — so the $0 property above
> was false for exactly the runs that produced every quotable number. Recorded
> because of how it failed: the field was added by the criterion-7 work, nothing
> re-read an old trace afterwards, and no test covered the older format, so a
> published property broke silently and stayed broken.

A trace with no `harness_sha` key now reads back as **`NO_SHA_RECORDED`**
(`"no_sha_recorded"`), and that value is deliberately **not** `"unknown"`:

| value | means |
|---|---|
| a SHA, e.g. `8a36f13` | the run is reproducible from that commit |
| `8a36f13-dirty` | the tree had uncommitted changes; **not** reproducible from any commit |
| `"unknown"` | **provenance ambiguous** — the field *was* written, and git could not answer (no repo, no git, a tarball) |
| `"no_sha_recorded"` | **provenance absent** — the trace predates the field, so nobody ever asked |

**Why the distinction is worth a separate constant.** Both are unquotable, so
collapsing them looks harmless. It is not: `"unknown"` is a fact about a *run* —
someone checked and git had no answer — while `no_sha_recorded` is a fact about a
*file format*. Merging them would let a trace nobody ever asked about read as one
that was asked and came back empty, which is a claim the artefact cannot support.
Same discipline as `gold_disputed` versus `unclassified`: a residual you can name
is evidence, one you fold into a neighbouring bucket is a fabricated number.

**Reading is widened; writing is not.** The sentinel is supplied only in
`TaskTrace.read`, never as a dataclass default, so constructing a trace still
requires a real `harness_sha` and a new run cannot acquire the sentinel by
omission. Round-tripping an old trace preserves it rather than upgrading it —
rewriting a file must not invent provenance the original never had. **No SHA is
backfilled or inferred anywhere.** Both properties are pinned by tests.

## The closed label set

Applied only to failed tasks (`ex == 0`); passing tasks get no label. Exactly one
primary label, precedence-ordered (first match wins), each with a structured
`evidence` dict so a human can audit it:

| # | label | fires when |
|---|---|---|
| 1 | `no_sql_produced` | no SQL was submitted (turn cap / ended without submitting) |
| 2 | `gold_disputed` | in the dispute registry, or the gold fails to execute |
| 3 | `syntax_error` | prediction doesn't parse, or the engine reports a syntax error |
| 4 | `timeout` | the predicted query exceeded the shared execution budget |
| 5 | `hallucinated_table` | a referenced table is not in the schema |
| 6 | `hallucinated_column` | a referenced column is not on its resolved table |
| 7 | `empty_result` | prediction ran, returned no rows, gold returns some |
| 8 | `bad_join` | join graph differs from gold (missing edge, wrong key, cartesian) |
| 9 | `wrong_aggregation` | aggregation differs (function, GROUP BY, DISTINCT, top-k) |
| 10 | `wrong_filter` | WHERE/HAVING predicates differ from gold |
| 11 | `wrong_projection` | joins, aggregation and filters all match gold, but the SELECT list differs |
| — | `unclassified` | executed, non-empty, wrong, but no rule fired (target < 5%) |

**How the three identifier faults are separated** (`sqlanalysis.py` +
`catalog.py`): the SQLite **engine error is authoritative** for labels 3–6 — it
is the database's real prepare-time verdict — while sqlglot parsing plus catalog
resolution *localizes* the fault for the evidence (the exact `(table, column)`,
case-folded). `syntax_error` can't parse; `hallucinated_table` parses but a
FROM/JOIN identifier isn't in the catalog; `hallucinated_column` resolves all
tables but a column isn't on its table.

**The structural labels (8–11)** run only when the prediction executed
successfully but returned the wrong rows. Canonical, alias-independent
signatures of the join graph, aggregation, filters and SELECT list are diffed
against gold. A wrong result with an identical structure (ordering or value
formatting — not in the closed set) is honestly left `unclassified` and listed
individually in `runs/<id>/unclassified.md`.

`gold_disputed` is **not rule-assigned** for semantic disputes — those need hand
adjudication. `corpus-manifest/gold_disputes.json` is the registry: 9 questions, as
of 2026-07-31. The engine assigns the label to any question listed there, and to any
whose gold fails to execute or parse.

## Tool-call correctness (per task, from the trace)

- `schema_inspected_before_sql` — did a schema tool run before submitting.
- `table_recall` / `table_precision` — tables the agent retrieved vs tables the
  gold query uses (plus a `used_*` pair for tables the prediction actually used).
- `invalid_tool_calls` — tool results flagged `is_error`.
- `recovery_after_error` — after an error, did the run still reach a submission.

## ⚠️ Construction/regression is not correctness

The fixtures drive a **construction/regression test**: each failing fixture is
gold mutated to be genuinely wrong in one specific way (drop a join edge, swap
MIN/MAX, flip a filter operator, over-restrict), sanity-checked against the real
database, and carries an `expected_label` read from the mutation. The taxonomy
run reports `engine label == expected_label`.

**This proves the code matches its author's intent — not that the taxonomy is
correct.** The same person writes the mutation and the rule, so a green run is a
regression signal, nothing more. It is labelled construction/regression
everywhere it appears (`taxonomy.json`, the report banner, this doc), in the
same terms as the [synthetic-run guards](agent.md). **No construction figure may
be quoted as taxonomy accuracy.** Two consequences of the discipline:

- Fixture mutations are derived from the **gold's semantics**, never from what a
  rule looks for.
- If a fixture does not classify as expected, that is a **finding about the
  rules to record** (surfaced as a rule finding in the run and the test), never
  a fixture to tune until it passes.

**Real correctness evidence is deferred to the live run.** The PLAN's target —
≥100 hand-labelled real failures at ≥90% agreement, with a committed confusion
matrix and `unclassified < 5%` — needs a model producing real, *ambiguous*
failures at volume (the `iter` suite). The 30 synthetic fixtures are single-fault
by construction and cannot measure agreement on ambiguity, which is the whole
point of that metric.

### The hand-label validation harness (built now, run later)

`validate.py` is turnkey for that live validation:

- **Format** — `docs/hand_labels.jsonl`, one object per line:
  `{"task_key": "iter:1234", "label": "bad_join"}`.
- **Agreement + confusion** — `agreement(engine_labels, hand_labels)` returns the
  rate, a hand→engine confusion matrix, and the individual disagreements.
- **Unclassified** — `unclassified_rate(...)` and a `runs/<id>/unclassified.md`
  that names every residual.

When a `docs/hand_labels.jsonl` exists, `run_taxonomy` computes agreement
automatically; until then it records `hand_label_agreement: deferred`. The
harness itself is verified now against a synthetic hand-label file in the tests.

## What the mock can't exercise (live-only)

`timeout` (real pathological query — unit-tested via a stubbed outcome),
`gold_disputed` semantic disputes (hand, live), real ambiguous/overlapping
failures, structural discrimination on near-miss SQL, and column resolution
under aliases/CTEs/subqueries. See the fixture set for the 8 labels covered as a
construction signal; the remaining two are unit/registry-tested.

## Running it

```bash
make agent-smoke     # produce traces (mock provider)
make taxonomy        # label failures + tool-call metrics over the smoke run
```

Output: `runs/<id>/taxonomy.json`, `runs/<id>/taxonomy_report.html` (opens with
the construction/regression banner), `runs/<id>/unclassified.md`.
