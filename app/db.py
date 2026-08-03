from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .models import Candidate, ConsentRequest, EvaluationEnvelope, PreferenceContract


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS rooms (
    id TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    departure_city TEXT NOT NULL,
    status TEXT NOT NULL,
    evaluation_round INTEGER NOT NULL DEFAULT 0,
    max_evaluation_rounds INTEGER NOT NULL DEFAULT 2,
    organizer_token_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS participants (
    id TEXT PRIMARY KEY,
    room_id TEXT NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    display_name TEXT NOT NULL,
    profile_name TEXT NOT NULL,
    api_url_env TEXT NOT NULL,
    api_key_env TEXT NOT NULL,
    invite_token_hash TEXT NOT NULL,
    contract_json TEXT NOT NULL,
    contract_confirmed INTEGER NOT NULL DEFAULT 0,
    consent_json TEXT,
    consent_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS candidates (
    id TEXT NOT NULL,
    room_id TEXT NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    candidate_json TEXT NOT NULL,
    position INTEGER NOT NULL,
    PRIMARY KEY (room_id, id)
);

CREATE TABLE IF NOT EXISTS evaluations (
    room_id TEXT NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    participant_id TEXT NOT NULL REFERENCES participants(id) ON DELETE CASCADE,
    round INTEGER NOT NULL,
    envelope_json TEXT NOT NULL,
    source TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (room_id, participant_id, round)
);

CREATE TABLE IF NOT EXISTS rejection_reviews (
    room_id TEXT NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    participant_id TEXT NOT NULL REFERENCES participants(id) ON DELETE CASCADE,
    round INTEGER NOT NULL,
    candidate_id TEXT NOT NULL,
    confirmed INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (room_id, participant_id, round, candidate_id)
);

CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id TEXT NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    participant_id TEXT,
    event_type TEXT NOT NULL,
    outcome TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS deleted_rooms (
    id TEXT PRIMARY KEY,
    deleted_at TEXT NOT NULL
);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(24)


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    def init(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as conn:
            conn.executescript(SCHEMA)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def create_room(
        self,
        *,
        room_id: str,
        question: str,
        start_date: str,
        end_date: str,
        departure_city: str,
        participants: list[dict[str, Any]],
        candidates: list[Candidate],
    ) -> dict[str, Any]:
        now = utc_now()
        organizer_token = new_token()
        with self.connection() as conn:
            conn.execute(
                "INSERT INTO rooms (id, question, start_date, end_date, departure_city, status, organizer_token_hash, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (room_id, question, start_date, end_date, departure_city, "collecting_preferences", token_hash(organizer_token), now, now),
            )
            for participant in participants:
                invite_token = new_token()
                contract = PreferenceContract.model_validate(participant["contract"])
                conn.execute(
                    "INSERT INTO participants (id, room_id, display_name, profile_name, api_url_env, api_key_env, invite_token_hash, contract_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        participant["id"],
                        room_id,
                        participant["display_name"],
                        participant["profile_name"],
                        participant["api_url_env"],
                        participant["api_key_env"],
                        token_hash(invite_token),
                        json.dumps(contract.model_dump(mode="json"), ensure_ascii=False),
                        now,
                    ),
                )
                participant["invite_token"] = invite_token
            for position, candidate in enumerate(candidates):
                conn.execute(
                    "INSERT INTO candidates (id, room_id, candidate_json, position) VALUES (?, ?, ?, ?)",
                    (candidate.id, room_id, json.dumps(candidate.model_dump(mode="json"), ensure_ascii=False), position),
                )
            conn.execute(
                "INSERT INTO audit_events (room_id, event_type, outcome, created_at) VALUES (?, ?, ?, ?)",
                (room_id, "room_created", "ok", now),
            )
        return {"organizer_token": organizer_token, "participants": participants}

    def get_room(self, room_id: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM rooms WHERE id = ?", (room_id,)).fetchone()
        return dict(row) if row else None

    def verify_organizer(self, room_id: str, token: str) -> bool:
        room = self.get_room(room_id)
        return bool(room and secrets.compare_digest(room["organizer_token_hash"], token_hash(token)))

    def list_participants(self, room_id: str) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute("SELECT * FROM participants WHERE room_id = ? ORDER BY rowid", (room_id,)).fetchall()
        return [dict(row) for row in rows]

    def get_participant(self, room_id: str, participant_id: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM participants WHERE room_id = ? AND id = ?", (room_id, participant_id)).fetchone()
        return dict(row) if row else None

    def verify_participant(self, room_id: str, participant_id: str, token: str) -> bool:
        participant = self.get_participant(room_id, participant_id)
        return bool(participant and secrets.compare_digest(participant["invite_token_hash"], token_hash(token)))

    def get_contract(self, room_id: str, participant_id: str) -> PreferenceContract:
        participant = self.get_participant(room_id, participant_id)
        if not participant:
            raise KeyError("participant not found")
        return PreferenceContract.model_validate(json.loads(participant["contract_json"]))

    def update_contract(self, room_id: str, participant_id: str, contract: PreferenceContract) -> None:
        now = utc_now()
        with self.connection() as conn:
            conn.execute(
                "UPDATE participants SET contract_json = ?, contract_confirmed = 0 WHERE room_id = ? AND id = ?",
                (json.dumps(contract.model_dump(mode="json"), ensure_ascii=False), room_id, participant_id),
            )
            conn.execute(
                "INSERT INTO audit_events (room_id, participant_id, event_type, outcome, created_at) VALUES (?, ?, ?, ?, ?)",
                (room_id, participant_id, "contract_updated", "ok", now),
            )

    def confirm_contract(self, room_id: str, participant_id: str) -> None:
        now = utc_now()
        with self.connection() as conn:
            conn.execute(
                "UPDATE participants SET contract_confirmed = 1 WHERE room_id = ? AND id = ?",
                (room_id, participant_id),
            )
            conn.execute(
                "INSERT INTO audit_events (room_id, participant_id, event_type, outcome, created_at) VALUES (?, ?, ?, ?, ?)",
                (room_id, participant_id, "contract_confirmed", "ok", now),
            )

    def list_candidates(self, room_id: str) -> list[Candidate]:
        with self.connection() as conn:
            rows = conn.execute("SELECT candidate_json FROM candidates WHERE room_id = ? ORDER BY position", (room_id,)).fetchall()
        return [Candidate.model_validate(json.loads(row["candidate_json"])) for row in rows]

    def add_candidate(self, room_id: str, candidate: Candidate) -> None:
        with self.connection() as conn:
            current = conn.execute("SELECT COALESCE(MAX(position), -1) FROM candidates WHERE room_id = ?", (room_id,)).fetchone()[0]
            conn.execute(
                "INSERT INTO candidates (id, room_id, candidate_json, position) VALUES (?, ?, ?, ?)",
                (candidate.id, room_id, json.dumps(candidate.model_dump(mode="json"), ensure_ascii=False), current + 1),
            )

    def set_room_state(self, room_id: str, *, status: str | None = None, evaluation_round: int | None = None) -> None:
        fields: list[str] = ["updated_at = ?"]
        values: list[Any] = [utc_now()]
        if status is not None:
            fields.append("status = ?")
            values.append(status)
        if evaluation_round is not None:
            fields.append("evaluation_round = ?")
            values.append(evaluation_round)
        values.append(room_id)
        with self.connection() as conn:
            conn.execute(f"UPDATE rooms SET {', '.join(fields)} WHERE id = ?", values)

    def start_next_round(self, room_id: str) -> int:
        with self.connection() as conn:
            row = conn.execute("SELECT evaluation_round, max_evaluation_rounds, status FROM rooms WHERE id = ?", (room_id,)).fetchone()
            if not row:
                raise KeyError("room not found")
            if row["evaluation_round"] >= row["max_evaluation_rounds"]:
                raise ValueError("evaluation round limit reached")
            next_round = row["evaluation_round"] + 1
            conn.execute("UPDATE rooms SET evaluation_round = ?, status = ?, updated_at = ? WHERE id = ?", (next_round, "evaluating", utc_now(), room_id))
            conn.execute("INSERT INTO audit_events (room_id, event_type, outcome, created_at) VALUES (?, ?, ?, ?)", (room_id, "evaluation_round_started", "ok", utc_now()))
        return next_round

    def save_evaluation(self, room_id: str, participant_id: str, round_number: int, envelope: EvaluationEnvelope, source: str) -> None:
        with self.connection() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO evaluations (room_id, participant_id, round, envelope_json, source, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (room_id, participant_id, round_number, json.dumps(envelope.model_dump(mode="json"), ensure_ascii=False), source, utc_now()),
            )

    def get_evaluations(self, room_id: str, round_number: int | None = None) -> dict[str, EvaluationEnvelope]:
        room = self.get_room(room_id)
        if not room:
            return {}
        round_number = round_number or int(room["evaluation_round"])
        with self.connection() as conn:
            rows = conn.execute("SELECT participant_id, envelope_json FROM evaluations WHERE room_id = ? AND round = ?", (room_id, round_number)).fetchall()
        return {row["participant_id"]: EvaluationEnvelope.model_validate(json.loads(row["envelope_json"])) for row in rows}

    def get_evaluation_sources(self, room_id: str, round_number: int | None = None) -> dict[str, str]:
        room = self.get_room(room_id)
        if not room:
            return {}
        round_number = round_number or int(room["evaluation_round"])
        with self.connection() as conn:
            rows = conn.execute("SELECT participant_id, source FROM evaluations WHERE room_id = ? AND round = ?", (room_id, round_number)).fetchall()
        return {row["participant_id"]: row["source"] for row in rows}

    def set_rejection_review(self, room_id: str, participant_id: str, round_number: int, candidate_id: str, confirmed: bool) -> None:
        with self.connection() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO rejection_reviews (room_id, participant_id, round, candidate_id, confirmed, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (room_id, participant_id, round_number, candidate_id, int(confirmed), utc_now()),
            )

    def get_rejection_reviews(self, room_id: str, round_number: int | None = None) -> dict[tuple[str, str], bool]:
        room = self.get_room(room_id)
        if not room:
            return {}
        round_number = round_number or int(room["evaluation_round"])
        with self.connection() as conn:
            rows = conn.execute("SELECT participant_id, candidate_id, confirmed FROM rejection_reviews WHERE room_id = ? AND round = ?", (room_id, round_number)).fetchall()
        return {(row["participant_id"], row["candidate_id"]): bool(row["confirmed"]) for row in rows}

    def set_consent(self, room_id: str, participant_id: str, consent: ConsentRequest) -> None:
        with self.connection() as conn:
            conn.execute(
                "UPDATE participants SET consent_json = ?, consent_at = ? WHERE room_id = ? AND id = ?",
                (json.dumps(consent.model_dump(mode="json"), ensure_ascii=False), utc_now(), room_id, participant_id),
            )
            conn.execute(
                "INSERT INTO audit_events (room_id, participant_id, event_type, outcome, created_at) VALUES (?, ?, ?, ?, ?)",
                (room_id, participant_id, "consent_recorded", "ok", utc_now()),
            )

    def audit(self, room_id: str, participant_id: str | None, event_type: str, outcome: str) -> None:
        with self.connection() as conn:
            conn.execute(
                "INSERT INTO audit_events (room_id, participant_id, event_type, outcome, created_at) VALUES (?, ?, ?, ?, ?)",
                (room_id, participant_id, event_type, outcome, utc_now()),
            )

    def list_audit(self, room_id: str) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute("SELECT participant_id, event_type, outcome, created_at FROM audit_events WHERE room_id = ? ORDER BY id", (room_id,)).fetchall()
        return [dict(row) for row in rows]

    def delete_room(self, room_id: str) -> None:
        with self.connection() as conn:
            exists = conn.execute("SELECT 1 FROM rooms WHERE id = ?", (room_id,)).fetchone()
            if not exists:
                return
            conn.execute("DELETE FROM rooms WHERE id = ?", (room_id,))
            conn.execute("INSERT OR REPLACE INTO deleted_rooms (id, deleted_at) VALUES (?, ?)", (room_id, utc_now()))

    def is_deleted(self, room_id: str) -> bool:
        with self.connection() as conn:
            return bool(conn.execute("SELECT 1 FROM deleted_rooms WHERE id = ?", (room_id,)).fetchone())
