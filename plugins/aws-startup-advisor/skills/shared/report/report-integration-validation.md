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

## Bedrock model-access section

The same combined run also carries the Bedrock model-access go-live section. The founder-facing
vocabulary and copy are the single source in the bedrock-migration-assessment skill's
`access_report.py`, which the assessment's own report renders too, so the
two reports never drift. The section reads `access-readiness.json` from the run directory — the
file the bedrock-migration-assessment Access check writes. _(Its founder-facing copy is PROPOSED,
pending sign-off; the whole report is a draft for review.)_

### Who writes the exec-access section

Never write this section by hand, and do not render it from this file. The same
`$PLUGIN_ROOT/scripts/integration-validation.py report "$MIGRATION_DIR"` run that writes the
integration-validation section inserts or replaces `<section id="exec-access">`:

- Placed just after `integration-validation` and before `exec-assumptions` (before the first
  appendix when the report has no `exec-assumptions`), with its Table of Contents link ("Bedrock
  model access") in the same order.
- Two states, decided once by `access_report.py` from `access-readiness.json`:
  - **Gate** — the Access check left no readable `access-readiness.json`, or the one it left is for
    an earlier design. `data-access-read="false"` and no `data-source-sha256`; the body is the
    standing go-live gate ("Model access has not been verified for this run ..."), which never
    implies any model is reachable.
  - **Table** — the Access check left a usable result for the **current** design. `data-access-read="true"`,
    `data-access-status` holds the overall access status, `data-source-sha256` holds the SHA-256 of
    `access-readiness.json`, and the body is one row per target model with its access status. A
    result whose `design_sha256` does not match the run's current `aws-design-ai.json` is treated as
    the gate, not this table.

When the run has no `integration-validation.json` (infrastructure-only, AI-only, a deferred AI
handoff, or a route the assessment does not run), the same command removes the exec-access section
along with the integration-validation one, so a report rendered for an earlier combined run does
not keep it.

### How the run directory gets access-readiness.json (the host Access-check step)

`access-check.py` writes `access-readiness.json` into the directory it is run against, with one row
per model in that directory's `aws-design-ai.json`. In a combined run the founder runs the Access
check in the assessment on the assessment's own `$BMA_DIR`, so `accept` does not carry its result
here. So on every combined report, before the host's `integration-validation.py report` step
splices the section, run the bedrock-migration-assessment Access check against the **host** run
directory. After `accept`, `$MIGRATION_DIR` holds `aws-design-ai.json` (the target models) and
`preferences.json` (the target Region), which is all the check reads — it makes no AWS call itself:

```bash
python3 "<BMA_BASE>/scripts/access-check.py" "$MIGRATION_DIR" \
  --availability "$BMA_DIR/model-availability.json" --region <target Region> \
  --out "$MIGRATION_DIR/access-readiness.json"
```

`<BMA_BASE>` is the `bma_base` path the handoff probe printed, and `$BMA_DIR` the assessment's own
run directory (`references/shared/ai-handoff.md` § Paths). `$BMA_DIR/model-availability.json` is the
read-only `aws bedrock get-foundation-model-availability` capture the assessment's Access-check
guide (`references/checks/access-check.md`) has the founder collect, one entry per target model.
Pass `--availability "$BMA_DIR/model-availability.json"` only when that file exists; drop the flag
otherwise.

**Run it every time, not only when a capture exists.** On success it rewrites `access-readiness.json`
from the current `aws-design-ai.json`, so a re-accepted design (new target models) can never leave an
earlier run's models in the table showing as reachable. The section then carries the per-model table
for the current design (`data-access-read="true"`): with the capture each row shows its real
reachability (for example "Reachable now"); without it every current model reads "Not verified"
(`unknown`), which still names the models and the step to take. If the check instead exits non-zero
(for example a malformed capture → `availability_invalid`), it leaves the previous
`access-readiness.json` untouched — but `access_report.py` still renders the gate
(`data-access-read="false"`), not that file, because its recorded `design_sha256` no longer matches
the current `aws-design-ai.json`. The gate is also for runs with no readable `access-readiness.json`
at all. This never requests access and changes nothing in the account.

### What the validator checks for exec-access

`validate-migration-report.py --migration-dir "$MIGRATION_DIR"`, on a combined run (one with
`integration-validation.json` in the run):

- Exactly one `<section id="exec-access">`.
- It agrees with `access-readiness.json`, decided through the shared `access_report.py`: the gate
  when access was not read or the readiness is for an earlier design (`data-access-read="false"`),
  the per-model table when it was read for the current design (`data-access-read="true"`, with
  `data-source-sha256` equal to the file's SHA-256).

A mismatch is `REPORT_FAIL`; the fix is to run `integration-validation.py report` again, not to
edit the HTML. The validator loads `access_report.py` from the bedrock-migration-assessment skill
installed beside it (the plugin layout, or beside the host skill in a packaged skillset); a
combined run always ships that skill, so being unable to load it is itself a `REPORT_FAIL`.
