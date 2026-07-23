#!/usr/bin/env bash
# Fetch the BIRD corpora into data/. Nothing here is committed — see
# docs/corpus.md and corpus-manifest/ for how a fetch is verified.
#
# Usage:  ./scripts/fetch_corpus.sh [--verify-only]
#
# --verify-only re-checksums what is already on disk against
# corpus-manifest/ and exits non-zero on any mismatch.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RAW="$REPO_ROOT/data/raw"
EXTRACTED="$REPO_ROOT/data/bird"
MANIFEST_DIR="$REPO_ROOT/corpus-manifest"

# Source of truth for the dev archive. Confirmed against bird-bench.github.io
# on 2026-07-23. If this 404s, DO NOT guess a replacement URL — check the site,
# because the project has moved hosting and re-cut the dev split before.
DEV_URL="https://bird-bench.oss-cn-beijing.aliyuncs.com/dev.zip"
MINI_DEV_REPO="https://github.com/bird-bench/mini_dev.git"

mkdir -p "$RAW" "$EXTRACTED" "$MANIFEST_DIR"

verify() {
  local manifest="$MANIFEST_DIR/$1"
  local base_dir="$2"
  if [[ ! -f "$manifest" ]]; then
    echo "no manifest at $manifest — nothing to verify against" >&2
    return 1
  fi
  echo "verifying against $(basename "$manifest") ..."
  ( cd "$base_dir" && shasum -a 256 -c "$manifest" )
}

if [[ "${1:-}" == "--verify-only" ]]; then
  verify archives.sha256 "$RAW"
  verify databases.sha256 "$EXTRACTED"
  echo "OK — on-disk corpus matches the committed manifest."
  exit 0
fi

# ---- full dev -------------------------------------------------------------
if [[ ! -f "$RAW/dev.zip" ]]; then
  echo "fetching full dev from $DEV_URL"
  curl -fL --retry 3 --retry-delay 5 -o "$RAW/dev.zip.part" "$DEV_URL"
  mv "$RAW/dev.zip.part" "$RAW/dev.zip"
else
  echo "dev.zip already present — skipping download"
fi

# ---- mini-dev (parity fixture only; see docs/corpus.md) -------------------
if [[ ! -d "$RAW/mini_dev" ]]; then
  echo "fetching Mini-Dev from $MINI_DEV_REPO"
  git clone --depth 1 "$MINI_DEV_REPO" "$RAW/mini_dev"
else
  echo "mini_dev already present — skipping clone"
fi

echo
echo "Fetched into $RAW. Next: scripts/extract_corpus.sh, then"
echo "  ./scripts/fetch_corpus.sh --verify-only"
