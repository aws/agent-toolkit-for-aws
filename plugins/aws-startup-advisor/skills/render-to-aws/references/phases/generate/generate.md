---
_phase: generate
_title: "Generate Migration Artifacts"
_requires_phase: estimate
_input:
  - render-resource-inventory.json
  - preferences.json
  - aws-design.json
  - estimation-infra.json
_interactive: false
_exec:
  _agent: rw
_fragments:
  - _id: artifacts-infra
    _trigger: { _always: true }
    _file: phases/generate/generate-artifacts-infra.md
  - _id: artifacts-infra-network-storage-delivery
    _trigger: { _always: true }
    _file: phases/generate/generate-artifacts-infra-network-storage-delivery.md
  - _id: infra-data
    _trigger: { _when: "aws-design.json has a render.postgres or render.key_value mapping with disposition mapped" }
    _file: phases/generate/generate-infra-data.md
  - _id: artifacts-infra-workflow
    _trigger: { _when: "aws-design.json has a render.workflow or render.workflow_task mapping (the fragment classifies each Workflow and writes terraform/workflow.tf only for a supported one; an estate with no Workflows has nothing for it to do)" }
    _file: phases/generate/generate-infra-workflow.md
  - _id: artifacts-baseline
    _trigger: { _always: true }
    _file: phases/generate/generate-artifacts-baseline.md
  - _id: infra-compute
    _trigger: { _when: "aws-design.json maps any resource to terraform/compute.tf (ECS on Fargate, Elastic Beanstalk, Elastic Beanstalk Cluster Mode, Amazon EKS, AWS Lambda, AWS Batch, or an EventBridge Scheduler target), or maps a Workflow task row to ECS (its cluster and execution role come from compute.tf)" }
    _file: phases/generate/generate-infra-compute.md
  - _id: artifacts-docs
    _trigger: { _always: true }
    _file: phases/generate/generate-artifacts-docs.md
  - _id: artifacts-report
    _trigger: { _always: true }
    _file: phases/generate/generate-artifacts-report.md
_assemble:
  _file: phases/generate/generate-assemble.md
_produces:
  - migration-report.html
  - generation-warnings.json
  - validation-report.json
  - README.md
  - terraform/
  - scripts/
  - MIGRATION_GUIDE.md
_advances_to: complete
_preconditions:
  - _check_phase_completed: estimate
    _on_failure: _halt_and_inform
  - _check_phase_completed: workshop
    _on_failure: _halt_and_inform
  - _check_single_active_phase: true
    _on_failure: _halt_and_inform
  - _check_file_exists: [render-resource-inventory.json, preferences.json, aws-design.json, estimation-infra.json]
    _on_failure: _unrecoverable
  - _assert: "region-availability.json, when present and current, has region_verdict ok or unverified. Current means its target_region equals preferences.json `global.aws_region` and its services[].aws_service values are exactly the distinct `aws_service` strings of the aws-design.json `mappings[]` entries whose disposition is `mapped`; a file that is not current describes another design (Region or services changed since it was written): ignore it, tell the user the Region check is out of date for this design and that re-running Design refreshes it, and continue. A blocked verdict on a current file stops Generate (Terraform for a service the Region does not offer cannot apply): tell the user which services, and offer another Region (re-run Design) or removing them. An absent file means Design ran before the check existed; say the Region was not checked and continue."
    _on_failure: _halt_and_inform
  - _assert: "run_mode is decide_and_execute; absent or decide is not execution consent"
    _on_failure: _halt_and_inform
  - _assert: "if inventory discovery_sources contains render_blueprint, Blueprint semantic validation evidence is valid, consented, and bound to the current source SHA-256; otherwise the Blueprint semantic gate is not applicable"
    _on_failure: _halt_and_inform
_postconditions:
  - _check_file_exists: [migration-report.html, generation-warnings.json, validation-report.json, README.md, MIGRATION_GUIDE.md]
    _on_failure: _halt_and_inform
  - _validate_json: [generation-warnings.json, validation-report.json]
    _on_failure: _halt_and_inform
  - _assert: "validation-report.json is passed or passed_degraded_offline under the strict Render validation contract; every independent local check passed and policy_status is POLICY_OK"
    _on_failure: _halt_and_inform
  - _assert: "deferred_shared_ai_engine and any Workflow outside the proven rubric are warnings, never fabricated artifacts"
    _on_failure: _halt_and_inform
_forbids_files:
  - render-resource-inventory.json
  - render-resource-clusters.json
  - preferences.json
  - aws-design.json
  - estimation-infra.json
---

# Phase 5: Generate migration artifacts

Generate is opt-in. The main window re-reads `.phase-status.json` immediately before dispatch and requires `run_mode: "decide_and_execute"`; neither an absent value nor `decide` is consent.

## Main-window semantic preflight

Before the worker starts, the main window inspects the validated inventory's `discovery_sources`. If `render_blueprint` is absent, no Blueprint source or semantic evidence exists and this preflight is not applicable; continue Generate using the live/application/billing-backed inventory. If `render_blueprint` is present, the main window hashes the current regular, non-symlinked Blueprint bytes with SHA-256 and re-reads the consented semantic-validation evidence. Reuse is allowed only when all of these match the active discovery attempt: workspace ID, attempt ID, consent digest, Blueprint absolute source identity, source SHA-256, successful Render CLI validation status, and capture-manifest digest. If any field is absent, stale, or different, invalidate the evidence, disclose the exact read-only command, obtain renewed consent, and rerun the allowlisted `render blueprints validate` capture in the main window. A declined or failed revalidation halts Generate. The dispatched worker never invokes Render, validates the Blueprint, prompts, writes state, or emits `HANDOFF_OK`.

## Main-window artifact pre-check

Before the worker is dispatched, the main window validates the JSON artifacts the report is rendered from:

```bash
python3 "$PLUGIN_ROOT/scripts/validate-artifacts.py" \
  --run-dir "$MIGRATION_DIR" \
  --skill render-to-aws
```

Dispatch the worker only on exit `0` (`PASS`). On exit `1` (`FAIL`) surface every `ERROR` line to the user, emit `GATE_FAIL | phase=generate | fragment=artifacts-report | reason=artifact_contract`, name the phase that owns the failing artifact so the user can re-run it (for a missing `scenarios.premium`, `scenarios.balanced`, `scenarios.optimized`, `scenarios.like_for_like` or `rightsizing_delta` key, the estimate was written before the current tier semantics, for example with `scenarios.capacity_preserving` / `right_sized` and `delta_monthly_usd`: tell the user to re-run Design and then Estimate, because the Design sizing the new Estimate prices may have changed too), do **not** patch any artifact to pass validation, and do **not** dispatch the worker — so `migration-report.html` is never written. Any other exit code means the validator did not run (e.g. `python3` unavailable): tell the user the pre-report check was skipped and never record it as a pass. The dispatched worker never runs this check itself (`generate-artifacts-report.md` Step 0).

## Worker sequence

1. Re-read and validate inventory, preferences, design, and estimate inputs.
2. Emit Terraform for every supported selected target by following `generate-artifacts-infra.md` and, for Workflow rows, `generate-infra-workflow.md`.
3. Emit cutover, migration, verification, and rollback documentation and scripts by following `generate-artifacts-docs.md`.
4. Emit the report and warnings by following `generate-artifacts-report.md`.
5. Run the file-only accounting and scan rules in `generate-assemble.md`. The worker does not create `validation-report.json`.

## Main-window validation and completion

After the worker returns, the main window performs every validation stage in `generate-assemble.md`, writes the single canonical `validation-report.json`, and evaluates this phase's postconditions. Stage 7 runs two report validators with absolute paths, in order: the plugin-root shared validator `$PLUGIN_ROOT/scripts/validate-migration-report.py` (structure, readability, accessibility, shared cost anchors) and the render-local `$SKILL_BASE/scripts/validate-render-migration-report.py` (render-specific sections, target rows, accounting, ledger). Both must print `REPORT_OK`; a failure from either renames the report to `migration-report.incomplete.html` and blocks completion. The main window never patches generated content to force a pass. Only after every gate passes does it write phase state, emit `HANDOFF_OK`, and advance to `complete`.

There is no skip-and-complete path. `passed_degraded_offline` is limited to an identified provider-registry failure during `terraform init` (and the consequential inability to run provider-backed `terraform validate`); formatting, local syntax where available, policy, secret, JSON Schema, report, and accounting checks still must pass.
