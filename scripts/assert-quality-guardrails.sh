#!/usr/bin/env bash
# Refuse a batch that changes the machinery used to judge that same batch.
#
# ci-local.sh executes this file from local main, not from the working tree. Keep
# every trust decision here: a branch may propose the next version of the guard,
# but it cannot use that proposal to approve itself.
set -uo pipefail

ROOT="${COUPON_GUARD_ROOT:-$(git -C "$(dirname "$0")" rev-parse --show-toplevel)}"
BASE_REF="main"
COUNTS_FILE="scripts/ci-test-counts.env"

if ! git -C "$ROOT" show-ref --verify --quiet "refs/heads/$BASE_REF"; then
  echo "quality guardrails: cannot compare this batch because local main is missing" >&2
  exit 2
fi

changed="$({
  git -C "$ROOT" diff --name-only "$BASE_REF" --
  git -C "$ROOT" ls-files --others --exclude-standard
} | sort -u)"

branch="$(git -C "$ROOT" symbolic-ref --short HEAD 2>/dev/null || true)"
bootstrap=false
if [[ "$branch" == feat/batch-152-* ]] \
   && git -C "$ROOT" show "$BASE_REF:docs/BUILD_PLAN.md" \
      | grep -qE '^- \[ \] \*\*Batch 152 '; then
  bootstrap=true
fi

# Owner approvals live in a data file, read from main (Batch 297). Before that they were
# tables inside this script, so every approval commit edited a protected file and turned
# main's CI red by design, which taught everyone to ignore a red main. Reading the file from
# BASE_REF, never the working tree, keeps the old property: a branch cannot approve itself.
# The matching BUILD_PLAN row must also be open on main and quote every approved path, so
# neither the approval nor the evidence can be supplied by the branch they approve.
APPROVALS_FILE="scripts/gate-approvals.txt"
approvals="$(git -C "$ROOT" show "$BASE_REF:$APPROVALS_FILE" 2>/dev/null || true)"

# approval_field <kind> <batch>: the third field of every matching line, one per line.
approval_field() {
  local kind batch rest
  while read -r kind batch rest; do
    [[ "$kind" == "$1" && "$batch" == "$2" && -n "$rest" ]] && printf '%s\n' "$rest"
  done <<<"$approvals"
  return 0
}

# Owner-approved gate maintenance: the protected paths this batch may change.
approved_gate_maintenance() {
  approval_field gate "$1" | tr '\n' ' ' | sed -E 's/ +$//'
}

# An expected-value change is still a weakening until the owner has approved the
# exact old oracle that may be replaced. Keep these fingerprints in trusted main,
# bind them to an open BUILD_PLAN row and an exact file list, and ignore only the
# named removed lines. Every other removed test, assertion or expectation remains
# a hard failure, including another removal from the same file.
approved_removed_oracles() {
  approval_field oracle "$1"
}

approved_oracle_paths() {
  approval_field oracle-path "$1" | tr '\n' ' ' | sed -E 's/ +$//'
}

main_batch_row() {
  local batch="$1"
  git -C "$ROOT" show "$BASE_REF:docs/BUILD_PLAN.md" | awk -v batch="$batch" '
    $0 ~ "^- \\[[ x]\\] \\*\\*Batch " batch " " { found=1 }
    found && seen && $0 ~ "^- \\[[ x]\\] \\*\\*Batch [0-9]+ " { exit }
    found { print; seen=1 }
  '
}

branch_batch="$(printf '%s' "$branch" | sed -nE 's#^(feat|fix|chore)/batch-([0-9]+)-.*#\2#p')"
approved=""
if [[ -n "$branch_batch" ]]; then
  row="$(main_batch_row "$branch_batch")"
  candidate="$(approved_gate_maintenance "$branch_batch")"
  if printf '%s\n' "$row" | grep -qE "^- \[ \] \*\*Batch $branch_batch " \
     && printf '%s\n' "$row" | grep -qF '**Gate maintenance approved' \
     && [[ -n "$candidate" ]]; then
    approval_complete=true
    for path in $candidate; do
      if ! printf '%s\n' "$row" | grep -qF "\`$path\`"; then
        approval_complete=false
      fi
    done
    if [[ "$approval_complete" == true ]]; then
      approved="$candidate"
    fi
  fi
fi

approved_oracles=""
if [[ -n "$branch_batch" ]]; then
  row="$(main_batch_row "$branch_batch")"
  oracle_candidate="$(approved_removed_oracles "$branch_batch")"
  oracle_paths="$(approved_oracle_paths "$branch_batch")"
  if printf '%s\n' "$row" | grep -qE "^- \[ \] \*\*Batch $branch_batch " \
     && printf '%s\n' "$row" | grep -qF '**Oracle changes approved' \
     && [[ -n "$oracle_candidate" && -n "$oracle_paths" ]]; then
    approval_complete=true
    for path in $oracle_paths; do
      if ! printf '%s\n' "$row" | grep -qF "\`$path\`"; then
        approval_complete=false
      fi
    done
    if [[ "$approval_complete" == true ]]; then
      approved_oracles="$oracle_candidate"
    fi
  fi
fi

# The lint config is protected under any name ESLint reads (Batch 317, 29 Dec 2026): a nested
# or renamed eslint.config.* would loosen the rules as surely as an edit to the web's one.
is_protected() {
  case "$1" in
    .github/workflows/ci.yml|apps/api/pyproject.toml|apps/api/requirements-dev.txt|\
    apps/web/package.json|apps/web/playwright.prod-bundle.config.ts|apps/web/vite.config.ts|\
    scripts/assert-quality-guardrails.sh|scripts/check-closeout-safety.sh|\
    scripts/check-deploy-drift.sh|scripts/check-migration-recovery.sh|scripts/ci-local.sh|\
    scripts/run-prod-bundle-smoke.sh|docs/agent-commands/phase-closeout.md|AGENTS.md|*/AGENTS.md|\
    conftest.py|*/conftest.py|pytest.ini|*/pytest.ini|mypy.ini|*/mypy.ini|\
    .mypy.ini|*/.mypy.ini|ruff.toml|*/ruff.toml|.ruff.toml|*/.ruff.toml|\
    setup.cfg|*/setup.cfg|.eslintrc*|*/.eslintrc*|.eslintignore|*/.eslintignore|\
    eslint.config.*|*/eslint.config.*|\
    vitest.config.*|*/vitest.config.*|tsconfig*.json|*/tsconfig*.json)
      return 0
      ;;
  esac
  return 1
}

# Approvals are recorded by a commit straight to main, never by the batch they approve.
if [[ -n "$branch_batch" ]] && printf '%s\n' "$changed" | grep -qxF "$APPROVALS_FILE"; then
  echo "quality guardrails: FAIL — a batch branch changes $APPROVALS_FILE" >&2
  echo "Owner approvals are committed to main on their own, before the batch is gated." >&2
  exit 1
fi

protected_changed=""
while IFS= read -r path; do
  [[ -z "$path" ]] && continue
  if is_protected "$path"; then
    protected_changed+="$path"$'\n'
  fi
done <<<"$changed"

unapproved=""
while IFS= read -r path; do
  [[ -z "$path" ]] && continue
  case " $approved " in
    *" $path "*) ;;
    *) unapproved+="$path"$'\n' ;;
  esac
done <<<"$protected_changed"

if [[ -n "$unapproved" && "$bootstrap" != true ]]; then
  echo "quality guardrails: FAIL — this batch changes its own gate or lint/type configuration:" >&2
  printf '  %s\n' $unapproved >&2
  echo "Move that work to an explicitly approved gate-maintenance batch." >&2
  exit 1
fi

# Explicit bypass markers and removed oracles can preserve exact test counts
# while making the suite green. New tests and stronger assertions remain free
# to land; weakening an existing oracle requires an owner decision.
added_lines=""
removed_test_lines=""
while IFS= read -r path; do
  [[ -z "$path" ]] && continue
  case "$path" in
    apps/api/src/*|apps/api/tests/*|apps/web/src/*|apps/web/e2e/*) ;;
    *) continue ;;
  esac
  if git -C "$ROOT" ls-files --error-unmatch -- "$path" >/dev/null 2>&1; then
    added_lines+="$(git -C "$ROOT" diff --unified=0 "$BASE_REF" -- "$path" \
      | sed -nE '/^\+\+\+ /d; /^\+/{s/^\+//;p;}')"$'\n'
    case "$path" in
      apps/api/tests/*|apps/web/src/test/*|apps/web/src/*/__tests__/*|apps/web/e2e/*)
        removed_lines="$(git -C "$ROOT" diff --unified=0 "$BASE_REF" -- "$path" \
          | sed -nE '/^--- /d; /^-/{s/^-//;p;}')"
        while IFS= read -r line; do
          [[ -z "$line" ]] && continue
          trimmed="$(printf '%s\n' "$line" | sed -E 's/^[[:space:]]+//; s/[[:space:]]+$//')"
          fingerprint="$path|$trimmed"
          if [[ -n "$approved_oracles" ]] \
             && printf '%s\n' "$approved_oracles" | grep -Fxq -- "$fingerprint"; then
            continue
          fi
          removed_test_lines+="$line"$'\n'
        done <<<"$removed_lines"
        ;;
    esac
  elif [[ -f "$ROOT/$path" ]]; then
    added_lines+="$(cat "$ROOT/$path")"$'\n'
  fi
done <<<"$changed"

if printf '%s\n' "$added_lines" | grep -Eq \
  'pytest\.mark\.(skip|xfail)|# *type: *ignore|# *noqa|eslint-disable|(^|[^[:alnum:]_])(it|test|describe)\.(skip|todo|only)\(|expect\(true\)\.toBe\(true\)|status_code +in +\([^)]*,[^)]*\)'; then
  echo "quality guardrails: FAIL — the diff adds a recorded test, type or lint bypass" >&2
  exit 1
fi

# A browser story's check usually reads `await expect(` or `await expect.poll(`, and the longer
# polls put `await expect` on a line of its own (Batch 317, 29 Dec 2026). The pattern reads one
# line at a time: a change to only an inner or closing line of a longer check is not seen.
if printf '%s\n' "$removed_test_lines" | grep -Eq \
  '^[[:space:]]*((async +)?def +test_|assert +|(await +)?expect(\.[[:alnum:]_]+)?\(|await +expect[[:space:]]*$|(it|test|describe)(\.(each|only))?\()'; then
  echo "quality guardrails: FAIL — the diff removes a test, assertion or expectation" >&2
  echo "Changing an existing oracle requires an owner decision; add stronger coverage instead." >&2
  exit 1
fi

read_count() {
  local file="$1" key="$2"
  sed -nE "s/^${key}=([0-9]+)$/\\1/p" "$file"
}

if [[ -e "$ROOT/$COUNTS_FILE" ]]; then
  current_backend="$(read_count "$ROOT/$COUNTS_FILE" BACKEND_TEST_COUNT)"
  current_frontend="$(read_count "$ROOT/$COUNTS_FILE" FRONTEND_TEST_COUNT)"
  if [[ -z "$current_backend" || -z "$current_frontend" ]]; then
    echo "quality guardrails: FAIL — $COUNTS_FILE must contain numeric backend and frontend counts" >&2
    exit 1
  fi
else
  echo "quality guardrails: FAIL — $COUNTS_FILE is missing" >&2
  exit 1
fi

if git -C "$ROOT" cat-file -e "$BASE_REF:$COUNTS_FILE" 2>/dev/null; then
  baseline="$(mktemp -t coupon-test-counts-XXXXXX)"
  trap 'rm -f "$baseline"' EXIT
  git -C "$ROOT" show "$BASE_REF:$COUNTS_FILE" >"$baseline"
  base_backend="$(read_count "$baseline" BACKEND_TEST_COUNT)"
  base_frontend="$(read_count "$baseline" FRONTEND_TEST_COUNT)"
  if [[ -z "$base_backend" || -z "$base_frontend" ]]; then
    echo "quality guardrails: FAIL — main has an invalid $COUNTS_FILE" >&2
    exit 1
  fi
  if (( current_backend < base_backend || current_frontend < base_frontend )); then
    echo "quality guardrails: FAIL — test-count baselines may rise, never fall" >&2
    echo "  backend: $base_backend -> $current_backend" >&2
    echo "  frontend: $base_frontend -> $current_frontend" >&2
    exit 1
  fi
  if (( current_backend > base_backend )) \
     && ! printf '%s\n' "$changed" | grep -qE '^apps/api/tests/'; then
    echo "quality guardrails: FAIL — the backend test ratchet rose without a backend test change" >&2
    exit 1
  fi
  if (( current_frontend > base_frontend )) \
     && ! printf '%s\n' "$changed" | grep -qE '^apps/web/(src/test/|src/.*/__tests__/|e2e/)'; then
    echo "quality guardrails: FAIL — the frontend test ratchet rose without a frontend test change" >&2
    exit 1
  fi
elif [[ "$bootstrap" != true ]]; then
  echo "quality guardrails: FAIL — only Batch 152 may introduce $COUNTS_FILE" >&2
  exit 1
fi

if [[ "$bootstrap" == true && -n "$protected_changed" ]]; then
  echo "quality guardrails: PASS — Batch 152 bootstrap changes are explicitly in scope"
elif [[ -n "$protected_changed" ]]; then
  echo "quality guardrails: PASS — Batch $branch_batch's owner-approved gate maintenance changes:"
  printf '  %s\n' $protected_changed
else
  echo "quality guardrails: PASS — gate and lint/type configuration unchanged"
fi
if [[ -n "$approved_oracles" ]]; then
  echo "quality guardrails: Batch $branch_batch owner-approved exact oracle replacements applied"
fi
echo "quality guardrails: expected tests — backend $current_backend · frontend $current_frontend"
