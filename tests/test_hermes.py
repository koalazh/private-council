from __future__ import annotations

from app.config import HermesBinding, Settings
from app.hermes import HermesParticipantClient
from app.models import Candidate, PreferenceContract


def test_invalid_envelope_is_retried_once_then_valid_output_is_accepted(monkeypatch):
    settings = Settings("/tmp/unused", b"secret", "test-model", 5, "hermes", {})
    binding = HermesBinding("participant-a", "http://127.0.0.1:1", "key", "URL", "KEY")
    client = HermesParticipantClient(settings, binding)
    candidate = Candidate(
        id="a",
        name="A",
        estimated_cost={"min": 1, "max": 2},
        max_daily_driving_hours=1,
        total_driving_hours=1,
        altitude="low",
        pace="slow",
        nature="high",
        food="medium",
        shopping="low",
        certainty="high",
    )
    responses = [
        '{"version":1,"participant_id":"p01","candidate_evaluations":[],"unexpected":"secret"}',
        '{"version":1,"participant_id":"p01","candidate_evaluations":[{"candidate_id":"a","tier":"good","rejected":false,"public_conditions":[],"private_conflict_categories":[],"owner_review_required":false}]}',
    ]

    async def fake_request(messages, *, room_id, participant_id):
        return responses.pop(0)

    monkeypatch.setattr(client, "_request", fake_request)
    outcome = __import__("asyncio").run(client.evaluate(room_id="room", participant_id="p01", contract=PreferenceContract(), candidates=[candidate]))
    assert outcome.attempts == 2
    assert outcome.envelope is not None
    assert outcome.envelope.candidate_evaluations[0].tier == "good"
