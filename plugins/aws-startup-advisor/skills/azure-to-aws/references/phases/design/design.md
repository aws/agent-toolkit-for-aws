---
_phase: design
_title: "Design AWS Architecture"
_requires_phase: clarify
_input:
  - azure-resource-inventory.json
  - azure-resource-clusters.json
  - preferences.json
_knowledge:
  - { file: knowledge/design/fast-path-services.json }
  - { file: references/shared/schema-design-aws.md }
  - { file: knowledge/design/azure-region-map.json }
  - { file: knowledge/design/appservice-eb-sizing.json, _when: "the inventory contains a Microsoft.Web/serverfarms resource" }
  - { file: knowledge/design/vm-ec2-sizing.json, _when: "the inventory contains a Microsoft.Compute/virtualMachines or virtualMachineScaleSets resource, or an AKS node pool whose vm_size must be resolved" }
  - { file: knowledge/design/aks-eks-sizing.json, _when: "the inventory contains a Microsoft.ContainerService/managedClusters resource" }
  - { file: knowledge/design/flexible-server-rds-sizing.json, _when: "the inventory contains a Microsoft.DBforPostgreSQL/* or Microsoft.DBforMySQL/* resource" }
  - { file: knowledge/design/cosmos-dynamodb-conversion.json, _when: "the inventory contains a Microsoft.DocumentDB/databaseAccounts resource whose kind is GlobalDocumentDB — the Core (SQL) API only" }
  - { file: knowledge/design/disk-ebs-sizing.json, _when: "the inventory contains a Microsoft.Compute/disks resource" }
  - { file: knowledge/estimate/rightsizing-thresholds.json, _when: "an eligible utilization row exists: metric_error is false, sample_count > 0, and numeric window_days meets min_window_days; unknown RDfA windows do not qualify" }
  - { file: references/design-refs/ai.md, _when: "ai-workload-profile.json exists AND (summary.ai_source is 'other', OR any workloads[] capability is document_extraction, image_analysis, or speech_transcription, OR any models[] service starts with cognitive_ or is azure_ml)" }
  - { file: references/vendored/ai/schema-design-aws-ai.md, _when: "ai-workload-profile.json exists AND summary.ai_source is 'other'" }
_fragments:
  - _id: infra
    _trigger: { _when: "azure-resource-inventory.json exists in $MIGRATION_DIR" }
    _file: phases/design/design-infra.md
_assemble:
  _file: phases/design/design-assemble.md
_produces:
  - aws-design.json
  - aws-design-ai.json
  - { file: region-availability.json, _when: "an infra route is active (azure-resource-inventory.json exists) and aws-design.json services[] is non-empty" }
_advances_to: estimate
_re_entry_guard:
  _stale_if_completed: estimate
  _stale_artifact: estimation-infra.json
  _on_reentry: stop_unless_confirmed
  _on_confirm: reset_downstream_to_pending
_preconditions:
  - _check_phase_completed: clarify
    _on_failure: _halt_and_inform
  - _check_single_active_phase: true
    _on_failure: _halt_and_inform
  - _check_file_exists: preferences.json
    _on_failure: _unrecoverable
  - _validate_json: preferences.json
    _on_failure: _unrecoverable
  - _assert: "WHEN azure-resource-inventory.json exists (a full or mixed migration): azure-resource-clusters.json also exists, and both validate as JSON. WHEN the run is AI-only (azure-resource-inventory.json absent): ai-workload-profile.json exists and validates against schema-discover-ai.md instead — this mirrors Clarify's own precondition for the identical fork"
    _on_failure: _unrecoverable
_postconditions:
  - _assert: "WHEN an infra route is active (azure-resource-inventory.json exists): aws-design.json exists, validates, and satisfies every services[]/cluster assert below. WHEN the run is AI-only (azure-resource-inventory.json absent): aws-design.json is NOT required to exist — there is no infra to design — and aws-design-ai.json alone satisfies this phase's completion in combination with the AI-only postconditions already present below"
    _on_failure: _halt_and_inform
  - _assert: "WHEN aws-design.json exists: it has phase == 'design' and a valid timestamp; services[] is present (empty only if every resource was deferred or skipped)"
    _on_failure: _halt_and_inform
  - _assert: "WHEN aws-design.json exists: every services[] entry has service_id, azure_id, azure_type, aws_service, aws_config, confidence, and rationale; confidence is one of deterministic, measured, inferred, billing_inferred"
    _on_failure: _halt_and_inform
  - _assert: "WHEN aws-design.json exists: every entry whose confidence is 'deterministic' matches a row in the Direct Mappings table, and no pattern constraint changed its aws_service — a pattern may narrow rubric candidates and may never override a deterministic mapping"
    _on_failure: _halt_and_inform
  - _assert: "WHEN aws-design.json exists: every cluster in azure-resource-clusters.json appears in clusters[] with pattern_id, pattern_status, a cluster-level rationale, and constraints_imposed; target_architecture is a real string when pattern_status is 'recognized' and is null otherwise — a plausible architecture string written while design-refs/patterns.md is absent is the failure this checks for"
    _on_failure: _halt_and_inform
  - _assert: "WHEN aws-design.json exists: no Microsoft.Web/sites resource has an entry in services[], deferred[], or pending_rubric[] unless preferences.json records an explicit isolation split for its plan — function apps included; the compute line belongs to the Microsoft.Web/serverfarms plan, and every serverfarms entry carries hosted_app_azure_ids and sizing_source"
    _on_failure: _halt_and_inform
  - _assert: "WHEN aws-design.json exists: every resource in the inventory is accounted for EXACTLY ONCE: mapped in services[], deferred in deferred[], held in pending_rubric[] because its rubric file is absent, or recorded in warnings[] as a skip or as an edge-bearing config source that was consumed"
    _on_failure: _halt_and_inform
  - _assert: "WHEN aws-design.json exists: iac_metadata.untranslated_types is empty; a type Discover could not name is treated as cost-bearing and STOPs the design, because the skill cannot demonstrate that a resource it could not identify is free"
    _on_failure: _halt_and_inform
  - _assert: "WHEN aws-design.json exists: every deferred[] entry carries aws_service 'Deferred — specialist engagement' and a reason, and carries NO confidence field — a deferral did not come from a rubric"
    _on_failure: _halt_and_inform
  - _assert: "WHEN aws-design.json exists: AWS App Runner does not appear as a target anywhere in it"
    _on_failure: _halt_and_inform
  - _assert: "WHEN aws-design.json exists: every entry whose confidence is 'measured' cites utilization evidence with metric_error false, sample_count > 0, and a numeric window_days meeting confidence_rules.min_window_days. Null/unknown windows and zero-sample rows remain inferred; p95 zero is eligible when positively sampled"
    _on_failure: _halt_and_inform
  - _assert: "WHEN the AI track is active (ai-workload-profile.json exists AND either its summary.ai_source is 'other' OR ai-handoff.json exists with a status other than deferred): aws-design-ai.json exists. On the delegate route its SHA-256 equals ai-handoff.json artifacts['aws-design-ai.json'] (accept copied it, and it was not edited). On the traditional_ml route it validates against references/vendored/ai/schema-design-aws-ai.md and every design_blocks[] row has target_bedrock_model null and a non-null target_aws_service. WHEN the AI track is not active, aws-design-ai.json does not exist"
    _on_failure: _halt_and_inform
  - _assert: "WHEN aws-design-ai.json exists: every design_blocks[] row has exactly one of target_bedrock_model / target_aws_service non-null (XOR), and every document_extraction/image_analysis/speech_transcription row has target_bedrock_model null and a non-null target_aws_service — per references/vendored/ai/schema-design-aws-ai.md"
    _on_failure: _halt_and_inform
  - _assert: "WHEN aws-design-ai.json exists AND its metadata.ai_sources[] has an entry with provider openai: every source model that is available on Bedrock and carried by the target region maps to itself with model_change false — not to a Claude/Nova substitute; and no bare proprietary openai.gpt-* model ID (including bare openai.gpt-5.5 or openai.gpt-5.4) is paired with a converse/bedrock-runtime migration path (bare proprietary openai.gpt-* IDs use Mantle only; runtime_openai_cris accepts documented Astra us./global., GPT-5.6/GPT-6 and GPT-5.5/GPT-5.4 us./global. profiles with caller-region checks and the selected API; GPT-5.6, GPT-6, GPT-5.5 and GPT-5.4 models MAY use migration_path: runtime_openai_cris on bedrock-runtime — this is not a violation; a same-model proprietary GPT row records migration_path runtime_openai_cris by default and a mantle_* path only with a recorded mantle_selector)"
    _on_failure: _halt_and_inform
  - _assert: "WHEN aws-design-ai.json exists: regional_warnings[] and multi_model_warnings[] are present (empty is fine), and App Runner appears nowhere"
    _on_failure: _halt_and_inform
  - _assert: "WHEN an infra route is active and aws-design.json services[] is non-empty: region-availability.json exists, validates against the region-availability contract, is current (its target_region equals preferences.json `global.target_region.value` and its services[].aws_service values are exactly the distinct `aws_service` strings of services[]), and its region_verdict is ok, unverified or blocked with every service row derived from its raw signals and failed_calls (references/vendored/region/region-availability.md). A blocked verdict does not fail Design: it is reported to the user with the offer to change Region or drop the service, and Generate stops on it. WHEN an infra route is active and aws-design.json services[] is empty: no region-availability.json exists (a file left by an earlier Design run is deleted, not kept)."
    _on_failure: _halt_and_inform
_forbids_files:
  - README.md
  - "*.txt"
  - "terraform/**"
  - MIGRATION_GUIDE.md
  - estimation-infra.json
---

# Phase 3: Design AWS Architecture

## Orientation

Turn the inventory, the clusters, and the confirmed preferences into
`aws-design.json`. Two product goals have to hold at once, and they pull against each
other the moment a workload-level decision disagrees with a per-resource one:

1. **Holistic** — the output describes workloads, not independent rows.
2. **Pre-determined where there is no ambiguity** — an unambiguous service is not
   routed through a rubric that could reason its way to a different answer.

The precedence order below is what reconciles them.

## Precedence order

1. **Skip Mappings** — not a target at all.
2. **Specialist gates → `Deferred`.** "We do not know" must never be overridden by
   anything below it.
3. **Eliminators** — hard technical blockers. Lambda's 30-minute ceiling is physics,
   not a preference.
4. **Direct Mappings → `deterministic`** — the pre-determined recommendations.
5. **Pattern constraint** — the holistic layer, applied to whatever is left.
6. **Six-criteria rubric** — chooses _within_ the pattern's candidate set:
   Eliminators, Operational Model, User Preference, Feature Parity, Cluster Context,
   Simplicity, applied in order, first match wins.
7. **Preferred-target substitution.**
8. **Post-selection** — right-sizing from measured utilization, then CPU
   architecture.

> **INVARIANT: a pattern may never change a `deterministic` mapping's target. It may
> only choose among rubric candidates.**

If a pattern could override a fast-path row, the `deterministic` tier would stop
meaning anything and its user-facing label ("Standard pairing") would be false. So a
genuine pattern/fast-path conflict is evidence the row does not belong in Direct
Mappings — the fix is to demote the row, never to let the pattern win.

Right-sizing is **post-selection, not a seventh criterion.** The six criteria select
a _service_ and never touch capacity; adding a seventh would break "apply in order,
first match wins". Each rubric file gets an additive `## Right-Sizing` section,
structurally parallel to `## CPU Architecture`.

## Status — build step 5 (both passes, partial)

**Pass 1 and pass 2 both run.** `knowledge/design/fast-path-services.json` carries the
disposition table; these are on disk — `compute.md`, `database.md`,
`networking.md`, `messaging.md`, `analytics.md`, `storage.md`, `identity.md`,
`fast-path.md` and `specialist-gates.md`. A resource routed by `index.md` to a category file that is **not** on disk
still halts rather than being improvised; `ai.md` is on disk (the AI-workload rubric);
only `licensing.md`, `gpu-hpc.md` and `patterns.md` are still to come.

**Check the filesystem, not this paragraph.** A status list in prose goes stale the moment a
file lands, and the halt decision reads from disk. If this list and `ls` disagree, `ls` is
right and this list is the bug.

Still absent: `patterns.md` and the cluster-level `data-pipeline` gate.
Clustering itself is real; only pattern recognition is outstanding, so every
cluster carries `pattern_status: "catalog_absent"`. The category rubrics named
above are on disk; AI workloads are designed by bedrock-migration-assessment (§ Step: AI track). Sizing tables under
`knowledge/design/` are on disk; look them up rather than treating them as future.

**A missing SIZING table is treated more softly than a missing RUBRIC file, on purpose.**
Without `appservice-eb-sizing.json` the design still names Elastic Beanstalk and states a
dev-tier instance size as a default; without `compute.md` it would have to invent the
service choice. The first degrades a number's precision, the second fabricates the answer.

The `_postconditions` encode the FINISHED contract, so some still fail by construction —
a halted design does not account for every resource. That is intended: the gate reports
the skill's gap loudly rather than letting a plausible mapping pass for a real one.

## Step: Run the phase

1. Order clusters by tier: network/identity/secrets → data → compute → edge.
2. Run each fragment whose `_trigger` holds.
3. Run `design-assemble.md`.
4. Run § Step: AI track.
5. Evaluate `_postconditions`. On all-pass emit `HANDOFF_OK`; on any failure emit
   `GATE_FAIL` and stop.

## Step: AI track

The AI design runs after the infrastructure design and shares no state with it. Take the first line that matches:

1. `ai-workload-profile.json` does not exist: there is no AI track. When `aws-design-ai.json` is on disk from an earlier pass, delete it.
2. `summary.ai_source` in `ai-workload-profile.json` is `other` (the `traditional_ml` route): follow `references/design-refs/ai.md` § Write the design.
3. `ai-handoff.json` does not exist: load `references/shared/ai-handoff.md` and follow its § Runs without a handoff record, then take the first line that matches again.
4. `ai-handoff.json` has `status` `deferred`: skip the AI track, and name the deferral and its `reason` in the Design summary. When `aws-design-ai.json` is on disk, this skill wrote it on an earlier pass (`route` already removed every copy the handoff recorded), so delete it.
5. Otherwise: load `references/shared/ai-handoff.md` and run its Step 4 with `<phase>` `design`. bedrock-migration-assessment designs the AI workloads, and `accept` copies its `aws-design-ai.json` here.

**Traditional-AI items on line 5.** `convert` leaves out traditional AI services, and the assessment does not design them. In the Design summary, list each `ai-workload-profile.json` `workloads[]` entry whose `capability` is `document_extraction`, `image_analysis`, or `speech_transcription`, and each `models[]` entry whose `service` starts with `cognitive_` or is `azure_ml`. Name its AWS target from `references/design-refs/ai.md` (Textract, Rekognition, Transcribe, Comprehend, Translate, Polly, or SageMaker), and say it is not in `aws-design-ai.json` and is not estimated.
