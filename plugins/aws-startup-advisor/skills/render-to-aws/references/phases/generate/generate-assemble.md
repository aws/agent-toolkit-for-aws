---
_assemble: assemble-generation
_of_phase: generate
_reads:
  - artifacts-infra
  - artifacts-infra-network-storage-delivery
  - infra-data (fragment contribution, when aws-design.json has a render.postgres or render.key_value mapping with disposition mapped)
  - artifacts-infra-workflow
  - artifacts-baseline
  - infra-compute (fragment contribution, when aws-design.json maps any resource to terraform/compute.tf, or maps a Workflow task row to ECS)
  - artifacts-docs
  - artifacts-report
_produces:
  - migration-report.html
  - generation-warnings.json
  - validation-report.json
  - README.md
  - terraform/
  - scripts/
  - MIGRATION_GUIDE.md
---

# Assemble generation and validate

The worker performs file-only assembly and writes `generation-warnings.json`; the main window is the sole author of `validation-report.json` and the sole owner of completion.

## Worker accounting gate

Validate the warnings ledger against `schema-generation-warnings.json`. Every `aws-design.json` mapping appears in exactly one classification array, with no duplicate or unknown ID. A generated row names existing target files; consumed topology names the concrete files into which it was folded; deferred and unsupported rows carry an explicit reason and no fabricated target file. Recompute all counts and byte-sort source IDs. Scan all outputs for captured secret values, credential patterns, `{{VARIABLE}}`, unexpanded tokens, and prohibited AI artifacts. Any mismatch is a gate failure. The files from `artifacts-baseline` (`baseline.tf`, `monitoring.tf`, `kms.tf`, `backup.tf`, `compliance.tf`) are not design mappings and are exempt from per-mapping classification.

## Main-window validation protocol

Run these independent checks after all worker writes, recording the exact command, terminal status, and bounded evidence for each:

1. **terraform_fmt** — `terraform fmt -check -recursive "$MIGRATION_DIR/terraform"`. Failure blocks completion.
2. **terraform_init** — from the Terraform directory run `terraform init -backend=false -input=false`. Only stderr that identifies provider-registry DNS/connectivity failure may become `provider_registry_unavailable`. Authentication, syntax, backend, checksum, configuration, or empty/unknown failures remain failures.
3. **terraform_validate** — run `terraform validate` after successful init. If init has the narrowly classified registry outage, record `provider_registry_unavailable`; otherwise any failure blocks completion.
4. **policy** — regardless of init outcome, run `python3 "$PLUGIN_ROOT/skills/tf-best-practices/scripts/validate-terraform-policy.py" "$MIGRATION_DIR/terraform" --json "$MIGRATION_DIR/.policy-verdict.tmp.json"`. When `preferences.json` → `global.compliance` holds at least one real regime — lowercase each token and drop empty values, `none` and `unknown`, the same normalization `baseline.tf` uses — append `--compliance '<regimes>'` (the surviving tokens, comma-separated) to that command so the gate enforces the regime's four compliance controls (VPC flow logs, S3 access logging, customer-managed KMS on secrets, secret rotation) on the generated Terraform. When the normalized set is empty, run the command exactly as written above, with no `--compliance` flag, so the no-regime verdict is byte-for-byte unchanged. Merge the verdict, require `POLICY_OK`, then remove the sidecar. `POLICY_FAIL` or not-run blocks completion.
5. **secret_scan** — run the repository-approved no-git secret scanner across the generated pack. Any finding or scanner failure blocks completion.
6. **schemas** — validate `generation-warnings.json` and the prospective validation report against their skill-local schemas and re-run cross-artifact accounting. Any error blocks completion.
7. **report** — run both report validators with absolute paths, the shared one first: `python3 "$PLUGIN_ROOT/scripts/validate-migration-report.py" "$MIGRATION_DIR/migration-report.html" --estimation-infra "$MIGRATION_DIR/estimation-infra.json" --aws-design "$MIGRATION_DIR/aws-design.json" --migration-dir "$MIGRATION_DIR"`, then `validate-render-migration-report.py` through the locked-runtime prefix with its absolute-path ABI (`generate-artifacts-report.md` Step 5). `checks.report` is `passed` only when both exit 0 with `REPORT_OK`, and its `command` string names both validators. On failure of either rename the HTML to `migration-report.incomplete.html` and block completion.

Write one atomic `validation-report.json` conforming to `schema-validation-report.json`. `status: passed` requires every stage passed. `status: passed_degraded_offline` requires only `terraform_init` and optionally `terraform_validate` to be `provider_registry_unavailable`; fmt, policy, secret, schema, and report checks remain passed. No `not_run`, skipped, user-continue, warning-only, or policy override status can complete Generate. If `uv` or the frozen environment is unavailable, stage 7 is recorded as `failed` (`checks.report.status: failed`, top-level `status: failed`) with evidence naming the missing `uv` or frozen environment, the incomplete-HTML rename still applies, completion stays blocked, and the preflight warning plus the rerun command are shown. A missing `python3` for the shared validator is likewise `failed`, with evidence naming `python3`. There is no validation skip; stages 1 to 6 are unaffected.

After writing, re-read and schema-validate the report, confirm the recorded commands correspond to the final file digests, then evaluate Generate postconditions. The main window emits `HANDOFF_OK` and updates phase state only on success.

After `HANDOFF_OK`, run the fail-open web handoff in `references/shared/web-handoff.md`: write `plan.json` and, only when the writer printed `PLAN_OK`, add the one plain-text `plan.json` entry to the completion summary, show the file location, and append the "See your AWS credits" What's next block with the run's `run_id`. A `PLAN_SKIP` or any error leaves Generate complete and adds nothing.
