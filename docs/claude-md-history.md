# CLAUDE.md history

Text moved out of `CLAUDE.md` on 2026-12-28, word for word. It records what was written
at the time and is not a current rule. In note 1, the sentence saying
`mimic-iv-omop-etl` keeps the old wording is out of date.

## Note 1: push rule, corrected 2026-07-31

Struck-out wording:

~~don't push unless told — pushes are batched.~~

Correction:

(Corrected 2026-07-31: the batching rule was written 2026-07-25 when this repo was
private and pre-ship, and it was accurate then. The repo went **public on 2026-07-30**,
at which point "pushes are batched" stopped naming a reason and started naming a delay.
**This does not reopen the deliberate divergence between the repo `CLAUDE.md` files** —
the vault entry that set them carries the revisit condition *"the vault's own working
rules change in a way the repo conventions should mirror"*, and the vault adopted
push-in-the-same-session for project repos on 2026-07-31, so this is that condition
firing rather than the decision being overturned. `mimic-iv-omop-etl` keeps the old
wording on purpose: still private, still pre-ship, so batching there still describes
something true.)

## Note 2: funded API key, corrected 2026-12-23

(Corrected 2026-12-23: this said there was no funded API key, which has been false
since 2026-07-29, `e2ea0ef`.)

## Note 3: live path, corrected 2026-07-28

(Corrected 2026-07-28: this said "one config flag" and there was no config —
`MockProvider()` was hardcoded and the mock-only `provider.bind()` was
unguarded, so the live path had never executed. See `docs/agent.md`.)
