#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
HERMES_BIN="${HERMES_BIN:-$(command -v hermes || true)}"
HERMES_HOME_ROOT="${PRIVATE_COUNCIL_HERMES_HOME:-$ROOT_DIR/.runtime/hermes}"

if [[ -z "$HERMES_BIN" ]]; then echo "hermes was not found on PATH" >&2; exit 1; fi

for profile in participant-a participant-b participant-c participant-d; do
  HERMES_HOME="$HERMES_HOME_ROOT" "$HERMES_BIN" -p "$profile" gateway stop || true
done

echo "Stopped only the four Private Council Profile gateways under $HERMES_HOME_ROOT."
