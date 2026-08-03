from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


Tier = Literal["ideal", "good", "tolerable", "reject"]
PreferenceLevel = Literal["high", "medium", "low"]
ConsentChoice = Literal["accept", "accept_with_public_condition", "reject"]
DisclosureMode = Literal["private", "aggregate_only", "public_summary"]

_CONFLICT_CATEGORIES = {
    "budget",
    "altitude",
    "driving",
    "pace",
    "nature",
    "food",
    "shopping",
    "intensity",
    "health",
    "family",
    "work",
}
_NO_NUMERIC_PUBLIC_TEXT = re.compile(r"[0-9０-９一二三四五六七八九十百千万亿￥$€¥]")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Disclosure(StrictModel):
    mode: DisclosureMode
    public_summary: str | None = None

    @model_validator(mode="after")
    def validate_summary(self) -> "Disclosure":
        if self.mode == "public_summary" and not self.public_summary:
            raise ValueError("public_summary is required for public_summary disclosure")
        if self.public_summary:
            _validate_public_text(self.public_summary, "public_summary")
        return self


class HardConstraint(StrictModel):
    id: str = Field(min_length=1, max_length=64)
    category: str = Field(min_length=1, max_length=32)
    rule: dict[str, Any]
    disclosure: Disclosure


class ConditionalPreference(StrictModel):
    condition: str = Field(min_length=1, max_length=240)
    effect: str = Field(min_length=1, max_length=240)


class Authority(StrictModel):
    may_evaluate_candidates: bool = True
    may_relax_constraints: Literal[False] = False
    may_give_final_consent: Literal[False] = False


class PreferenceContract(StrictModel):
    version: Literal[1] = 1
    hard_constraints: list[HardConstraint] = Field(default_factory=list, max_length=12)
    soft_preferences: dict[str, PreferenceLevel] = Field(default_factory=dict, max_length=20)
    conditional_preferences: list[ConditionalPreference] = Field(default_factory=list, max_length=12)
    disclosure_policy: dict[str, DisclosureMode] = Field(default_factory=dict, max_length=20)
    authority: Authority = Field(default_factory=Authority)


class EstimatedCost(StrictModel):
    min: int = Field(ge=0, le=1_000_000)
    max: int = Field(ge=0, le=1_000_000)

    @model_validator(mode="after")
    def validate_range(self) -> "EstimatedCost":
        if self.min > self.max:
            raise ValueError("estimated_cost.min must not exceed max")
        return self


class Candidate(StrictModel):
    id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9-]*$")
    name: str = Field(min_length=1, max_length=120)
    estimated_cost: EstimatedCost
    max_daily_driving_hours: int = Field(ge=0, le=24)
    total_driving_hours: int = Field(ge=0, le=10_000)
    altitude: Literal["low", "medium", "high"]
    pace: Literal["slow", "medium", "fast"]
    nature: PreferenceLevel
    food: PreferenceLevel
    shopping: PreferenceLevel
    certainty: Literal["low", "medium", "high"]


class CandidateEvaluation(StrictModel):
    candidate_id: str = Field(min_length=1, max_length=64)
    tier: Tier
    rejected: bool
    public_conditions: list[str] = Field(default_factory=list, max_length=3)
    private_conflict_categories: list[str] = Field(default_factory=list, max_length=8)
    owner_review_required: bool

    @field_validator("public_conditions")
    @classmethod
    def validate_public_conditions(cls, values: list[str]) -> list[str]:
        for value in values:
            _validate_public_text(value, "public_conditions")
        return values

    @field_validator("private_conflict_categories")
    @classmethod
    def validate_categories(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values):
            raise ValueError("private_conflict_categories must not contain duplicates")
        unknown = set(values) - _CONFLICT_CATEGORIES
        if unknown:
            raise ValueError(f"unknown private conflict category: {sorted(unknown)[0]}")
        return values

    @model_validator(mode="after")
    def validate_rejection_contract(self) -> "CandidateEvaluation":
        expected_rejected = self.tier == "reject"
        if self.rejected != expected_rejected:
            raise ValueError("rejected must match tier == 'reject'")
        if self.owner_review_required != self.rejected:
            raise ValueError("owner_review_required must match rejected")
        return self


class EvaluationEnvelope(StrictModel):
    version: Literal[1] = 1
    participant_id: str = Field(min_length=3, max_length=80)
    candidate_evaluations: list[CandidateEvaluation] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def validate_unique_candidates(self) -> "EvaluationEnvelope":
        ids = [item.candidate_id for item in self.candidate_evaluations]
        if len(ids) != len(set(ids)):
            raise ValueError("candidate_evaluations must contain each candidate at most once")
        return self

    def validate_for_candidates(self, candidate_ids: set[str]) -> None:
        actual = {item.candidate_id for item in self.candidate_evaluations}
        if actual != candidate_ids:
            missing = sorted(candidate_ids - actual)
            extra = sorted(actual - candidate_ids)
            details = []
            if missing:
                details.append(f"missing={missing}")
            if extra:
                details.append(f"extra={extra}")
            raise ValueError("candidate_evaluations must match the complete batch: " + ", ".join(details))


class ConsentRequest(StrictModel):
    candidate_id: str = Field(min_length=1, max_length=64)
    choice: ConsentChoice
    public_condition: str | None = Field(default=None, max_length=240)

    @model_validator(mode="after")
    def validate_condition(self) -> "ConsentRequest":
        if self.choice == "accept_with_public_condition" and not self.public_condition:
            raise ValueError("public_condition is required for accept_with_public_condition")
        if self.public_condition:
            _validate_public_text(self.public_condition, "public_condition")
        return self


class ChatRequest(StrictModel):
    message: str = Field(min_length=1, max_length=4000)
    requested_profile: str | None = Field(default=None, max_length=64)


class CandidateCreate(StrictModel):
    candidate: Candidate


class CreateRoomRequest(StrictModel):
    question: str = Field(default="2026 国庆四人从深圳去哪里", min_length=1, max_length=240)
    start_date: str = Field(default="2026-10-01", pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str = Field(default="2026-10-07", pattern=r"^\d{4}-\d{2}-\d{2}$")
    departure_city: str = Field(default="深圳", min_length=1, max_length=40)


def _validate_public_text(value: str, field_name: str) -> None:
    if not value or len(value) > 240 or "\n" in value or "\r" in value:
        raise ValueError(f"{field_name} must be a short single-line value")
    if _NO_NUMERIC_PUBLIC_TEXT.search(value):
        raise ValueError(f"{field_name} must not disclose numeric thresholds")


def allowed_conflict_categories() -> set[str]:
    return set(_CONFLICT_CATEGORIES)
