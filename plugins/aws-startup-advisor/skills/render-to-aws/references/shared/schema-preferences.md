# Render Clarify preferences contract

`preferences.json` validates against `schema-render-preferences.json`. Its `inventory_fingerprint` is the lowercase SHA-256 of the exact raw `render-resource-inventory.json` bytes used to derive questions.

`global.vertical` (CQ0, enum `general`/`fintech`/`healthcare`/`govtech`/`edtech`, default `general`) records the industry sector the vendored compliance CQ0 asks before Q2. It pre-highlights a Q2 regime but never auto-confirms it, and is never inferred from discovery. When `≠ general` it fires `references/vendored/compliance/compliance-core.md` Part 2b (biases a skipped CQ1–CQ4) and Part 3b (the vertical framework → control matrix: WORM retention, CloudTrail data events, FIPS endpoints, …) that Generate emits and Estimate prices. `general` adds nothing.

Questions are unique and byte-sorted by `(resource_id or "", question_id)`. A completed artifact contains only `answered`, `defaulted`, or `not_applicable`; unresolved questions are retained in the interactive assumption sheet but prevent writing the completed artifact. Every row names the decision it can change and its user-visible consequence. Defaults require a named rule and `provenance: default`; answered values require `provenance: user`.

Values never contain secrets, credentials, database/Key Value content, or connection information. AI answers remain attached to the exact deferred profile state and cannot activate AI Design, Estimate, or Generate.
