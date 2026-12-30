#!/usr/bin/env bash
# Set a new PIN on production's site-admin account, from this Mac, when it has been forgotten.
# Run by the owner, by hand, as docs/runbooks/site-admin-pin.md says. It asks for the PIN
# twice, hidden; nothing secret goes on the command line, and nothing secret is printed.
#
#   scripts/recover-site-admin-pin.sh                    a PIN of 6 to 12 digits
#   scripts/recover-site-admin-pin.sh --after-rollback   four digits, for a rolled-back API
set -euo pipefail

ROOT="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
PYTHON="$HOME/.cache/the-coupon/ci-local-venv/bin/python"

if [[ ! -t 0 || ! -t 1 ]]; then
  echo "Run this yourself, in a terminal: it asks for a PIN and will not take one any other way." >&2
  exit 2
fi
if [[ ! -x "$PYTHON" ]]; then
  echo "The gate's Python is missing at $PYTHON. Run scripts/ci-local.sh once to build it." >&2
  exit 2
fi

# Production's project, environment and api service, always explicit: the CLI's own default
# link is staging.
PATH="$HOME/.nvm/versions/node/v24.24.0/bin:$PATH" exec /opt/homebrew/bin/railway run --no-local \
  --project e030ebe3-e7fc-43c9-9478-4e80cafaa126 \
  --environment 8f18cb49-5137-4557-900a-031bcab4ac38 \
  --service d59f4f17-3e7d-4b3b-bf40-30620150fa2f \
  -- "$PYTHON" -I "$ROOT/scripts/recover-site-admin-pin.py" "$@"
