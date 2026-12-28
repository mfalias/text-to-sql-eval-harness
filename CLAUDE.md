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
- **Commit only when asked; push in the same session as the commit.**
  This repo is **public**, so an unpushed commit closes no
  criterion for any actual reader and the artefact stops being the deliverable. **Hold
  only for a stated reason** — work-in-progress you don't want visible, or an open
  criterion whose README does not yet carry the honesty burden for it.
  (Corrected 2026-07-31: pushes were batched before. `docs/claude-md-history.md`, note 1.)
- For code, docs, and plans: state success criteria before drafting; self-critique against them before delivering.

## Measurement honesty

This is a benchmark harness; a number that can't be trusted is worse than no number.

- **Mock by default, live with a key.** By default the agent runs against a fixture-backed
  mock provider, so every accuracy (EX) and cost figure from a mock run is *synthetic* — it
  measures the fixtures, not a model. Going live is a runner flag: `--provider anthropic`.
  (Corrected 2026-12-23: a funded API key exists. `docs/claude-md-history.md`, note 2.)
  (Corrected 2026-07-28: live path, see `docs/agent.md` and `docs/claude-md-history.md`, note 3.)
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
  - Real correctness comes from independent human-labelled data.
    (Corrected 2026-12-28: this said "deferred to the live run". The comparison with human
    labels ran and closed NOT MET. A model drafted those labels and a person reviewed them,
    so they are not independent. See `README.md`.)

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
