# Taxonomy agreement — the figure, and why the criterion is not met

Criterion: **≥100 hand-labelled real failures at ≥90% agreement with the engine's labels, confusion matrix committed.**

**Result: 55 / 114 = 48.25%. The criterion is not met.** It fails on the number, and it fails independently on provenance. Both are recorded here rather than deferred, because a criterion that is missed is evidence about the rules and the deferral existed to make exactly this outcome possible.

## Provenance — read this before using the labels

**The labels are model-drafted and human-adjudicated (2026-07-31), not independent hand labels.** A model proposed a label and a written rationale for each of the 114 pooled failures; the maintainer reviewed each one. `docs/hand_labels.jsonl` carries the same warning in its header.

**This matters for what may be concluded, not just for wording.** The criterion says *hand-labelled*, and this repo places LLM-as-judge in `Later`, explicitly gated on *measured agreement against the hand labels* — the rule-based path is supposed to be validated against humans before a model is admitted to the loop at all. Using model-drafted labels as the reference inverts that order. So:

- **A low agreement figure here does not license the conclusion "the rules are wrong."** That inference requires the labels to be the trusted reference, and these are not.
- **Nor does it license "the labels are wrong."** Symmetry cuts both ways, and the disagreements below are informative regardless of which side is at fault.

**What the figure is good for** is locating *where* the two disagree. That is a map of the closed set's contested boundaries, and it is worth having even though it settles nothing about correctness.

**Blindness was preserved:** the review file withheld the engine's label, so the labels are not anchored on the engine's output. `handlabel/review-114-failures.csv` — the unlabelled original — is retained unmodified as the evidence of that, alongside the labelled copy. Both are gitignored; they carry BIRD questions, gold SQL and result values, and this repo does not redistribute the corpus.

## The figure

| | value |
|---|---|
| Failures compared | **114** (pooled `live-iter-20260730` 98 + `live-smoke-20260729` 16, disjoint by construction) |
| Agreement, before gold-dispute adjudication | 46 / 114 = **40.35%** |
| Agreement, after | **55 / 114 = 48.25%** |
| Bar | **≥90%** — would require ≤11 disagreements; there are **59** |

**The pooled set mixes two difficulty profiles** — `iter` is 16% challenging, `smoke` 7%. Sound for this purpose because the criterion measures label agreement rather than a rate, but stated rather than left to be inferred.

## Confusion matrix — hand label (rows) × engine label (columns)

Diagonal in bold. `·` is zero.

| hand \ engine | bad_join | empty_result | gold_disputed | hallucinated_column | syntax_error | unclassified | wrong_aggregation | wrong_filter | wrong_projection | **n** |
|---|---|---|---|---|---|---|---|---|---|---|
| `bad_join` | **15** | 4 | · | · | · | · | 2 | · | 1 | 22 |
| `gold_disputed` | 2 | · | **9** | · | · | · | · | 1 | · | 12 |
| `hallucinated_column` | · | · | · | **1** | · | · | · | · | · | 1 |
| `syntax_error` | · | · | · | · | **7** | · | · | · | · | 7 |
| `unclassified` | 1 | · | · | · | · | · | 4 | 2 | · | 7 |
| `wrong_aggregation` | 3 | · | · | · | · | · | **14** | · | · | 17 |
| `wrong_filter` | 4 | 4 | · | · | · | · | 7 | **2** | · | 17 |
| `wrong_projection` | 10 | · | · | · | · | · | 9 | 5 | **7** | 31 |
| **engine total** | 35 | 8 | 9 | 1 | 7 | 0 | 36 | 10 | 8 | 114 |

## What the disagreements decompose into

**Not one failure. At least three, and they call for different responses.**

**1. Label precedence, not label error — the largest cluster.** The hand pass assigned `wrong_projection` 31 times against the engine's 8. The engine fires `wrong_projection` **last**, only once joins, aggregation *and* filters have all matched gold — it means *"the logic is right and only the output shape is wrong."* The hand pass instead picked the **most salient** fault. Task `iter:1` is the clean example: its own rationale notes the prediction *"adds an unneeded join"*, which under the documented precedence makes `bad_join` correct. **Most of this cluster is the labeller not applying a stated rule, not the rule being wrong** — but it is evidence that the precedence is unintuitive enough to need stating in the labelling protocol, which it currently is not.

**2. A structural gap the engine could not have closed: `gold_disputed`.** 12 hand labels against an engine that emitted **0**, because it reads the label from `corpus-manifest/gold_disputes.json` and that registry was **empty**. These were automatic misses, not judgements. Adjudicated on 2026-07-31 — see below.

**3. Genuine rule findings, and they are not tuned away.** `wrong_filter` agreed only 2 of 17, and `bad_join`/`empty_result` cross-assign 4 both ways. Task `iter:156` — *"same correct client via same join logic; predicted adds 3 extra columns"* — looks like a real `wrong_projection` the engine called `bad_join`. **Per the standing anti-circularity rule these are recorded as findings about the rules, never resolved by editing labels.**

**And what did not go wrong:** `syntax_error` agreed **7/7** and `hallucinated_column` **1/1** — the branches grounded in an engine error rather than in a structural diff are the ones that hold. The disagreement is concentrated entirely in the structural-diff branches, which is a specific and actionable finding.

## Isolating the rule-quality signal — added 2026-07-31

The three causes above are not equally informative. Separating them changes what the figure means, and it changes which branch looks weak.

**Method.** The engine's precedence is fixed and published (`classify.py`): `no_sql_produced` → `gold_disputed` → `syntax_error` → `timeout` → `hallucinated_table` → `hallucinated_column` → `empty_result` → `bad_join` → `wrong_aggregation` → `wrong_filter` → `wrong_projection`. A disagreement is called **precedence-consistent** when the hand label sits *strictly later* in that order than the engine's — the signature of a labeller picking the most salient fault where the engine correctly stopped at an earlier one.

| | count | agreement |
|---|---:|---|
| Measured, as it stands | — | **55 / 114 = 48.25%** |
| Disagreements that are precedence-consistent | **53 of 59** | — |
| Residual `gold_disputed` (1 rejected + 2 unresolved) | 3 | — |
| **Genuine rule-quality candidates** | **3** | — |
| Upper bound, if *every* precedence-consistent case is protocol | — | **108 / 114 = 94.74%** |
| Restricted to genuinely contested rows | — | 55 / 58 = 94.83% (n=58) |

### ⚠️ 94.74% is an upper bound, not a corrected figure, and the reason is structural

**The test cannot distinguish "the labeller ignored the precedence" from "the precedence is wrong."** Both produce a hand label ranked later than the engine's. Treating all 53 as protocol assumes the engine's ordering is correct, which is the thing under test — that is assuming the conclusion, and it is the same tuning-to-fit move in a new costume.

**The test is also weak by construction at the bottom of the order.** `wrong_projection` is rank 11 of 11, so *any* disagreement where the hand label is `wrong_projection` is automatically "precedence-consistent" — the classification is nearly free for that branch and should not be read as evidence about it.

**So both numbers stand and neither is the answer.** 48.25% is what was measured. 94.74% is what it would be if the protocol explanation were wholly right. The truth is between them and **no amount of re-reading this label set will locate it** — the label set was produced without the precedence stated, so it cannot answer whether the precedence is agreeable.

### What the isolation *does* establish, and it corrects an earlier read

**`wrong_filter` is not the weak branch.** It agreed 2 of 17, which looked like the worst result in the matrix — but **all 15 of its disagreements are precedence-consistent**: `wrong_filter` is rank 10, and the engine assigned `bad_join` (8), `wrong_aggregation` (9) or `empty_result` (7) — every one earlier. Under the published precedence the engine is right on all 15 by construction. **A branch that looks broken in the raw matrix and is fully explained by rank is the clearest single argument for doing this decomposition before acting on a confusion matrix.**

**There are exactly 3 genuine rule-quality candidates in 114 failures**, and they share a direction and a branch:

| n | hand | engine | reading |
|---:|---|---|---|
| 2 | `bad_join` | `wrong_aggregation` | labeller saw a join fault the structural diff did not |
| 1 | `bad_join` | `wrong_projection` | same |

All three have the hand label ranked **earlier** than the engine's — the one direction precedence cannot explain, because a labeller ignoring precedence produces the opposite error. **These are possible false negatives in the join-graph diff**, they are the only rule-quality signal the exercise produced, and they are 3 rows: minutes to adjudicate.

## The gold-dispute adjudication

12 candidates the hand pass labelled `gold_disputed`. **9 accepted, 1 rejected, 2 left unresolved.** Full reasoning per question in `corpus-manifest/gold_disputes.json`.

**The standard applied:** a dispute is accepted only where the gold objectively fails to express its own question — a wrong literal (`qid 110` filters `1997-08-20` for a question about 1998/9/2), an operator-precedence bug (`qid 1265`: `A OR B AND C`), an aggregate that is identically 1 (`qid 1279`: `COUNT(CASE … ELSE 0 END)` counts every row), a projection of the wrong entity (`qid 679` returns `users.Id` for a question asking a post's id), a contradiction of the question's own hint (`qid 1531`), or an inverted result shape (`qid 1322` returns the names of events that are *not* meetings, for a question asking how many *are*).

**`qid 888` was rejected** even though its gold does under-project, because the prediction is independently wrong too — it matches `LIKE '%European%'` rather than the exact race name, so the task fails against a corrected gold as well. `gold_disputed` means *not the model's fault*, and that does not hold there.

**`qid 1014` and `qid 1481` were left unresolved** because settling them requires executing both queries, not reading them. They remain plain disagreements, which is the conservative direction.

**The guard on this step, stated because it is the obvious place to cheat.** Populating a dispute registry from the rows that disagree with the engine is editing a fixture so a rule passes — the exact move the anti-circularity rule forbids. Each candidate was therefore adjudicated on its own gold against its own question, deliberately not on whether accepting it would raise agreement; **accepting all 12 would have raised the figure further.** That 3 of 12 were declined is the check reporting that it can decline. The before/after figures are both published above for the same reason.

## Known defect found while doing this

**The taxonomy can no longer be re-run over the runs that produced every quotable number.** `TaskTrace.harness_sha` was added as a **required** field by the criterion-7 work, so `TaskTrace.read` raises `TypeError` on any trace written before it — which is both live runs. The project's stated property that *"the taxonomy can be rewritten and re-run over every historical run for free"* is currently false.

The figures above are unaffected: the registry is consulted first and deterministically in `classify.py`, so its effect on stored labels was applied directly rather than by re-running. **Recorded, not fixed here** — the fix is a decision about what a trace with no recorded SHA should be taken to mean, and backfilling the field would fabricate provenance.

## What would close the criterion

**Done 2026-07-31:** the precedence order is now stated in `handlabel/LABELS.md`, at the top, with the `wrong_projection`-fires-last rule called out as the one most easily got wrong. It had lived only in `classify.py` and `docs/taxonomy.md` — neither of which a labeller opens.

**The remaining sequence, cheapest-first, and deliberately not a full re-label yet:**

1. **Adjudicate the 3 join-graph candidates.** 3 rows, minutes, and the only genuine rule signal in the set. If the join diff has false negatives, that is a rule change argued on its own merits.
2. **A ~30-row *independent* blind pass with the precedence now stated** — stratified across branches, on rows drawn from the same 114. This is a **diagnostic, not a criterion run**: it does not meet the ≥100 bar and is not meant to. It exists to settle the one question the current label set cannot answer, and it makes a **falsifiable prediction** — if the protocol explanation is right, agreement should land near 95%; if it stays near 50%, the precedence order itself is contested, which is a design finding about the closed set rather than a labelling problem.
3. **Then, and only then, the full independent pass** on ≥100 rows to actually close the criterion. Sequenced last on purpose: it is the expensive item, it must be independent rather than a review of model output to fix the provenance half, and running it before step 2 would spend it on an untested hypothesis. If step 2 comes in near 95%, this is likely to pass; if it does not, the closed set needs work first and the pass would have been wasted.
4. Execute `qid 1014` and `qid 1481` to close the two unresolved gold disputes.

**Why not a targeted re-label of just the structural-diff branches**, which is the obvious cheaper option: `wrong_filter` and `wrong_projection` are precisely the branches whose disagreement is *fully* precedence-shaped, so re-labelling them would mostly measure whether the labeller read the new protocol — not whether the rules are right. The cheap targeted option aims at the part that is already explained.
