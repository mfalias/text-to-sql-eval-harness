.PHONY: help corpus verify-corpus suites fixtures agent-smoke parity install test lint

help:
	@grep -E '^[a-z-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  %-16s %s\n", $$1, $$2}'

# requirements.lock was made with Python 3.13.
install:  ## create .venv, then install the locked packages and this one
	python3 -m venv .venv
	./.venv/bin/python -m pip install --require-hashes -r requirements.lock
	./.venv/bin/python -m pip install --no-deps -e .

corpus:  ## fetch the BIRD corpora into data/ (not committed)
	./scripts/fetch_corpus.sh

verify-corpus:  ## re-checksum data/ against corpus-manifest/
	./scripts/fetch_corpus.sh --verify-only

suites:  ## rebuild the frozen suite manifests (deterministic)
	./.venv/bin/python scripts/build_suites.py

fixtures:  ## regenerate the committed mock-provider fixtures (deterministic)
	./.venv/bin/python scripts/build_fixtures.py

agent-smoke:  ## run the specimen agent over smoke (mock provider; SYNTHETIC, not quotable)
	./.venv/bin/python scripts/run_agent.py --suite smoke --run-id smoke

taxonomy:  ## label failures + tool-call metrics over the smoke run (offline, no model)
	./.venv/bin/python scripts/run_taxonomy.py --run smoke

parity:  ## check our scorer against BIRD's evaluation_ex.py
	./.venv/bin/python scripts/check_parity.py --suite parity-full

test:  ## run the test suite
	./.venv/bin/python -m pytest -q

lint:  ## ruff + mypy
	./.venv/bin/ruff check src tests
	./.venv/bin/mypy src
