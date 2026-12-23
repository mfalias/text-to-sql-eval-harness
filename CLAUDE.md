# CLAUDE.md

Text-to-SQL evaluation harness. Solo repo — measurement honesty is the point.

## Workflow

- **The maintainer and the agent commit directly to `main`** — no branches, no PRs.
  Solo repo; trunk is the workflow. This rule scopes to *us*: an external contributor
  (should one ever appear) can't push to `main` and necessarily opens a PR — so it does
  not contradict the README's contribution guidance, it simply doesn't apply to them.
- **Commit messages:** `area: summary` subject, lowercase area prefix (`scoring:`,
  `taxonomy:`, `agent:`, `suites:`, `scripts:`…), tagged with its milestone (`Now #N`)
  when it has one. Body says what changed and *why*; end with an explicit **Verified:**
  line (tests / lint / mypy actually run) and a **Deferred:** note for anything left
  pending. **No trailers by standing rule** — neither a co-author nor a session link is
  added automatically. Both are per-commit decisions.
- **Commit only when asked; push in the same session as the commit.** ~~don't push unless
  told — pushes are batched.~~ This repo is **public**, so an unpushed commit closes no
  criterion for any actual reader and the artefact stops being the deliverable. **Hold
  only for a stated reason** — work-in-progress you don't want visible, or an open
  criterion whose README does not yet carry the honesty burden for it.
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
- For code, docs, and plans: state success criteria before drafting; self-critique against them before delivering.

## Measurement honesty

This is a benchmark harness; a number that can't be trusted is worse than no number.

- **Mock by default, live with a key.** By default the agent runs against a fixture-backed
  mock provider, so every accuracy (EX) and cost figure from a mock run is *synthetic* — it
  measures the fixtures, not a model. Going live is a runner flag: `--provider anthropic`.
  (Corrected 2026-12-23: this said there was no funded API key, which has been false
  since 2026-07-29, `e2ea0ef`.)
  (Corrected 2026-07-28: this said "one config flag" and there was no config —
  `MockProvider()` was hardcoded and the mock-only `provider.bind()` was
  unguarded, so the live path had never executed. See `docs/agent.md`.)
- **Guard every synthetic figure.** Mock-run numbers carry explicit `quotable: false`
  + source fields (`accuracy_source: synthetic-fixtures`, `usage_source: synthetic-mock`);
  reports open with a NOT-QUOTABLE banner. **No mock number may be quoted as a result** —
  anywhere, ever.
- **Anti-circular tests.** When one author writes both a rule (scorer, classifier,
  taxonomy) and its fixtures, passing proves only that the code matches its author's
  intent — not that the rule is correct. So:
  - Build fixtures from the **ground-truth semantics** of the input (mutate a gold query
    to be genuinely wrong in one specific way), then read the expected label off the
    mutation. **Never** reverse-engineer a fixture from what the rule looks for.
  - A construction/regression check (`engine == expected`) is a **regression signal,
    never correctness evidence** — labelled as such wherever it's reported.
  - If a fixture doesn't classify as expected, that's a **finding about the rule** to
    record — never a fixture to tune until it's green.
  - Real correctness comes from independent human-labelled data (deferred to the live run).

## How to work here

- **Think before coding.** State assumptions, surface tradeoffs, ask when the task is
  genuinely underspecified — don't paper over ambiguity with a guess.
- **Simplicity first.** Minimum code for the task; no speculative abstraction. If a
  senior engineer would call it overcomplicated, it is.
- **Surgical changes.** Touch only what the task requires. Don't refactor or "improve"
  adjacent code, don't rename in passing, match the surrounding style.
- **Goal-driven.** Turn the task into verifiable success criteria up front, then prove
  you met them (the **Verified:** line is that proof).
- **Model choice.** Opus for scorers, classifiers, taxonomy rules, and fixtures — fixture
  work is a judgement call wearing execution's clothes, and "the rule is wrong" has to
  stay reachable. Sonnet for harness plumbing, CLI, and report rendering. If work surfaces
  a decision mid-task, stop and raise it rather than deciding it on whichever model is
  loaded.
