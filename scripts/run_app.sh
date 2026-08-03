#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"
if [[ -f .runtime/private-council.env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .runtime/private-council.env
  set +a
fi
exec uv run uvicorn app.main:app --host "${PRIVATE_COUNCIL_HOST:-127.0.0.1}" --port "${PRIVATE_COUNCIL_PORT:-8788}"
