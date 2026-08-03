#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
HERMES_BIN="${HERMES_BIN:-$(command -v hermes || true)}"
HERMES_HOME_ROOT="${PRIVATE_COUNCIL_HERMES_HOME:-$ROOT_DIR/.runtime/hermes}"
MODEL="${PRIVATE_COUNCIL_MODEL:-deepseek-v4-flash}"
MODEL_BASE_URL="${PRIVATE_COUNCIL_MODEL_BASE_URL:-https://api.deepseek.com}"
MODEL_API_KEY="${PRIVATE_COUNCIL_MODEL_API_KEY:-${API_KEY:-}}"

if [[ -z "$HERMES_BIN" ]]; then
  echo "hermes was not found on PATH" >&2
  exit 1
fi

mkdir -p "$HERMES_HOME_ROOT"

if python3 -c 'import yaml' >/dev/null 2>&1; then
  YAML_PYTHON=(python3)
elif command -v uv >/dev/null 2>&1; then
  YAML_PYTHON=(uv run --with pyyaml --no-project python)
else
  echo "PyYAML or uv is required to write the Hermes tool allowlist" >&2
  exit 1
fi

for profile in participant-a participant-b participant-c participant-d; do
  profile_dir="$HERMES_HOME_ROOT/profiles/$profile"
  if [[ ! -d "$profile_dir" ]]; then
    HERMES_HOME="$HERMES_HOME_ROOT" "$HERMES_BIN" profile create "$profile" --no-alias --no-skills --description "Private Council participant agent; represents only one travel participant." >/dev/null
  fi

  server_key="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
  case "$profile" in
    participant-a) port=8651 ;;
    participant-b) port=8652 ;;
    participant-c) port=8653 ;;
    participant-d) port=8654 ;;
  esac

  PROFILE_DIR="$profile_dir" PROFILE_NAME="$profile" SERVER_KEY="$server_key" PROFILE_PORT="$port" MODEL_NAME="$MODEL" MODEL_BASE_URL="$MODEL_BASE_URL" MODEL_API_KEY="$MODEL_API_KEY" python3 - <<'PY'
import os
from pathlib import Path

profile_dir = Path(os.environ["PROFILE_DIR"])
env_text = "\n".join(
    [
        "API_SERVER_ENABLED=true",
        "API_SERVER_HOST=127.0.0.1",
        f"API_SERVER_PORT={os.environ['PROFILE_PORT']}",
        f"API_SERVER_KEY={os.environ['SERVER_KEY']}",
        f"API_SERVER_MODEL_NAME={os.environ['PROFILE_NAME']}",
        f"OPENAI_BASE_URL={os.environ['MODEL_BASE_URL']}",
        f"OPENAI_API_KEY={os.environ['MODEL_API_KEY']}",
        "",
    ]
)
profile_dir.joinpath(".env").write_text(env_text, encoding="utf-8")
profile_dir.joinpath(".env").chmod(0o600)
PY

  # Copy the versioned app Skill after profile creation. This is data owned by
  # the application; the Hermes runtime still owns Profile/Session/Memory.
  mkdir -p "$profile_dir/skills/private-participant"
  cp "$ROOT_DIR/profiles/private-participant/SOUL.md" "$profile_dir/SOUL.md"
  cp "$ROOT_DIR/profiles/private-participant/SKILL.md" "$profile_dir/skills/private-participant/SKILL.md"
  chmod 600 "$profile_dir/SOUL.md" "$profile_dir/.env"

  HERMES_HOME="$HERMES_HOME_ROOT" "$HERMES_BIN" -p "$profile" config set model.provider custom >/dev/null
  HERMES_HOME="$HERMES_HOME_ROOT" "$HERMES_BIN" -p "$profile" config set model.default "$MODEL" >/dev/null
  HERMES_HOME="$HERMES_HOME_ROOT" "$HERMES_BIN" -p "$profile" config set model.base_url "$MODEL_BASE_URL" >/dev/null
  HERMES_HOME="$HERMES_HOME_ROOT" "$HERMES_BIN" -p "$profile" config set toolsets "[]" >/dev/null
  HERMES_HOME="$HERMES_HOME_ROOT" "$HERMES_BIN" -p "$profile" config set platform_toolsets.api_server "[]" >/dev/null
  HERMES_HOME="$HERMES_HOME_ROOT" "$HERMES_BIN" -p "$profile" config set agent.max_turns 12 >/dev/null
  PROFILE_CONFIG="$profile_dir/config.yaml" "${YAML_PYTHON[@]}" - "$profile_dir/config.yaml" <<'PY'
import sys
from pathlib import Path

import yaml

path = Path(sys.argv[1])
config = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
config["toolsets"] = []
config.setdefault("platform_toolsets", {})["api_server"] = []
path.write_text(yaml.safe_dump(config, sort_keys=False, allow_unicode=True), encoding="utf-8")
PY
  HERMES_HOME="$HERMES_HOME_ROOT" "$HERMES_BIN" -p "$profile" gateway install --no-start-now --no-start-on-login >/dev/null
done

ENV_FILE="$ROOT_DIR/.runtime/private-council.env" HERMES_HOME_ROOT="$HERMES_HOME_ROOT" MODEL="$MODEL" MODEL_API_KEY="$MODEL_API_KEY" python3 - <<'PY'
import os
import secrets
import shlex
from pathlib import Path

root = Path(os.environ["HERMES_HOME_ROOT"])
lines = [
    f"PRIVATE_COUNCIL_HERMES_HOME={shlex.quote(str(root))}",
    "PRIVATE_COUNCIL_AGENT_MODE=hermes",
    f"PRIVATE_COUNCIL_AGENT_MODEL={shlex.quote(os.environ['MODEL'])}",
]
for suffix, profile in (("A", "participant-a"), ("B", "participant-b"), ("C", "participant-c"), ("D", "participant-d")):
    port = {"A": 8651, "B": 8652, "C": 8653, "D": 8654}[suffix]
    profile_env = root / "profiles" / profile / ".env"
    values = {}
    for line in profile_env.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key] = value
    lines.extend(
        [
            f"PRIVATE_COUNCIL_PARTICIPANT_{suffix}_URL={shlex.quote(f'http://127.0.0.1:{port}')}",
            f"PRIVATE_COUNCIL_PARTICIPANT_{suffix}_API_KEY={shlex.quote(values.get('API_SERVER_KEY', ''))}",
        ]
    )
path = Path(os.environ["ENV_FILE"])
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text("\n".join(lines) + "\n", encoding="utf-8")
path.chmod(0o600)
PY

echo "Created four project-scoped Hermes Profiles under $HERMES_HOME_ROOT."
if [[ -z "$MODEL_API_KEY" ]]; then
  echo "No upstream model credential was written; set PRIVATE_COUNCIL_MODEL_API_KEY before real evaluation."
fi
echo "Run scripts/start_profiles.sh, then source .runtime/private-council.env before starting the app."
