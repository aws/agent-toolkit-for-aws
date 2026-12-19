# Assess A5: Plan confirmation gate

Covers intake Step 4 (confirm migration plan), the migration plan report, the confirm, save, or adjust gate, the cutover gate, and the Fast Path and Full Path routing.

**MANDATORY: complete the cost analysis in `phases/assess/assess-cost.md` (A4) before presenting this summary.** Use the pricing source selected in PF4 to get actual Aurora pricing for the proposed target configuration. Do NOT skip cost estimation even if the user does not ask for it. It is a required deliverable of the Assess phase.

## Step 1: Migration path (Q19)

Present the recommended path and the reasoning from the A3 decisions: size, downtime tolerance, primary key status, IPv4 or IPv6 result. If the user asks for a different path, follow `references/shared/behavioral-rules.md` (present the recommended approach BEFORE accepting overrides, and proceed with the non-recommended path only after explicit confirmation). The path table:

| Path | When | Details in |
| ---- | ---- | ---------- |
| Offline (pg_dump/pg_restore) | Downtime OK, < 100 GB | `phases/migrate/migrate.md` § Path 1 |
| Native Logical Replication | Zero-downtime, source has IPv4 | Setup: `phases/mobilize/mobilize-replication.md` § Native Logical Replication Setup. Execution: `phases/migrate/migrate.md` § Path 2 |
| AWS DMS with CDC | Zero-downtime, IPv6-only source, or need validation | Infrastructure: `phases/mobilize/mobilize-replication.md` § AWS DMS Setup (Fallback Path). Task execution: `phases/migrate/migrate.md` § Path 3 |
| Hybrid | Mixed requirements | `references/shared/strategy-reference.md` § Flow Summary: Hybrid Approach (the source playbook points to a "Path 4" section in the migrate phase that does not exist) |

**Rule of thumb for online migration**: when the source is reachable over IPv4, try native PostgreSQL logical replication first. For an IPv6-only source, the routes are in the connectivity paragraph below and the user decides. If it does not work for a specific table because of an unsupported data type, use DMS for that table. A table without a primary key is not sent to DMS CDC as it is: add a primary key or set `REPLICA IDENTITY FULL` first, or move that table offline at cutover. Native replication needs the same fix for UPDATE and DELETE, because PostgreSQL requires a replica identity on a published table.

**Connectivity**: for an IPv6-only Supabase source, online replication has these routes, listed side by side: DMS with a public dual-stack instance (Route A), DMS with a private instance and a relay (Route B2), DMS with the IPv4 add-on and a NAT gateway (Route C), native logical replication through a relay, and native logical replication from a publicly accessible writer when the user requires one. A direct subscription from a private dual-stack writer to an IPv6-only publisher timed out in the tests listed under Verification status. The facts for each route are in `references/shared/prerequisites-and-connectivity.md` § Connectivity Routes: Facts, and the user chooses. See also § Online Migration from IPv6-Only Supabase Sources in that file.

## Step 2: Write the decision summary

Fill in the Decision Summary Template at the end of `phases/assess/assess-decisions.md` and save it as `$MIGRATION_DIR/decision-summary.md`. That includes the one-line record of the AWS Amplify pointer at the end of the `Migration approach` justification (`references/shared/aws-amplify-when-it-fits.md`, "Record in the plan").

## Step 3: Write the plan pack

Nothing is created on AWS, no application code changes, and the source is not touched in this step. It only writes files in `$MIGRATION_DIR`.

1. **Check the inputs.** `source-inventory.json`, `preferences.json`, `cost-estimate.json` (written by A4), and `decision-summary.md` must exist in `$MIGRATION_DIR`. If `cost-estimate.json` is missing, go back to A4 (`phases/assess/assess-cost.md`, Step 4b). Do not hand-write figures.
2. **Record the path.** Write `decisions.path` (the Q19 result) and `decisions.path_mode` (`fast_path` for the Fast Path, otherwise `full_path`) to `preferences.json`, and keep `decisions.plan_confirmed` false with the `approval` fields null. Do this before the verdict and the render. If the user later changes the path (choice [C]), rewrite both here.
3. **Set the verdict.** Write `decisions.plan_verdict` in `preferences.json` using the verdict rules in `references/shared/report-template.md`.
4. **Render the plan.** Run the render helper with absolute paths:

   ```bash
   python3 "<SKILL_BASE>/scripts/render-supabase-migration-plan.py" --mode decision --migration-dir "$MIGRATION_DIR"
   ```

   It writes `$MIGRATION_DIR/migration-plan.html` (shareable) and `$MIGRATION_DIR/migration-plan.md` (the Markdown twin) from the JSON artifacts and `decision-summary.md`, overwrites any earlier version, and prints `RENDERED`. When it exits 1 it has written nothing: read the one-line reason, fix the input it names, and run it again. If Python or the script is unavailable, load `references/shared/report-template.md` and write both files by hand from it. Do not write a second copy under a new name.
5. **Validate.** Run, with absolute paths:

   ```bash
   python3 "<SKILL_BASE>/scripts/validate-supabase-migration-plan.py" "$MIGRATION_DIR/migration-plan.html" --mode decision --migration-dir "$MIGRATION_DIR"
   ```

   On `REPORT_FAIL`, fix the plan files or the inputs, then run it again. Never weaken the validator, and never type a number that is not in `cost-estimate.json`. Do not present the plan or ask the confirmation question until the output is `REPORT_OK`.

## Step 4: Present the plan and the gate

Start with one recap line, then the full summary. Populate every field from auto-discovery, the intake answers, and the cost analysis.

```text
Source <plan> | Target <cluster-id> <region> | Migration Path <path> | Application <framework> on <hosting> | Cost <current> -> <recommended>
```

```text
Source: Supabase (<plan>) — <project-ref> — PG <version> — <size>
  → <table-count> tables, <index-count> indexes, <trigger-count> triggers, <extension-count> extensions
  → Tables without primary keys: <list or "None">
  → Supabase features in use: <RLS, Auth, Storage, etc. or "None (database only)">
  → Data type compatibility: <all compatible or list issues>
Target: Aurora PostgreSQL <version> — <cluster-id> — <region>
  → <capacity-model> (<instance-type or ACU range>), encrypted, <backup-days>-day backups
Database: <database-name>
Migration Path: <offline | online-native-replication | online-dms | hybrid>
  → Reasoning: <why this path was chosen based on size, downtime tolerance, PK status>
Validation: <DMS online validation | offline spot-check>
Application: <framework> on <hosting>
  → Connection refactoring needed: <yes/no and what>
Cost Estimate (multi-option comparison completed — see details below):
  → Current Supabase cost: $<monthly> (<plan>, <mcp | stated by you | unknown>)
  → Recommended Aurora option: <option-name> — $<monthly> (<capacity-model>, <region>)
  → Savings/increase vs source: <percentage and direction>   (for a $0 baseline: increase of $N per month (the Supabase plan is Free, so no percentage), N copied from cost-estimate.json)
  → Options compared: On-Demand, 1yr RI, 3yr RI, DB Savings Plan, Serverless v2, Serverless v2 + Savings Plan
  → Notes: <why recommended option was chosen, commitment trade-offs>
```

If `source.current_monthly` is null, write `Current Supabase cost: unknown` and `Savings/increase vs source: cannot be stated`, and show `Cost unknown -> $N` in the recap line. Every dollar figure and percentage in this recap is copied from `cost-estimate.json` (rounded half up), never recomputed or typed from memory. A $0 baseline always follows the cost interpretation rule: the recap says the migration adds cost and never calls it a saving.

Add one line after the summary: all figures are estimated monthly figures, with the pricing source and date from `cost-estimate.json`, and the plan is saved as `migration-plan.html` and `migration-plan.md`.

If the cost analysis could not be produced with live pricing, label every figure "estimate" and say why. Show the assumptions that came from defaults (the Assumed rows of the sheet) next to the numbers they affect.

**Cost interpretation rule**: if Aurora costs more than the source, you MUST reference `references/shared/aurora-capabilities.md` and present the key migration drivers: enterprise reliability (99.99% SLA, automatic Multi-AZ failover), security (VPC isolation, IAM auth, encryption), compliance (FedRAMP, HIPAA, PCI-DSS), scale (15 replicas, 256 TiB, auto-scaling, serverless), and AWS ecosystem integration (Lambda, Secrets Manager, Performance Insights, zero-ETL). Frame Aurora as the production-grade path, then ask whether the user wants to proceed. Weight the drivers by what the user chose in Q4 (`references/shared/migration-drivers.md`). If they chose none, use all of them.

Then show the gate and wait for a choice:

```text
Plan ready: migration-plan.html (shareable) and migration-plan.md (paste into Slack, GitHub, or docs) are saved in <MIGRATION_DIR>.
Does this look correct? Ready to proceed?
[A] Confirm and continue to Mobilize
[B] Save the plan and stop here (done for now). Nothing is created on AWS and no code changes.
[C] Adjust: change an answer or the migration path, then I regenerate the plan
```

Only proceed after the user explicitly confirms. **Only after the user confirms should you begin execution.**

**What counts as a choice.** Match the reply to the table, ignoring case and surrounding punctuation.

| Choice | Replies that select it |
| ------ | ---------------------- |
| [A] | `[A]`, `A`, `confirm`, `confirm and continue`, `continue to Mobilize` |
| [B] | `[B]`, `B`, `save`, `save and stop`, `done for now` |
| [C] | `[C]`, `C`, `adjust`, or naming something to change (an answer, the path, the region) |

Anything else is not a choice. "Proceed", "ok", "next stage", and "go ahead" are examples. Change no state: restate the three options in one line and ask, once. If the second reply is still not a choice, keep the gate open, change no state, and end the turn.

### Choice handling

**A: Confirm and continue to Mobilize.**

1. Always ask for the approver name before stamping [A]: "Who should I record as the approver for this plan?" Record the name or role the user types. Record `user` only if the user declines.
   Before stamping, check `target.account`: if `environment` is `production` or `unknown` and `acknowledged` is not true, ask the user to acknowledge working in that account. If they refuse, treat the reply as [B].
2. Confirm `decisions.path` and `decisions.path_mode` still match Step 3 item 2 (rewrite them only if the path changed in the meantime). Then, in `preferences.json`, write `decisions.plan_confirmed: true` and `decisions.approval` (`approver`, and `confirmed_on` as `YYYY-MM-DD`).
3. Render both plan files again so the Approvals section shows the approver and date: run the helper from Step 3 item 4 with `--mode confirmed` (or write the files by hand if it is unavailable). Then run the validator with `--mode confirmed` (same command as Step 3 item 5, with `--mode confirmed`). The validator reads `preferences.json` from disk, which is why `plan_confirmed: true` is written first. Do not advance state until it prints `REPORT_OK`.
   **Reset rule.** On `REPORT_FAIL`, or if the session stops between the write in item 2 and the state update in item 5, reset: set `decisions.plan_confirmed` to false, set `decisions.approval.approver` and `decisions.approval.confirmed_on` to null, regenerate both plan files with Step 3 items 2 to 5, validate with `--mode decision`, and show the gate again.
4. Run the Validation Checklist in `references/shared/intake-catalog.md`.
5. Only then update `.phase-status.json`, writing `run_mode: "decide_and_execute"`, `phases.assess: "completed"`, `current_phase: "mobilize"`, and a fresh `last_updated` in one edit, never one field at a time.
6. Continue with the Full Path or Fast Path section below.

**B: Save the plan and stop here (done for now).**

1. Update `.phase-status.json`: `run_mode: "decide"`, `current_phase: "assess"`, `phases.assess: "in_progress"`, `phases.mobilize`, `phases.migrate`, and `phases.modernize` stay `"pending"`, and refresh `last_updated`. `decisions.plan_confirmed` stays false.
2. Take no action outside `$MIGRATION_DIR`. Nothing is created on AWS, no AWS resource is read or changed, no application code or repository changes, and the source is not touched. Do not create the migration branch.
3. Close with three facts: where `migration-plan.html` and `migration-plan.md` are saved, that Mobilize has not started, and that saying "continue the migration" picks the plan up again. End the turn.

**C: Adjust.**

1. Ask what to change. Re-run only the affected step: the intake rules in `references/shared/intake-catalog.md` for an answer, `phases/assess/assess-decisions.md` for the path or a decision, and `phases/assess/assess-cost.md` Steps 2 to 4b when sizing, region, cost scope, or commitment tolerance changed.
2. Update `preferences.json`, `decision-summary.md`, and `cost-estimate.json` as needed. Remove `run_mode` from `.phase-status.json` if it was `decide`.
3. Regenerate both plan files (repeat Step 3 items 2 to 5; overwrite), run the validator with `--mode decision`, and return to the gate in Step 4.

### Resume rule

A saved plan is `current_phase` `assess` with `run_mode` `decide` and `phases.mobilize` `pending`. On a warm start in that state, do not redo A1 to A4. Read the saved files, run the validator with `--mode decision`, and show the gate from Step 4 again. If the inputs changed since the plan was saved and the validator fails, regenerate the plan first. If `decisions.plan_confirmed` is true while `phases.assess` is not `completed`, an earlier [A] was interrupted: apply the reset rule from [A] item 3, then show the gate. [A] and [C] behave as above. [B] leaves the state unchanged and ends the turn.

## Full Path

Database over 1 GB OR zero-downtime required: follow Decisions 0 to 12 in `phases/mobilize/mobilize.md` (load `mobilize-target.md` and `mobilize-replication.md` only as that file directs).

## Fast Path

Database under 1 GB AND brief downtime acceptable. Skip Decisions 1 to 11 in `phases/mobilize/mobilize.md` (no DMS or replication infrastructure needed). Decision 12 (the application database role) still applies when an app connects to the new cluster. Still follow `references/shared/behavioral-rules.md` and the branch and validation rules below. Aurora still has to exist, so the network assessment (Decision 0, required before creating any VPC resource) and target provisioning in `phases/mobilize/mobilize-target.md` § Target Environment Setup still apply (the AWS CLI recipe is § Provision with the AWS CLI). A target reached only through the Data API needs no inbound rule; add port 5432 rules only for an application host in the VPC, native replication, or DMS. Set `phases.mobilize` to `"completed"` only after the target is provisioned and reachable and the Mobilize report gate in `phases/mobilize/mobilize.md` § Final Step: Mobilize Report is met. The Fast Path still produces the same two plan files, with the reduced sections listed in `references/shared/report-template.md`.

For databases this small, there are two execution methods:

- **If shell access is available** (EC2 bastion, CloudShell): use `pg_dump` from the source and `pg_restore` to Aurora. Takes seconds. If no bastion exists, provision one per `references/shared/prerequisites-and-connectivity.md` § EC2 Bastion Setup.
- **If no shell access** (agent running locally without VPC connectivity): for a small database (at most 50 MB and 20,000 rows), copy data through the Supabase connection (read) and the Aurora Data API (write) with `phases/migrate/migrate-small-copy.md`. Otherwise provision a bastion. See `phases/migrate/migrate.md` § Path 1, Execution Method Decision.
- **If the source is IPv6-only**: test IPv6 from the machine that runs the agent before offering a local `pg_dump` (`references/shared/prerequisites-and-connectivity.md` § Online Migration from IPv6-Only Supabase Sources, step 0). With no IPv6 route, the offline copy cannot run from that machine. State the two options: (a) an EC2 bastion with IPv6 reached over SSM, or (b) for a very small database (at most 50 MB and 20,000 rows), the small-database copy in `phases/migrate/migrate-small-copy.md`: read through the Supabase connection (the MCP, read-only) and write through the Aurora Data API.

The post-copy checklist in `phases/migrate/migrate-small-copy.md` § Post-copy checklist closes either copy.
Then proceed to application refactoring after the data is verified, after the steps in "Before touching application code (both paths)" below.

## Before touching application code (both paths)

Applies to the Full Path and the Fast Path. Before touching any code (only after the user chose [A]):

1. Create a migration branch: `git checkout -b migration/aurora-refactor`
2. Verify that the git user email matches a verified email on the user's git provider account: `git config user.email`. Vercel's [collaboration page](https://vercel.com/docs/deployments/troubleshoot-project-collaboration) (last updated 2026-03-13, read 2026-12-11) says the commit email must match a verified email on the git provider account, and says that with several commit emails you configure a secondary email with either the git provider or Vercel, depending on whether the git repository is linked to the project. An older source guide said Vercel rejects internal or corporate domains, which that page does not state, so treat it as not confirmed and ask the user to check Vercel's current documentation if a deployment is refused. Set it with `git config user.email "<public-email>"` if needed. Ask the user before changing it.
3. Read `references/shared/feature-mapping-vercel-dms-cost.md` § Vercel + Aurora Connectivity before writing any connection helper or `db.ts` file.

## Cutover gate

**CUTOVER GATE**: Do NOT announce "ready for cutover" until BOTH are true: (1) data replication or copy is complete and validated, AND (2) application refactoring is complete and tested against Aurora on a preview or staging deployment. "I don't know your application stack" is not an acceptable state at cutover time. The application stack must be established in the intake (Batch 3).

## Security rule enforced here

NEVER ask the user for `AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY` for Vercel deployments. Always use Vercel OIDC federation for Aurora access, which provides short-lived credentials automatically with no static keys. See `references/shared/feature-mapping-vercel-dms-cost.md` § Vercel + Aurora Connectivity for the complete OIDC setup. If Vercel OIDC is not feasible (for example a Vercel Free plan without OIDC enabled), use Aurora Data API with an IAM role. Still no static keys.
