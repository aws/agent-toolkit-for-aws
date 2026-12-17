# Workshop — Refresh (patch → Design → Estimate → snapshot)

## Inner runs (artifact-only) — mandatory

Follow the canonical allowed/forbidden contract in
`references/vendored/workshop/workshop-invariants.md` § 3 for every inner
Design/Estimate run. GCP specifics: Design follows `design.md` § Inner
workshop reprice and Estimate follows `estimate.md` § Inner workshop
reprice (both skip state transitions); `phases.design`/`phases.estimate`
stay `"completed"`; `current_phase` stays `"estimate"` until
`workshop-assemble.md`.

## Baseline capture

You MUST read `references/shared/schema-workshop-scenarios.md` and use its exact
index and manifest shapes. After each capture, apply, or restore, check the saved
index and manifests against that canonical schema and correct mismatches before
updating phase completion. Independent repository acceptance enforces this
contract; do not assume repository-only validation tools are installed in the
skill runtime.

When `scenarios/` or `scenarios/index.json` is absent:

1. `inventory_fingerprint` per `references/vendored/workshop/workshop-invariants.md` § 1, over `gcp-resource-inventory.json`.
2. Create `scenarios/`.
3. Copy working-tree artifacts:
   - `scenarios/scenario-001.preferences.json`
   - `scenarios/scenario-001.aws-design.json`
   - `scenarios/scenario-001.estimation-infra.json`
   - For each contributing AI or billing track, its matching design and estimate
     under the same `scenario-001.` prefix. Preserve the estimates' `export_inputs`.
4. Write `scenarios/scenario-001.json` (`source: "baseline"`, summary from
   estimation-infra including three monthly tiers).
5. Write `scenarios/index.json` (`baseline_scenario_id` /
   `active_scenario_id` = `scenario-001`, `max_scenarios: 5`, plus the fingerprint
   and a `scenarios[]` entry pointing to the baseline manifest).
6. Ensure `preferences.workshop` exists:
   `{ "active": true, "last_sheet_at": "<now>", "active_scenario_id": "scenario-001" }`
7. If baseline-only, return to `workshop.md` for the sheet.

## Apply & reprice

### 1. Inventory guard

Recompute the fingerprint and apply `references/vendored/workshop/workshop-invariants.md` § 1 (abort on mismatch).

### 2. Stale Generate guard

Apply the Estimate re-entry guard in `references/vendored/workshop/workshop-invariants.md` § 2.

### 3. Patch preferences

Apply sheet edits. Set `workshop.active: true`, `workshop.last_sheet_at` now.
Leave non-knob fields (including AI/agentic constraints) untouched.

**Graviton caveat carry-forward:** If the sheet showed a Graviton risk-signal
caveat (any `graviton_profile` entry with `tier` in
`{incompatible, conditional, unknown}`) and the SA set
`cpu_architecture` to `graviton` or `mixed`, set
`preferences.workshop.graviton_note` to a short string naming the counts, e.g.
`"1 incompatible, 0 conditional — graviton applies where tier: ready"`. Clear
`graviton_note` when arch is `x86` or when no risk-signal tiers exist.

### 4–5. Inner Design then Estimate

Per **Inner runs**. Design must follow `design.md` § Inner workshop reprice
(skip handoff / phase-status). Estimate must follow `estimate.md` § Inner
workshop reprice. You MUST refresh all knob-dependent explanations, including
each resource's `rubric_applied`, not just its numeric config. Verify that a
Single-AZ database has no retained selected-topology Multi-AZ claim; preserve
unaffected application replica requirements. Chat note after Estimate:
"Workshop reprice Estimate complete; returning to workshop loop."

### 6. Snapshot

1. Next id `scenario-00N`.
2. Apply the scenario-store cap and eviction rules in `references/vendored/workshop/workshop-invariants.md` § 4.
3. Copy prefs / design / estimation into `scenarios/{id}.*`.
   Include every contributing track's design and estimate, with `export_inputs`
   unchanged, so a mixed export can verify the same selected scenario for all rows.
4. `preferences_subset` per `references/vendored/workshop/workshop-invariants.md` § 4.
5. Label: summarize the subset; if `workshop.graviton_note` is set, append
   `(caveat: <graviton_note>)` to the scenario `label` and copy the note into
   the manifest as `graviton_note`.
6. `estimation_summary.recommendation_outcome` per `references/vendored/workshop/workshop-invariants.md` § 4 (copied
   from `recommendation.outcome` when the inner estimate wrote v2 decision fields).
7. Update `index.active_scenario_id` and `preferences.workshop.active_scenario_id`;
   preserve `index.baseline_scenario_id`, fingerprint, and `max_scenarios: 5`.

### Restore a saved scenario

When asked to restore or select an existing scenario, you MUST read its complete
saved preferences, design, and estimate from the manifest paths. Verify the
inventory fingerprint, then copy those bytes back to the active files without
rerunning Design or Estimate. Update only `preferences.workshop` bookkeeping
and `index.active_scenario_id` to record selection; preserve saved snapshot
bytes and all scenarios. Do not claim byte-exact preferences when bookkeeping
changed. Validate the resulting index and artifact contracts before continuing.

### 7. Hand back

Return to `workshop.md` → `workshop-compare.md`.
