# Private Council MVP

[简体中文](README.zh-CN.md) | English

Private Council lets every participant privately tell their own AI agent what they truly need, then finds options the whole group can explicitly accept without exposing everyone’s raw constraints.

This is a deliberately bounded four-person travel MVP:

- fixed participants A/B/C/D and fixed Hermes Profile bindings;
- default question: 2026-10-01 through 2026-10-07, Shenzhen departure;
- default candidates: Yunnan, Western Sichuan, and Gansu;
- two complete batch-evaluation rounds at most;
- application-owned feasibility, Pareto comparison, ranking, disclosure, consent, deletion, and audit;
- Hermes Agents perform private preference interpretation and candidate evaluation only.

The MVP provides logical isolation and minimal disclosure. It does not provide cryptographic privacy, MPC, ZKP, or a guarantee against a platform operator, OS administrator, or other privileged local actor.

## Run the demo

```bash
uv sync
export PRIVATE_COUNCIL_AGENT_MODE=fixture
uv run uvicorn app.main:app --host 127.0.0.1 --port 8788
```

Open [http://127.0.0.1:8788](http://127.0.0.1:8788), create a room, and give each participant their own invite token. The fixture mode is deterministic and never calls a model provider. `scripts/run_app.sh` also starts the app and loads `.runtime/private-council.env` when the Hermes setup has been run.

## Use local Hermes Profiles

The setup is project-scoped and does not modify the existing global Hermes Profiles:

```bash
scripts/setup_profiles.sh
scripts/start_profiles.sh
scripts/status_profiles.sh
scripts/run_app.sh
```

`setup_profiles.sh` creates `participant-a` through `participant-d` under `.runtime/hermes`, gives each Profile its own API Server port and bearer key, installs the versioned `private-participant` Skill, and writes only app-facing Profile API keys to `.runtime/private-council.env`. Put the upstream model credential in `PRIVATE_COUNCIL_MODEL_API_KEY` for setup; it is written only to the Profile-local `.env` files. Stop only these project gateways with `scripts/stop_profiles.sh`.

See [docs/en/hermes-capabilities.md](docs/en/hermes-capabilities.md) for the local Hermes capability boundary and [docs/en/pilot-guide.md](docs/en/pilot-guide.md) for the four-person walkthrough.

## HTTP surface

Public:

- `POST /api/rooms` creates the fixed four-person room and returns one-time organizer/participant tokens.
- `GET /api/rooms/{room_id}/public` returns only public room state, candidate facts, aggregate conflict labels, decision views, and consent counts.

Organizer-authenticated with `X-Organizer-Token`:

- `GET /api/rooms/{room_id}/organizer`
- `GET /api/rooms/{room_id}/audit`
- `POST /api/rooms/{room_id}/evaluate`
- `POST /api/rooms/{room_id}/candidates`
- `DELETE /api/rooms/{room_id}`

Participant-authenticated with `X-Participant-Token`:

- private contract read/update/confirm;
- private chat bound to the fixed Profile;
- private evaluation rejection review;
- strict manual Envelope fallback;
- final `accept`, `accept_with_public_condition`, or `reject` consent.

The browser uses a signed HttpOnly session cookie after login; Hermes API keys never enter the browser URL or form surface.

## Verification

```bash
uv run --group dev pytest -q
uv run --group dev ruff check app scripts tests
uv run --group dev python -m compileall -q app
```

Tests cover deterministic scoring and disclosure, fixed identity/profile permissions, retry and manual-envelope boundaries, acceptance, two-round deadlock, and deletion tombstones.

## Project map

- `app/models.py`: strict Preference Contract, Envelope, Candidate, consent, and request schemas.
- `app/decision.py`: feasibility, Pareto dominance, and the three deterministic views.
- `app/service.py`: room lifecycle, Hermes calls, manual fallback, owner review, consent, deletion, and public projection.
- `app/db.py`: SQLite persistence with token hashes, private JSON ownership, and audit events.
- `app/hermes.py`: fixed four-endpoint client, batch-only Envelope prompt, one retry, and safe failure categories.
- `profiles/private-participant/`: the app-owned versioned participant Skill/SOUL copied into each Hermes Profile.
- `docs/en/` and `docs/zh/`: English and Simplified Chinese architecture, capability evidence, privacy boundary, and pilot runbook.
