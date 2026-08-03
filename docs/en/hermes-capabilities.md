# Hermes capability boundary

[简体中文](../zh/hermes-capabilities.md) | English

This note records the local Hermes integration used by the MVP. It distinguishes source/configuration evidence from application guarantees; a Hermes health response alone is not treated as proof of a successful business call.

## Local facts used by this app

- Local binary: `hermes` Agent v0.19.0 (2026.7.20).
- The CLI supports independent named Profiles and per-Profile `HERMES_HOME` roots.
- Hermes API Server exposes `/health`, `/health/detailed`, `/v1/models`, `/v1/capabilities`, `/v1/chat/completions`, and `/v1/responses`.
- API Server requests use a bearer key. The app calls `/v1/chat/completions` with `stream=false`.
- The API Server can be configured without application platform tools. This app sets `toolsets=[]` and `platform_toolsets.api_server=[]`; the participant Skill is a local prompt/data asset, not a tool-enabled control plane.
- Hermes owns Profile/Session/Memory lifecycle. The app owns room identity, private contract permissions, candidate set, decision calculations, and consent.

## Live local verification record

On 2026-08-03, all four project gateways were started on ports 8651–8654. Each returned successful authenticated `/health`, `/v1/capabilities`, and `/v1/models` responses. Hermes' own runtime resolver reported an empty effective `api_server` toolset for all four Profiles. `/v1/toolsets` was intentionally not used as proof of enablement because it is the available-tool catalog.

A real `/v1/chat/completions` request also reached each API Server, but the configured DeepSeek credentials were rejected upstream with HTTP 401 (`finish_reason=error`). Therefore real provider-backed Envelope success is not claimed. The application remains fail-closed: that condition becomes a participant endpoint error/manual-evaluation path rather than an inferred acceptance.

## Project setup

`scripts/setup_profiles.sh` creates four independent Profiles under `.runtime/hermes`:

| Profile | API Server | App binding |
| --- | ---: | --- |
| `participant-a` | `127.0.0.1:8651` | `PRIVATE_COUNCIL_PARTICIPANT_A_*` |
| `participant-b` | `127.0.0.1:8652` | `PRIVATE_COUNCIL_PARTICIPANT_B_*` |
| `participant-c` | `127.0.0.1:8653` | `PRIVATE_COUNCIL_PARTICIPANT_C_*` |
| `participant-d` | `127.0.0.1:8654` | `PRIVATE_COUNCIL_PARTICIPANT_D_*` |

Each Profile gets the same versioned `private-participant` Skill and a distinct generated API Server key. The upstream model credential is never copied into the browser-facing `.runtime/private-council.env`.

## What still needs live verification

For a real pilot, record all of the following together:

1. each project gateway is live on its intended port and responds to health/capability checks;
2. a real `/v1/chat/completions` call from each endpoint returns a valid Private Council Envelope;
3. the BFF persists the Envelope under the correct participant and round;
4. no public projection contains the private contract or raw Agent response;
5. the full acceptance or deadlock path completes through the application, not only through a direct Hermes call.

If any endpoint is unavailable or returns an invalid Envelope after the single retry, the app fails closed to manual evaluation. It does not silently substitute another Profile.
