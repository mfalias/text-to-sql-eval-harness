# Taxonomy agreement — the figure, and why the criterion is not met

Criterion: **≥100 hand-labelled real failures at ≥90% agreement with the engine's labels, confusion matrix committed.**

**Result: 55 / 114 = 48.25%. The criterion is not met.** It fails on the number, and it fails independently on provenance. Both are recorded here rather than deferred, because a criterion that is missed is evidence about the rules and the deferral existed to make exactly this outcome possible.

> **STATUS — closed 2026-08-01, and the project ships with it open.** This criterion is **not met and will not be reopened**. It was closed with a *stated basis* rather than a redefined metric, and the project ships with the limitation documented rather than resolved. **No further labelling pass is planned or forthcoming.**
>
> The document below was written on 2026-07-31, while the criterion was still live work, and its analysis stands. Everything from 2026-08-01 — the independent diagnostic, the attestation, the co-occurring-fault ceiling, and the closure itself — is in [**What closed the criterion**](#what-closed-the-criterion--2026-08-01) at the end, which **replaces** the forward-looking plan this file used to end with.
>
> **Why it is closed rather than pursued:** agreement collapses where structural faults co-occur, and on this corpus **91.0% of structural failures carry two or more**. A metric that forces exactly one primary label cannot approach 90% here. That finding reads no labels at all, so it does not depend on the provenance caveat below — and it is reproducible: `scripts/fault_counts.py`.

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

## The 3 join-graph candidates, adjudicated — 2 confirmed, 1 rejected

These were the only disagreements where the hand label ranked *earlier* than the engine's, the one direction precedence cannot explain. Adjudicated against `sqlanalysis.join_edges`, read rather than assumed.

**`join_edges` collects only `EQ` predicates linking columns of two different tables.** It therefore does **not** capture the join *type*, and does **not** capture non-`EQ` join predicates. Two of the three land exactly there:

| task | hand | engine | verdict |
|---|---|---|---|
| `iter:328` | `bad_join` | `wrong_aggregation` | ✅ **confirmed rule finding** |
| `smoke:390` | `bad_join` | `wrong_projection` | ✅ **confirmed rule finding** |
| `iter:484` | `bad_join` | `wrong_aggregation` | ❌ **rejected** — the join graph genuinely matches |

**`iter:328` — non-`EQ` join predicates are invisible.** Gold joins `atom`↔`bond` on `molecule_id` alone. The prediction joins the same two tables on `molecule_id` **plus** a pair of `LIKE` conditions pattern-matching `bond_id` against `atom_id` — a materially different and much stricter join. Because the `LIKE`s are not `exp.EQ`, `join_edges` returns an identical edge set for both, `bad_join` never fires, and the label falls through to `wrong_aggregation` on a `DISTINCT` difference. A `DISTINCT` mismatch is a far weaker signal than a fabricated join predicate.

**`smoke:390` — the join *type* is invisible, and it corrupts a later rule.** Gold `INNER JOIN`s `cards`↔`legalities` on `uuid`; the prediction `LEFT JOIN`s the same tables on the same key. Same edge set, so no `bad_join`. **The second-order effect is the more serious half:** `wrong_projection` is defined to fire *only once joins, aggregation and filters have all matched*, so a false negative in the join diff let `wrong_projection` fire when its own precondition was not satisfied. **A gap in an earlier rule silently corrupts a later one**, which is a stronger statement than "one label was wrong".

**`iter:484` — rejected.** The prediction joins `cards`↔`foreign_data` on `uuid` and `cards`↔`sets` on `setCode`/`code`; so does gold. The edge sets genuinely match and the difference is a `MAX` subquery filter, so the engine's `wrong_aggregation` is defensible and the hand label is not supported. *Recorded separately:* the rationale for this one actually argues that **gold** is wrong — it orders by cost descending with no `LIMIT` for a question asking for "the highest" — which makes it a **possible missed `gold_disputed`**. It is **not** retro-nominated to the registry, because relabelling a case after the fact to make a disagreement disappear is the move the anti-circularity rule forbids. Logged as a candidate for the next adjudication pass.

**Both confirmed findings share one root cause: `join_edges` captures *which* columns are joined, not *how*.** That is a single, specific, actionable defect rather than two.

**Deliberately not fixed here.** Changing the join signature is a rule change, it would move labels across the whole corpus, and this repo's standing rule is that a disagreement is evidence about the rules and a rule change gets argued on its own merits. ~~**Note also what fixing it would do to the headline figure: it would raise agreement**, which is exactly why it should be argued before it is implemented rather than after.~~

> **IMPLEMENTED 2026-08-01 as `573f5f3`, and the prediction in the struck sentence was wrong.** The signature was widened to carry join *type* and non-`EQ` predicates, pre-registered in [`join-signature-prereg.md`](join-signature-prereg.md) **before** any implementation so the ordering is in the git log.
>
> **It did not raise agreement. Measured delta: +0.00pp** — 55/114 = 48.25% before and after. The struck claim generalised from the two confirmed findings, which were the only rows whose hand label already said `bad_join`; corpus-wide the same fix also breaks two rows that previously agreed on a later label. **2 gains, 2 losses, 2 neutral.**
>
> **So the change was adopted on whether the signature is right, having been shown to buy nothing on the number** — which is the position the pre-registration existed to create, and a cleaner outcome than if it had helped.

## The gold-dispute adjudication

12 candidates the hand pass labelled `gold_disputed`. **9 accepted, 1 rejected, 2 left unresolved.** Full reasoning per question in `corpus-manifest/gold_disputes.json`.

**The standard applied:** a dispute is accepted only where the gold objectively fails to express its own question — a wrong literal (`qid 110` filters `1997-08-20` for a question about 1998/9/2), an operator-precedence bug (`qid 1265`: `A OR B AND C`), an aggregate that is identically 1 (`qid 1279`: `COUNT(CASE … ELSE 0 END)` counts every row), a projection of the wrong entity (`qid 679` returns `users.Id` for a question asking a post's id), a contradiction of the question's own hint (`qid 1531`), or an inverted result shape (`qid 1322` returns the names of events that are *not* meetings, for a question asking how many *are*).

**`qid 888` was rejected** even though its gold does under-project, because the prediction is independently wrong too — it matches `LIKE '%European%'` rather than the exact race name, so the task fails against a corrected gold as well. `gold_disputed` means *not the model's fault*, and that does not hold there.

**`qid 1014` and `qid 1481` were left unresolved** because settling them requires executing both queries, not reading them. They remain plain disagreements, which is the conservative direction.

**The guard on this step, stated because it is the obvious place to cheat.** Populating a dispute registry from the rows that disagree with the engine is editing a fixture so a rule passes — the exact move the anti-circularity rule forbids. Each candidate was therefore adjudicated on its own gold against its own question, deliberately not on whether accepting it would raise agreement; **accepting all 12 would have raised the figure further.** That 3 of 12 were declined is the check reporting that it can decline. The before/after figures are both published above for the same reason.

## Known defect found while doing this — ✅ RESOLVED 2026-07-31

**The taxonomy can no longer be re-run over the runs that produced every quotable number.** `TaskTrace.harness_sha` was added as a **required** field by the criterion-7 work, so `TaskTrace.read` raises `TypeError` on any trace written before it — which is both live runs. The project's stated property that *"the taxonomy can be rewritten and re-run over every historical run for free"* is ~~currently false~~ **true again as of `8692528`**.

The figures above are unaffected: the registry is consulted first and deterministically in `classify.py`, so its effect on stored labels was applied directly rather than by re-running. ~~**Recorded, not fixed here** — the fix is a decision about what a trace with no recorded SHA should be taken to mean, and backfilling the field would fabricate provenance.~~

> **RESOLVED 2026-07-31 (`8692528`).** A trace with no `harness_sha` key reads back as the sentinel **`no_sha_recorded`**, deliberately *not* `"unknown"`: the sentinel is **provenance absent** (nobody ever asked), `"unknown"` is **provenance ambiguous** (the field was written and git could not answer). Merging them would let a trace nobody asked about read as one that was asked.
>
> **Reading is widened; writing is not.** The sentinel exists only in `TaskTrace.read`, never as a dataclass default, so a new run cannot acquire it by omission and **no SHA is backfilled or inferred**. **230/230 previously unreadable traces now load.**
>
> *Independently re-confirmed 2026-08-09:* `scripts/fault_counts.py` reads every trace in both live runs from a clean checkout, which is the property being claimed rather than an assertion about it.

## What closed the criterion — 2026-08-01

*This section replaces the forward-looking plan this document used to end with. That plan sequenced a 30-row diagnostic, then a full independent ≥100-row pass. **The diagnostic ran. The ≥100 pass did not, and will not** — the diagnostic and the analysis under it are why.*

**Done 2026-07-31, and it stands:** the precedence order is now stated in `handlabel/LABELS.md`, at the top, with the `wrong_projection`-fires-last rule called out as the one most easily got wrong. It had lived only in `classify.py` and `docs/taxonomy.md` — neither of which a labeller opens. **That is the finding, not the fix:** a protocol gap cost roughly a fifth of an agreement figure and was invisible because the rule existed, just not where it was needed.

### The 30-row independent diagnostic — **56.67%**, the contested branch

`handlabel/diagnostic-30-blind.csv`: 30 rows, engine label withheld, **simple random at seed `20260731`, deliberately not stratified** so the rate stays comparable to the 48.25% it was built to test. Mix: 16 simple / 8 moderate / 6 challenging, 26 `iter` / 4 `smoke`.

**The prediction was recorded before the labels existed:** near **95%** would confirm that the disagreement is a protocol artefact; near **50%** would mean the precedence order itself is contested, which is a design finding about the closed set.

| | |
|---|---|
| Agreement | **17/30 = 56.67%** (Wilson 95% CI **[39.2%, 72.6%]**) |
| Distance from the two branches | **6.7pp** from 50% · **38.3pp** from 95% |
| vs the 48.25% it tests | two-proportion **z = 0.82** — indistinguishable at n=30 |

**The protocol explanation did not confirm.** And **56.67% vs 48.25% is not an improvement** — at these sample sizes the two figures cannot be separated, so the +8.42pp must not be read as a gain.

Decomposition of the 13 disagreements: **10 precedence-consistent, 2 hand-earlier, 1 off-ladder.** The off-ladder row (`iter:1359`) returned `unclassified` — the *engine's* residual, which is not on the labelling ladder at all. Logged as an open case with **no rule and no default label**, because one instance is not enough to generalise from.

### Provenance: this figure is clean, and it is the only one that is

**The 30 rows were labelled fully independently** (maintainer attestation, 2026-08-01): no reference to the 114-row labels, no model drafting, no model review. **So 56.67% is the first provenance-clean agreement figure this project has** — it is not subject to the objection that disqualifies the 48.25% in the Provenance section above.

**It closes neither half of the criterion**: below the bar, and n=30 is not ≥100.

**One number here must not be over-read.** The 30 independent labels agree with the earlier model-drafted 114 on **27/30 = 90.0%**. That is **intra-rater (test–retest), not inter-rater** — the same person adjudicated the 114 and labelled the 30 a day apart on overlapping rows, and an attestation can cover *consulting* the earlier labels but not *recalling* them. It is **corroboration, and it is not load-bearing.** The argument below needs no labels at all.

### The ceiling: co-occurring structural faults

Reproducible — **`scripts/fault_counts.py`**, artifact `evidence/fault-counts.json`. **Fault counts are computed from SQL structure alone and read no labels**, so this half of the evidence is independent of every provenance caveat above.

A *fault* is a difference from gold in one of four dimensions: **joins/tables · aggregation · filters · projection**. A row is *structural* if it reaches the structural-diff step of the precedence at all. Of the **114** pooled failures, **89 are structural**; the other **25** are `gold_disputed` 9 · `empty_result` 8 · `syntax_error` 7 · `hallucinated_column` 1, and the four signature comparisons say nothing about them.

| difficulty | n | mean faults | exactly 1 | 2 or more | % 2+ |
|---|---:|---:|---:|---:|---:|
| simple | 43 | 2.60 | 6 | 37 | 86.0% |
| moderate | 28 | 2.68 | 2 | 26 | 92.9% |
| challenging | 18 | 3.17 | **0** | 18 | **100.0%** |
| **all structural** | **89** | **2.74** | **8** | **81** | **91.0%** |

**Every challenging failure in the corpus carries two or more faults. None carries exactly one.**

Agreement against fault count *(this cross-tab uses the hand labels, so it inherits their provenance)*:

| co-occurring faults | agreement |
|---|---|
| 1 | 7/8 = 87.5% — **see the caveat below** |
| 2 | 13/30 = 43.3% |
| 3 | 11/28 = 39.3% |
| 4 | 7/23 = 30.4% |

> **⚠️ The one-fault cell is published and deliberately not leaned on.** 7/8 carries a 95% Wilson interval of **[52.9%, 97.8%]** — it supports no conclusion in either direction, and it must **not** be used to argue the taxonomy is "near the bar". Its predecessor was no better: 8/10 = 80.0% spans **[49.0%, 94.3%]**. **The ceiling argument does not rest on this cell.** It rests on the fault distribution above, which needs no labels and has a tight interval (91.0%, CI [83.3%, 95.4%]).

**These figures are stated at `573f5f3`, and they moved.** The table was originally computed at `7b5e5e2` and read **79/89 = 88.8%** at 2+ faults, 10 rows at exactly one, mean 2.67, and 8/10 at one fault. **Both are correct for their own commit.** The join-signature widening of `573f5f3` added dimensions to the comparison, and adding dimensions can only turn a false-equal into a true-unequal — so **fault counts can only rise**, and two rows crossed from one fault to two. The script reproduces the original table cell-for-cell when run at `7b5e5e2`, which is how the shift was established as *mechanical* rather than as a defect in either version.

### The decision: not met, stated basis, metric unchanged

**On a corpus where 91.0% of structural failures carry two or more co-occurring faults, a metric that forces exactly one primary label cannot approach 90% agreement.** The precedence order resolves the tie deterministically; a human resolves it by salience; the two need not coincide, and **neither is wrong**. That makes this a **design limitation of single-primary-label scoring**, not a rule-quality problem — which is why more rule work would not close it.

**The metric was not amended, and no ceiling number is claimed.** Agreement has been published four times under one definition (48.25% measured, 94.74% as a precedence upper bound, 56.67% independent, and the 90.0% cross-check). Redefining *agreement* after a low number invites more scrutiny than it resolves, and it is the metric-side twin of the rule-tuning the anti-circularity rule already forbids. What is stated is the **basis** — the table above — not a figure, because no ceiling figure was measured.

**What this does not establish.** It is a statement about **this corpus and this closed set**, from one model on two suites. 114 is not 1,534. The residual is designed to surface a further cluster and is provably still able to fire.

### The two remaining items from the old plan, resolved

- **The 3 join-graph candidates** — adjudicated (section above): 2 confirmed, 1 rejected. The rule change was pre-registered and **implemented** as `573f5f3`; it moved 6 rows and changed agreement by **+0.00pp**.
- **`qid 1014` and `qid 1481`** — still unresolved, still counted as plain disagreements, which is the conservative direction. They do not change the conclusion: adjudicating both in the labeller's favour moves agreement by under 2pp against a 42pp shortfall.
