# Security

## Reporting a problem

Please report security problems privately, through GitHub:
[report a vulnerability](https://github.com/mfalias/text-to-sql-eval-harness/security/advisories/new).
You can also get there from the repository's Security and quality tab. Please do not open
a public issue for a security problem.

Say which commit you used, what you ran, what happened and what you expected. Leave out
API keys and other secrets.

One person maintains this project, so there is no promised response time and no bounty.

## What is covered

Only the latest commit on `main` is supported. Fixes go there, and older commits are not
patched.

The harness runs SQL written by a model, and `make parity` runs code from a copy of BIRD's
repository. These reports are the most useful:

- Predicted SQL that changes a database, or reaches anything outside the database it is
  scored on.
- Predicted SQL that gets past the time limit or the 10,000,000 byte cap.
- A way to make `make parity` run code from a `mini_dev` clone that is not the pinned
  commit, or that has been changed.
- An API key that ends up in a saved run, a report or a log.
- A known weakness in a locked dependency that affects this project.

## Known limits

- The size cap covers one value, or one row that SQLite has to sort or de-duplicate. A
  result with many rows or columns, each under the cap, can still use a lot of memory
  within the time limit.
- Installing the package downloads its build tool, `hatchling`, without a hash check. The
  packages in `requirements.lock` are checked.

A wrong score or failure label is not a security problem, so please open a normal issue
for it. Problems in BIRD's own data or code are best reported to BIRD.
