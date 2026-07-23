# Holdout usage log

`suites/holdout.json` — 300 tasks from full dev, disjoint from `iter` and
`smoke`.

**The holdout is not touched during development.** It exists so a milestone
number is not contaminated by prompt- or harness-overfitting to `iter`. Every
use is recorded here, with the date, the reason, and the run record it
produced. An unlogged use is a bug in process, not a shortcut.

This is the structural fix for the flaw project 1 shipped with and stated in
its README: the segmentation validation set was used for checkpoint selection,
so it never gave a clean generalisation estimate. Splitting the suite up front
and refusing to look is the only fix that works, because the alternative —
promising to be careful — is what failed last time.

**Scorable denominator is 298, not 300.** Both known benchmark-ceiling tasks
(`question_id` 518 and 701) landed in this suite. No system can score 1 on
them at BIRD's default 30s timeout, including one that emits the gold SQL
verbatim. Report `EX = correct / 298` and state the exclusion; see
`docs/parity.md` and `corpus-manifest/benchmark-ceiling.json`.

## Rules

1. Milestones only. Never in a development loop, never "just to check".
2. Log **before** running, not after.
3. Report the full-precision number produced. A holdout result is not
   negotiable after the fact — if it disappoints, that is the finding.
4. Every use burns a little of its value. Budget accordingly.

## Log

| date | reason | run record | result |
|---|---|---|---|
| — | *(unused as of 2026-07-23)* | — | — |
