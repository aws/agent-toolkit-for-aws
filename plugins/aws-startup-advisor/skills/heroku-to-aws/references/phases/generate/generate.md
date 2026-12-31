---
_phase: generate
_title: "Generate Migration Artifacts"
_requires_phase: estimate
_input:
  - aws-design.json
  - estimation-infra.json
  - preferences.json
  - heroku-resource-inventory.json
_knowledge:
  - { file: references/phases/generate/generate-terraform-vpc-existing.md, _when: "aws-design.json vpc_design.mode == 'existing_vpc'; loaded at generate-terraform.md Step 4" }
  - { file: references/phases/generate/generate-terraform-vpc-new.md, _when: "aws-design.json vpc_design.mode == 'new_vpc'; loaded at generate-terraform.md Step 4" }
_fragments:
  - _id: terraform
    _trigger: { _always: true }
    _file: phases/generate/generate-terraform.md
  - _id: terraform-fargate
    _trigger: { _when: "aws-design.json has a service with aws_service containing 'Fargate' OR aws_service == 'ALB'" }
    _file: phases/generate/generate-terraform-fargate.md
  - _id: terraform-database
    _trigger: { _when: "aws-design.json has a service with aws_service containing 'RDS' or 'Aurora'" }
    _file: phases/generate/generate-terraform-database.md
  - _id: terraform-cache
    _trigger: { _when: "aws-design.json has a service with aws_service containing 'ElastiCache'" }
    _file: phases/generate/generate-terraform-cache.md
  - _id: terraform-messaging
    _trigger: { _when: "aws-design.json has a service with aws_service containing 'MSK'" }
    _file: phases/generate/generate-terraform-messaging.md
  - _id: terraform-finish
    _trigger: { _always: true }
    _file: phases/generate/generate-terraform-finish.md
  - _id: terraform-beanstalk
    _trigger: { _when: "aws-design.json has a service with aws_service == 'Elastic Beanstalk'" }
    _file: phases/generate/generate-terraform-beanstalk.md
  - _id: terraform-beanstalk-cluster
    _trigger: { _when: "aws-design.json has a service with aws_service == 'Beanstalk Cluster'" }
    _file: phases/generate/generate-terraform-beanstalk-cluster.md
  - _id: terraform-dns
    _trigger: { _when: "preferences.json data.dns_strategy == 'route53' AND at least one heroku-resource-inventory.json domain belongs to a heroku_app whose web formation is Elastic Beanstalk or Fargate in aws-design.json" }
    _file: phases/generate/generate-terraform-dns.md
  - _id: eks-generate
    _trigger: { _when: "aws-design.json has an eks_cluster entry OR a service with aws_service == 'EKS'" }
    _file: phases/generate/generate-eks.md
_assemble:
  _file: phases/generate/generate-assemble.md
_produces:
  - terraform/main.tf
  - terraform/baseline.tf
  - terraform/variables.tf
  - terraform/outputs.tf
  - terraform/security.tf
  - terraform/.gitignore
  - terraform/terraform.tfvars.example
  - { file: MIGRATION_GUIDE.md, _when: "every run; the guide worker writes it after this worker returns (§ Guide worker), so this worker's self-check skips it" }
  - { file: README.md, _when: "every run; the guide worker writes it after this worker returns (§ Guide worker), so this worker's self-check skips it" }
  - { file: migration-report.html, _when: "every run; the report worker writes it after this worker returns (§ Report worker), so this worker's self-check skips it" }
  - generation-warnings.json
  - validation-report.json
_advances_to: complete
_interactive: false
_exec:
  _agent: rwx
_preconditions:
  - _check_phase_completed: estimate
    _on_failure: _halt_and_inform
  - _check_single_active_phase: true
    _on_failure: _halt_and_inform
  - _check_file_exists: [aws-design.json, estimation-infra.json, preferences.json, heroku-resource-inventory.json]
    _on_failure: _unrecoverable
  - _assert: "region-availability.json, when present and current, has region_verdict ok or unverified. Current means its target_region equals preferences.json `global.target_region` and its services[].aws_service values are exactly the distinct `aws_service` strings of aws-design.json `services[]`; a file that is not current describes another design (Region or services changed since it was written): ignore it, tell the user the Region check is out of date for this design and that re-running Design refreshes it, and continue. A blocked verdict on a current file stops Generate (Terraform for a service the Region does not offer cannot apply): tell the user which services, and offer another Region (re-run Design) or removing them. An absent file means Design ran before the check existed; say the Region was not checked and continue."
    _on_failure: _halt_and_inform
  - _validate_json: [aws-design.json, estimation-infra.json, preferences.json, heroku-resource-inventory.json]
    _on_failure: _unrecoverable
  - _assert: "Tier-basis check: estimation-infra.json projected_costs._premium_basis and projected_costs._optimized_basis are both present. If either is absent the file predates the current Premium / Optimized definitions: tell the user its Premium and Optimized figures were produced under the earlier tier definitions and offer to re-run Estimate first (a user-confirmed re-run, never a silent repair; set phases.estimate and phases.generate back to pending only if they accept). If they decline, continue, and the report's reading guide states the earlier-definitions notice (report-decision-core.md, How to read cost tiers) instead of the new derivations."
    _on_failure: _halt_and_inform
  - _assert: "preferences.json metadata.questions_deferred_to_generate is absent or an empty array — every Generate-time question Clarify defaulted (Q4 maintenance window, Q6c DB migration method, Q12d EB deploy method) was asked at the Decision gate's 'Confirm execution choices' step (estimate-assemble.md). A non-empty array means MIGRATION_GUIDE.md / Terraform is about to be written against an answer the user never gave; return to that step."
    _on_failure: _halt_and_inform
  - _assert: "When the design contains RDS PostgreSQL or Aurora PostgreSQL, rds-windows.json exists with the validated backup_window and maintenance_window prepared from current confirmed preferences by the main-window Decision gate. If absent or invalid, return to that gate before dispatch; the worker must not compute these using its policy-only shell."
    _on_failure: _halt_and_inform
_postconditions:
  - _check_file_exists: [terraform/main.tf, terraform/baseline.tf, terraform/variables.tf, terraform/outputs.tf, terraform/security.tf, terraform/.gitignore, terraform/terraform.tfvars.example, MIGRATION_GUIDE.md, README.md, migration-report.html, generation-warnings.json, validation-report.json]
    _on_failure: _halt_and_inform
  - _assert: "terraform/main.tf has valid provider configuration; terraform/variables.tf declares at least an aws_region variable"
    _on_failure: _halt_and_inform
  - _assert: "terraform/baseline.tf contains a locals block with cloudtrail_retention_days set to a positive integer, plus aws_account_alternate_contact resources for each of operations, billing, and security, aws_iam_account_password_policy, aws_s3_account_public_access_block, aws_ebs_encryption_by_default, aws_accessanalyzer_analyzer, aws_ec2_instance_metadata_defaults, aws_cloudtrail with its log bucket, aws_budgets_budget, and aws_guardduty_detector"
    _on_failure: _halt_and_inform
  - _assert: "terraform/baseline.tf has the Compliance-Conditional section (aws_config_* recorder/delivery/status, aws_securityhub_account, FSBP standards subscription) exactly when the normalized preferences compliance array contains soc2, pci, hipaa, or fedramp; a PCI DSS standards subscription exists only when it contains pci; no NIST 800-53 standards subscription exists regardless of compliance values"
    _on_failure: _halt_and_inform
  - _assert: "terraform/compliance.tf exists exactly when the normalized preferences compliance array contains soc2, pci, hipaa, or fedramp (the deep-posture regimes; a none/unknown/empty or gdpr/ccpa-only estate emits no such file). When present it declares the regime's deeper posture above the baseline per compliance-core Part 4 — for example aws_config_conformance_pack plus the controls CQ1–CQ4 trigger (aws_macie2_account, aws_inspector2_enabler, aws_guardduty_detector_feature, Backup Vault Lock, aws_vpc_endpoint interface endpoints, a Security Hub CIS standards subscription) — and never re-declares a baseline.tf resource (the Config recorder, the GuardDuty detector, or the Security Hub account); CloudHSM, Network Firewall, and Shield Advanced appear only commented out. This gate is READ-ONLY: do not run a generator, edit .tf, or edit the verdict here"
    _on_failure: _halt_and_inform
  - _assert: "terraform/variables.tf declares operations_email, billing_email, and security_email with no defaults and placeholder-rejecting validation blocks, and terraform/terraform.tfvars.example lists all three with TODO placeholders"
    _on_failure: _halt_and_inform
  - _validate_json: [validation-report.json]
    _on_failure: _halt_and_inform
  - _assert: "validation-report.json has $schema 'validation-report/v2' and its policy_status is 'POLICY_OK' (produced by the assembler after every Terraform-producing fragment, including conditional eks-generate, completed; a not_run placeholder is never accepted). POLICY_FAIL or not_run fails closed. TRUST BOUNDARY: this gate reads the worker-written verdict and trusts its provenance claim (the worker MUST NOT invent POLICY_OK — see generate-assemble.md); it does NOT independently re-run the checker to re-derive the result. This is the same trust level as every other _postconditions _assert here (each reads what the worker wrote). This gate is READ-ONLY: do not run the checker, edit .tf, or edit the verdict here."
    _on_failure: _halt_and_inform
  - _assert: "at least one domain .tf file exists beyond the core files"
    _on_failure: _halt_and_inform
  - _assert: "MIGRATION_GUIDE.md has Prerequisites, Verification, Cutover, and Rollback sections, in that order, with Decommission after Rollback; the Rollback section names a DNS-revert action (when terraform/dns.tf exists: one that persists cutover_weight in terraform.tfvars, never a one-command -var override; otherwise: setting each hostname back to its Heroku DNS target at the current provider). When Postgres is in the design, the Rollback section states where the primary database is after the Phase 2 database handoff, never instructs dropping that database as a disposable copy, and gives a database failback that stops every writer (Heroku maintenance plus every process type scaled to 0 and Scheduler disabled, with the formation recorded for restore; Fargate via writers_quiesced in terraform.tfvars, which is emitted whether or not dns.tf exists, so a later apply stays at 0; Elastic Beanstalk via the Auto Scaling group, never MinSize 0, and later applies do not apply aws_elastic_beanstalk_environment; EKS by writing replicas 0 into kubernetes/*-deployment.yaml from the migration directory and applying it), confirms no application session is active, resets the Heroku public schema, restores with pg_restore --exit-on-error, restores the recorded formation and checks web readiness before maintenance:off, and stops if that restore fails. When Elastic Beanstalk is in the design the failback DNS move is aws route53 change-resource-record-sets, and a saved plan that changes aws_elastic_beanstalk_environment is not applied. When Postgres is not in the design, the Rollback section contains no pg_dump, pg_restore, or migrate-postgres.sh command. README.md lists the artifacts"
    _on_failure: _halt_and_inform
  - _assert: "if preferences.json data.dns_strategy (the field Clarify Q10 writes; there is no global.dns_strategy) is 'route53' and at least one heroku-resource-inventory.json resource_type 'domain' resource belongs to a heroku_app whose web formation is an Elastic Beanstalk or Fargate service in aws-design.json, then terraform/dns.tf exists and declares hosted_zone_ids (map, one zone per hostname), heroku_dns_targets, heroku_apex_ips, and cutover_weight variables, a per-hostname local.aws_targets map (no shared scalar target), weighted apex_heroku/apex_aws records, and an aws_acm_certificate_validation resource, and no terraform file declares var.acm_certificate_arn; otherwise — including every EKS design and every domain whose app has no EB/Fargate web service — terraform/dns.tf does not exist and such domains are listed in generation-warnings.json"
    _on_failure: _halt_and_inform
  - _assert: "migration-report.html has decision-summary (with Migrate if / Stay entirely if and a Next steps ordered list), exec-share, exec-services, exec-costs, exec-optimization, developer-workflow, exec-timeline, exec-risks, exec-assumptions, appendix-services, appendix-costs, appendix-optimization, appendix-artifacts, appendix-config, appendix-security, appendix-assumptions, appendix-glossary, the GCP visual-shell selectors including .share-card, and a draft-for-review footer; the security appendix names What it does and Threat mitigated; the configuration appendix has Question, Your choice, Source and Design consequence columns; if scenarios/index.json has ≥2 scenarios, also what-if-scenarios"
    _on_failure: _halt_and_inform
  - _assert: "report-validation-status.json exists and its report_status is 'REPORT_OK', stamped by the main-window 'Finish Generate' report-validation step (described below, run BEFORE this gate); a REPORT_FAIL, a missing/not_run stamp (validator could not run), or a missing file blocks completion. This gate is READ-ONLY: do not run the validator or edit the report/stamp here."
    _on_failure: _halt_and_inform
  - _assert: "artifact-validation-status.json exists, validates as JSON, and has artifact_status 'ARTIFACTS_OK' from the main-window generated-artifact checker. ARTIFACTS_FAIL, ARTIFACTS_ERROR, a missing checker, or a missing report blocks completion; never substitute a prose review or a fabricated success stamp."
    _on_failure: _halt_and_inform
  - _assert: "if Postgres is in the design, scripts/migrate-postgres.sh exists; if Redis is in the design, scripts/migrate-redis.sh exists"
    _on_failure: _halt_and_inform
  - _assert: "if EKS is in the design, terraform/eks.tf exists WITH cluster + node group resources, AND a kubernetes/ directory has namespace + deployment manifests"
    _on_failure: _halt_and_inform
  - _assert: "if Elastic Beanstalk is in the design, terraform/beanstalk.tf exists; if preferences.design_constraints.eb_deploy_method.value is github_actions or absent, .github/workflows/deploy-eb.yml exists (exactly one Beanstalk app across both modes) or one .github/workflows/deploy-eb-<slug>.yml exists per app with Standard formations (otherwise), AND .github/workflows/promote.yml exists; if codepipeline, terraform/pipeline.tf exists; if manual, no automated deploy artifact is required"
    _on_failure: _halt_and_inform
  - _assert: "if aws-design.json has a service whose aws_service is 'Fargate' or 'ALB', terraform/compute.tf exists; if one contains 'RDS PostgreSQL' or 'Aurora PostgreSQL', terraform/database.tf exists; if one is 'ElastiCache Valkey' or 'ElastiCache Redis', terraform/cache.tf exists; if one is 'Amazon MSK', terraform/messaging.tf exists. A generation-warnings.json entry does not stand in for any of these files."
    _on_failure: _halt_and_inform
  - _assert: "if Beanstalk Cluster is in the design: (a) NO Terraform file declares an aws_iam_role for the cluster, node, observability or image-build role (they are fixed-name account-level roles the console creates; generating them fails on an account that already has them), AND terraform/variables.tf declares required eb_cluster_role_arn, eb_node_role_arn and eb_observability_role_arn string variables with no defaults, AND no Terraform file declares an aws_elastic_beanstalk_environment for a Cluster entry (the provider rejects the Cluster tier); (b) terraform/ecr.tf declares one aws_ecr_repository per Cluster app, and MIGRATION_GUIDE.md carries the role prerequisite before any Cluster deploy step; (c) if preferences.design_constraints.eb_deploy_method.value is github_actions, codepipeline or absent (codepipeline cannot deploy a Cluster environment, so its Cluster formations fall back to the workflow), .github/workflows/deploy-eb-cluster.yml exists when the design has exactly one Beanstalk app across both modes, or one .github/workflows/deploy-eb-cluster-<slug>.yml exists per app with Cluster formations otherwise (an app with both modes gets both workflows), AND MIGRATION_GUIDE.md covers the GitHub OIDC deploy role (secret AWS_ROLE_ARN) that workflow assumes; (d) if manual, no workflow is required and MIGRATION_GUIDE.md carries the Cluster CLI steps, which create each application version from a prebuilt image only"
    _on_failure: _halt_and_inform
  - _assert: "if Beanstalk Cluster is in the design, every generated data-store security group (RDS, Aurora, ElastiCache, MSK) carries an ingress rule on its port whose cidr_blocks are the CIDRs of the Cluster entries' subnets — Cluster replicas are not in aws_security_group.app, so without it they cannot reach any generated data store"
    _on_failure: _halt_and_inform
  - _assert: "for every Elastic Beanstalk web service, terraform/variables.tf declares required per-app eb_application_port_<app>_web and eb_health_check_path_<app>_web string variables with no defaults and basic validation, and terraform/beanstalk.tf passes them unchanged to that app's PORT and HealthCheckPath settings; non-web Elastic Beanstalk services do not require these web-only variables"
    _on_failure: _halt_and_inform
  - _assert: "every designed service is accounted for (generated or listed in generation-warnings.json)"
    _on_failure: _halt_and_inform
  - _assert: "no placeholder {{VARIABLE}} tokens remain in Terraform .tf files (those belong in variables.tf as var.* references)"
    _on_failure: _halt_and_inform
  - _assert: "if aws-design.json and ai-workload-profile.json exist and ai-handoff.json does not have status deferred (a combined run; a missing ai-handoff.json counts, and fails the AI track), integration-validation.json exists with verdict `passed`, written by the main-window 'Finish Generate' integration check (step 0, run BEFORE this gate); otherwise integration-validation.json does not exist. This gate is READ-ONLY: do not run the check or edit the file here."
    _on_failure: _halt_and_inform
  - _assert: "if ai-workload-profile.json exists and ai-handoff.json has a status other than deferred, generation-ai.json exists, ai-handoff.json through is generate, and every ai-migration/ file it lists is on disk (§ Step: AI track); otherwise generation-ai.json does not exist"
    _on_failure: _halt_and_inform
_forbids_files:
  - heroku-resource-inventory.json
  - preferences.json
  - aws-design.json
  - estimation-infra.json
---

# Phase 5: Generate Migration Artifacts

> **CONSENT GUARD (check before anything else):** This phase runs only by explicit
> opt-in (the decision is the product; execution artifacts are opt-in). If
> `.phase-status.json` → `run_mode` is not `"decide_and_execute"`: when this turn's
> user message is an explicit Execute request ("generate the Terraform", "create the
> migration scripts", or Decision-gate choice C), set `run_mode: "decide_and_execute"`
> (read-merge-write) and proceed; otherwise STOP — do not generate anything — and
> re-present the Decision gate (or the decide-complete resume offer) from
> `estimate-assemble.md` / `SKILL.md`.

## Orientation

Transform the design + estimate into migration artifacts in `$MIGRATION_DIR/`: a
`terraform/` directory, `MIGRATION_GUIDE.md`, `README.md`, `migration-report.html`
(stakeholder summary + optional what-if scenarios), database migration scripts,
`generation-warnings.json`, and `validation-report.json` (the Terraform
policy-gate verdict the assembler produces after all fragments — it runs the
tf-best-practices policy checker against the final `terraform/` directory, and
the read-only completion gate then reads that verdict).
For a PostgreSQL design, include the main-window-prepared `rds-windows.json`
path in the worker's input-artifact list alongside the existing phase inputs.
Terraform for each Elastic Beanstalk web service
is intentionally incomplete until the customer supplies that app's required
application port and health check path. Non-web Elastic Beanstalk services do not
require those web-only inputs. This is the multi-artifact phase.

Composed of the terraform fragments + an EKS-generate fragment + one
cross-artifact validator assembler (declared in the frontmatter
`_fragments`/`_assemble`); the interpreter runs each fragment whose `_trigger` is
true, then the assembler. The guide and the report are not among these fragments: a
second worker, the guide worker, writes `MIGRATION_GUIDE.md`, `README.md` and the
database migration scripts after the Generate worker returns (§ Guide worker), and a
third worker, the report worker, writes `migration-report.html` after the guide worker
returns (§ Report worker). The `eks-generate` fragment is an ALTERNATIVE compute
path — it fires only when the design has an `eks_cluster` (its `_when` trigger),
emitting `eks.tf` + `kubernetes/` manifests. Templates are output skeletons
(`templates/generate/...`); the fragments are the routing algorithm. Read each unit
file for its own contract; the assembler owns the cross-artifact completion gate.

---

## Scope Boundary

**This phase covers artifact generation ONLY.**

FORBIDDEN — Do NOT include ANY of:

- Re-designing or changing AWS service selections (Phase 3 decisions are final)
- Re-estimating costs (Phase 4 estimates are final)
- Asking the user additional clarification questions (Phase 2 is done)
- Discovering new Heroku resources (Phase 1 is done)
- Feedback collection (Phase 6 handles this)

**Your ONLY job: Transform the design into migration artifacts. Nothing else** — with two
exceptions. Running the tf-best-practices policy checker against the generated `terraform/` and
applying its `fix_hint`s is part of _producing_ the artifacts: the assembler does this after all
Terraform-producing fragments (Generate is dispatched at `_exec._agent: rwx`, which grants exactly
the scoped shell the checker needs — nothing else). Running the integration check and the report
validator over `migration-report.html` is a separate, main-window exception: the dispatched
Generate worker's shell is scoped to the policy checker only, and the guide worker (§ Guide
worker) and the report worker (§ Report worker) have no shell (none of the three can run either
script), so those checks are part of _finishing_ the artifacts and happen in the "Finish
Generate" step below, after all three workers return. Design/estimate decisions stay final.

---

## Guide worker (main window, after the Generate worker returns)

`MIGRATION_GUIDE.md`, `README.md` and the database migration scripts are written in a second
worker window, so the guide rules do not share a window with the Terraform rules. The
Generate worker skips this section: a worker never dispatches.

Only when the Generate worker returned `WORKER_DONE`, dispatch
`aws-startup-advisor:generic-phase-worker-rw` per `INTERPRETER.md` § How to dispatch, with
this context block:

```
Skill: heroku-to-aws
Skill root: <absolute path to the skill directory>
Phase: generate
Phase file: references/phases/generate/generate-guide-worker.md
Migration dir: <the absolute $MIGRATION_DIR>
Input artifacts (Read these): <comma-joined paths of this phase's _input artifacts already on disk>, <the absolute path of generation-warnings.json>
```

The guide worker runs after the Generate worker because it reads `generation-warnings.json`
and lists in `README.md` the files that are on disk. It runs before the report worker because
`generate-report.md` § Inputs requires `MIGRATION_GUIDE.md`. The main window does not open
`generate-docs.md` to fill this block.

The guide worker writes `MIGRATION_GUIDE.md`, `README.md` and, for the designs that have
them, `scripts/migrate-postgres.sh` and `scripts/migrate-redis.sh`. It runs no command. Every
check stays in "Finish Generate" below.

- When the Generate worker returned `WORKER_BLOCKED`, do not dispatch the guide worker. When
  the guide worker returns `WORKER_BLOCKED`, or `MIGRATION_GUIDE.md` or `README.md` is absent
  afterwards, do not dispatch the report worker. In both cases Generate does not advance:
  follow the first rule of § Report worker (the `not_run` stamp, "Finish Generate" steps 0 and
  1, then the gate). A `MIGRATION_GUIDE.md` or `README.md` left by an earlier Generate run does
  not count.
- Recovery when only the guide worker failed (the Generate worker returned `WORKER_DONE`):
  dispatch the guide worker again with the same context block, then the report worker, then
  run "Finish Generate" steps 0 to 3 and the gate. Do not re-run the Generate worker for a
  missing guide: it re-authors `terraform/`.
- When the host has no sub-agent tool, run `generate-guide-worker.md` inline at this step (it
  loads `generate-docs.md`), after the Generate work and before the report.

## Report worker (main window, after the guide worker returns)

`migration-report.html` is written in a third worker window, so the report rules do not
share a window with the Terraform rules or the guide rules. The Generate worker skips this
section: a worker never dispatches.

Only when the Generate worker and the guide worker both returned `WORKER_DONE`, dispatch
`aws-startup-advisor:generic-phase-worker-rw` per `INTERPRETER.md` § How to dispatch, with
this context block:

```
Skill: heroku-to-aws
Skill root: <absolute path to the skill directory>
Phase: generate
Phase file: references/phases/generate/generate-report-worker.md
Migration dir: <the absolute $MIGRATION_DIR>
Input artifacts (Read these): <comma-joined paths of this phase's _input artifacts already on disk>
```

The other files that `generate-report.md` § Inputs names (`MIGRATION_GUIDE.md`, `scenarios/`, the
AI artifacts) are in the migration directory, and the report worker takes them from there. The
main window does not open `generate-report.md` to fill this block.

The report worker writes `migration-report.html` and runs no command. Every check stays in
"Finish Generate" below.

- When any of the three workers returns `WORKER_BLOCKED`, or `MIGRATION_GUIDE.md`, `README.md`
  or `migration-report.html` is absent afterwards, Generate does not advance (`INTERPRETER.md`
  § How to dispatch: "Do NOT advance"). A `MIGRATION_GUIDE.md`, `README.md`,
  `migration-report.html` or `report-validation-status.json` left by an earlier Generate run does
  not count: write `report-validation-status.json` as `{"report_status": "not_run"}`. Still run
  "Finish Generate" steps 0 and 1, so `integration-validation.json` and
  `artifact-validation-status.json` are from this run, and skip steps 2 and 3. Then run the gate,
  which fails closed on the `not_run` stamp.
- Recovery when only the report worker failed (the Generate worker and the guide worker
  returned `WORKER_DONE`): dispatch the report worker again with the same context block, then
  run "Finish Generate" steps 0 to 3 and the gate. Do not re-run the Generate worker or the
  guide worker for a missing report: they re-author `terraform/` and `MIGRATION_GUIDE.md`.
- When the host has no sub-agent tool, run `generate-report-worker.md` inline at this step (it
  loads `generate-report.md`), after the guide work and before "Finish Generate".

## Finish Generate in the main window — BEFORE the gate

This is **leftover Generate work**, before the read-only gate. The dispatched
`_exec._agent: rwx` worker has a shell scoped to the Terraform policy checker;
the interpreter runs the additional checks in the MAIN window **after the worker
returns and before `_postconditions`**.

0. Run the integration check (**required, blocking**), then let its script update the report. On a
   combined run, first run the bedrock-migration-assessment Access check against this run — before
   the `report` command below — so the model-access section carries the per-model table for the
   current design:
   `python3 "<BMA_BASE>/scripts/access-check.py" "$MIGRATION_DIR" --availability "$BMA_DIR/model-availability.json" --region <target Region> --out "$MIGRATION_DIR/access-readiness.json"`
   (`$MIGRATION_DIR` holds `aws-design-ai.json` and `preferences.json` after `accept`, which is all
   it reads, and it makes no AWS call; `$BMA_DIR/model-availability.json` is the founder's capture
   from the assessment's Access check — drop `--availability` when that file does not exist). Run it
   every time: it rewrites `access-readiness.json` from the current `aws-design-ai.json`, so a
   re-accepted design cannot leave an earlier run's models showing as reachable; with the capture the
   rows show real reachability, without it they read "Not verified" (see
   `references/vendored/report/report-integration-validation.md` § How the run directory gets
   access-readiness.json):

   ```bash
   python3 "$PLUGIN_ROOT/scripts/integration-validation.py" write "$MIGRATION_DIR" --host heroku-to-aws
   python3 "$PLUGIN_ROOT/scripts/integration-validation.py" report "$MIGRATION_DIR"
   ```

   `write` prints JSON whose `mode` says whether this is a combined run (`combined`: an
   infrastructure design, an AI profile and an AI handoff that is not `deferred`). Only a combined
   run gets `integration-validation.json`; every other mode writes nothing and removes a stale
   file. `report` then inserts, replaces or removes the integration check section of
   `migration-report.html` (`references/vendored/report/report-integration-validation.md`). The
   script makes that edit; you do not edit the HTML yourself, here or in the steps below. Run
   `report` whenever `write` exits `0` or `1`, so the report shows the result the validators in
   step 2 compare against. `write` exit `1` (verdict `failed`): show each `failures[]` entry's
   `file` and `fix`, finish steps 1 to 3, then emit `GATE_FAIL` naming
   `integration-validation.json`; do **NOT** edit the AI copies or the file to pass. Any other
   non-zero exit from either command: show `error` and `message`; the check did not run, so the
   gate fails on a combined run. Then, when `ai-handoff.json` exists with a `status` other than `deferred`, run `python3 "<BMA_BASE>/scripts/report-ai.py" host-section "$MIGRATION_DIR"`: `<BMA_BASE>` is the `bma_base` path the handoff probe printed in this phase (`references/shared/ai-handoff.md` § Paths; run the probe again if this window does not have it). The script inserts Appendix D (`appendix-ai`) with bedrock-migration-assessment's model mapping, cost and workload tables, and its contents link; you do not edit the HTML. The same command adds the unranked "AI migration risks" group at the end of `exec-risks` and, at the end of `appendix-glossary`, the AI terms the report uses and its glossary does not define. After any later change to the report, run the command again before the validator: the AI terms block records the rest of the report. A non-zero exit means the block was not inserted: show `error` and `detail` and go on to step 2, whose shared validator then fails the report.

1. Run the read-only generated-artifact checker (**required, blocking**):

   ```bash
   python3 "$PLUGIN_ROOT/skills/tf-best-practices/scripts/validate-migration-artifacts.py" \
     "$MIGRATION_DIR" --json "$MIGRATION_DIR/artifact-validation-status.json"
   ```

   Add `--require-postgres-script` when the design includes PostgreSQL.
   Add `--require-eb-workflow` when the design includes Elastic Beanstalk and
   `preferences.design_constraints.eb_deploy_method.value` is `github_actions`
   or absent. Do not require a GitHub workflow for `codepipeline` or `manual`.

   The checker reads the final files without executing migration scripts. Its
   bounded checks cover PostgreSQL verification control flow, EB/database
   security-group wiring, GitHub Actions references/deployment steps, and
   literal RDS time-window conflicts. They complement, not replace, Terraform
   validation and the policy checker.

   Only exit `0` with `artifact_status: "ARTIFACTS_OK"` permits continuation.
   On exit `1` or `2`, report the actual findings/error and stop with `GATE_FAIL`;
   do not mark Generate complete. An unsupported shape requires review, not an
   assumed pass. The checker output is already the report; do not rewrite it as
   a success summary.

2. Run both report validators (**required, blocking** — the shared structure/content
   gate under the heroku profile, then the heroku add-on):

   ```bash
   python3 "$PLUGIN_ROOT/scripts/validate-migration-report.py" \
     "$MIGRATION_DIR/migration-report.html" \
     --profile heroku \
     --estimation-infra "$MIGRATION_DIR/estimation-infra.json" \
     --estimation-ai "$MIGRATION_DIR/estimation-ai.json" \
     --migration-dir "$MIGRATION_DIR"
   python3 "<SKILL_BASE>/scripts/validate-heroku-migration-report.py" \
     "$MIGRATION_DIR/migration-report.html" \
     --migration-dir "$MIGRATION_DIR"
   ```

   Pass `--estimation-ai` only when `estimation-ai.json` exists (the AI track ran); drop
   that line otherwise. With it, the shared validator requires the combined `exec-tco`
   run rate; the heroku add-on reads the AI artifacts from `--migration-dir` itself.

   Both commands must print `REPORT_OK` and exit 0. Either `REPORT_FAIL` blocks; a
   validator that does not run (non-0/1 exit, missing `python3`, missing
   `$PLUGIN_ROOT/scripts/validate-migration-report.py`) is not a pass. There is no skip path.

3. Both `REPORT_OK` → **stamp the durable result** so the gate reads an artifact, not
   conversation memory: write `$MIGRATION_DIR/report-validation-status.json` as
   `{"report_status": "REPORT_OK"}`, then continue to the gate. Any `REPORT_FAIL` → write
   `{"report_status": "REPORT_FAIL", "errors": [ … ]}` with the `errors[]` of whichever
   validator failed, and **emit `GATE_FAIL`, pasting those errors verbatim** so the user
   knows exactly what failed (missing section id, a bare week range, empty
   `appendix-optimization`, a banned `badge-verdict-*` pill class, a `<th>` without `scope`, a
   cost-figure mismatch, etc.). This step does **not** edit the HTML.

4. If either validator cannot run at all (no shell on the host), do **not** write
   `report_status: "REPORT_OK"` — leave the stamp absent (or `not_run`) so the gate fails closed.

Then the `_postconditions` gate runs (read-only): the section-id `_assert` plus the
`report-validation-status.json` `_assert` above. The gate runs no validator and edits nothing (per
`INTERPRETER.md` § `_postconditions`, a gate never mutates artifacts to pass).

**Recovery on `GATE_FAIL`:** fix the report from the pasted `errors[]` — either hand-edit
`migration-report.html`, re-run the validator directly, and re-stamp `report-validation-status.json`
on `REPORT_OK`; or a maintainer re-runs Generate for a clean rebuild. Do **not** rely on "just
re-run Generate" as the fix path in prose: re-dispatch re-authors the report under the shell-less
worker, so the pasted error list is what makes the next attempt actionable. An AI appendix, AI migration risks or AI glossary block failure is never fixed by hand-editing: run step 0's `host-section` command again. When a readability or executive-vocabulary failure quotes words inside one of these blocks, do not edit the block, because the next run puts the words back: the words come from `aws-design-ai.json` or `generation-ai.json`, so have bedrock-migration-assessment redo the phase that wrote that file with the sentence reworded, run the handoff's `accept` step again (`references/shared/ai-handoff.md`), then run step 0's command again.

`report-validation-status.json` is a temp status sidecar (like the policy sidecar) — not a
`_produces` artifact; it exists only to carry the validator result across the worker→gate boundary.

## Step: AI track

Run this in the main window, after the consent guard and before the interpreter dispatches the Generate worker, so the report fragment sees the AI artifacts. The AI generate shares no state with the infrastructure generate. Take the first line that matches:

1. `ai-workload-profile.json` does not exist: there is no AI track. When `generation-ai.json` or another AI file is on disk, follow § AI files no handoff recorded in `references/shared/ai-handoff.md` first.
2. `ai-handoff.json` does not exist: load `references/shared/ai-handoff.md` and follow its § Runs without a handoff record, then take the first line that matches again.
3. `ai-handoff.json` has no `infrastructure_moves` field and its `status` is not `deferred`: an earlier version wrote it. Load `references/shared/ai-handoff.md` and follow its § Records from an earlier version, then take the first line that matches again.
4. `ai-handoff.json` has `status` `deferred`: when its `reason` is `bma_absent`, run `references/shared/ai-handoff.md` Step 1 first, and take the first line that matches again when it no longer defers (the user installed the assessment). Otherwise skip the AI track, and name the deferral and its `reason` in the Generate summary. When `generation-ai.json` or another AI file is on disk, follow § AI files no handoff recorded in `references/shared/ai-handoff.md` first.
5. Otherwise: load `references/shared/ai-handoff.md` and run its Step 4 with `<phase>` `generate`. bedrock-migration-assessment runs its Generate on the AI workloads, and `accept` copies `generation-ai.json` and every `ai-migration/` file it lists here.

`accept` also writes the assessment's AI answers into `preferences.json` again; that main-window write is the one exception to `_forbids_files`. Generate itself still writes no AI model, price, adapter, or Terraform: the AI migration files are the assessment's, copied as they are.
