from __future__ import annotations

from app.decision import decision_views, feasibility_filter, pareto_dominated_ids, tier_score
from app.models import Candidate, EvaluationEnvelope


def candidate(candidate_id: str) -> Candidate:
    return Candidate(
        id=candidate_id,
        name=candidate_id,
        estimated_cost={"min": 1, "max": 2},
        max_daily_driving_hours=2,
        total_driving_hours=4,
        altitude="low",
        pace="slow",
        nature="high",
        food="medium",
        shopping="low",
        certainty="high",
    )


def envelope(participant_id: str, rows: list[dict]) -> EvaluationEnvelope:
    return EvaluationEnvelope(version=1, participant_id=participant_id, candidate_evaluations=rows)


def row(candidate_id: str, tier: str, *, reject: bool = False, category: str | None = None) -> dict:
    return {
        "candidate_id": candidate_id,
        "tier": tier,
        "rejected": reject,
        "public_conditions": [],
        "private_conflict_categories": [category] if category else [],
        "owner_review_required": reject,
    }


def test_tier_mapping_and_confirmed_feasibility():
    assert [tier_score(tier) for tier in ("ideal", "good", "tolerable", "reject")] == [3, 2, 1, 0]
    candidates = [candidate("a"), candidate("b")]
    envelopes = {
        "p01": envelope("p01", [row("a", "reject", reject=True), row("b", "good")]),
    }
    assert [item.id for item in feasibility_filter(candidates, envelopes, {})] == ["a", "b"]
    assert [item.id for item in feasibility_filter(candidates, envelopes, {("p01", "a"): True})] == ["b"]


def test_pareto_filter_and_three_views_are_deterministic():
    candidates = [candidate("a"), candidate("b"), candidate("c")]
    envelopes = {
        "p01": envelope("p01", [row("a", "ideal"), row("b", "good"), row("c", "tolerable")]),
        "p02": envelope("p02", [row("a", "good"), row("b", "good"), row("c", "tolerable")]),
    }
    cells = __import__("app.decision", fromlist=["build_cells"]).build_cells(envelopes, {})
    assert pareto_dominated_ids(["a", "b", "c"], ["p01", "p02"], cells) == {"b", "c"}
    views = decision_views(candidates, envelopes, {}, ["p01", "p02"])
    assert views.protect_the_floor[0] == "a"
    assert views.balance_the_burden[0] == "b"
    assert views.maximize_acceptance[0] == "a"
    assert views.dominated_ids == ("b", "c")


def test_public_conflict_category_requires_two_people_or_explicit_disclosure():
    from app.decision import aggregate_public_conflicts

    one = {
        "p01": envelope("p01", [row("a", "reject", reject=True, category="budget")]),
        "p02": envelope("p02", [row("a", "good")]),
    }
    assert aggregate_public_conflicts("a", one, {("p01", "budget"): "aggregate_only"}) == ()
    assert aggregate_public_conflicts("a", one, {("p01", "budget"): "public_summary"}) == ("budget",)
    two = {
        "p01": envelope("p01", [row("a", "reject", reject=True, category="budget")]),
        "p02": envelope("p02", [row("a", "reject", reject=True, category="budget")]),
    }
    assert aggregate_public_conflicts("a", two, {}) == ("budget",)
