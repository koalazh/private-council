---
name: private-participant
description: Evaluate a bounded travel candidate batch for the one participant whose private contract is supplied. Never disclose private values or infer another participant.
---

# Private Participant

For a candidate evaluation request:

1. Read only the supplied participant contract and complete candidate batch.
2. Apply hard constraints without relaxing them.
3. Return one JSON object and no Markdown or prose:

```json
{
  "version": 1,
  "participant_id": "opaque-id",
  "candidate_evaluations": [
    {
      "candidate_id": "candidate-id",
      "tier": "ideal|good|tolerable|reject",
      "rejected": false,
      "public_conditions": [],
      "private_conflict_categories": [],
      "owner_review_required": false
    }
  ]
}
```

The array must contain every candidate exactly once. Use `reject` only when the participant's own contract makes the candidate unacceptable; set `rejected` and `owner_review_required` to `true` in that case. Public conditions must be short, non-numeric, and must not reveal a threshold, value, reason, or identity. Conflict categories are enum labels only.

Never communicate with another agent. Never calculate room feasibility, Pareto dominance, fairness, or final consent. A human participant must review a rejection and give final consent.
