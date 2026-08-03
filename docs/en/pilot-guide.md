# Four-person pilot guide

[简体中文](../zh/pilot-guide.md) | English

## Before the pilot

1. Run `uv sync` and the verification commands in the [README](../../README.md).
2. Use fixture mode for a deterministic rehearsal, or run `scripts/setup_profiles.sh` with `PRIVATE_COUNCIL_MODEL_API_KEY` set in the shell only.
3. Start the four project-scoped gateways and confirm their statuses. Do not stop or reconfigure unrelated global Hermes Profiles.
4. Open the app and create the default 2026-10-01 to 2026-10-07 Shenzhen room.

## Participant steps

1. Send each person only their own invite token.
2. Each person opens the participant entry, edits their structured Preference Contract, and confirms it.
3. Participants may use private chat to clarify their own needs. The organizer cannot read this chat.
4. After the first batch, each participant reviews their own Agent `reject` decisions. Confirming a reject makes it effective; not confirming leaves it inert.

## Organizer steps

1. Wait until all four contracts are confirmed.
2. Start round one. The app sends all candidates to all four fixed endpoints once.
3. Resolve any `awaiting_manual_evaluation` participant with a strict version-1 Envelope through that participant's authenticated manual endpoint.
4. Review the public result. If there is no feasible candidate, add or adjust candidates once and start round two.
5. Never interpret a missing/invalid Agent output as acceptance and never start a third round.

## Completion and failure cases

- `results_ready`: every Agent response is valid and all effective rejects have been owner-reviewed.
- `agreed`: all four participants explicitly accept the same feasible candidate.
- `awaiting_manual_evaluation`: a participant must supply or correct their own complete Envelope.
- `awaiting_round2`: the first round has no feasible candidate and a single adjustment remains.
- `deadlocked`: two complete rounds still have no candidate all participants can accept. The app leaves the decision unresolved.

For a post-pilot record, save the organizer audit export and the final public result, but do not export participant contracts, raw chat, private values, or raw Agent responses.
