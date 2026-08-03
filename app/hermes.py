from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable

import httpx

from .config import HermesBinding, Settings
from .models import Candidate, EvaluationEnvelope, PreferenceContract


class HermesClientError(RuntimeError):
    """Safe, user-facing category for a participant endpoint failure."""

    def __init__(self, error_type: str):
        super().__init__(error_type)
        self.error_type = error_type


class EnvelopeFailure(HermesClientError):
    pass


class HermesUnavailable(HermesClientError):
    pass


@dataclass(frozen=True)
class EvaluationOutcome:
    envelope: EvaluationEnvelope | None
    error_type: str | None = None
    attempts: int = 0


PRIVATE_PARTICIPANT_SYSTEM_PROMPT = """You are one private participant's Hermes agent in Private Council.
You represent only the participant whose contract is supplied in this request.
Never infer or mention another participant's constraints. Never relax a hard
constraint. Never give final consent. For evaluation requests, output ONLY the
versioned JSON object requested by the user: no Markdown, no prose, no extra
fields. The application, not you, calculates feasibility, Pareto dominance,
ranking, fairness, and room state.
"""


class HermesParticipantClient:
    def __init__(self, settings: Settings, binding: HermesBinding):
        self.settings = settings
        self.binding = binding

    def _ensure_configured(self) -> None:
        if not self.binding.base_url or not self.binding.api_key:
            raise HermesUnavailable("participant_endpoint_not_configured")

    async def _request(self, messages: list[dict[str, str]], *, room_id: str, participant_id: str) -> str:
        self._ensure_configured()
        headers = {
            "Authorization": f"Bearer {self.binding.api_key}",
            "X-Hermes-Session-Id": f"private-council-{room_id}-{participant_id}",
            "X-Hermes-Session-Key": f"private-council:{room_id}:{participant_id}",
        }
        payload = {
            "model": self.settings.agent_model,
            "messages": messages,
            "stream": False,
        }
        try:
            async with httpx.AsyncClient(timeout=self.settings.hermes_timeout_seconds) as client:
                response = await client.post(f"{self.binding.base_url}/v1/chat/completions", headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise HermesUnavailable("participant_endpoint_timeout") from exc
        except httpx.HTTPError as exc:
            raise HermesUnavailable("participant_endpoint_unreachable") from exc
        if response.status_code >= 400:
            raise HermesUnavailable(f"participant_endpoint_http_{response.status_code}")
        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise EnvelopeFailure("participant_response_shape_invalid") from exc
        if isinstance(content, list):
            content = "".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
        if not isinstance(content, str) or not content.strip():
            raise EnvelopeFailure("participant_response_empty")
        return content.strip()

    async def evaluate(
        self,
        *,
        room_id: str,
        participant_id: str,
        contract: PreferenceContract,
        candidates: list[Candidate],
    ) -> EvaluationOutcome:
        batch = [candidate.model_dump(mode="json") for candidate in candidates]
        private_context = {
            "participant_id": participant_id,
            "preference_contract": contract.model_dump(mode="json"),
            "candidates": batch,
        }
        messages = [
            {"role": "system", "content": PRIVATE_PARTICIPANT_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    "Evaluate the complete candidate batch once. Return exactly this JSON shape:\n"
                    '{"version":1,"participant_id":"opaque-id","candidate_evaluations":[{"candidate_id":"id","tier":"ideal|good|tolerable|reject","rejected":false,"public_conditions":[],"private_conflict_categories":[],"owner_review_required":false}]}\n'
                    "Use rejected=true and owner_review_required=true only with tier=reject. "
                    "public_conditions must be short, non-numeric, and must not reveal private values. "
                    "Here is the private request context:\n" + json.dumps(private_context, ensure_ascii=False),
                ),
            },
        ]
        try:
            content = await self._request(messages, room_id=room_id, participant_id=participant_id)
            envelope = self._parse_envelope(content, participant_id, {candidate.id for candidate in candidates})
            return EvaluationOutcome(envelope=envelope, attempts=1)
        except EnvelopeFailure:
            pass
        except HermesClientError as exc:
            return EvaluationOutcome(envelope=None, error_type=exc.error_type, attempts=1)

        correction = [
            *messages,
            {
                "role": "user",
                "content": (
                    "Fixed correction: your previous output did not satisfy the exact envelope contract. "
                    "Return only one valid JSON object with all candidate ids exactly once, the allowed enum values, "
                    "and no additional keys or prose. Do not reveal numeric thresholds or private values."
                ),
            },
        ]
        try:
            content = await self._request(correction, room_id=room_id, participant_id=participant_id)
            envelope = self._parse_envelope(content, participant_id, {candidate.id for candidate in candidates})
            return EvaluationOutcome(envelope=envelope, attempts=2)
        except EnvelopeFailure:
            return EvaluationOutcome(envelope=None, error_type="envelope_invalid_after_retry", attempts=2)
        except HermesClientError as exc:
            return EvaluationOutcome(envelope=None, error_type=exc.error_type, attempts=2)

    @staticmethod
    def _parse_envelope(content: str, participant_id: str, candidate_ids: set[str]) -> EvaluationEnvelope:
        cleaned = content.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`").strip()
            if cleaned.startswith("json"):
                cleaned = cleaned[4:].strip()
        try:
            envelope = EvaluationEnvelope.model_validate_json(cleaned)
            if envelope.participant_id != participant_id:
                raise ValueError("participant_id_mismatch")
            envelope.validate_for_candidates(candidate_ids)
            return envelope
        except Exception as exc:
            raise EnvelopeFailure("envelope_invalid") from exc

    async def chat(self, *, room_id: str, participant_id: str, contract: PreferenceContract, message: str) -> str:
        messages = [
            {"role": "system", "content": PRIVATE_PARTICIPANT_SYSTEM_PROMPT + " Explain only to this participant; do not expose their raw contract to anyone else."},
            {
                "role": "user",
                "content": "Private contract context:\n" + json.dumps(contract.model_dump(mode="json"), ensure_ascii=False) + "\n\nParticipant message:\n" + message,
            },
        ]
        return await self._request(messages, room_id=room_id, participant_id=participant_id)


class HermesClientFactory:
    def __init__(self, settings: Settings, client_builder: Callable[[Settings, HermesBinding], Any] | None = None):
        self.settings = settings
        self.client_builder = client_builder or HermesParticipantClient

    def for_profile(self, profile_name: str) -> HermesParticipantClient:
        binding = self.settings.bindings.get(profile_name)
        if not binding:
            raise HermesUnavailable("participant_profile_not_allowlisted")
        return self.client_builder(self.settings, binding)
