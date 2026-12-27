# text-to-sql-eval-harness

This project tests how well an AI agent turns questions into SQL. It runs the agent on
the [BIRD](https://bird-bench.github.io/) benchmark and reports whether each query was
right, whether the agent looked at the database schema before writing, how it failed
when it failed, what each answer cost, and which tasks broke after a prompt or model
change.

**The test harness is the point, not the agent.** The agent is deliberately simple.

## Main results

- **Scoring:** the harness agrees task for task with BIRD's official `evaluation_ex.py`
  ([docs/parity.md](docs/parity.md)).
- **Tool-call checks:** 25 agent runs were checked by hand, 125 comparisons in all, with
  zero mismatches (`scripts/handcheck_traces.py`).
- **Failure labels:** two live runs gave 114 real failures. The rules put a specific label
  on all of them, so `unclassified` is 0 of 114 against a bar of under 5%.
- **Agreement with human labels: NOT MET.** The rules matched the reference labels on 55
  of 114 failures, 48.25%, against a bar of at least 90%. This criterion is closed, and no
  further labelling is planned. [Why](#why-the-agreement-criterion-is-closed) is below.
- **Benchmark errors:** 9 of BIRD's own reference answers are recorded as disputed, with
  reasons, in [corpus-manifest/gold_disputes.json](corpus-manifest/gold_disputes.json).

This README quotes no accuracy figure for the agent. That figure may only come from the
`holdout` suite ([docs/suites.md](docs/suites.md)), and
[its log](docs/holdout-log.md) records no run.

## How to run it

You need Python 3.11 or later. `requirements.lock` lists the exact package versions and
their hashes, including the packages `make parity` needs. It was made with Python 3.13.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r requirements.lock
.venv/bin/python -m pip install --no-deps -e .
```

The BIRD databases are not included. The next step downloads them, and BIRD's own scorer,
into `data/`, which git ignores. It does not unpack them.

```bash
./scripts/fetch_corpus.sh
```

Check the downloads, unpack them, then check the result against the committed hashes:

```bash
(cd data/raw && shasum -a 256 -c ../../corpus-manifest/archives.sha256)
unzip data/raw/dev.zip -d data/bird
unzip data/bird/dev_20240627/dev_databases.zip -d data/bird/dev_20240627
unzip data/raw/minidev.zip -d data
./scripts/fetch_corpus.sh --verify-only
```

Then try it with a scripted stand-in for the model, which needs no API key:

```bash
make agent-smoke   # run the agent on 30 tasks
make taxonomy      # label the failures and check the tool calls
make parity        # compare the scorer with BIRD's evaluation_ex.py
```

**Results from the stand-in must not be quoted.** They show that the code works and say
nothing about any model.

A live run calls the Anthropic API and costs money. It needs `ANTHROPIC_API_KEY`, set in
the environment or in a `.env` file:

```bash
.venv/bin/python scripts/run_agent.py --suite smoke --provider anthropic
```

## Limits

- Only the Anthropic client exists. A second provider, and the routing and fallback work
  it would allow, are not built, and no comparison between models is claimed.
- The human labels were drafted by a model and then reviewed by a person. They are not
  independent hand labels, so they miss the criterion's wording as well as its number.
- A low match against labels like these does not show that the rules are wrong. It shows
  where the two disagree. No claim is made that the rule labels are correct, only that the
  same input always gets the same label.
- Two tasks, `question_id` 518 and 701, are left out of every score. Their reference
  queries need about 278 and 272 seconds against BIRD's 30-second limit, so no system can
  pass them. The most any system can score on the full dev set is 1532/1534 = 99.87%.
- Published "BIRD dev accuracy" figures can come from the full dev set, a sample of about
  10% per database, Mini-Dev, or an older split. Read [docs/corpus.md](docs/corpus.md)
  before comparing any of them with a number from here.

## Detail

### What it measures

| Measure | How |
|---|---|
| Execution accuracy | Runs the predicted and reference SQL and compares the results |
| Tool-call correctness | Whether the schema was read before SQL was written, which tables were looked up against those needed, invalid calls, and recovery after an error |
| Failure label | Exactly one of eleven labels per failure, or `unclassified`. Set by fixed rules, with no LLM judge in the primary path |
| Cost and latency | Per task and per model call, read from the API response and not estimated |
| Regressions | Which tasks broke after a change, by task ID, not only the change in score |

The eleven labels are hallucinated table, hallucinated column, bad join, syntax error,
timeout, wrong aggregation, wrong filter, wrong projection, empty result, no SQL produced
and disputed gold. Labels are worked out from saved runs without calling a model, so the
rules can be changed and rerun on old runs for $0 ([docs/taxonomy.md](docs/taxonomy.md)).

Reaching 0 unclassified took two additions to the rules, both prompted by real failures:
SQL written for another database's dialect now counts as a syntax error, and
`wrong_projection` was added for right logic with the wrong output columns. The 5% bar did
not change.

### Why the agreement criterion is closed

The criterion asked for at least 100 hand-labelled failures and at least 90% agreement.
The result was 55/114 = 48.25%, or 40.35% before the disputed BIRD answers were settled.

The main reason does not depend on the human labels. Many failed queries are wrong in
several ways at once: in their joins or tables, aggregation, filters or output columns. Of
the 114 failures, 89 differ from the reference in structure, and **81 of those 89 (91.0%,
95% CI 83.3 to 95.4) have two or more such faults**. Every failure on a challenging task
has at least two. The rules must pick one label, and they pick by a fixed order. A person
picks the fault that stands out. The two can differ without either being wrong.

So this is a limit of giving each failure a single label, and better rules would not
remove it. The metric was not changed, and no maximum possible score is claimed, because
none was measured. `scripts/fault_counts.py` reproduces the counts, saved in
`evidence/fault-counts.json`.

- The counts are for commit `573f5f3`. At `7b5e5e2` the same table read 79/89 = 88.8%,
  because the later version compares joins more strictly. Both are right for their commit.
- Where a failure had exactly one fault, agreement was 7/8 = 87.5% (95% CI 52.9 to 97.8).
  Eight cases are too few to show anything.

[docs/taxonomy-agreement.md](docs/taxonomy-agreement.md) has the full analysis and the
confusion matrix.

### Disputed BIRD answers

12 reference answers were nominated as wrong: 9 were accepted, 1 was rejected and 2 are
unresolved. The accepted ones include a wrong date, an `A OR B AND C` precedence bug, a
`COUNT(CASE … ELSE 0 END)` that is always 1, and an `EXCEPT` that returns the opposite of
what was asked.

### Test sets

Two BIRD sets are used and never mixed. **Full dev** (1,534 questions) is the main one, and
everything quoted comes from it. **Mini-Dev** (500 questions, SELECT only) is a second
check of the scorer. It is harder (20% challenging against 9.5%), but it is different data
and not a subset, so it cannot replace full dev.

| Suite | Tasks | Use |
|---|---|---|
| `holdout` | 300 (298 scored) | Milestones only, never touched in development |
| `iter` | 200 | Day-to-day work |
| `smoke` | 30 | Every code change |
| `parity-full` | 220 | Main check against `evaluation_ex.py` |
| `parity-mini` | 500 | Second check against `evaluation_ex.py` |

`holdout`, `iter` and `smoke` share no tasks. The lists are committed with a content hash,
and the loader refuses a list that no longer matches. `make suites` rebuilds them
byte for byte. [docs/suites.md](docs/suites.md) says what each suite may be used to claim.

### Safety and spending

- Databases are opened read-only and predicted SQL is SELECT-only, so a predicted
  `DROP TABLE` is refused and not run.
- Each query has a time limit, so a bad one cannot hang a run.
- A query that builds a value, or a row to sort or de-duplicate, of over 10,000,000
  bytes is refused and scores 0. BIRD's scorer has no such limit
  ([docs/parity.md](docs/parity.md)).
- There are two separate spending limits. One counts API requests, retries included, and
  refuses the next one before it is sent, which stops a runaway loop. The other estimates
  the cost with a free token count and stops the run at 1.2 times that estimate. It checks
  after each task, once the money is spent, so it catches a run that costs more than
  expected but not a runaway one.

### Run records

- Every run record names the commit that produced it, and adds `-dirty` if the code had
  uncommitted changes. A dirty run cannot be reproduced from any commit.
- Runs made before that field existed read back as `no_sha_recorded`. No commit is guessed
  for them ([why](docs/taxonomy.md#provenance-on-old-traces--no_sha_recorded)).
- Stand-in runs are saved with `quotable: false`, and their HTML report opens with a
  warning. A live run is quotable only if it finished, because a run that stopped early
  covers only part of its suite, and not a random part.
- The stand-in's scripted failures test that the rules do what their author meant. The same
  person wrote both, so a pass is never evidence that the rules are correct. On a live run
  this check reports "not applicable".

## Not included

- No API or container: the deliverables are command-line scripts and a static HTML report.
- No LLM judge in the main scoring or labelling.
- No attempt at a leaderboard place. The agent may be mediocre, which suits a harness that
  has to work on weak agents too.

## Licence

The code is licensed under Apache-2.0 ([LICENSE](LICENSE)). Material from BIRD is not:

- **The folder `fixtures/mock_smoke/` is under CC BY-SA 4.0, not Apache-2.0.** Its files
  contain SQL from BIRD, some of it changed. The
  [notice in that folder](fixtures/mock_smoke/NOTICE.md) gives the credit and the changes.
- Two other files quote BIRD:
  [corpus-manifest/gold_disputes.json](corpus-manifest/gold_disputes.json) and
  [docs/taxonomy-agreement.md](docs/taxonomy-agreement.md). The quoted text stays under
  CC BY-SA 4.0.

The BIRD databases are not included. `data/` and the hand-label review files in
`handlabel/` are ignored by git, and only the final label for each hand-labelled task is
committed.

If you use BIRD, cite its paper by Jinyang Li and co-authors:
[arXiv:2305.03111](https://arxiv.org/abs/2305.03111). [docs/corpus.md](docs/corpus.md)
records its terms.
