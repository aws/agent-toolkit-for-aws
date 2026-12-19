# supabase-to-aws shared references

Reference material used by more than one phase of the `supabase-to-aws` skill. Phase orchestrators live under `references/phases/`. Everything here is loaded on demand, never all at once (see `SKILL.md` § Context Loading Rules).

## Provenance

Ported from an earlier Supabase-to-Aurora migration guide with minimal rewording. Oversized files were split at heading boundaries, cross-references were updated, wording was made host-neutral, and inclusive-language and formatting fixes were applied. The intake (Assess steps A1 to A5 and the `intake-catalog.md` question catalog) is new structure built from that guide's intake text and phase decisions.

## Files

| File | Purpose | Load when |
| ---- | ------- | --------- |
| `behavioral-rules.md` | Mandatory security, interaction, MCP, and phase-execution guardrails | Before any phase (`SKILL.md` § Non-negotiables summarizes it) |
| `intake-catalog.md` | Preflight checks, auto-discovery IDs, question catalog, defaults, `preferences.json` shape, validation checklist | Assess A1 to A5 |
| `schema-source-inventory.md` | Published shape of `source-inventory.json` (D1 to D14 results) | Assess A1 (writing the inventory) |
| `schema-cost-estimate.md` | Published shape of `cost-estimate.json`, report anchors, consistency rules | Assess A4 (writing the cost estimate) |
| `report-template.md` | Section skeleton, source map, trust rules, CSS and HTML skeleton, and Markdown twin rules for the migration plan report. | Assess A5 (writing the plan) |
| `scripts/render-supabase-migration-plan.py` | Render helper for `migration-plan.html` and `migration-plan.md`. Run with `--mode decision` or `--mode confirmed` and `--migration-dir`. It reads the five Assess inputs and the CSS in `report-template.md`, is deterministic, and exits 1 with a one-line reason, writing nothing, on a missing or invalid input. It does not validate. Lives under the skill root, not in `references/` | Assess A5 (rendering the plan) |
| `scripts/validate-supabase-migration-plan.py` | Validator for `migration-plan.html` and `migration-plan.md`. Run with `--mode decision` or `--mode confirmed` and `--migration-dir`. Lives under the skill root, not in `references/` | Assess A5 (after rendering the plan) |
| `stage-reports.md` | Procedure for the Mobilize, Migrate and Modernize reports: the four status words, the evidence rule, record points, render and validate commands, exit gate, resume rule, sections per stage | Start and final step of Mobilize, Migrate and Modernize |
| `schema-mobilize-results.md` | Published shape of `mobilize-results.json` (decisions, resources, checks, schema parity, pilot) | Mobilize (writing the results file) |
| `schema-migrate-results.md` | Published shape of `migrate-results.json` (path, tables, CDC test, cutover, rollback, cleanup) | Migrate (writing the results file) |
| `schema-modernize-results.md` | Published shape of `modernize-results.json` (checklist, cost, decommission) | Modernize (writing the results file) |
| `scripts/record-stage-result.py` | Writes evidence into `mobilize-results.json`, `migrate-results.json` or `modernize-results.json` atomically. Run with `--migration-dir`, `--stage` and one of `--set`, `--append` or `--upsert`. It creates the file from a skeleton, takes a lock, refreshes `generated_at`, stamps `recorded_at` on verified and failed rows, and rejects secret-like keys and values with exit 2 (nothing is written). Lives under the skill root, not in `references/` | Mobilize, Migrate, Modernize (recording evidence after each step) |
| `scripts/render-stage-report.py` | Renders `<stage>-report.html` and `<stage>-report.md` from `<stage>-results.json`. Run with `--stage` and `--migration-dir`. Lives under the skill root, not in `references/` | Mobilize, Migrate, Modernize (report step) |
| `scripts/validate-stage-report.py` | Exit gate for a stage: checks `<stage>-results.json` and the report pair. Run with `--stage` and `--migration-dir` (add `--results-only` before the reports exist). Prints `REPORT_OK` or `REPORT_FAIL`. Lives under the skill root, not in `references/` | Mobilize, Migrate, Modernize (report step) |
| `scripts/stage-report-sections.py` | Builds the report sections (tables, evidence cells, computed match columns) for the stage renderer. Not run directly. Lives under the skill root, not in `references/` | Used by the stage renderer |
| `scripts/stage-report-model.py` | Constants shared by the stage report scripts: stages, status words, enums, section ids and titles. Not run directly. Lives under the skill root, not in `references/` | Used by the stage report scripts |
| `discovery-queries.md` | Read-only SQL and shell used for auto-discovery, tagged D1 to D14 | Assess A1 |
| `migration-drivers.md` | The "When to Migrate from Supabase" drivers behind intake question Q4 | Assess A2 (Q4) and cost interpretation |
| `strategy-reference.md` | Approach decision tree, validation strategy by size, flow summaries, cutover checklist | Path selection (A5, Mobilize, Migrate) |
| `prerequisites-and-connectivity.md` | Source config, Aurora target access, bastion, DMS prerequisites, IPv6 and dual-stack connectivity, route facts and consent text, MCP setup | Mobilize, connectivity questions, MCP setup |
| `route-b2-relay-recipe.md` | Route B2 create steps: network, Secrets Manager endpoint, relay host and user data, source secret, delete order | Mobilize, only when the user chose Route B2 |
| `feature-mapping-platform.md` | Part 1 of 3: schema exclusions, extensions, feature audit, Auth/Storage/Realtime/Edge/PostgREST replacements, CLI replication config | Q16 features detected, Mobilize replication |
| `feature-mapping-app-refactor.md` | Part 2 of 3: Supabase SDK to direct PostgreSQL refactoring | Application refactoring |
| `data-api-app-guide.md` | Aurora Data API client for Next.js server code: tested helper, SDK-to-SQL mapping, retry, verification | Application refactoring when the connectivity method is the Data API |
| `feature-mapping-vercel-dms-cost.md` | Part 3 of 3: Vercel + Aurora connectivity (OIDC, Data API), DMS configuration, cost comparison | Vercel or serverless hosting, DMS, cost |
| `auth-comparison.md` | Supabase Auth vs Aurora authentication, RLS rewrite, key patterns | Auth, Storage, or Realtime in use |
| `aws-amplify-when-it-fits.md` | Optional, information-only pointer to AWS Amplify: when it applies, what differs for Auth, PostgREST-style access, and other Supabase features, and the user guide link | Assess A2 (Batch 3, Q16 step, also when no Q16 is asked) when its conditions hold, or when the user asks about AWS Amplify |
| `aurora-capabilities.md` | Aurora value proposition for cost interpretation | Aurora costs more than the source |
| `aurora-pg-best-practices.md` | Post-migration Aurora best practices | Modernize |
| `database-operations.md` | General PostgreSQL query library | As referenced |
| `migration-overview.md` | Central index: phases, source platform comparison, naming, MCP connection methods | As referenced |
| `troubleshooting.md` | Connection, DMS, Data API, and platform errors | Any error |

## Phase files

Under `references/phases/`. `SKILL.md` § Context Loading Rules says when each is loaded.

| File | Contents |
| ---- | -------- |
| `assess/assess.md` | Orchestrator for Assess steps A1 to A5 |
| `assess/assess-discover.md` | Preflight checks and auto-discovery (A1) |
| `assess/assess-clarify.md` | Intake interview (A2) |
| `assess/assess-decisions.md` | Migration decision tree (Decisions 1 to 10) and the Decision Summary Template |
| `assess/assess-analysis.md` | Source database discovery through risk assessment |
| `assess/assess-cost.md` | Pre-migration cost analysis (A4, writes `cost-estimate.json`) through next steps |
| `assess/assess-confirm.md` | Plan report and confirm, save, or adjust gate (A5), Full Path and Fast Path routing, cutover gate |
| `mobilize/mobilize.md` | Overview through Decision 12, including the Decision 0 network assessment and the DMS creation checklist |
| `mobilize/mobilize-target.md` | Target environment setup, schema migration and the application database role |
| `mobilize/mobilize-replication.md` | ENUM types through the Mobilize phase complete checklist |
| `migrate/migrate.md` | Decisions, wave planning, pre-migration checklist, migration Paths 1 to 3 |
| `migrate/migrate-small-copy.md` | Small-database offline copy through the Data API: eligibility, schema rebuild, typed idempotent inserts, validation |
| `migrate/migrate-cutover.md` | Application code refactoring through best practices, including cutover |
| `modernize/modernize.md` | Modernize decisions: tuning, HA and DR, cost, security, monitoring |

Large playbooks are split across files. A split file starts with a one-line "Part N of M" note that links back to this README.

## `.phase-status.json`

Lives in `$MIGRATION_DIR` (`.migration/<MMDD-HHMM>/`). Created when Assess starts. The shape follows the shared state schema (`skills/shared/state/phase-status.schema.json`).

```json
{
  "migration_id": "0512-1030",
  "last_updated": "2026-05-12T10:30:00Z",
  "current_phase": "assess",
  "run_mode": "decide",
  "phases": {
    "assess": "in_progress",
    "mobilize": "pending",
    "migrate": "pending",
    "modernize": "pending"
  }
}
```

- `migration_id`: the `$MIGRATION_DIR` folder name. Set at creation, never changed.
- `last_updated`: ISO 8601 timestamp, refreshed on every state change.
- `current_phase`: `assess`, `mobilize`, `migrate`, `modernize`, or `complete`.
- `run_mode`: optional, with three states.
  - Absent: the Assess plan gate has not been reached, or the user chose to adjust the answers.
  - `decide`: [B]. The plan is saved and the user stopped at the gate. `current_phase` stays `assess`, `phases.assess` stays `in_progress`, and the other phases stay `pending`. A later "continue the migration" re-presents the gate.
  - `decide_and_execute`: [A]. The user confirmed the plan, `phases.assess` is `completed`, and `current_phase` is `mobilize`.
- Fast Path or Full Path is not stored here. It is `decisions.path_mode` in `preferences.json`.
- Each entry in `phases` is `pending`, `in_progress`, or `completed`. A phase becomes `completed` only after its exit gate in `SKILL.md` § Execution is met.

## `$MIGRATION_DIR` artifacts

| File | Written by | Content |
| ---- | ---------- | ------- |
| `.phase-status.json` | every phase | Phase state (above) |
| `source-inventory.json` | Assess A1 | Results of auto-discovery D1 to D14. Shape in `schema-source-inventory.md`. No secrets |
| `preferences.json` | Assess A2 | Intake answers with provenance. Shape in `intake-catalog.md`. No secrets |
| `cost-estimate.json` | Assess A4 | Six-option cost comparison with the recommended option, pricing source, and interpretation. Shape in `schema-cost-estimate.md`. No secrets |
| `decision-summary.md` | Assess A3 to A5 | The Decision Summary Template filled in, shown at the confirmation gate |
| `migration-plan.html` | Assess A5 | The shareable migration plan the user reviews before anything is created. Rendered per `report-template.md`, checked by the validator. Overwritten on every revision. No secrets |
| `migration-plan.md` | Assess A5 | Markdown twin of the plan, with the same headings and figures, for pasting into chat, issues, or docs. No secrets |
| `mobilize-results.json` | Mobilize, after each step | Evidence for decisions, resources, checks, schema parity and pilot. Shape in `schema-mobilize-results.md`. No secrets |
| `migrate-results.json` | Migrate, after each step | Evidence for path, tables, DMS validation, CDC test, cutover, rollback and source cleanup. Shape in `schema-migrate-results.md`. No secrets |
| `modernize-results.json` | Modernize, after each step | Evidence for the optimization checklist, cost review and decommission list. Shape in `schema-modernize-results.md`. No secrets |
| `mobilize-report.html`, `migrate-report.html`, `modernize-report.html` | Final step of each phase | The shareable stage report, rendered from the matching results file and checked by `validate-stage-report.py`. Overwritten on every render. No secrets |
| `mobilize-report.md`, `migrate-report.md`, `modernize-report.md` | Final step of each phase | Markdown twin of the matching stage report, with the same headings and figures. No secrets |
| `.gitignore` | Assess start | A single line, `*`, so the whole run directory (including this file) stays out of version control |
