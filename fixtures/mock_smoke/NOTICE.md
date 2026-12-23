# Notice for this folder

The files in this folder are licensed under
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). The Apache-2.0 licence
that covers the code in this repository does not apply to them.

They contain SQL and table names from BIRD, a text-to-SQL benchmark:

- Credit: Jinyang Li and co-authors, arXiv:2305.03111, <https://arxiv.org/abs/2305.03111>
- Project: <https://bird-bench.github.io>
- Licence: CC BY-SA 4.0. The project site says the data moved to this licence on 27 April
  2024, before the release used here.
- Release used: `dev_20240627`

## What was changed

`scripts/build_fixtures.py` built these files from BIRD's reference SQL for the 30 tasks in
the `smoke` suite. Each file wraps the SQL in a scripted conversation between the agent and
its tools.

- In the scenarios where the agent is meant to succeed, the submitted SQL is BIRD's own,
  unchanged.
- In the scenarios where it is meant to fail with a wrong query, the SQL was altered to be
  wrong in one specific way, such as a dropped `GROUP BY`, a flipped filter, a changed join
  key or an impossible condition.

Nothing here implies that BIRD's authors endorse these changes.
