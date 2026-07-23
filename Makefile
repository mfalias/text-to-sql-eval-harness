.PHONY: help corpus verify-corpus install test lint

help:
	@grep -E '^[a-z-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  %-16s %s\n", $$1, $$2}'

install:  ## install the package + dev deps
	pip install -e ".[dev]"

corpus:  ## fetch the BIRD corpora into data/ (not committed)
	./scripts/fetch_corpus.sh

verify-corpus:  ## re-checksum data/ against corpus-manifest/
	./scripts/fetch_corpus.sh --verify-only

test:  ## run the test suite
	pytest -q

lint:  ## ruff + mypy
	ruff check src tests
	mypy src
