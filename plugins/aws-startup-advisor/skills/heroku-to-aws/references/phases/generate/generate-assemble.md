---
_assemble: assemble-generation
_of_phase: generate
_reads:
  - terraform (fragment contribution)
  - terraform-fargate (fragment contribution, when Fargate or an ALB is in the design)
  - terraform-database (fragment contribution, when RDS or Aurora is in the design)
  - terraform-cache (fragment contribution, when ElastiCache is in the design)
  - terraform-messaging (fragment contribution, when MSK is in the design)
  - terraform-finish (fragment contribution)
  - terraform-beanstalk (fragment contribution, when Elastic Beanstalk is in the design)
  - terraform-dns (fragment contribution, when Route 53 cutover is eligible)
  - eks-generate (fragment contribution, when EKS in design)
_produces:
  - generation-warnings.json
  - validation-report.json
---

# Generate — Validate and Assemble

> **Assembler unit.** Runs after the generation fragments (`generate-terraform.md`,
> `generate-terraform-fargate.md` when Fargate or an ALB is present,
> `generate-terraform-database.md` when RDS or Aurora is present,
> `generate-terraform-cache.md` when ElastiCache is present,
> `generate-terraform-messaging.md` when MSK is present, `generate-terraform-finish.md`,
> `generate-terraform-beanstalk.md` when EB is present, `generate-terraform-dns.md` when
> Route 53 cutover is eligible, and `generate-eks.md` when EKS is in
> the design) have written their artifacts. It runs the cross-artifact validation
> (every-service-generated-or-warned, reference integrity, no `{{VAR}}` leak) and
> emits the handoff signal, then updates `.phase-status.json` in Step 4. The
> report validator itself runs later, in the main-window "Finish Generate" step
> (this assembler is dispatched and has no shell). It owns the phase's final
> artifact-level contract. `MIGRATION_GUIDE.md`, `README.md` and the database migration
> scripts are written after this assembler returns, by the guide worker (`generate.md` §
> Guide worker), and are not required here. `migration-report.html` is written after this assembler
> returns, by the report worker (`generate.md` § Report worker), and is not required here.

---

## Step 3: Validate Complete Artifact Set

The full generated artifact set (core terraform files + MIGRATION_GUIDE.md +
README.md + migration-report.html + generation-warnings.json) is gate-checked by
this phase's `_postconditions` (see the Completion Handoff Gate below). This
assembler adds the cross-artifact checks that span multiple fragment outputs. The two
checks that read `README.md` and `MIGRATION_GUIDE.md` run in the guide worker's self-check
(`generate-guide-worker.md`), because those files do not exist yet when this assembler runs:

**Cross-reference checks:**

- Every service in `aws-design.json.services[]` is either generated in Terraform OR listed in `generation-warnings.json`
- If any service has `aws_service: "EKS"` → `terraform/eks.tf` must exist AND `kubernetes/` directory must contain at least one Deployment manifest
- If any service has `aws_service: "Beanstalk Cluster"` → `terraform/variables.tf` must declare the three role ARN variables, with no `aws_iam_role` generated for them, plus the selected deploy artifact: `.github/workflows/deploy-eb-cluster.yml` for `github_actions` or `codepipeline` (CodePipeline cannot deploy Cluster, so it falls back to the workflow; one `deploy-eb-cluster-<eb_app_slug>.yml` per Cluster app whenever the design has two or more Beanstalk apps across both modes), or none for `manual`. `codepipeline` is not valid for a Cluster service. The guide's Cluster role prerequisite and CLI steps are checked by `generate.md` `_postconditions`, after the guide worker writes the guide.
- If any service has `aws_service: "Elastic Beanstalk"` → `terraform/beanstalk.tf` must exist, plus the selected EB deploy artifacts (`.github/workflows/deploy-eb.yml` for `github_actions` — one `deploy-eb-<eb_app_slug>.yml` per app with Standard formations when the design has two or more Beanstalk apps across both modes — and `.github/workflows/promote.yml`; `terraform/pipeline.tf` for `codepipeline`; none for `manual`)
- If any service has `aws_service: "Fargate"` or `aws_service: "ALB"` → `terraform/compute.tf` must exist
- If any service has an `aws_service` containing `"RDS PostgreSQL"` or `"Aurora PostgreSQL"` → `terraform/database.tf` must exist
- If any service has `aws_service: "ElastiCache Valkey"` or `aws_service: "ElastiCache Redis"` → `terraform/cache.tf` must exist
- If any service has `aws_service: "Amazon MSK"` → `terraform/messaging.tf` must exist
- If `preferences.global.compliance` contains `soc2`, `pci`, `hipaa`, or `fedramp` → `terraform/compliance.tf` must exist (the deep-posture file from generate-terraform Step 1.6), and alongside it `terraform/compliance-evidence.json` and `terraform/compliance-evidence.csv` (the Part 8 attestation artifact that generate-terraform Step 1.6 serializes in the same step; not Terraform, ignored by `terraform apply`); when compliance is `none`/`unknown`/empty or only `gdpr`/`ccpa`, none of the three must be present
- A `generation-warnings.json` entry does not stand in for `compute.tf`, `database.tf`, `cache.tf` or `messaging.tf`

**Authoritative Terraform policy check (after all Terraform producers):**

1. Invoke the `tf-best-practices` skill at its post-writing (Part 2) touchpoint
   against `$MIGRATION_DIR/terraform`, writing the checker output to the temporary
   `$MIGRATION_DIR/validation-report.policy.json` sidecar. Also pass the **declared
   compliance regime set** as the validation-context `compliance` signal — the same
   normalized array from `generate-terraform.md` Step 1.5 item 0 (`preferences.json`
   → `global.compliance`, lowercased, `none`/`unknown`/absent dropped) that the Step 0
   authoring posture used — so the skill forwards it as `--compliance <tokens>` and the
   gate verifies the compliance-conditional controls that step emitted; when the set is
   empty, pass nothing and the checker invocation is unchanged. This assembler runs
   after `eks-generate`, so the scan covers `eks.tf` and every other final `.tf`
   file. The scoped shell runs only that checker (`python3`/`uvx`), never `git`,
   network calls, or arbitrary commands.
2. On `POLICY_FAIL`, apply the `fix_hint`s to the named `.tf` sites and rerun the
   checker, up to the shared budget of three attempts.
3. Write `$MIGRATION_DIR/validation-report.json` in the v2 envelope from
   `$PLUGIN_ROOT/skills/tf-best-practices/references/terraform-validation.md`, preserving
   `status: "passed_degraded_offline"` and `offline_fallback_used: true` because
   this path does not run `terraform fmt/init/validate`. Merge the sidecar's
   `policy_status` into `policy_status` and its `violations[]` into
   `policy_violations[]`; never invent `POLICY_OK`.
4. Delete `validation-report.policy.json` after the merge. If no shell is
   available, write `policy_status: "not_run"` so `_postconditions` fails closed.

---

## Completion Handoff Gate (Fail Closed)

The completion checks are declared in this phase's `_postconditions` frontmatter and
enforced per `INTERPRETER.md` § Gate protocol: re-read the generated artifacts from
disk, run the mechanical checks (`_check_file_exists` for the core terraform files
including `baseline.tf` + MIGRATION_GUIDE.md + README.md + migration-report.html)
and the `_assert` judgment checks (valid provider / aws_region variable, a domain
.tf beyond core, security-baseline resource inventory + compliance-conditional
section + contact email variables, guide sections, report sections, conditional
Postgres/ Redis migration scripts, conditional EKS terraform + kubernetes
manifests, every service accounted for, no `{{VARIABLE}}` placeholders), then emit
`GATE_FAIL` (STOP) or
`HANDOFF_OK | phase=generate | artifacts=terraform/,MIGRATION_GUIDE.md,README.md,migration-report.html,validation-report.json`.

The report validators (**required, blocking**) run in the **main window**, not here — this
assembler's `rwx` worker has a shell scoped to the Terraform policy checker
(`INTERPRETER.md` § `_exec`). `generate.md`'s "Finish Generate in the main window"
step first runs the shared generated-artifact checker, then runs both report validators —
`$PLUGIN_ROOT/scripts/validate-migration-report.py --profile heroku` (the shared
structure/content gate) and `<SKILL_BASE>/scripts/validate-heroku-migration-report.py` (the
heroku add-on) — over `migration-report.html` **after this assembler returns and before** the
read-only `_postconditions` gate; when both print `REPORT_OK` it stamps
`report-validation-status.json` (the durable result the gate asserts), and on either
`REPORT_FAIL` it emits `GATE_FAIL` and pastes that validator's `errors[]`. Per `INTERPRETER.md` § `_postconditions`,
the gate does **not** edit the HTML, artifacts, or state — it halts. Recovery is a hand-edit of
`migration-report.html` from the pasted errors + a direct re-run of the validator and re-stamp (or
a maintainer re-running Generate for a clean rebuild), not this assembler repairing the report.

The generated-artifact checker similarly records its actual verdict in
`artifact-validation-status.json`. An absent checker, an unsupported output
shape, or `ARTIFACTS_FAIL`/`ARTIFACTS_ERROR` blocks the main-window handoff.
Do not fabricate this result or update phase state before the controller has
finished both checks. Targeted repairs rerun the checker against the saved
files and replace the verdict only with the actual rerun result.

The Terraform **policy gate** is not optional, and it is enforced by `generate.md`
`_postconditions` — a **read-only** gate the interpreter runs in the **main window**
(`INTERPRETER.md` § `_exec` step 4). The policy checker run, the budget-3 `.tf`
fix-and-retry loop, and the verdict write all happen **before** this gate in this
assembler, after every Terraform-producing fragment has finished. This is where
`terraform/` may be edited. By the time the gate runs, the retry budget is already
spent and `validation-report.json` covers the final Terraform directory. The gate only does
`_validate_json` + assert `policy_status == "POLICY_OK"`. If `validation-report.json` is
missing/invalid or its `policy_status` is `"POLICY_FAIL"` (or `not_run`), the gate emits
`GATE_FAIL`. Per `INTERPRETER.md` § `_postconditions`, this assembler does **not** modify
`.tf` files or the verdict after the read-only gate begins, and it does not advance on
failure — it halts and surfaces the residual violations.

Targeted recovery is: (1) human-edit the named `.tf` sites; (2) rerun the checker
against `$MIGRATION_DIR/terraform` with `--json
$MIGRATION_DIR/validation-report.policy.json`; (3) merge the sidecar's
`policy_status` and `violations[]` into the canonical v2 report's `policy_status`
and `policy_violations[]` without replacing its `$schema` envelope; (4) delete the
sidecar; and (5) rerun the read-only Generate `_postconditions`. Do **not**
redispatch Generate: it re-authors `terraform/` and would wipe manual fixes.

---

## Step 4: Update Phase Status and Hand Off

Only after `HANDOFF_OK`, apply the phase-status update protocol (`INTERPRETER.md` § The interpreter loop) — mark `phases.generate` completed and advance per `_advances_to` (the `complete` terminal) — in the **same turn** as the output message below.

**Refresh the estate workbook (fail-open):** run
`python3 "<SKILL_BASE>/scripts/emit-estate-workbook.py" --migration-dir "$MIGRATION_DIR"`
(absolute paths). It rewrites `$MIGRATION_DIR/heroku-estate.xlsx` from the final
inventory, design and estimate, printing `ESTATE_OK | …` or `ESTATE_SKIP | reason=…`.
On skip, continue and omit the workbook line from the artifact list.

**Write the web-handoff summary (fail-open):** run
`python3 "<SKILL_BASE>/scripts/emit-plan-json.py" --migration-dir "$MIGRATION_DIR" --plugin-json "$PLUGIN_ROOT/.claude-plugin/plugin.json" --schema-version 2`
(absolute paths — cwd must not be load-bearing). It reads the estimate artifacts and writes `$MIGRATION_DIR/plan.json`, the uploadable handoff file, printing `PLAN_OK | …` or `PLAN_SKIP | reason=…`. This is an optional enhancement, never a gate: on any skip or error the migration is still complete — continue without it and do not surface the script output to the user. When it printed `PLAN_OK`, present the web-handoff block described after the Output section below.

Output to user:

```
Phase 5 of 6 complete (Generate).

Artifacts produced:
• terraform/ — [N] Terraform files for AWS infrastructure (includes baseline.tf, the account security baseline — MIGRATION_GUIDE.md Phase 1 covers its contact variables and how to opt out)
• MIGRATION_GUIDE.md — Step-by-step migration procedure
• README.md — Artifact listing and quick start
• migration-report.html — Stakeholder summary (costs + what-if scenarios when present)
• heroku-estate.xlsx — Reviewable estate inventory with AWS mapping and costs   (show this line only when the workbook writer above printed ESTATE_OK)
• scripts/ — Database migration scripts
[• generation-warnings.json — N service(s) require manual setup]   (show this line only when warnings is non-empty; the file is always written)

Migration planning is complete. All artifacts are in $MIGRATION_DIR/.
Share migration-report.html with stakeholders; use MIGRATION_GUIDE.md for cutover.
```

**Web-handoff — only when the writer above printed `PLAN_OK`** (if it printed `PLAN_SKIP`, omit this whole block; there is no file to upload). Do three things, in order:

- **(a)** In the "Artifacts produced" list in the output above, add exactly one entry as **plain text** — that list renders inside a code block, where Markdown links do not work, so write the address out as text here (the clickable link is the What's next call-to-action below): `plan.json — upload at AWS Startup Advisor (https://startups.aws.com/migrate/plans/import?source=plugin) to see if you qualify for AWS credits`. Keep every existing entry on its own line; do not merge, collapse, or re-wrap them.
- **(b)** Then show the user their `plan.json`. The `.migration` folder is hidden by default
  on macOS and Linux, so open the file's location for them instead of leaving them
  to find it. Run the command for the user's OS once, as an ordinary command — the
  agent's own permission prompt is the user's choice, so do not ask separately
  first:

  - macOS: `open -R "$MIGRATION_DIR/plan.json"` — opens Finder with the file
    selected, even inside the hidden folder.
  - Windows: `MSYS_NO_PATHCONV=1 explorer.exe /select,"<absolute Windows path to plan.json>"`
    — the prefix stops Git Bash from rewriting `/select,` as a path (drop it in
    PowerShell or cmd). In Git Bash, get the Windows path with
    `cygpath -w "$MIGRATION_DIR/plan.json"`. `explorer.exe` exits non-zero even
    when it succeeds, so treat it as opened unless it prints an error.
  - Linux: `xdg-open "$MIGRATION_DIR"` — opens the folder (it cannot select the
    file).

  Then show exactly ONE of the two messages below, as plain text (not in a code
  block). Do not reword them — this copy is owned by the web experience.

  If the folder opened:

  > **The folder is open with your plan.json selected.**

  On Linux, where the file cannot be selected, show **The folder with your
  plan.json is open.** instead.

  If the command failed, was not available, or the user declined it, show this
  as its own message, separate from the phase summary, and do not add any other
  explanation of why it did not open. Replace `<absolute path to plan.json>`
  with the real absolute path:

  > The folder did not open. The open command is blocked in your permissions.
  >
  > Your plan.json is saved at:
  > `<absolute path to plan.json>`
  >
  > The .migration folder is hidden by default on macOS. In Finder, press Command + Shift + Period (.) to show it.

  On Linux, use this last line instead: "The .migration folder is hidden by
  default on Linux. In your file manager, press Ctrl + H to show it." On Windows,
  the folder is not hidden, so omit the last line.

  Adjust only the first line: if the migration report also failed to open, start
  with "The report and the folder did not open." instead; keep "The open command
  is blocked in your permissions." only when a permission rule blocked it, and
  drop that sentence when the user declined or the command failed for another
  reason.

- **(c)** Then append the What's next block below, verbatim, replacing `<run_id>` in both links with the run's `run_id` (from `.phase-status.json`), lowercased if it is a UUID so the `run=` value matches the plan's `runId`. It MUST begin with the "💬 What's next" heading. The call-to-action must be a Markdown link so it renders as clickable text with no bare URL. Never name AWS Startup Advisor's import page without its address: if you shorten or restate any of this, keep the address. (The plain-text mentions use `?source=plugin` without `run=` on purpose, to stay short; the two links in this block carry the run.) Do not reword it — this copy is owned by the web experience:

> **💬 What's next**
>
> - **Refine your plan**
>   Tell me what to change. For example: "use Fargate instead," "make it multi-region," or "reduce the cost."
> - **See your AWS credits**
>   Sign in with your AWS Builder ID (or create one) on [AWS Startup Advisor](https://startups.aws.com/migrate/plans/import?source=plugin&run=<run_id>), the AWS Startups site where you import your migration plan, then upload plan.json to see the AWS migration credits you qualify for.
>
> [Go to AWS Startup Advisor →](https://startups.aws.com/migrate/plans/import?source=plugin&run=<run_id>)
>
> After you upload, you also get:
>
> - Interactive plan dashboard
> - Monthly cost estimate
> - Migration paths: AI agent, AWS expert, or AWS Partner

Note: this `plan.json` import handoff is separate from the base64url plan-share link gated off in `SKILL.md`/`feedback-collect.md`.

After this output, SKILL.md handles the post-Generate feedback offer (one line, only while `phases.feedback` is `"pending"`).

---

## Output Files

This phase's artifacts are declared in `_produces` (the terraform floor + MIGRATION_GUIDE.md + README.md + generation-warnings.json; `.phase-status.json` is updated per Step 4). `MIGRATION_GUIDE.md` and `README.md` are written by the guide worker after this assembler returns (`generate.md` § Guide worker). Conditional outputs (`scripts/migrate-postgres.sh` when Postgres in design, `scripts/migrate-redis.sh` when Redis in design) are also written by the guide worker, governed by `generate-docs-data.md` Step 0/Step 3; `generation-warnings.json` is always written (empty `warnings` array when nothing was skipped).

---

## Error Handling

Non-fatal generation errors and their handling (fatal predecessor/input/gate failures are handled by `_preconditions`/`_postconditions` + `INTERPRETER.md` § `_on_error`):

| Error Category                       | Behavior                                  |
| ------------------------------------ | ----------------------------------------- |
| Terraform generation partial failure | Log to generation-warnings.json, continue |
| Documentation generation failure     | GATE_FAIL at the completion gate          |
| Handoff gate check fails             | Halt pipeline, surface diagnostic         |
