# Suites

All frozen, all committed, all content-hashed. `read_manifest` refuses a
manifest whose task list no longer matches its recorded hash, so a manifest
cannot be edited in place without the loader noticing.

Rebuild with `make suites` — deterministic, so re-running reproduces every
manifest byte-for-byte.

## Model-evaluation suites — drawn from full dev, mutually disjoint

| suite | n | scorable | role |
|---|---|---|---|
| `holdout` | 300 | **298** | Milestones only. Never touched in development — see `holdout-log.md`. |
| `iter` | 200 | 200 | The day-to-day workhorse. |
| `smoke` | 30 | 30 | Every code change. |

Disjointness is **structural, not checked afterwards**: each
(db_id × difficulty) cell is shuffled once and every suite consumes a
contiguous slice from a per-cell cursor, so no index can be issued twice. The
assertion in `stratified_partition` is a statement about the code, not a filter
that repairs anything.

**Draw order — `holdout` → `iter` → `smoke` — is part of the frozen
definition.** Holdout draws first deliberately: it is the suite that must never
be re-drawn, so it takes first claim on the scarce cells (the smallest cell in
dev has only 4 members). A consequence worth having: resizing `iter` later
cannot disturb `holdout`, and there is a test pinning that.

Coverage: `holdout` and `iter` cover all 33 cells; `smoke` covers all 11
databases but only 23 of 33 cells — 30 tasks cannot span 33 cells, and for a
smoke suite catching a missing or corrupt database file matters more than
spanning every difficulty tier.

### What each suite may be used to claim

* **`smoke`** — nothing. It is a liveness check. No accuracy figure from it
  should ever be quoted.
* **`iter`** — relative comparisons only, and **paired**. At n=200 a single
  accuracy estimate carries a 95% CI of roughly ±7pp, so it cannot detect a
  3pp aggregate change. Gate on per-task diffs against a previous run
  (McNemar), never on an aggregate delta.
* **`holdout`** — the milestone number, once, logged.

## Scorer fixtures — drawn separately

| suite | n | role |
|---|---|---|
| `parity-full` | 220 | **Primary** `evaluation_ex.py` parity check, from full dev. |
| `parity-mini` | 500 | Secondary parity pass, all of Mini-Dev. |

These overlap the model-evaluation suites, and that is **not contamination**:
they are scored with deterministic perturbations of gold SQL, not model output.
No model ran on them and no prompt or harness decision was made from them. They
were deliberately *not* excluded from the partition, because the smallest cell
in dev has 4 members and `parity-full`'s floor of 4 consumes it entirely —
excluding them would have left a (db × difficulty) cell that no evaluation
suite could reach.

## Benchmark-ceiling tasks

`corpus-manifest/benchmark-ceiling.json` is the single source of truth for
tasks no system can score 1 on at BIRD's default settings. Manifests annotate
*from* it; they do not each carry their own opinion.

Two tasks qualify — `question_id` 518 (`card_games`, gold needs ~278s) and 701
(`codebase_community`, ~272s), against a 30s official timeout. **Both landed in
`holdout`**, which is why its scorable denominator is 298.

The annotation is written **outside** the hashed task body, so marking a
newly-discovered ceiling task does not invalidate run records that cite a
manifest's hash — while editing the task list still does. There is a test for
that.
