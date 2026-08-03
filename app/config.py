from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class HermesBinding:
    profile_name: str
    base_url: str
    api_key: str
    api_url_env: str
    api_key_env: str


@dataclass(frozen=True)
class Settings:
    database_path: Path
    ui_session_secret: bytes
    agent_model: str
    hermes_timeout_seconds: float
    agent_mode: str
    bindings: dict[str, HermesBinding]


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def load_settings() -> Settings:
    db_path = Path(_env("PRIVATE_COUNCIL_DB", str(PROJECT_ROOT / "data" / "private-council.db"))).expanduser()
    raw_secret = _env("PRIVATE_COUNCIL_UI_SESSION_SECRET")
    session_secret = raw_secret.encode("utf-8") if raw_secret else secrets.token_bytes(32)
    bindings: dict[str, HermesBinding] = {}
    for suffix, profile in (("A", "participant-a"), ("B", "participant-b"), ("C", "participant-c"), ("D", "participant-d")):
        url_env = f"PRIVATE_COUNCIL_PARTICIPANT_{suffix}_URL"
        key_env = f"PRIVATE_COUNCIL_PARTICIPANT_{suffix}_API_KEY"
        bindings[profile] = HermesBinding(
            profile_name=profile,
            base_url=_env(url_env).rstrip("/"),
            api_key=_env(key_env),
            api_url_env=url_env,
            api_key_env=key_env,
        )
    try:
        timeout = float(_env("PRIVATE_COUNCIL_HERMES_TIMEOUT_SECONDS", "45"))
    except ValueError:
        timeout = 45.0
    return Settings(
        database_path=db_path,
        ui_session_secret=session_secret,
        agent_model=_env("PRIVATE_COUNCIL_AGENT_MODEL", "private-participant"),
        hermes_timeout_seconds=max(5.0, min(timeout, 180.0)),
        agent_mode=_env("PRIVATE_COUNCIL_AGENT_MODE", "hermes").lower(),
        bindings=bindings,
    )
