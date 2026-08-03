from __future__ import annotations

import json
import re
from dataclasses import replace

from fastapi.testclient import TestClient

from app.config import HermesBinding
from app.hermes import EvaluationOutcome, HermesClientFactory
from app.main import create_app
from app.service import PrivateCouncilService


def setup_room(service: PrivateCouncilService):
    created = service.create_room(question="测试旅行", start_date="2026-10-01", end_date="2026-10-07", departure_city="深圳")
    return created, {item["id"]: item for item in created["participants"]}


def confirm_all(client: TestClient, created: dict, participants: dict):
    for participant_id, participant in participants.items():
        response = client.post(
            f"/api/rooms/{created['room_id']}/participants/{participant_id}/contract/confirm",
            headers={"X-Participant-Token": participant["invite_token"]},
        )
        assert response.status_code == 200


def review_all_rejects(client: TestClient, created: dict, participants: dict):
    for participant_id, participant in participants.items():
        private = client.get(
            f"/api/rooms/{created['room_id']}/participants/{participant_id}/private",
            headers={"X-Participant-Token": participant["invite_token"]},
        ).json()
        for evaluation in private["participant"]["evaluations"]:
            if evaluation["tier"] == "reject":
                response = client.post(
                    f"/api/rooms/{created['room_id']}/participants/{participant_id}/evaluation-review",
                    headers={"X-Participant-Token": participant["invite_token"]},
                    json={"candidate_id": evaluation["candidate_id"], "confirmed": True},
                )
                assert response.status_code == 200


def test_four_person_acceptance_path_keeps_private_budget_out_of_public_result(service):
    app = create_app(service)
    with TestClient(app) as client:
        created, participants = setup_room(service)
        confirm_all(client, created, participants)
        evaluated = client.post(f"/api/rooms/{created['room_id']}/evaluate", headers={"X-Organizer-Token": created["organizer_token"]})
        assert evaluated.status_code == 200
        assert evaluated.json()["public_result"]["status"] == "awaiting_owner_review"
        review_all_rejects(client, created, participants)

        public = client.get(f"/api/rooms/{created['room_id']}/public")
        assert public.status_code == 200
        result = public.json()
        assert result["status"] == "results_ready"
        assert result["feasible_candidate_ids"] == ["gansu-south"]
        dumped = json.dumps(result, ensure_ascii=False)
        assert "6500" not in dumped
        assert "budget" not in dumped
        assert "p_" not in dumped
        assert client.post(f"/api/rooms/{created['room_id']}/evaluate", headers={"X-Organizer-Token": created["organizer_token"]}).status_code == 409

        candidate_id = result["feasible_candidate_ids"][0]
        for participant_id, participant in participants.items():
            response = client.post(
                f"/api/rooms/{created['room_id']}/participants/{participant_id}/consent",
                headers={"X-Participant-Token": participant["invite_token"]},
                json={
                    "candidate_id": candidate_id,
                    "choice": "accept_with_public_condition",
                    "public_condition": "需要保留休息空间",
                } if participant_id == next(iter(participants)) else {"candidate_id": candidate_id, "choice": "accept"},
            )
            assert response.status_code == 200
        final_public = client.get(f"/api/rooms/{created['room_id']}/public").json()
        assert final_public["status"] == "agreed"
        assert final_public["public_conditions"] == ["需要保留休息空间"]


def test_permission_boundaries_and_fixed_profile_binding(service):
    app = create_app(service)
    with TestClient(app) as client:
        created, participants = setup_room(service)
        a_id, a = next(iter(participants.items()))
        b_id, b = list(participants.items())[1]
        assert client.get(f"/api/rooms/{created['room_id']}/participants/{b_id}/contract", headers={"X-Participant-Token": a["invite_token"]}).status_code == 403
        assert client.get(f"/api/rooms/{created['room_id']}/participants/{a_id}/contract", headers={"X-Organizer-Token": created["organizer_token"]}).status_code == 403
        chat = client.post(
            f"/api/rooms/{created['room_id']}/participants/{a_id}/chat",
            headers={"X-Participant-Token": a["invite_token"]},
            json={"message": "hello", "requested_profile": "participant-b"},
        )
        assert chat.status_code == 403
        organizer = client.get(f"/api/rooms/{created['room_id']}/organizer", headers={"X-Organizer-Token": created["organizer_token"]})
        assert organizer.status_code == 200
        organizer_dump = json.dumps(organizer.json(), ensure_ascii=False)
        assert "hard_constraints" not in organizer_dump
        assert "private_value" not in organizer_dump
        assert "candidate_evaluations" not in organizer_dump


def test_deadlock_after_two_rounds_and_room_delete(service):
    app = create_app(service)
    with TestClient(app) as client:
        created, participants = setup_room(service)
        a_id, a = next(iter(participants.items()))
        contract_response = client.get(f"/api/rooms/{created['room_id']}/participants/{a_id}/private", headers={"X-Participant-Token": a["invite_token"]})
        contract = contract_response.json()["participant"]["contract"]
        contract["hard_constraints"][0]["rule"]["private_value"] = 5000
        assert client.put(f"/api/rooms/{created['room_id']}/participants/{a_id}/contract", headers={"X-Participant-Token": a["invite_token"]}, json=contract).status_code == 200
        confirm_all(client, created, participants)
        assert client.post(f"/api/rooms/{created['room_id']}/evaluate", headers={"X-Organizer-Token": created["organizer_token"]}).status_code == 200
        review_all_rejects(client, created, participants)
        assert client.get(f"/api/rooms/{created['room_id']}/public").json()["status"] == "awaiting_round2"
        extra_candidate = {
            "candidate": {
                "id": "over-budget",
                "name": "预算外变体",
                "estimated_cost": {"min": 8000, "max": 9000},
                "max_daily_driving_hours": 3,
                "total_driving_hours": 6,
                "altitude": "low",
                "pace": "slow",
                "nature": "medium",
                "food": "medium",
                "shopping": "low",
                "certainty": "low",
            }
        }
        assert client.post(f"/api/rooms/{created['room_id']}/candidates", headers={"X-Organizer-Token": created["organizer_token"]}, json=extra_candidate).status_code == 200
        assert client.post(f"/api/rooms/{created['room_id']}/evaluate", headers={"X-Organizer-Token": created["organizer_token"]}).status_code == 200
        review_all_rejects(client, created, participants)
        assert client.get(f"/api/rooms/{created['room_id']}/public").json()["status"] == "deadlocked"
        assert client.post(f"/api/rooms/{created['room_id']}/evaluate", headers={"X-Organizer-Token": created["organizer_token"]}).status_code == 409
        assert client.delete(f"/api/rooms/{created['room_id']}", headers={"X-Organizer-Token": created["organizer_token"]}).status_code == 200
        assert client.get(f"/api/rooms/{created['room_id']}/public").status_code == 404


def test_invalid_hermes_output_falls_back_to_authenticated_manual_envelope(service):
    for profile in service.settings.bindings:
        service.settings.bindings[profile] = HermesBinding(profile, "http://fake", "key", "URL", "KEY")

    class FakeClient:
        def __init__(self, settings, binding):
            self.settings = settings

        async def evaluate(self, *, room_id, participant_id, contract, candidates):
            if participant_id == target_id:
                return EvaluationOutcome(None, "envelope_invalid_after_retry", 2)
            return EvaluationOutcome(
                PrivateCouncilService._fixture_envelope(participant_id, contract, candidates),
                attempts=1,
            )

    service.settings = replace(service.settings, agent_mode="hermes")
    service.hermes_factory = HermesClientFactory(service.settings, client_builder=FakeClient)
    app = create_app(service)
    with TestClient(app) as client:
        created, participants = setup_room(service)
        target_id, target = next(iter(participants.items()))
        confirm_all(client, created, participants)
        evaluated = client.post(f"/api/rooms/{created['room_id']}/evaluate", headers={"X-Organizer-Token": created["organizer_token"]})
        assert evaluated.status_code == 200
        assert evaluated.json()["manual_required"] == [{"participant_id": target_id, "display_name": "参与者 A", "error_type": "envelope_invalid_after_retry"}]
        assert evaluated.json()["public_result"]["status"] == "awaiting_manual_evaluation"

        manual = PrivateCouncilService._fixture_envelope(
            target_id,
            service.db.get_contract(created["room_id"], target_id),
            service.db.list_candidates(created["room_id"]),
        )
        response = client.post(
            f"/api/rooms/{created['room_id']}/participants/{target_id}/manual-evaluation",
            headers={"X-Participant-Token": target["invite_token"]},
            json=manual.model_dump(mode="json"),
        )
        assert response.status_code == 200
        assert service.db.get_evaluation_sources(created["room_id"])[target_id] == "manual"


def test_browser_surface_renders_home_room_organizer_and_participant(service):
    app = create_app(service)
    with TestClient(app) as client:
        home = client.get("/")
        assert home.status_code == 200
        assert "让每个人私下说出" in home.text

        created = client.post("/ui/create", data={"question": "2026 国庆四人从深圳去哪里"})
        room_match = re.search(r"/ui/rooms/(room_[^/]+)/organizer", created.text)
        codes = re.findall(r"<code>([^<]+)</code>", created.text)
        assert created.status_code == 200
        assert room_match and len(codes) == 5
        room_id = room_match.group(1)

        organizer = client.get(f"/ui/rooms/{room_id}/organizer")
        assert organizer.status_code == 200
        assert "参与者状态" in organizer.text
        assert "hard_constraints" not in organizer.text

        join = client.get(f"/ui/join/{room_id}")
        participant_match = re.search(r'<option value="(p_[^"]+)">', join.text)
        assert join.status_code == 200
        assert participant_match
        participant_id = participant_match.group(1)
        participant = client.post(
            "/ui/join",
            data={"room_id": room_id, "participant_id": participant_id, "token": codes[1]},
        )
        assert participant.status_code == 200
        assert "你的偏好合同" in participant.text
        assert "Private contract" in participant.text
