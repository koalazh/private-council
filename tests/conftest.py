from __future__ import annotations

from pathlib import Path

import pytest

from app.config import HermesBinding, Settings
from app.db import Database
from app.service import PrivateCouncilService


def build_settings(tmp_path: Path, *, mode: str = "fixture") -> Settings:
    bindings = {
        profile: HermesBinding(
            profile_name=profile,
            base_url="",
            api_key="",
            api_url_env=f"PRIVATE_COUNCIL_{profile[-1].upper()}_URL",
            api_key_env=f"PRIVATE_COUNCIL_{profile[-1].upper()}_API_KEY",
        )
        for profile in ("participant-a", "participant-b", "participant-c", "participant-d")
    }
    return Settings(
        database_path=tmp_path / "test.db",
        ui_session_secret=b"test-ui-secret",
        agent_model="test-model",
        hermes_timeout_seconds=5,
        agent_mode=mode,
        bindings=bindings,
    )


@pytest.fixture
def service(tmp_path: Path) -> PrivateCouncilService:
    settings = build_settings(tmp_path)
    db = Database(settings.database_path)
    db.init()
    return PrivateCouncilService(db, settings)
