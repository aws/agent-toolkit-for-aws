---
_phase: estimate
_title: "Estimate AWS Costs"
_requires_phase: design
_input:
  - aws-design.json
  - preferences.json
  - heroku-resource-inventory.json
_knowledge:
  - { file: knowledge/estimate/estimate-defaults.json }
  - { file: references/vendored/pricing/aws-infra-pricing.json }
  - { file: references/vendored/estimate/complexity-tiers.json }
  - { file: references/vendored/estimate/estimation-infra.schema.json }
_fragments:
  - _id: cost-engine
    _trigger: { _always: true }
    _file: phases/estimate/estimate-cost-engine.md
_assemble:
  _file: phases/estimate/estimate-assemble.md
_produces:
  - estimation-infra.json
_advances_to: generate
_re_entry_guard:
  _stale_if_completed: generate
  _stale_artifact: MIGRATION_GUIDE.md
  _on_reentry: stop_unless_confirmed
  _on_confirm: reset_downstream_to_pending
_preconditions:
  - _check_phase_completed: design
    _on_failure: _halt_and_inform
  - _check_single_active_phase: true
    _on_failure: _halt_and_inform
  - _check_file_exists: [aws-design.json, preferences.json, heroku-resource-inventory.json]
    _on_failure: _unrecoverable
  - _validate_json: [aws-design.json, preferences.json]
    _on_failure: _unrecoverable
  - _assert: "aws-design.json services[] exists and is non-empty, and every entry has aws_service and aws_config"
    _on_failure: _unrecoverable
_postconditions:
  - _check_file_exists: estimation-infra.json
    _on_failure: _halt_and_inform
  - _validate_json: estimation-infra.json
    _on_failure: _halt_and_inform
  - _assert: "recommendation.path is one of {migrate_optimized, migrate_phased, stay} and recommendation.path_label is a non-empty string"
    _on_failure: _halt_and_inform
  - _assert: "recommendation.migrate_if and recommendation.stay_if are non-empty arrays"
    _on_failure: _halt_and_inform
  - _assert: "recommendation.outcome is one of {go, conditional_go, defer_for_evidence, stay}; conditions is a non-empty array when outcome is conditional_go; outcome may be stay only when path is stay"
    _on_failure: _halt_and_inform
  - _assert: "projected_costs.aws_monthly_balanced is a positive number"
    _on_failure: _halt_and_inform
  - _assert: "every service in aws-design.json services[] appears in the cost breakdown, or is listed as 'unpriced' in warnings"
    _on_failure: _halt_and_inform
  - _assert: "the balanced total equals the arithmetic sum of the per-service costs, excluding unpriced (Property-16 invariant)"
    _on_failure: _halt_and_inform
  - _assert: "complexity_tier is one of {small, medium, large}"
    _on_failure: _halt_and_inform
  - _assert: "WHEN estimation-infra.json exists, this is the outer Estimate run (not a what-if workshop reprice), and the design's target Region is a commercial AWS Region, us-east-1 included (a three-part code such as eu-south-2 or us-east-1 that does not start with cn-; us-gov-west-1 and us-iso-east-1 are not commercial): region-rates.json exists in $MIGRATION_DIR, its region is that target Region, and its status is one of {measured, declined, unavailable} — the measured-Region-prices offer in references/vendored/pricing/region-rates.md was made and its answer recorded. This check reads the file only: it never asks the user, calls a tool, or writes the file"
    _on_failure: _halt_and_inform
  - _assert: "if ai-workload-profile.json exists and ai-handoff.json has a status other than deferred, estimation-ai.json exists and ai-handoff.json through is estimate or generate (§ Step: AI track); otherwise estimation-ai.json does not exist"
    _on_failure: _halt_and_inform
_forbids_files:
  - README.md
  - "*.txt"
  - "terraform/**"
  - "kubernetes/**"
  - MIGRATION_GUIDE.md
---

# Phase 4: Estimate AWS Costs

## Orientation

Calculate projected monthly AWS costs for the designed Heroku-to-AWS architecture,
producing `estimation-infra.json` (conforming to
`references/vendored/estimate/estimation-infra.schema.json`) and classifying
migration complexity using the tier thresholds in
`references/vendored/estimate/complexity-tiers.json`.

Composed of a cost-engine fragment + one assembler (declared in the frontmatter
`_fragments`/`_assemble`); the interpreter runs the fragment, then the assembler,
and evaluates the `_knowledge` guards to load the pricing/defaults/tier data. The
fragment selects the pricing mode and computes the financial picture; the assembler
writes the final artifact, runs the completion gate, presents the summary, and
**offers the optional what-if workshop sidebar**
(`references/phases/workshop/workshop.md`, `_kind: sidebar`), then the
**post-Estimate Decision gate** — read each unit file for its own contract.
Outer Estimate defers `current_phase → generate` until both the workshop AND
the Decision gate are resolved (see `estimate-assemble.md`).

**Decision gate deviation from `_advances_to` (documented exception):** this
phase's frontmatter declares `_advances_to: generate`, which the interpreter
loop treats as the default next `current_phase` on `HANDOFF_OK`. The Decision
gate's choice **A** ("Done for now") deliberately overrides that default and
sets `current_phase: "complete"` instead, leaving `phases.generate` at
`"pending"` (the decide-complete state) — see `estimate-assemble.md` §
"Post-Estimate: Decision Gate". This is a documented exception to "advance to
`_advances_to`", in the same spirit as the inner-workshop-reprice path
documented below skipping `HANDOFF_OK` entirely: both exist because the phase
orchestrates a user choice the frontmatter's static routing cannot express.
Choice **C** ("Generate Terraform and migration scripts") follows
`_advances_to` normally.

---

## Step: AI track

Run this in the main window, after `estimate-assemble.md` writes `estimation-infra.json` and before its Completion Handoff Gate, so the summary, the workshop offer, and the Decision gate (and its `decision-report.html`, which renders `exec-tco` from both estimates) see the AI estimate. An inner workshop reprice does not run it. The AI estimate shares no state with the infrastructure estimate. Take the first line that matches:

1. `ai-workload-profile.json` does not exist: there is no AI track. When `estimation-ai.json` or another AI file is on disk, follow § AI files no handoff recorded in `references/shared/ai-handoff.md` first.
2. `ai-handoff.json` does not exist: load `references/shared/ai-handoff.md` and follow its § Runs without a handoff record, then take the first line that matches again.
3. `ai-handoff.json` has no `infrastructure_moves` field and its `status` is not `deferred`: an earlier version wrote it. Load `references/shared/ai-handoff.md` and follow its § Records from an earlier version, then take the first line that matches again.
4. `ai-handoff.json` has `status` `deferred`: when its `reason` is `bma_absent`, run `references/shared/ai-handoff.md` Step 1 first, and take the first line that matches again when it no longer defers (the user installed the assessment). Otherwise skip the AI track, and name the deferral and its `reason` in the Estimate summary. When `estimation-ai.json` or another AI file is on disk, follow § AI files no handoff recorded in `references/shared/ai-handoff.md` first.
5. Otherwise: load `references/shared/ai-handoff.md` and run its Step 4 with `<phase>` `estimate`. bedrock-migration-assessment runs its Estimate on the AI workloads, and `accept` copies its `estimation-ai.json` here.

**After the what-if workshop.** An inner reprice does not run this step, but a scenario can change the region, compliance, or credits answer the handoff passed. When the workshop exits (`workshop-assemble.md`) and line 5 applies, run `HANDOFF accept "$MIGRATION_DIR" "$BMA_DIR" --through estimate` from `references/shared/ai-handoff.md` before the Decision gate renders anything. It changes nothing when the answers are unchanged. On `host_answers_stale`, follow that row (AI Clarify, then this phase's Step 4) so `exec-tco` never pairs a repriced infrastructure estimate with an AI estimate made for the old answers.

The Estimate summary adds one line for the AI track: the projected Bedrock monthly cost from `estimation-ai.json` `cost_comparison.projected_bedrock_monthly`, or the deferral and its reason.

---

## Scope Boundary

**This phase covers financial analysis ONLY.**

FORBIDDEN — Do NOT include ANY of:

- Changes to architecture mappings from Phase 3 (Design)
- Execution timelines or migration schedules (beyond tier classification)
- Terraform or IaC code generation
- Detailed migration procedures or runbooks
- Team staffing, human labor costs, or professional services fees
- AI workload estimation (not applicable to Heroku migrations)

**Your ONLY job: Show the financial picture of moving from Heroku to AWS. Nothing else.**
