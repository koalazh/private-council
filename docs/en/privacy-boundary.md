# Privacy boundary

[简体中文](../zh/privacy-boundary.md) | English

## What is private in the MVP

- Each participant's Preference Contract, including private numeric values and reasons.
- The raw chat sent to that participant's Hermes Profile.
- That participant's full evaluation Envelope and rejection explanation.
- The participant's invite token and the room organizer token (stored only as hashes after issuance).

Participant endpoints verify the participant token against the room and participant ID. A participant cannot read another participant's contract or request another Profile through `requested_profile`.

## What can be public

- Room question, dates, departure city, and candidate facts.
- Feasible/non-feasible candidate status after the required owner reviews.
- Deterministic decision views and consent counts.
- A conflict category only when at least two participants expose the same category through aggregate disclosure, or the owner explicitly chooses `public_summary`.
- A generic conflict notice when a candidate is not feasible and no category is safe to expose.

Public condition text is short, single-line, and rejected if it contains numeric thresholds, currency, or Chinese numeric characters. Raw model text is never used to construct public results.

## What the boundary does not claim

The MVP does not protect against a trusted application operator, a compromised host, process memory inspection, database theft, upstream provider logging, or a privileged OS actor. It does not implement encryption-at-rest, secure enclaves, MPC, ZKP, differential privacy, or any other cryptographic privacy protocol.

The correct pilot statement is: logical participant isolation plus minimum necessary structured disclosure, with human review at every durable decision boundary.
