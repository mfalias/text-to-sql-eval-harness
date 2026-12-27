#!/usr/bin/env bash
# Fetch the BIRD corpora into data/. Nothing here is committed — see
# docs/corpus.md and corpus-manifest/ for how a fetch is verified.
#
# Usage:  ./scripts/fetch_corpus.sh [--verify-only]
#
# --verify-only re-checksums what is already on disk against
# corpus-manifest/, checks the mini_dev clone against its pinned commit, and
# exits non-zero on any mismatch.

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
# check_parity.py runs code from that repo, so the clone is pinned to one commit.
MINI_DEV_PIN="$MANIFEST_DIR/mini_dev.commit"
CHECK_MINI_DEV="$REPO_ROOT/scripts/check_mini_dev.sh"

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
  bash "$CHECK_MINI_DEV" "$RAW/mini_dev" "$MINI_DEV_PIN"
  echo "OK — on-disk corpus matches the committed manifest."
  exit 0
fi

# ---- full dev (primary suite) --------------------------------------------
fetch "$DEV_URL" "$RAW/dev.zip"

# ---- mini-dev (parity fixture only; see docs/corpus.md) -------------------
fetch "$MINI_DEV_URL" "$RAW/minidev.zip"

# Official evaluation scripts — what we check our scorer against. Built in a
# temporary folder and moved into place only after it passes the check, so a
# failed or interrupted fetch never leaves a half-made clone behind.
if [[ ! -e "$RAW/mini_dev" ]]; then
  pinned="$(cat "$MINI_DEV_PIN")"
  echo "fetching Mini-Dev repo (evaluation scripts) at $pinned from $MINI_DEV_REPO"
  tmp="$(mktemp -d "$RAW/mini_dev.tmp.XXXXXX")"
  trap 'rm -rf "$tmp"' EXIT
  git init -q "$tmp"
  git -C "$tmp" fetch -q --depth 1 "$MINI_DEV_REPO" "$pinned"
  git -C "$tmp" checkout -q --detach FETCH_HEAD
  bash "$CHECK_MINI_DEV" "$tmp" "$MINI_DEV_PIN"
  mv "$tmp" "$RAW/mini_dev"
  trap - EXIT
else
  echo "mini_dev repo already present — checking it"
  bash "$CHECK_MINI_DEV" "$RAW/mini_dev" "$MINI_DEV_PIN"
fi

cat <<EOF

Fetched into $RAW. Nothing is unpacked yet. Next, from the repo root:

  (cd data/raw && shasum -a 256 -c ../../corpus-manifest/archives.sha256)
  unzip data/raw/dev.zip -d data/bird
  unzip data/bird/dev_20240627/dev_databases.zip -d data/bird/dev_20240627
  unzip data/raw/minidev.zip -d data
  ./scripts/fetch_corpus.sh --verify-only
EOF
