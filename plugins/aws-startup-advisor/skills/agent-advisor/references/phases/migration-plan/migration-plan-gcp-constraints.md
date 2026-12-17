---
_fragment: migration-plan-gcp-constraints
_of_phase: migration-plan
---

# gcp-to-aws Global Constraints for Inline Execution

Loaded by `migration-plan.md` Step 2.5. These constraints mirror gcp-to-aws's SKILL.md
and govern every phase that migration-plan.md executes inline. Apply them exactly as if
gcp-to-aws's own state machine were running.

## Design principles (always active)

- **Dev sizing unless specified** — default to dev-tier capacity (db.t4g.micro, single AZ,
  0.5 vCPU Fargate). Only upgrade when the user explicitly requests it.
- **No human one-time migration costs** — do not present engineering labor or professional
  services as dollar estimates. Only vendor charges grounded in data are allowed.
- **Re-platform by default** — select AWS services that match GCP workload types.
- **BigQuery specialist gate** — if discovery finds BigQuery (`google_bigquery_*` in IaC or
  billing rows), STOP the migration and surface the specialist advisory before Design. Do
  not recommend a specific AWS analytics service; direct the user to their AWS account team.

## Context loading budget

Each phase should load no more than ~800 lines of instructions. Load conditional reference
files (`design-refs/`, sub-files) ONLY when their trigger condition is met — do not
speculatively load all sub-files.

**Always-run parts of Generate (do not skip even when context is tight):**

- `generate-artifacts-docs.md` — produces MIGRATION_GUIDE.md + README.md (mandatory)
- The HTML report step (gcp-to-aws `generate.md` § HTML Report, through `generate-report.md`)
  — produces migration-report.html and opens it in the browser. It must NOT be skipped. The
  report worker reads `generate-artifacts-report.md`; the main window runs the validator and
  the `open` / `xdg-open` step from `generate-report.md` Steps C and D.

gcp-to-aws loads no AI design references of its own, and this phase does not run its AI
handoff: the AI track runs in the bedrock-migration-assessment skill as host `AGENT_ADVISOR`
through `migration-plan-ai-track.md`, whose files resolve under `<BMA_BASE>` (see the path
table in migration-plan.md).

## Feedback sidebar handling

gcp-to-aws offers feedback once, as one line in the message that ends its run: the
close in `estimate.md` when the user is done for now, or the completion message in
`generate.md`. Because this execution runs inside agent-advisor's session, do not make
that offer in either place, and continue to the next phase. Do
NOT load `$GCP_BASE/references/phases/feedback/feedback.md`.
