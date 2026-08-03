# Architecture

[简体中文](../zh/architecture.md) | English

## Runtime boundary

```text
Browser
  │ signed HttpOnly UI session / participant or organizer action
  ▼
Private Council FastAPI BFF + Decision Core
  │ fixed allowlisted URL + per-Profile bearer key
  ├──► Hermes API Server: participant-a
  ├──► Hermes API Server: participant-b
  ├──► Hermes API Server: participant-c
  └──► Hermes API Server: participant-d
          │ one private Hermes Profile each
          ▼
      upstream model provider
```

The browser never chooses a Profile, endpoint, or upstream model credential. The server derives the binding from the authenticated opaque participant ID created with the room.

## Ownership

| Concern | Owner |
| --- | --- |
| private contract storage and editing | participant-authenticated app endpoint + SQLite |
| private candidate interpretation | that participant's Hermes Profile |
| Envelope schema and complete-batch validation | Pydantic model + BFF |
| feasibility and confirmed rejection semantics | Decision Core |
| Pareto dominance and three views | Decision Core |
| safe aggregate conflict labels | Decision Core + disclosure policy |
| room state and two-round limit | service/database |
| owner review and final consent | authenticated participant endpoint |
| deletion and audit record | organizer endpoint + database |

The application never asks a participant Agent to rank the room, negotiate with another Agent, relax a hard constraint, or issue final consent.

## Evaluation sequence

1. All four participants edit and explicitly confirm their own Preference Contract.
2. The organizer starts one round. The BFF sends the complete candidate batch and only that participant's contract to each fixed endpoint concurrently.
3. Each response must be a version-1 Envelope with every candidate exactly once and no extra fields. A malformed response gets one fixed correction retry; failure moves that participant to `awaiting_manual_evaluation`.
4. Agent `reject` is inert until the owning participant confirms it. Raw Envelopes stay in the private participant view.
5. The Decision Core filters only confirmed rejects, computes Pareto dominance, then derives Protect the Floor, Balance the Burden, and Maximize Acceptance views.
6. If no candidate remains, the organizer may add/adjust candidates once and run the second complete batch. A third round is rejected.
7. Every participant must explicitly choose the same feasible candidate with `accept` or `accept_with_public_condition` before the room becomes `agreed`.

## Persistence

SQLite stores private contracts, per-round Envelopes, owner-review decisions, and consent under the room. Tokens are stored as hashes. Public projections are assembled without contracts, private values, raw chat, participant IDs, or raw Agent text.
