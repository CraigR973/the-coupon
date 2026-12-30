#!/usr/bin/env bash
# Batch 297 (December 2026 review, SP286-07). Refuse text this branch adds that carries a
# member's name or id from a private list.
#
# The repository is public and every push publishes it. Two members' full names reached the
# tree again after Batch 155's sweep, because nothing checked. The list itself must never be
# committed, so it lives in a gitignored file on the owner's Mac, one name or id per line
# (blank lines and # comments ignored):
#
#   .local/private-names.txt      (or COUPON_PRIVATE_NAMES=<path>)
#
# Checked: every line this branch adds against main (committed, staged or not), and every
# untracked file, case-insensitively. Prints only the paths that hit, never a value.
#
# Exit 0: nothing found, or no list on this machine (CI has none; said so, not hidden).
# Exit 1: a listed name or id is in the branch's text.
set -uo pipefail

ROOT="${COUPON_NAMES_ROOT:-$(git -C "$(dirname "$0")" rev-parse --show-toplevel)}"
LIST="${COUPON_PRIVATE_NAMES:-$ROOT/.local/private-names.txt}"
BASE="${1:-main}"

patterns="$(mktemp -t coupon-names-XXXXXX)"
trap 'rm -f "$patterns"' EXIT
if [[ -f "$LIST" ]]; then
  grep -vE '^[[:space:]]*(#|$)' "$LIST" | sed -E 's/^[[:space:]]+//; s/[[:space:]]+$//' >"$patterns"
fi
if [[ ! -s "$patterns" ]]; then
  echo "private names: SKIP — no list at $LIST (it is kept only on the owner's Mac)"
  exit 0
fi

hits=()
while IFS= read -r path; do
  [[ -z "$path" || "$path" == .local/* ]] && continue
  if git -C "$ROOT" ls-files --error-unmatch -- "$path" >/dev/null 2>&1; then
    text="$(git -C "$ROOT" diff --unified=0 "$BASE" -- "$path" | sed -nE '/^\+\+\+ /d; /^\+/{s/^\+//;p;}')"
  elif [[ -f "$ROOT/$path" ]]; then
    text="$(cat "$ROOT/$path")"
  else
    continue
  fi
  if [[ -n "$text" ]] && printf '%s\n' "$text" | grep -qaiF -f "$patterns"; then
    hits+=("$path")
  fi
done < <({
  git -C "$ROOT" diff --name-only "$BASE" --
  git -C "$ROOT" ls-files --others --exclude-standard
} | sort -u)

if (( ${#hits[@]} )); then
  echo "private names: FAIL — a listed member name or id is in this branch's text:" >&2
  printf '  %s\n' "${hits[@]}" >&2
  echo "Replace it with a role (\"a member\", \"Member C\"); the repository is public." >&2
  exit 1
fi
echo "private names: PASS — $(wc -l <"$patterns" | tr -d ' ') listed values, none in this branch's text"
