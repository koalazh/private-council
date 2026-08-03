from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Mapping

from .models import Candidate, EvaluationEnvelope, Tier


TIER_SCORE: dict[Tier, int] = {
    "ideal": 3,
    "good": 2,
    "tolerable": 1,
    "reject": 0,
}


@dataclass(frozen=True)
class EvaluationCell:
    participant_id: str
    candidate_id: str
    tier: Tier
    rejected: bool
    rejection_confirmed: bool


@dataclass(frozen=True)
class DecisionViews:
    feasible_ids: tuple[str, ...]
    dominated_ids: tuple[str, ...]
    protect_the_floor: tuple[str, ...]
    balance_the_burden: tuple[str, ...]
    maximize_acceptance: tuple[str, ...]


def tier_score(tier: Tier) -> int:
    return TIER_SCORE[tier]


def build_cells(
    envelopes: Mapping[str, EvaluationEnvelope],
    rejection_confirmations: Mapping[tuple[str, str], bool],
) -> dict[tuple[str, str], EvaluationCell]:
    cells: dict[tuple[str, str], EvaluationCell] = {}
    for participant_id, envelope in envelopes.items():
        for evaluation in envelope.candidate_evaluations:
            cells[(participant_id, evaluation.candidate_id)] = EvaluationCell(
                participant_id=participant_id,
                candidate_id=evaluation.candidate_id,
                tier=evaluation.tier,
                rejected=evaluation.rejected,
                rejection_confirmed=bool(rejection_confirmations.get((participant_id, evaluation.candidate_id), False)),
            )
    return cells


def feasibility_filter(
    candidates: Iterable[Candidate],
    envelopes: Mapping[str, EvaluationEnvelope],
    rejection_confirmations: Mapping[tuple[str, str], bool],
) -> list[Candidate]:
    """Return candidates without a participant-confirmed reject.

    A model-generated reject is deliberately inert until its owner confirms it.
    """
    cells = build_cells(envelopes, rejection_confirmations)
    return [
        candidate
        for candidate in candidates
        if not any(
            cell.candidate_id == candidate.id and cell.rejected and cell.rejection_confirmed
            for cell in cells.values()
        )
    ]


def pending_rejection_reviews(
    candidates: Iterable[Candidate],
    envelopes: Mapping[str, EvaluationEnvelope],
) -> list[tuple[str, str]]:
    pending: list[tuple[str, str]] = []
    candidate_ids = {candidate.id for candidate in candidates}
    for participant_id, envelope in envelopes.items():
        for evaluation in envelope.candidate_evaluations:
            if evaluation.candidate_id in candidate_ids and evaluation.rejected:
                pending.append((participant_id, evaluation.candidate_id))
    return pending


def _score_vector(candidate_id: str, participant_ids: list[str], cells: dict[tuple[str, str], EvaluationCell]) -> list[int]:
    return [tier_score(cells[(participant_id, candidate_id)].tier) for participant_id in participant_ids]


def pareto_dominated_ids(
    candidate_ids: Iterable[str],
    participant_ids: list[str],
    cells: dict[tuple[str, str], EvaluationCell],
) -> set[str]:
    ids = list(candidate_ids)
    dominated: set[str] = set()
    for possible_dominator in ids:
        left = _score_vector(possible_dominator, participant_ids, cells)
        for possible_dominated in ids:
            if possible_dominator == possible_dominated:
                continue
            right = _score_vector(possible_dominated, participant_ids, cells)
            if all(a >= b for a, b in zip(left, right)) and any(a > b for a, b in zip(left, right)):
                dominated.add(possible_dominated)
    return dominated


def decision_views(
    candidates: list[Candidate],
    envelopes: Mapping[str, EvaluationEnvelope],
    rejection_confirmations: Mapping[tuple[str, str], bool],
    participant_ids: list[str],
) -> DecisionViews:
    feasible = feasibility_filter(candidates, envelopes, rejection_confirmations)
    feasible_ids = [candidate.id for candidate in feasible]
    cells = build_cells(envelopes, rejection_confirmations)
    required_cells = {(participant_id, candidate_id) for participant_id in participant_ids for candidate_id in feasible_ids}
    if required_cells - cells.keys():
        raise ValueError("decision views require a complete participant-by-candidate batch")
    dominated = pareto_dominated_ids(feasible_ids, participant_ids, cells)

    def floor(candidate_id: str) -> int:
        return min(_score_vector(candidate_id, participant_ids, cells), default=0)

    def total(candidate_id: str) -> int:
        return sum(_score_vector(candidate_id, participant_ids, cells))

    def spread(candidate_id: str) -> int:
        values = _score_vector(candidate_id, participant_ids, cells)
        return max(values, default=0) - min(values, default=0)

    protect = sorted(feasible_ids, key=lambda cid: (-floor(cid), -total(cid), cid))
    balance = sorted(feasible_ids, key=lambda cid: (-floor(cid), spread(cid), -total(cid), cid))
    maximize = sorted(
        [cid for cid in feasible_ids if all(not cells[(pid, cid)].rejected for pid in participant_ids)],
        key=lambda cid: (-total(cid), -floor(cid), spread(cid), cid),
    )
    return DecisionViews(
        feasible_ids=tuple(feasible_ids),
        dominated_ids=tuple(sorted(dominated)),
        protect_the_floor=tuple(protect),
        balance_the_burden=tuple(balance),
        maximize_acceptance=tuple(maximize),
    )


def aggregate_public_conflicts(
    candidate_id: str,
    envelopes: Mapping[str, EvaluationEnvelope],
    disclosure_modes: Mapping[tuple[str, str], str],
) -> tuple[str, ...]:
    """Expose only categories meeting the aggregate or explicit disclosure rule."""
    categories_by_participant: dict[str, set[str]] = {}
    for participant_id, envelope in envelopes.items():
        for evaluation in envelope.candidate_evaluations:
            if evaluation.candidate_id == candidate_id:
                categories_by_participant[participant_id] = set(evaluation.private_conflict_categories)
                break
    counts = Counter(category for values in categories_by_participant.values() for category in values)
    exposed = {
        category
        for category, count in counts.items()
        if count >= 2 or any(disclosure_modes.get((pid, category)) == "public_summary" for pid, values in categories_by_participant.items() if category in values)
    }
    return tuple(sorted(exposed))
