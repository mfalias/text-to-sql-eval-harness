# Pre-registration — three-part join signature

**Written 2026-08-01, before any implementation and before any re-run.** Committed
ahead of the change so the ordering is in the git log, the same discipline the
survey-inference project used for its analysis plan. The point of this file is
that the prediction cannot be adjusted after the result is seen.

A rule change that moves labels corpus-wide and touches the agreement figure is
exactly the change most able to launder a preferred outcome. So the numbers below
are fixed now.

## The defect being fixed

`sqlanalysis.join_edges` collects **only `EQ` predicates between columns of two
different tables**. It captures *which* columns are joined and never *how*. Two
consequences, both confirmed by hand on 2026-07-31:

- **`iter:328`** (`toxicology`, challenging) — the prediction joins with
  `b.bond_id LIKE a.atom_id || '_%' OR b.bond_id LIKE '%_' || a.atom_id` alongside
  one real equality. Only the equality is seen, it matches gold, `bad_join` never
  fires, and the label falls through to `wrong_aggregation` on a `DISTINCT`
  difference. Gold returns 5 rows; the prediction returns 1.
- **`smoke:390`** (`card_games`, simple) — `INNER` vs `LEFT` on an identical edge
  set. Gold returns 24 rows; the prediction returns 157. `bad_join` does not fire,
  and **`wrong_projection` then fires with its own stated precondition unsatisfied**
  (*joins, aggregation and filters have all matched*). A gap in an earlier rule
  silently corrupted a later one, which is the more serious half.

## The proposed signature

Replace the bare edge set with a triple:

1. **Equality edges** — unchanged from today.
2. **Join type per edge**, normalised. `LEFT OUTER` → `LEFT`, `RIGHT OUTER` →
   `RIGHT`, `FULL OUTER` → `FULL`. **Absent type normalises to `INNER`**, so
   old-style `WHERE` joins and comma joins compare equal to an explicit
   `INNER JOIN` rather than producing a spurious diff. This normalisation is
   load-bearing and is the first thing to check if the real result overshoots.
3. **Non-`EQ` cross-table predicate markers** — non-equality predicates inside an
   `ON` clause that reference **two different tables**. Deliberately *not* "any
   non-`EQ` predicate in `ON`": gold's own `ON a.x = b.y AND a.z > 5` carries a
   single-table filter in `ON`, and flagging that would fire on gold-shaped SQL.

`bad_join` fires if any of the three differ.

## Prediction — locked

Simulated over the pooled 114 (`live-iter-20260730` 98 + `live-smoke-20260729` 16)
with a standalone script that reuses `sqlanalysis`'s parser and alias map but does
**not** modify `classify.py` or `sqlanalysis.py`. All 114 predictions and golds
parsed; zero parse failures.

**54 of 114** rows reach the join step at all — the rest carry a label ranking
earlier than `bad_join` (`gold_disputed`, `syntax_error`, `empty_result`,
`hallucinated_column`), so an earlier rule already fired and the join comparison
never runs. Only those 54 can move.

| | predicted |
|---|---|
| Rows changing label | **6** |
| Direction — **into** `bad_join` | **6** |
| Direction — **out of** `bad_join` | **0** |
| Cause: join type (`INNER` → `LEFT`) | 5 |
| Cause: non-`EQ` join predicate (`LIKE`) | 1 |
| From `wrong_aggregation` | 4 |
| From `wrong_projection` | 2 |
| Difficulty: simple / moderate / challenging | 2 / 3 / 1 |

**Direction is one-way by construction, and this is a structural claim rather than
an observation:** adding dimensions to a signature comparison can only turn *equal*
into *unequal*, never the reverse. No row can leave `bad_join`. **If the real
re-run moves any row out of `bad_join`, the implementation does not match this
design and the result should be rejected rather than explained.**

The six rows, named so the prediction is checkable row by row:

| task | db | difficulty | label now | cause |
|---|---|---|---|---|
| `iter:328` | toxicology | challenging | `wrong_aggregation` | non-`EQ` predicate |
| `iter:530` | card_games | moderate | `wrong_projection` | join type |
| `iter:557` | codebase_community | moderate | `wrong_aggregation` | join type |
| `iter:1410` | student_club | simple | `wrong_aggregation` | join type |
| `smoke:273` | toxicology | moderate | `wrong_aggregation` | join type |
| `smoke:390` | card_games | simple | `wrong_projection` | join type |

All four rows not already hand-verified were read individually: each is a plain
`INNER JOIN` in gold against a `LEFT JOIN` in the prediction. None is a parser
artefact.

## The agreement prediction — the part that matters

The plan has recorded since 2026-07-31 that this fix *"would raise the agreement
figure,"* and that this is the reason to argue it before implementing it.

**That is predicted to be false. The net effect on agreement is zero.**

| task | hand label | engine now | engine after | effect |
|---|---|---|---|---|
| `iter:328` | `bad_join` | `wrong_aggregation` | `bad_join` | **gain** |
| `smoke:390` | `bad_join` | `wrong_projection` | `bad_join` | **gain** |
| `iter:530` | `wrong_projection` | `wrong_projection` | `bad_join` | **loss** |
| `smoke:273` | `wrong_aggregation` | `wrong_aggregation` | `bad_join` | **loss** |
| `iter:1410` | `wrong_projection` | `wrong_aggregation` | `bad_join` | no change |
| `iter:557` | `unclassified` | `wrong_aggregation` | `bad_join` | no change |

**2 gains, 2 losses, 2 neutral. Agreement predicted to stay at 55/114 = 48.25%,
delta +0.00pp.**

The two known defects were the two rows where the hand label already said
`bad_join`; those are the only rows that could gain, and the plan's claim
generalised from them. Corpus-wide the fix also breaks two rows that currently
agree on a later label. **The change should therefore be argued purely on whether
the signature is right, because on this corpus it buys nothing on the number** —
which is the cleanest position to argue a rule change from.

Caveat on the hand labels used for this half: they are the model-drafted,
human-adjudicated set (`docs/hand_labels.jsonl`), which does not meet criterion 3's
*hand-labelled* wording. The agreement delta inherits that provenance. The
label-movement prediction above does not — it depends only on the SQL.

## What would refute this

- Any row moving **out of** `bad_join` → implementation does not match the design.
- A count materially above 6 → the `INNER`-default normalisation is likely not
  applied, and comma/`WHERE` joins are producing spurious diffs against explicit
  `INNER JOIN`s.
- A count below 6, or any of the six named rows not moving → the non-`EQ` marker or
  the type normalisation is narrower than specified here.
- An agreement delta materially different from `+0.00pp` → the six-row set differs
  from the prediction, and the difference is the finding.

A result matching this file confirms the simulation, not the rule. **Whether the
signature is the right one is a separate judgement and is not settled by any number
in this document.**

---

## Outcome — recorded 2026-08-09, verified by re-derivation

*Implementation landed 2026-08-01 as `573f5f3`. This result was verified by classifying the same traces at `7b5e5e2` (pre) and `573f5f3` (post) in two detached worktrees, with corpus, `dev.json`, `gold_disputes.json` and `docs/hand_labels.jsonl` held constant — so **the only variable between the two runs is the taxonomy code**. `573f5f3` touches exactly `classify.py`, `sqlanalysis.py` and tests, which is what makes that isolation clean.*

| | predicted (locked at `7b5e5e2`) | **actual (re-derived at `573f5f3`)** |
|---|---|---|
| Rows changing label | 6 | **6** ✅ |
| Into `bad_join` | 6 | **6** ✅ |
| Out of `bad_join` | 0 | **0** ✅ |
| Moved set | `iter:328/530/557/1410`, `smoke:273/390` | **identical** ✅ |
| Agreement before | 55/114 = 48.25% | **55/114 = 48.25%** ✅ |
| Agreement after | 55/114 = 48.25% | **55/114 = 48.25%** ✅ |
| Delta | +0.00pp | **+0.00pp** ✅ |

**Every refutation condition in this file passed.** Nothing moved *out* of `bad_join`, the count was neither above nor below 6, all six named rows moved, and the delta was not materially different from +0.00pp.

Per-row, against the hand labels on disk:

| row | hand label | before | after | effect |
|---|---|---|---|---|
| `iter:328` | `bad_join` | `wrong_aggregation` | `bad_join` | **gain** |
| `smoke:390` | `bad_join` | `wrong_projection` | `bad_join` | **gain** |
| `iter:530` | `wrong_projection` | `wrong_projection` | `bad_join` | **loss** |
| `smoke:273` | `wrong_aggregation` | `wrong_aggregation` | `bad_join` | **loss** |
| `iter:1410` | `wrong_projection` | `wrong_aggregation` | `bad_join` | no change |
| `iter:557` | `unclassified` | `wrong_aggregation` | `bad_join` | no change |

**2 gains, 2 losses, 2 neutral.**

### The standing claim this refutes

`docs/taxonomy-agreement.md` asserted from 2026-07-31 that fixing the join signature *"would raise agreement"*. **It does not: +0.00pp, measured.** That claim generalised from the two confirmed findings — the only rows whose hand label already said `bad_join` — while corpus-wide the same fix also breaks two rows that previously agreed on a later label.

**So the change was adopted on whether the signature is right, having been shown to buy nothing on the number.** That is the position this pre-registration existed to create, and it is a cleaner outcome than if the fix had helped: a rule change that improves the headline figure is the one hardest to distinguish from tuning to fit.

### A second-order effect on a figure elsewhere

Widening the signature adds dimensions to the structural comparison, and adding dimensions can only turn a false-equal into a true-unequal. So **fault counts can only rise**, never fall. The co-occurring-fault table in `docs/taxonomy-agreement.md` moved with it — 79/89 = 88.8% at two-or-more faults before, **81/89 = 91.0%** after, with two rows crossing from one fault to two. Both figures are correct for their own commit; `scripts/fault_counts.py` reproduces either by checkout.

*Gate at `573f5f3`: 116 tests, `ruff check src tests` clean, `mypy src` clean on 30 files.*
