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

# Mini-Dev's DATA is not in the git repo — that repo carries only a pointer
# README. The archive is a separate ~763MB download. The repo is still worth
# cloning for the official evaluation scripts we check parity against.
MINI_DEV_URL="https://bird-bench.oss-cn-beijing.aliyuncs.com/minidev.zip"
MINI_DEV_REPO="https://github.com/bird-bench/mini_dev.git"

# The Aliyun origin drops long transfers (observed: curl 56 at 96% of a 763MB
# file, twenty minutes in). Always resume rather than restart — `-C -` plus
# --retry-all-errors, which unlike bare --retry also retries a mid-body recv
# failure. Without -C -, a retry restarts from zero and can loop indefinitely.
fetch() {
  local url="$1" out="$2"
  if [[ -f "$out" ]]; then
    echo "$(basename "$out") already present — skipping"
    return 0
  fi
  echo "fetching $(basename "$out") from $url"
  curl -fL -C - --retry 5 --retry-delay 5 --retry-all-errors -o "$out.part" "$url"
  mv "$out.part" "$out"
}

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

# ---- full dev (primary suite) --------------------------------------------
fetch "$DEV_URL" "$RAW/dev.zip"

# ---- mini-dev (parity fixture only; see docs/corpus.md) -------------------
fetch "$MINI_DEV_URL" "$RAW/minidev.zip"

# Official evaluation scripts — what we check our scorer against.
if [[ ! -d "$RAW/mini_dev" ]]; then
  echo "cloning Mini-Dev repo (evaluation scripts) from $MINI_DEV_REPO"
  git clone --depth 1 "$MINI_DEV_REPO" "$RAW/mini_dev"
else
  echo "mini_dev repo already present — skipping clone"
fi

echo
echo "Fetched into $RAW. Next: scripts/extract_corpus.sh, then"
echo "  ./scripts/fetch_corpus.sh --verify-only"
