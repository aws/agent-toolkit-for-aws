---
_assemble: assemble-generation
_of_phase: generate
_reads:
  - artifacts-infra (fragment contribution)
  - artifacts-docs (fragment contribution)
  - artifacts-scripts (fragment contribution, when the run has an infra track)
  - startup-programs (fragment contribution, when preferences.json has a startup-program or AI-spend answer)
  - artifacts-report (fragment contribution)
_produces:
  - generation-warnings.json
  - { file: validation-report.json, _when: "run has an infra track" }
---

# Generate — Assemble and Account

> **Assembler unit.** The single creator of `generation-warnings.json`. The
> artifact-emitting fragments create their own files; this unit's job is to prove
> nothing was dropped. See `generate.md` for how it is composed into the phase.
>
> **`validation-report.json` — declared here, written by the orchestrator.** This unit is
> the phase's declared owner of `validation-report.json` (the single-creator ledger), but
> its CONTENT — the Terraform fmt/init/validate result plus the `tf-best-practices` policy
> verdict — is authored by the orchestrator (`generate.md`) in the MAIN window after this
> worker returns, because the file-only `rw` worker cannot invoke skills or run
> `terraform`/`python`. This assembler itself writes only `generation-warnings.json`.

**Execute the steps in order. This is the phase's accounting gate.**

## Step 1: Account for every designed service

**Route on what exists.** When `aws-design-ai.json` exists and `ai-workload-profile.json` `summary.ai_source` is `other` (the `traditional_ml` route), write one `generation-warnings.json` entry per `design_blocks[]` entry with reason `ai_artifacts_not_generated`, its `workload_id` as the subject, and its `target_aws_service`: no AI migration artifacts are generated for traditional AI services (`generate.md` § Step: AI track, line 2). On that route an AI design block with no such entry is a dropped item, a gate failure. On the assessment route, bedrock-migration-assessment's Generate accounts for every design block in `generation-ai.json`, so this step writes no AI entry. When the run is AI-only there is no `aws-design.json`, no `terraform/` and no `.tf` file, so Step 3's scans have nothing to read. The rest of this step (below) applies to a run WITH an infra track.

Walk `aws-design.json` `services[]`. Each entry must be in exactly one of these states,
and the state must be demonstrable:

- **Generated** — a resource for it exists in an emitted `.tf` file. A service folded by the
  App Service Plan fan-in is counted ONCE via its parent's single compute target: the PARENT
  (the `Microsoft.Web/serverfarms` plan → its one compute target) is the `generated[]` entry,
  and each folded child is recorded as `skipped: folded_into_plan` — folded, not dropped, and
  not double-counted.
- **Intentionally not generated** — a skip (config source / observability) or a `deferred[]`
  specialist item. This MUST have a `generation-warnings.json` entry saying why.

The scripts fragment reports each database that `scripts/02-migrate-data.sh` does not handle
as a `warnings[]` entry `{ code: "ENGINE_NOT_SUPPORTED", subject, detail }`; expect one per such
database and write it as given. The fragment does not write `generation-warnings.json`. When
that database is also a `deferred[]` entry, its warning satisfies this handoff: write one entry
per `azure_id`, not two.

The infra fragment (`generate-artifacts-infra.md`) reports a `warnings[]` entry
`{ code: "fips_region_unavailable", subject: <target Region>, detail }` when the govtech vertical's
FIPS control is skipped because the target Region offers no FIPS endpoints (its Region gate); expect
at most one. Write it as given — the infra fragment does not write `generation-warnings.json`
itself.
Any service that is neither generated nor warned is a **dropped resource** — a gate
failure, not a warning.

## Step 2: Carry deferrals

For every `aws-design.json` `deferred[]` entry, write a `generation-warnings.json` entry
with its reason and recommendation, so a specialist deferral is visible in the output and
not only in the design.

## Step 3: Scans (gate failures, not warnings)

Scan the emitted `.tf` files:

1. **Placeholder scan** — any leftover `{{VARIABLE}}` token is a gate failure. User-supplied
   values belong in `variables.tf` as `var.*` references (with validation blocks).
2. **Secret-value scan** — no secret VALUE from `azure-resource-inventory.json` may appear in
   any generated artifact. Secrets are emitted as Secrets Manager references only. A hit is a
   gate failure. (Match against the inventory's captured secret values / Key Vault secret
   contents; note discovery never captured Key Vault secret _values_, so this guards against
   any that leaked via app-settings.)

Scan `scripts/*.sh` the same way: a script carries no password value or literal credential,
no secret VALUE, and no connection URI containing a password. Scripts may name a Key Vault secret; they never hold its
value. Scripts are written, never run, during Generate.
On any gate failure: emit `GATE_FAIL`, do not mark the phase complete, do not patch the
artifact to force a pass.

## Step 4: Do not overwrite inputs

Emit only `generation-warnings.json` (and the fragments' own files). Never write a phase
input — `generate.md`'s `_forbids_files` names the state artifacts explicitly.

## generation-warnings.json shape

The generated-service field is named **`generated[]`** — a canonical ARRAY parallel to
`deferred[]` and `skipped[]`, one element per generated service, never a bare count. This
is the single authoritative name: there is no `generated_detail`, no `generated_services`,
and no scalar `generated` — those drifted names are retired.

```json
{
  "phase": "generate",
  "generated": [ { "azure_id": "...", "azure_type": "...", "aws_service": "...", "target_file": "..." } ],
  "deferred": [ { "azure_id": "...", "azure_type": "...", "reason": "...", "recommendation": "..." } ],
  "skipped": [ { "azure_id": "...", "reason": "config_source|observability|folded_into_plan", "detail": "..." } ],
  "warnings": [ { "code": "...", "subject": "...", "detail": "..." } ],
  "accounted": <int>
}
```

`accounted` is DERIVED and it is the HEADLINE figure — `len(generated) + len(deferred)`. It
counts the primary services actually emitted (each App Service Plan fan-in fold counted ONCE
via its parent's compute target) plus the deferred specialist items. Every `services[]` entry
is still reflected in exactly one of `generated[]`, `deferred[]`, or `skipped[]` — the ledger
stays complete and nothing is dropped — but `skipped[]` entries (reason `config_source`,
`observability`, or `folded_into_plan`) are recorded for completeness and **EXCLUDED from the
`accounted` headline**: a config source, an observability sink, or a plan-folded child is not a
distinct billed service, and folding it into `accounted` double-counts against its parent.
`total_resources` in `azure-resource-inventory.json` remains the separate RAW discovered figure
(do not conflate the two).

**EventHub — record the namespace as `generated`, its children as folded.** A
`Microsoft.EventHub/namespaces` maps to Kinesis or MSK (per `kafka_enabled`) and is emitted as a
`services[]` entry, so it is a `generated[]` entry. Its `Microsoft.EventHub/.../eventhubs` and
`.../consumergroups` children are folded into that namespace's target — record each as
`skipped: folded_into_plan`, never as `generated` and never as `deferred`. (This fixes the
design-vs-generation inversion where the namespace was folded and a child was counted.)

## Step 5: Report

Report to the parent orchestrator (`generate.md` owns the phase-status update and the
final `HANDOFF_OK`). Do not update `.phase-status.json` here.

## Status — implemented (build step: Generate)

Accounting + scans implemented: per-service accounting (generated / deferred / skipped /
folded), deferral carry-through, placeholder + secret-value scans as gate failures, and
the `generation-warnings.json` shape. Mirrors the discipline of gcp-to-aws's generate
completion gate while owning azure's fan-in "folded" state explicitly.
