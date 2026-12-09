# Report Section: Infrastructure and AI Integration Check

A combined run (an infrastructure track and a bedrock-migration-assessment AI track in one
run directory) carries `integration-validation.json`, the cross-track check written by
`$PLUGIN_ROOT/scripts/integration-validation.py write`. Its contract is the
plugin's `integration-validation.schema.json`. The report shows that file in one section.

## Who writes the section

Never write this section by hand, and do not render it from this file. After the file is
written, `$PLUGIN_ROOT/scripts/integration-validation.py report "$MIGRATION_DIR"` inserts or
replaces it in `migration-report.html`:

- `<section id="integration-validation">`, placed just before `exec-assumptions` (before the
  first appendix when the report has no `exec-assumptions`), with a Table of Contents link
  just before the `exec-assumptions` link.
- `data-integration-verdict` holds the file's `verdict`, and `data-source-sha256` holds the
  SHA-256 of the file's bytes.
- A verdict line, then one table row each for the two tracks and the nine checks, with the
  result and the files each one compared.

When the run has no `integration-validation.json` (infrastructure-only, AI-only, a deferred
AI handoff, or a route the assessment does not run), the same command removes the section,
so a report rendered for an earlier combined run does not keep it.

## What the validator checks

`validate-migration-report.py --migration-dir "$MIGRATION_DIR"`:

- With `integration-validation.json` in the run: exactly one section, and its verdict and
  SHA-256 attributes match the file.
- Without it: no section.

A mismatch is `REPORT_FAIL`. The fix is to run `integration-validation.py write`, then
`report`, again; editing the HTML does not fix it.

## What each check compares

| Part                      | Rule                                                                                                                                                                                                                |
| ------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Infrastructure track      | The host's infrastructure files are readable JSON, `aws-design.json` has a `services` list, and `validation-report.json` has a passing `status` with `policy_status` `POLICY_OK`.                                    |
| AI track                  | `ai-handoff.json` is `assessment_completed` through `generate` with no `pending_artifacts`, and every recorded copy except `preferences.json` matches its SHA-256. The assessed profile matches its digest.          |
| Networking and Region     | `ai-migration/setup_bedrock.sh` `REGION` is the host's target Region, and `aws-design-ai.json` records a regional validation and no regional warnings.                                                               |
| IAM and secrets           | `ai-migration/iam-policy.json` has only plain `Allow` statements with no `*` or `service:*` action; a `*` resource only for `bedrock-mantle:CallWithBearerToken` or for Web Search actions conditioned on the target Region; and ARNs with a plain service name, no wildcard account or bare `*` resource, in the target partition and Region, with Region `*` only on `foundation-model/` ARNs (cross-Region inference). No AWS access key ID appears in `ai-migration/`, and a file there that cannot be read, or is a symlink, fails the check. |
| Data flow                 | Every profile model, and every gateway upstream model, reaches a `generation-ai.json` `artifacts_by_source` row with at least one generated file, or a design block Estimate lists as not estimated (matched by workload id). A model that bedrock-migration-assessment's capability catalog does not support is a capability gap, not a dropped model: Design leaves it undesigned, so it needs no generated file. When that catalog cannot be read, no model is excused. A profile or plan field of the wrong type fails the check. |
| Observability             | `generation-ai.json` has dashboards and alerting rules, and `terraform/baseline.tf` has `aws_cloudtrail`.                                                                                                           |
| Deployment order          | `generation-ai.json` phase sequences increase, and the AI switch defaults to `source`.                                                                                                                              |
| Cutover and Rollback      | The `MIGRATION_GUIDE.md` Cutover and Rollback sections each name `<rollback_plan.flag_name>=<rollback_plan.default_value>`. Text belongs to its innermost heading that names cutover or rollback; a heading that names both counts as Rollback. |
| Cost estimate             | Both estimates are readable, and the infrastructure breakdown has no Bedrock line.                                                                                                                                  |
| Validation dependencies   | Infrastructure validation passes, and `ai-migration/test_comparison.py` is a recorded AI copy.                                                                                                                      |

`write` prints each failure with a reason code, the file, and the step to run again. The
file itself keeps the schema 1.0 shape, which has no room for reasons.
