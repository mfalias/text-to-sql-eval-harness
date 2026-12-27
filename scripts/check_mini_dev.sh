#!/usr/bin/env bash
# Check that a mini_dev clone is at the pinned commit and unchanged.
#
# Usage:  ./scripts/check_mini_dev.sh CLONE_DIR PIN_FILE
#
# scripts/check_parity.py imports the official scorer from this clone, which
# runs its code. Exits 0 if the clone matches the pin, and 1 with the reason on
# stderr if it does not or if that cannot be established. Changes nothing.

set -euo pipefail

# Set by git when it runs a hook; they would point the commands below elsewhere.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE

refuse() {
  printf 'mini_dev check: %s\n' "$1" >&2
  exit 1
}

[[ $# -eq 2 ]] || refuse "usage: check_mini_dev.sh CLONE_DIR PIN_FILE"
clone="$1"
pin_file="$2"

[[ -f "$pin_file" ]] || refuse "pin file not found: $pin_file"
pinned="$(cat "$pin_file")" || refuse "cannot read the pin file: $pin_file"
[[ "$pinned" =~ ^[0-9a-f]{40}$ ]] \
  || refuse "the pin file must hold one full commit hash: $pin_file"

[[ -d "$clone" ]] || refuse "clone not found: $clone"

# Without a repo of its own, git would answer for whichever repo is above it.
prefix="$(git -C "$clone" rev-parse --show-prefix 2>/dev/null)" \
  || refuse "$clone is not its own git repo"
[[ -z "$prefix" ]] || refuse "$clone is not its own git repo"

actual="$(git -C "$clone" rev-parse --verify HEAD)" \
  || refuse "cannot read the commit of $clone"
[[ "$actual" == "$pinned" ]] || refuse "$clone is at $actual, expected $pinned
Move that folder away and rerun scripts/fetch_corpus.sh."

edited="$(git --no-optional-locks -C "$clone" status --porcelain --untracked-files=no)" \
  || refuse "cannot read the state of $clone"
[[ -z "$edited" ]] || refuse "$clone has edited tracked files:
$edited"

# No exclude option, so ignored files are listed too. The list is filtered here
# and not with grep, so a git failure cannot be mistaken for an empty list.
others="$(git -C "$clone" ls-files --others -- evaluation)" \
  || refuse "cannot list the untracked files in $clone"
stray=""
while IFS= read -r path; do
  case "$path" in
    "" | */__pycache__/*) ;;
    *) stray="$stray$path"$'\n' ;;
  esac
done <<< "$others"
[[ -z "$stray" ]] || refuse "$clone has untracked files in evaluation/:
$stray"

echo "mini_dev clone is unchanged at the pinned commit $pinned"
