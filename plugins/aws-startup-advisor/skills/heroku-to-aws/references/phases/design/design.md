---
_phase: design
_title: "Design AWS Architecture"
_requires_phase: clarify
_input:
  - heroku-resource-inventory.json
  - preferences.json
_knowledge:
  - { file: knowledge/design/dyno-eb-sizing.json, _when: "inventory has a formation AND (design_constraints.compute_target.default is exactly elastic_beanstalk OR design_constraints.compute_target.value is exactly elastic_beanstalk OR design_constraints.compute_target is absent OR any compute_target override is exactly elastic_beanstalk). elastic_beanstalk_cluster does NOT load this table: it takes its requests and node type from eks-pod-sizing.json." }
  - { file: knowledge/design/dyno-fargate-sizing.json, _when: "inventory has a formation AND (design_constraints.compute_target.default is ecs-fargate OR design_constraints.compute_target.value is ecs-fargate OR design_constraints.compute_target.default is exactly elastic_beanstalk OR design_constraints.compute_target.value is exactly elastic_beanstalk OR design_constraints.compute_target is absent OR any compute_target override is ecs-fargate)" }
  - { file: knowledge/design/eks-pod-sizing.json, _when: "inventory has a formation AND (design_constraints.compute_target.default is eks-managed or eks-or-ecs or elastic_beanstalk_cluster OR design_constraints.compute_target.value is eks-managed or eks-or-ecs or elastic_beanstalk_cluster OR any compute_target override is elastic_beanstalk_cluster). Beanstalk Cluster uses its rows for cpu and memory requests and its node_size_rank for the node type, exactly as the EKS branch does." }
  - { file: knowledge/design/postgres-rds-sizing.json, _when: "inventory has a heroku-postgresql addon" }
  - { file: knowledge/design/redis-elasticache-sizing.json, _when: "inventory has a heroku-redis addon OR a rediscloud addon" }
  - { file: knowledge/design/kafka-msk-sizing.json, _when: "inventory has a heroku-kafka addon" }
  - { file: knowledge/design/fast-path-addons.json, _when: "inventory has a non-core addon (not postgresql/redis/kafka)" }
_fragments:
  - _id: mapping-engine
    _trigger: { _always: true }
    _file: phases/design/design-mapping.md
  - _id: eks-mapping
    _trigger: { _when: "preferences.design_constraints.compute_target.default is 'eks-managed' or 'eks-or-ecs' OR preferences.design_constraints.compute_target.value is 'eks-managed' or 'eks-or-ecs'" }
    _file: phases/design/design-eks.md
_assemble:
  _file: phases/design/design-assemble.md
_produces:
  - aws-design.json
  - { file: region-availability.json, _when: "aws-design.json services[] is non-empty" }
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
  - _check_file_exists: [heroku-resource-inventory.json, preferences.json]
    _on_failure: _unrecoverable
  - _validate_json: [heroku-resource-inventory.json, preferences.json]
    _on_failure: _unrecoverable
_postconditions:
  - _check_file_exists: aws-design.json
    _on_failure: _halt_and_inform
  - _validate_json: aws-design.json
    _on_failure: _halt_and_inform
  - _assert: "WHEN aws-design.json services[] is non-empty: region-availability.json exists, validates against the region-availability contract, is current (its target_region equals preferences.json `global.target_region` and its services[].aws_service values are exactly the distinct `aws_service` strings of services[]), and its region_verdict is ok, unverified or blocked with every service row derived from its raw signals and failed_calls (references/vendored/region/region-availability.md). A blocked verdict does not fail Design: it is reported to the user with the offer to change Region or drop the service, and Generate stops on it. WHEN aws-design.json services[] is empty: no region-availability.json exists (a file left by an earlier Design run is deleted, not kept)."
    _on_failure: _halt_and_inform
  - _assert: "aws-design.json has phase == 'design' and a valid timestamp; services[] is present (empty only if all resources deferred)"
    _on_failure: _halt_and_inform
  - _assert: "every services[] entry has service_id, source_resource_id, heroku_app, aws_service, confidence, aws_config; every deferred[] entry has addon_name, addon_plan, provider, reason, recommendation"
    _on_failure: _halt_and_inform
  - _assert: "vpc_design is present with a valid mode (existing_vpc or new_vpc); if existing_vpc then existing_vpc_id is non-empty; if new_vpc then at least 2 subnets across separate AZs"
    _on_failure: _halt_and_inform
  - _assert: "metadata.total_services matches services[].length"
    _on_failure: _halt_and_inform
  - _assert: "every services[] entry whose aws_service is 'RDS PostgreSQL' or 'Aurora PostgreSQL' has aws_config.engine_version equal to the integer part of the source add-on's config.pg_version ('16.4' -> '16'); when pg_version is absent it is '18' and warnings[] names the app. No such entry has an engine_version lower than its source major"
    _on_failure: _halt_and_inform
  - _assert: "no Fir-specific Terraform (ARM/Graviton instance targeting, Fir builder project.toml) appears anywhere in output; Cedar containerization via pack build (containerization_method cnb_heroku_builder) is not Fir-specific"
    _on_failure: _halt_and_inform
  - _assert: "if ai-workload-profile.json exists and ai-handoff.json has a status other than deferred, aws-design-ai.json exists and ai-handoff.json through is design, estimate or generate (§ Step: AI track); otherwise aws-design-ai.json does not exist"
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

Single-pass mapping engine: translate each Heroku resource to its AWS equivalent
using deterministic lookup tables. No clustering, no dependency graphs — resources
are processed as a flat list in input order.

Composed of a mapping fragment + one assembler (declared in the frontmatter
`_fragments`/`_assemble`); the interpreter runs the fragments whose `_trigger` is
true, then the assembler, and evaluates the `_knowledge` `_when` guards to load only
the sizing tables the inventory needs (see `INTERPRETER.md` § `_knowledge`). The
compute target branch is selected by `design_constraints.compute_target`: Elastic
Beanstalk is the default, Fargate is the direct-container override, and EKS is the
Kubernetes-team alternative. The preferred shape is `compute_target.default` plus
per-formation `overrides[]`; legacy `compute_target.value` is accepted only for
reused older preferences. The EKS branch (`design-eks`, fired by its `_when` trigger
when the global compute target selects EKS) is an ALTERNATIVE path, not an addition:
it maps ALL formations to EKS pods + an `eks_cluster` aggregate instead of the
EB/Fargate paths. On the Beanstalk **Standard** path, persistent non-web formations with
`quantity > 1` route to Fargate to preserve Heroku worker capacity, because a Standard
single-instance environment holds one instance. Beanstalk **Cluster** has no such limit:
it runs a non-web formation at its dyno count as replicas, so nothing routes off it.
On the Fargate path, a web formation gets `ecs_mode: "express"` only when its app does not resolve to CNB (`app_containerization_method != "cnb_heroku_builder"`); CNB web formations use a standard ECS service (`ecs_mode_reason: "cnb_image"`) because their image comes from the app's ECR repository and an image-tag variable, which the Express template does not support.

---

## Step: AI track

Run this in the main window, after `design-assemble.md` writes `aws-design.json` and before its Completion Handoff Gate. The AI design shares no state with the infrastructure design. Take the first line that matches:

1. `ai-workload-profile.json` does not exist: there is no AI track. When `aws-design-ai.json` or another AI file is on disk, follow § AI files no handoff recorded in `references/shared/ai-handoff.md` first.
2. `ai-handoff.json` does not exist: load `references/shared/ai-handoff.md` and follow its § Runs without a handoff record, then take the first line that matches again.
3. `ai-handoff.json` has no `infrastructure_moves` field and its `status` is not `deferred`: an earlier version wrote it. Load `references/shared/ai-handoff.md` and follow its § Records from an earlier version, then take the first line that matches again.
4. `ai-handoff.json` has `status` `deferred`: when its `reason` is `bma_absent`, run `references/shared/ai-handoff.md` Step 1 first, and take the first line that matches again when it no longer defers (the user installed the assessment). Otherwise skip the AI track, and name the deferral and its `reason` in the Design summary. When `aws-design-ai.json` or another AI file is on disk, follow § AI files no handoff recorded in `references/shared/ai-handoff.md` first.
5. Otherwise: load `references/shared/ai-handoff.md` and run its Step 4 with `<phase>` `design`. bedrock-migration-assessment runs its Design on the AI workloads, and `accept` copies its `aws-design-ai.json` here.

---

## Scope Boundary

**This phase covers Heroku → AWS Design ONLY.**

FORBIDDEN — Do NOT include ANY of:

- Cost estimates or pricing calculations (that is Phase 4 — Estimate)
- Terraform generation or HCL code (that is Phase 5 — Generate)
- Migration scripts or runbooks (that is Phase 5 — Generate)
- Data migration procedures (that is Phase 5 — Generate)
- Feedback collection or plan sharing (that is Phase 6 — Feedback)
- Clarify questions or preference gathering (that is Phase 2 — Clarify)
- Resource discovery or API calls (that is Phase 1 — Discover)

**Your ONLY job: Map each Heroku resource to its AWS equivalent. Nothing else.**
