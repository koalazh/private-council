from __future__ import annotations

import asyncio
import secrets
from dataclasses import dataclass
from typing import Any

from .config import Settings
from .db import Database
from .decision import aggregate_public_conflicts, decision_views, pending_rejection_reviews
from .hermes import EvaluationOutcome, HermesClientError, HermesClientFactory
from .models import (
    Candidate,
    ConsentRequest,
    EvaluationEnvelope,
    PreferenceContract,
    Tier,
)


class ServiceError(Exception):
    def __init__(self, code: str, detail: str, status_code: int = 400):
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.status_code = status_code


def default_candidates() -> list[Candidate]:
    return [
        Candidate(
            id="yunnan-northwest",
            name="云南滇西北",
            estimated_cost={"min": 6200, "max": 7600},
            max_daily_driving_hours=5,
            total_driving_hours=18,
            altitude="medium",
            pace="medium",
            nature="high",
            food="high",
            shopping="medium",
            certainty="medium",
        ),
        Candidate(
            id="western-sichuan",
            name="川西小环线",
            estimated_cost={"min": 5400, "max": 7000},
            max_daily_driving_hours=7,
            total_driving_hours=25,
            altitude="high",
            pace="fast",
            nature="high",
            food="medium",
            shopping="low",
            certainty="medium",
        ),
        Candidate(
            id="gansu-south",
            name="甘南与河西",
            estimated_cost={"min": 5800, "max": 6400},
            max_daily_driving_hours=4,
            total_driving_hours=16,
            altitude="medium",
            pace="medium",
            nature="high",
            food="medium",
            shopping="low",
            certainty="medium",
        ),
    ]


def default_contract(index: int) -> PreferenceContract:
    contracts = [
        PreferenceContract(
            hard_constraints=[
                {
                    "id": "max-budget",
                    "category": "budget",
                    "rule": {"operator": "lte", "private_value": 6500},
                    "disclosure": {"mode": "aggregate_only", "public_summary": "不适合高预算方案"},
                }
            ],
            soft_preferences={"nature": "high", "food": "medium", "driving": "low"},
            conditional_preferences=[{"condition": "如果减少长距离驾驶", "effect": "自驾方案更容易接受"}],
            disclosure_policy={"budget": "aggregate_only", "driving": "public_summary"},
        ),
        PreferenceContract(
            hard_constraints=[],
            soft_preferences={"nature": "high", "food": "medium", "shopping": "low"},
            conditional_preferences=[{"condition": "如果节奏不要太赶", "effect": "高海拔路线可以继续考虑"}],
            disclosure_policy={"altitude": "private"},
        ),
        PreferenceContract(
            hard_constraints=[
                {
                    "id": "max-driving",
                    "category": "driving",
                    "rule": {"operator": "lte", "private_value": 5},
                    "disclosure": {"mode": "public_summary", "public_summary": "希望每天保留充分休息"},
                }
            ],
            soft_preferences={"driving": "low", "nature": "high", "food": "medium"},
            conditional_preferences=[],
            disclosure_policy={"driving": "public_summary"},
        ),
        PreferenceContract(
            hard_constraints=[],
            soft_preferences={"food": "high", "nature": "medium", "shopping": "low"},
            conditional_preferences=[],
            disclosure_policy={"food": "private"},
        ),
    ]
    return contracts[index % len(contracts)]


@dataclass(frozen=True)
class EvaluationReport:
    room_id: str
    round_number: int
    received: tuple[str, ...]
    manual_required: tuple[dict[str, str], ...]
    public_result: dict[str, Any]


class PrivateCouncilService:
    def __init__(self, db: Database, settings: Settings, hermes_factory: HermesClientFactory | None = None):
        self.db = db
        self.settings = settings
        self.hermes_factory = hermes_factory or HermesClientFactory(settings)

    def create_room(self, *, question: str, start_date: str, end_date: str, departure_city: str) -> dict[str, Any]:
        room_id = f"room_{secrets.token_urlsafe(8)}"
        participants = []
        for index, suffix in enumerate(("a", "b", "c", "d")):
            profile_name = f"participant-{suffix}"
            participants.append(
                {
                    "id": f"p_{secrets.token_hex(5)}",
                    "display_name": f"参与者 {suffix.upper()}",
                    "profile_name": profile_name,
                    "api_url_env": self.settings.bindings[profile_name].api_url_env,
                    "api_key_env": self.settings.bindings[profile_name].api_key_env,
                    "contract": default_contract(index),
                }
            )
        result = self.db.create_room(
            room_id=room_id,
            question=question,
            start_date=start_date,
            end_date=end_date,
            departure_city=departure_city,
            participants=participants,
            candidates=default_candidates(),
        )
        return {
            "room_id": room_id,
            "organizer_token": result["organizer_token"],
            "participants": [
                {"id": item["id"], "display_name": item["display_name"], "profile_name": item["profile_name"], "invite_token": item["invite_token"]}
                for item in result["participants"]
            ],
        }

    def _room_or_error(self, room_id: str) -> dict[str, Any]:
        room = self.db.get_room(room_id)
        if not room:
            code = "room_deleted" if self.db.is_deleted(room_id) else "room_not_found"
            raise ServiceError(code, "Room is not available", 404)
        return room

    def require_organizer(self, room_id: str, token: str | None) -> dict[str, Any]:
        room = self._room_or_error(room_id)
        if not token or not self.db.verify_organizer(room_id, token):
            raise ServiceError("organizer_unauthorized", "Organizer token is invalid", 403)
        return room

    def require_participant(self, room_id: str, participant_id: str, token: str | None) -> tuple[dict[str, Any], dict[str, Any]]:
        room = self._room_or_error(room_id)
        participant = self.db.get_participant(room_id, participant_id)
        if not participant or not token or not self.db.verify_participant(room_id, participant_id, token):
            raise ServiceError("participant_unauthorized", "Participant token is invalid", 403)
        return room, participant

    def organizer_snapshot(self, room_id: str) -> dict[str, Any]:
        room = self._room_or_error(room_id)
        participants = self.db.list_participants(room_id)
        public = self.public_result(room_id)
        return {
            "room": {
                "id": room["id"],
                "question": room["question"],
                "dates": {"start": room["start_date"], "end": room["end_date"]},
                "departure_city": room["departure_city"],
                "status": room["status"],
                "evaluation_round": room["evaluation_round"],
                "max_evaluation_rounds": room["max_evaluation_rounds"],
            },
            "participants": [
                {
                    "id": participant["id"],
                    "display_name": participant["display_name"],
                    "contract_confirmed": bool(participant["contract_confirmed"]),
                    "consent": self._safe_consent(participant.get("consent_json")),
                }
                for participant in participants
            ],
            "candidates": [candidate.model_dump(mode="json") for candidate in self.db.list_candidates(room_id)],
            "public_result": public,
            "audit": [{"event_type": row["event_type"], "outcome": row["outcome"], "created_at": row["created_at"]} for row in self.db.list_audit(room_id)],
        }

    def participant_private_view(self, room_id: str, participant_id: str) -> dict[str, Any]:
        return self.participant_private_view_unauthed(room_id, participant_id)

    async def run_evaluation(self, room_id: str) -> EvaluationReport:
        room = self._room_or_error(room_id)
        if room["evaluation_round"] >= room["max_evaluation_rounds"]:
            raise ServiceError("evaluation_round_limit", "This room has used its two evaluation rounds", 409)
        if room["evaluation_round"] == 1 and room["status"] != "awaiting_round2":
            raise ServiceError("round2_not_open", "A second round is available only after the first round has no feasible candidate", 409)
        participants = self.db.list_participants(room_id)
        missing_contracts = [p["display_name"] for p in participants if not p["contract_confirmed"]]
        if missing_contracts:
            raise ServiceError("contracts_not_confirmed", "Every participant must confirm their own contract first", 409)
        candidates = self.db.list_candidates(room_id)
        if not candidates:
            raise ServiceError("no_candidates", "Add at least one candidate before evaluation", 400)
        round_number = self.db.start_next_round(room_id)

        async def one(participant: dict[str, Any]) -> tuple[dict[str, Any], EvaluationOutcome]:
            contract = self.db.get_contract(room_id, participant["id"])
            if self.settings.agent_mode == "fixture":
                outcome = EvaluationOutcome(self._fixture_envelope(participant["id"], contract, candidates), attempts=1)
            else:
                try:
                    client = self.hermes_factory.for_profile(participant["profile_name"])
                    outcome = await client.evaluate(room_id=room_id, participant_id=participant["id"], contract=contract, candidates=candidates)
                except HermesClientError as exc:
                    outcome = EvaluationOutcome(envelope=None, error_type=exc.error_type, attempts=0)
            return participant, outcome

        results = await asyncio.gather(*(one(participant) for participant in participants))
        received: list[str] = []
        manual_required: list[dict[str, str]] = []
        for participant, outcome in results:
            if outcome.envelope:
                self.db.save_evaluation(room_id, participant["id"], round_number, outcome.envelope, "fixture" if self.settings.agent_mode == "fixture" else "hermes")
                self.db.audit(room_id, participant["id"], "evaluation_envelope", "schema_pass")
                received.append(participant["id"])
            else:
                error_type = outcome.error_type or "participant_evaluation_missing"
                self.db.audit(room_id, participant["id"], "evaluation_envelope", "manual_required")
                manual_required.append({"participant_id": participant["id"], "display_name": participant["display_name"], "error_type": error_type})
        if manual_required:
            self.db.set_room_state(room_id, status="awaiting_manual_evaluation")
        else:
            self.db.set_room_state(room_id, status="awaiting_owner_review")
        public = self.public_result(room_id)
        return EvaluationReport(room_id, round_number, tuple(received), tuple(manual_required), public)

    def save_manual_evaluation(self, room_id: str, participant_id: str, envelope: EvaluationEnvelope) -> dict[str, Any]:
        room = self._room_or_error(room_id)
        if envelope.participant_id != participant_id:
            raise ServiceError("participant_id_mismatch", "Envelope participant does not match the authenticated participant", 400)
        candidate_ids = {candidate.id for candidate in self.db.list_candidates(room_id)}
        try:
            envelope.validate_for_candidates(candidate_ids)
        except ValueError as exc:
            raise ServiceError("envelope_batch_invalid", str(exc), 422) from exc
        if room["evaluation_round"] == 0:
            raise ServiceError("no_evaluation_round", "There is no active evaluation round", 409)
        self.db.save_evaluation(room_id, participant_id, room["evaluation_round"], envelope, "manual")
        self.db.audit(room_id, participant_id, "evaluation_envelope", "manual_schema_pass")
        if len(self.db.get_evaluations(room_id)) == len(self.db.list_participants(room_id)):
            self.db.set_room_state(room_id, status="awaiting_owner_review")
        return self.participant_private_view_unauthed(room_id, participant_id)

    def participant_private_view_unauthed(self, room_id: str, participant_id: str) -> dict[str, Any]:
        room = self._room_or_error(room_id)
        participant = self.db.get_participant(room_id, participant_id)
        if not participant:
            raise ServiceError("participant_not_found", "Participant is not available", 404)
        contract = self.db.get_contract(room_id, participant_id)
        own = self.db.get_evaluations(room_id).get(participant_id)
        reviews = self.db.get_rejection_reviews(room_id)
        evaluations = []
        if own:
            evaluations = [{**item.model_dump(mode="json"), "rejection_confirmed": bool(reviews.get((participant_id, item.candidate_id), False))} for item in own.candidate_evaluations]
        return {
            "room": {
                "id": room["id"],
                "question": room["question"],
                "dates": {"start": room["start_date"], "end": room["end_date"]},
                "departure_city": room["departure_city"],
                "status": room["status"],
                "evaluation_round": room["evaluation_round"],
            },
            "participant": {"id": participant_id, "display_name": participant["display_name"], "profile_name": participant["profile_name"], "contract": contract.model_dump(mode="json"), "contract_confirmed": bool(participant["contract_confirmed"]), "evaluations": evaluations, "consent": self._safe_consent(participant.get("consent_json"))},
            "candidates": [candidate.model_dump(mode="json") for candidate in self.db.list_candidates(room_id)],
            "public_result": self.public_result(room_id),
        }

    def confirm_rejection(self, room_id: str, participant_id: str, candidate_id: str, confirmed: bool = True) -> dict[str, Any]:
        room = self._room_or_error(room_id)
        envelope = self.db.get_evaluations(room_id).get(participant_id)
        if not envelope or not any(item.candidate_id == candidate_id and item.rejected for item in envelope.candidate_evaluations):
            raise ServiceError("rejection_not_found", "This participant has no Agent reject for that candidate", 404)
        self.db.set_rejection_review(room_id, participant_id, room["evaluation_round"], candidate_id, confirmed)
        self.db.audit(room_id, participant_id, "rejection_reviewed", "confirmed" if confirmed else "not_confirmed")
        self._refresh_after_review(room_id)
        return self.participant_private_view_unauthed(room_id, participant_id)

    def update_contract(self, room_id: str, participant_id: str, contract: PreferenceContract) -> dict[str, Any]:
        room = self._room_or_error(room_id)
        if room["evaluation_round"] > 0 and room["status"] != "awaiting_round2":
            raise ServiceError("contract_locked_after_evaluation", "The contract cannot change after a result is ready", 409)
        self.db.update_contract(room_id, participant_id, contract)
        return self.participant_private_view_unauthed(room_id, participant_id)

    def confirm_contract(self, room_id: str, participant_id: str) -> dict[str, Any]:
        self._room_or_error(room_id)
        self.db.confirm_contract(room_id, participant_id)
        return self.participant_private_view_unauthed(room_id, participant_id)

    def add_candidate(self, room_id: str, candidate: Candidate) -> dict[str, Any]:
        room = self._room_or_error(room_id)
        if room["evaluation_round"] >= room["max_evaluation_rounds"]:
            raise ServiceError("evaluation_round_limit", "The room cannot add candidates after the two-round limit", 409)
        if room["evaluation_round"] == 1 and room["status"] != "awaiting_round2":
            raise ServiceError("round2_not_open", "Candidates can be adjusted only after the first round has no feasible candidate", 409)
        if any(existing.id == candidate.id for existing in self.db.list_candidates(room_id)):
            raise ServiceError("candidate_exists", "Candidate id already exists", 409)
        self.db.add_candidate(room_id, candidate)
        self.db.set_room_state(room_id, status="collecting_preferences" if room["evaluation_round"] == 0 else "awaiting_round2")
        return self.organizer_snapshot(room_id)

    def set_consent(self, room_id: str, participant_id: str, consent: ConsentRequest) -> dict[str, Any]:
        public = self.public_result(room_id)
        if public["status"] not in {"results_ready", "agreed"}:
            raise ServiceError("consent_not_open", "Consent is available only after a complete result", 409)
        if consent.candidate_id not in set(public["feasible_candidate_ids"]):
            raise ServiceError("candidate_not_feasible", "Consent must refer to a feasible candidate", 409)
        self.db.set_consent(room_id, participant_id, consent)
        participants = self.db.list_participants(room_id)
        consents = [self._safe_consent(item.get("consent_json")) for item in participants]
        if len(consents) == len(participants) and all(item and item["choice"] in {"accept", "accept_with_public_condition"} for item in consents) and len({item["candidate_id"] for item in consents if item}) == 1:
            self.db.set_room_state(room_id, status="agreed")
        else:
            self.db.set_room_state(room_id, status="results_ready")
        return self.participant_private_view_unauthed(room_id, participant_id)

    async def chat(self, room_id: str, participant_id: str, message: str, requested_profile: str | None = None) -> str:
        self._room_or_error(room_id)
        participant = self.db.get_participant(room_id, participant_id)
        if not participant:
            raise ServiceError("participant_not_found", "Participant is not available", 404)
        if requested_profile and requested_profile != participant["profile_name"]:
            raise ServiceError("profile_switch_forbidden", "A participant endpoint is fixed by the room binding", 403)
        if self.settings.agent_mode == "fixture":
            return "这是演示模式：你的消息只会交给当前参与者的本地 fixture，不会访问其他参与者。"
        try:
            client = self.hermes_factory.for_profile(participant["profile_name"])
            response = await client.chat(room_id=room_id, participant_id=participant_id, contract=self.db.get_contract(room_id, participant_id), message=message)
            self.db.audit(room_id, participant_id, "private_chat", "ok")
            return response
        except HermesClientError as exc:
            self.db.audit(room_id, participant_id, "private_chat", exc.error_type)
            raise ServiceError("participant_agent_unavailable", "The private Agent is temporarily unavailable", 503) from exc

    def delete_room(self, room_id: str) -> None:
        self._room_or_error(room_id)
        self.db.delete_room(room_id)

    def public_result(self, room_id: str) -> dict[str, Any]:
        room = self._room_or_error(room_id)
        participants = self.db.list_participants(room_id)
        candidates = self.db.list_candidates(room_id)
        envelopes = self.db.get_evaluations(room_id)
        consent_items = [self._safe_consent(p.get("consent_json")) for p in participants]
        base = {
            "status": room["status"],
            "evaluation_round": room["evaluation_round"],
            "max_evaluation_rounds": room["max_evaluation_rounds"],
            "participant_count": len(participants),
            "evaluated_participant_count": len(envelopes),
            "pending_owner_review_count": 0,
            "feasible_candidate_ids": [],
            "views": {"protect_the_floor": [], "balance_the_burden": [], "maximize_acceptance": []},
            "candidates": [],
            "public_conditions": sorted({item["public_condition"] for item in consent_items if item and item.get("public_condition")}),
            "consent": {"accepted_count": sum(1 for item in consent_items if item and item["choice"] in {"accept", "accept_with_public_condition"}), "total": len(participants)},
            "message": self._status_message(room["status"]),
        }
        if not envelopes or len(envelopes) != len(participants):
            base["message"] = "所有参与者的评价尚未齐全；缺失时不会推断或补写结果。"
            return base
        candidate_ids = {candidate.id for candidate in candidates}
        incomplete = any(
            {item.candidate_id for item in envelope.candidate_evaluations} != candidate_ids
            for envelope in envelopes.values()
        )
        if incomplete:
            base["status"] = "awaiting_round2"
            base["message"] = "候选集合已变化，必须对完整候选批次重新评价；旧批次结果不会被沿用。"
            return base
        reviews = self.db.get_rejection_reviews(room_id)
        pending = pending_rejection_reviews(candidates, envelopes)
        pending = [item for item in pending if not reviews.get(item, False)]
        base["pending_owner_review_count"] = len(pending)
        if pending:
            base["status"] = "awaiting_owner_review"
            base["message"] = "有 Agent 标记为不可接受的候选，必须由对应参与者亲自确认后才会影响结果。"
            return base
        participant_ids = [p["id"] for p in participants]
        views = decision_views(candidates, envelopes, reviews, participant_ids)
        base["feasible_candidate_ids"] = list(views.feasible_ids)
        name_by_id = {candidate.id: candidate.name for candidate in candidates}
        base["views"] = {
            "protect_the_floor": [name_by_id[cid] for cid in views.protect_the_floor],
            "balance_the_burden": [name_by_id[cid] for cid in views.balance_the_burden],
            "maximize_acceptance": [name_by_id[cid] for cid in views.maximize_acceptance],
        }
        disclosure_modes: dict[tuple[str, str], str] = {}
        for participant in participants:
            contract = self.db.get_contract(room_id, participant["id"])
            for category, mode in contract.disclosure_policy.items():
                disclosure_modes[(participant["id"], category)] = mode
            for constraint in contract.hard_constraints:
                disclosure_modes[(participant["id"], constraint.category)] = constraint.disclosure.mode
        for candidate in candidates:
            conflict_categories = aggregate_public_conflicts(candidate.id, envelopes, disclosure_modes)
            base["candidates"].append(
                {
                    **candidate.model_dump(mode="json"),
                    "feasible": candidate.id in set(views.feasible_ids),
                    "dominated": candidate.id in set(views.dominated_ids),
                    "public_conflict_categories": list(conflict_categories),
                    "conflict_notice": "；".join(conflict_categories) if conflict_categories else ("一个或多个未公开的私人约束未被满足" if candidate.id not in set(views.feasible_ids) else None),
                }
            )
        if not views.feasible_ids:
            if room["evaluation_round"] >= room["max_evaluation_rounds"]:
                self.db.set_room_state(room_id, status="deadlocked")
                base["status"] = "deadlocked"
                base["message"] = "在两轮有限评价后，没有所有参与者都能接受的候选。Private Council 不会替大家强行选择。"
            else:
                self.db.set_room_state(room_id, status="awaiting_round2")
                base["status"] = "awaiting_round2"
                base["message"] = "第一轮没有可行候选；组织者可以只调整一次候选，再进行第二轮。"
        elif room["status"] not in {"agreed", "results_ready"}:
            self.db.set_room_state(room_id, status="results_ready")
            base["status"] = "results_ready"
        return base

    def _refresh_after_review(self, room_id: str) -> None:
        try:
            self.public_result(room_id)
        except ServiceError:
            return

    @staticmethod
    def _safe_consent(raw: str | None) -> dict[str, Any] | None:
        if not raw:
            return None
        import json

        value = json.loads(raw)
        return {"candidate_id": value["candidate_id"], "choice": value["choice"], "public_condition": value.get("public_condition")}

    @staticmethod
    def _status_message(status: str) -> str:
        return {
            "collecting_preferences": "等待每位参与者确认自己的私人合同。",
            "evaluating": "正在进行本轮完整批量评价。",
            "awaiting_manual_evaluation": "有参与者的 Agent 输出未通过 Schema，需要本人手工确认。",
            "awaiting_owner_review": "等待参与者确认 Agent 标记的不可接受候选。",
            "results_ready": "结果已准备好，最终决定仍需要每位参与者亲自确认。",
            "agreed": "所有参与者已对同一候选完成明确 Consent。",
            "deadlocked": "无法达成：没有所有人都能接受的候选。",
            "awaiting_round2": "第一轮无解，可进行一次有限的第二轮。",
        }.get(status, "房间状态待确认。")

    @staticmethod
    def _fixture_envelope(participant_id: str, contract: PreferenceContract, candidates: list[Candidate]) -> EvaluationEnvelope:
        max_budget: int | None = None
        max_driving: int | None = None
        for constraint in contract.hard_constraints:
            value = constraint.rule.get("private_value")
            if constraint.category == "budget" and constraint.rule.get("operator") == "lte" and isinstance(value, int):
                max_budget = value
            if constraint.category == "driving" and constraint.rule.get("operator") == "lte" and isinstance(value, int):
                max_driving = value
        evaluations = []
        for candidate in candidates:
            categories: list[str] = []
            if max_budget is not None and candidate.estimated_cost.max > max_budget:
                categories.append("budget")
            if max_driving is not None and candidate.max_daily_driving_hours > max_driving:
                categories.append("driving")
            if categories:
                tier: Tier = "reject"
                conditions: list[str] = []
            else:
                tier = "good" if candidate.nature == "high" else "tolerable"
                conditions = ["需要根据实际节奏保留休息空间"] if candidate.pace == "fast" else []
            evaluations.append(
                {
                    "candidate_id": candidate.id,
                    "tier": tier,
                    "rejected": tier == "reject",
                    "public_conditions": conditions,
                    "private_conflict_categories": categories,
                    "owner_review_required": tier == "reject",
                }
            )
        return EvaluationEnvelope(version=1, participant_id=participant_id, candidate_evaluations=evaluations)
