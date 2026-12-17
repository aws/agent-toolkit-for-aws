# Schema — `preferences.json`

Contract for the Clarify artifact. `clarify-assemble.md` is its single creator.

## The justification key is `source`, and it is REQUIRED on `DETECTED`

A row's shape is `disposition`, `value`, `default`, plus **exactly one** justification key.
Which key depends on the disposition:

| Disposition                   | Required key                           | Holds                                                                                                                   |
| ----------------------------- | -------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| `DETECTED`                    | **`source`**                           | _What in the estate was read._ "every resource is westeurope", "source is `Microsoft.Cache/Redis`, not redisEnterprise" |
| `PROPOSED`                    | none required                          | the value came from the documented default, and `default` already says so                                               |
| `ESSENTIAL`                   | `context` when there is useful framing | what the user needs in order to answer. `unanswered: true` + `blocks_phase: true` when left null — **except `vertical`** (CQ0), the one ESSENTIAL row carrying a `default`: a null `vertical` resolves to `general`, recorded **on the row** (`chosen_by: "default"`, `source: "default:CQ0"`) and **not** in `metadata.questions_defaulted[]`, and never blocks (see its row and the bullet below) |
| `N/A`                         | **`reason`**                           | why the category or row does not apply                                                                                  |
| any, when a blocker forced it | **`forced_by`**                        | the `hard_blockers` key that removed the choice                                                                         |

**`DETECTED` means READ FROM THE ESTATE, so it must say what it read.** A `DETECTED` row
whose `value` equals its `default` and which carries no `source` is indistinguishable from a
**promoted default**, and that distinction is the whole point of decision 13.5c: Design's
rationale prints "you chose Elastic Beanstalk" differently from "we assumed Elastic
Beanstalk", and the report prints the difference — but only if this file recorded which
happened.

**Use these key names and no others.** Not `note`, not `mapped_from`, not `detail`, not
`why`. Capability run 5 used `note` and `mapped_from` for nine rows whose content was
entirely correct, and the assertion failed on the key name rather than the substance —
because nothing here said which name to use. Between that run and the committed golden there
were **nine different justification key names in play**. A field a fixture keys on has to be
named by a rule, exactly as `service_id` does in `schema-design-aws.md`.

Extra keys are allowed alongside the required one when they carry genuinely different
information — `residency_warning`, `source_ha_context`, `conflict` — but they never
substitute for it.

## Disposition vocabulary

Every row carries one of four dispositions, and the distinction is load-bearing:

| Disposition | Meaning                                                               |
| ----------- | --------------------------------------------------------------------- |
| `DETECTED`  | read from the estate; shown for confirmation, not asked               |
| `PROPOSED`  | the skill's recommendation with a default the user may change         |
| `ESSENTIAL` | cannot be defaulted; the phase does not complete until it is answered |
| `N/A`       | considered and does not apply to this estate                          |

`N/A` is written explicitly, never omitted. An absent key and a considered `N/A` are
different facts, and the report distinguishes them — "we checked your estate for SQL
licensing exposure and found none" is a different statement from silence.

## Shape

```jsonc
{
  "phase": "clarify",
  "clarify_status": "COMPLETE", // REQUIRED — COMPLETE | BLOCKED_ON_ESSENTIAL — the phase's own verdict (clarify-assemble.md § clarify_status)
  "metadata": {
    "clarify_mode": "wizard", // "fast_path" | "wizard" — which Clarify flow produced this file
    "fast_path_eligible": false, // copied from azure-resource-inventory.json metadata.clarify_fast_path.eligible
    "questions_defaulted": [], // dotted row keys that took their documented default without being asked, e.g. "design_constraints.compute_target"; array rows use index notation — "app_service_plans[0].isolation_split", "clusters[1].pattern_id"
    "deferred_to_generate": ["data.db_cutover"], // execution-only rows carrying a default here and asked for real at the Decision gate's [C] (estimate-assemble.md § Step 3b); Generate must not run while any of these is still unconfirmed. DISJOINT from questions_defaulted — a row is in exactly one list
    "ai_preferences_source": {} // ONLY after the AI handoff: bma-handoff.py accept records the assessment run its AI and startup answers came from (references/shared/ai-handoff.md)
  },
  "global": {
    "target_region": { "disposition": "DETECTED", "value": "eu-west-1", "default": "eu-west-1" },
    "user_geography": {
      "disposition": "PROPOSED",
      "value": "single-region",
      "default": "single-region"
    },
    "environment_scope": { "disposition": "DETECTED", "value": ["prod"], "default": ["prod"] },
    "migration_window": { "disposition": "PROPOSED", "value": null, "default": null }
  },
  "design_constraints": {
    "vertical": { "disposition": "ESSENTIAL", "value": null, "default": "general" }, // CQ0: general|fintech|healthcare|govtech|edtech — asked before Q-A1c; pre-highlights a Q-A1c regime (never auto-confirms) and, when ≠ `general`, fires compliance-core Part 2b (biases a skipped CQ1–CQ4) and Part 3b (vertical framework → control matrix: WORM retention, CloudTrail data events, FIPS endpoints, …) that Generate emits / Estimate prices. `general` adds nothing. Never inferred from discovery
    "compliance": { "disposition": "ESSENTIAL", "value": [], "default": null },
    "data_classification": { "disposition": "PROPOSED", "value": null, "default": null }, // CQ1: pii/phi/cardholder/other_regulated[] — written only when `compliance` has a real regime (vendored/compliance/compliance-core.md Part 1), defaulted per Part 2; drives Macie, Bedrock Guardrail PII filters, CMK bias
    "key_management": { "disposition": "PROPOSED", "value": null, "default": null }, // CQ2: aws_managed|cmk|hsm — regime-only; KMS CMK vs CloudHSM and whether data stores reference a CMK (compliance-core rows 6–7)
    "audit_log_retention_years": { "disposition": "PROPOSED", "value": null, "default": null }, // CQ3: regime_default|1|3|6|7 — regime-only; raises CloudTrail/Config retention, adds S3 Object Lock + Backup Vault Lock when ≥3y (rows 8–9)
    "network_isolation": { "disposition": "PROPOSED", "value": null, "default": null }, // CQ4: public_ok|private_preferred|no_public — regime-only; VPC endpoints/PrivateLink, Network Firewall for pci/fedramp no_public (rows 10–11)
    "compliance_attestation": { "disposition": "PROPOSED", "value": null, "default": null }, // CQ5: free-text, optional — report hand-off only, never blocks
    "cpu_architecture": { "disposition": "PROPOSED", "value": "x86_64", "default": "x86_64" },
    "compute_target": { "disposition": "PROPOSED", "value": null, "default": "elastic_beanstalk" },
    "cost_optimization": { "disposition": "PROPOSED", "value": null, "default": "balanced" },
    "traffic_pattern": { "disposition": "PROPOSED", "value": null, "default": "steady" },
    "long_lived_connections": { "disposition": "PROPOSED", "value": null, "default": false },
    "release_strategy": { "disposition": "PROPOSED", "value": null, "default": "canary" }, // canary | rolling | blue_green — Q-C7, N/A when nothing lands on Fargate
    "compute_shape": { "disposition": "DETECTED", "value": {}, "default": {} }, // per-service http_service | worker | tcp_or_grpc_passthrough, recorded only when Design cannot derive it
    "vm_cutover": { "disposition": "ESSENTIAL", "value": "mgn", "default": null }
  },
  "data": {
    "availability": {
      "disposition": "ESSENTIAL",
      "value": "single-az",
      "default": null,
      "source_ha_context": "pg-contoso-store: ZoneRedundant, standby zone 2"
    },
    "db_cutover": {
      "disposition": "PROPOSED",
      "value": "dump_restore",
      "default": "dump_restore",
      "deferred_to_generate": true, // asked for real at estimate-assemble.md § Step 3b when the user chooses [C] Generate; Step 3b sets it to false
      "default_basis": "largest relational DB 64 GiB <= 100 GiB",
      "largest_relational_db_gib": 64, // what Discover measured; null when no relational server carried storage_mb
      "size_coverage": "complete", // "complete" | "partial" | "unknown" — whether every relational server had a measured size
      "user_stated_size_gib": 120 // optional. estimate-assemble.md § Step 3b writes this when the user states a size Discover did not measure. Absent until then. Does not replace largest_relational_db_gib or size_coverage.
    },
    "traffic_pattern": { "disposition": "PROPOSED", "value": null, "default": "steady" },
    "storage_io": { "disposition": "PROPOSED", "value": null, "default": "medium" },
    "cosmos_rw_split": { "disposition": "N/A", "value": null, "default": null },
    "redis_modules": { "disposition": "DETECTED", "value": false, "default": false }
  },
  "baseline": {
    "azure_monthly_spend": {
      "disposition": "ESSENTIAL",
      "value": null,
      "default": null,
      "currency": "USD", // clarify-global.md Q-A5 records currency and period beside the figure
      "period": "month"
    }
  },
  "identity": {
    "disposition": "PROPOSED",
    "value": "identity_center_reinvite",
    "default": "identity_center_reinvite"
  },
  "licensing": {
    "disposition": "N/A", // unfired stub only — clarify-licensing.md § Step 3; absent when the per-model rows below are present
    "value": null,
    "default": null,
    "windows_model": {
      "disposition": "ESSENTIAL",
      "value": "license_included",
      "default": null,
      "context": "4 Windows VMs, 14 vCPUs total"
    },
    "sql_model": { "disposition": "N/A", "value": null, "default": null },
    "ahub_in_use": { "disposition": "DETECTED", "value": false, "default": false },
    "blockers": [
      {
        "azure_id": "<azure_id>",
        "code": "azure_edition_windows_server",
        "severity": "blocker", // clarify-assemble.md § clarify_status requires "blocker" on every entry
        "message": "<what the user must change before replication can start>"
      }
    ]
  },
  "app_service_plans": [
    {
      "plan_azure_id": "<azure_id>",
      "plan_name_expression": "asp-${var.prefix}-web", // clarify-compute.md Q-C2: carried so the sheet can render the plan
      "sku_name": "S1",
      "worker_count": 2,
      "hosted_app_count": 5,
      "isolation_split": { "disposition": "PROPOSED", "value": false, "default": false }
    }
  ],
  "clusters": [
    {
      "cluster_id": "<slug>",
      "confirmed": false, // pattern confirmation written by the assembler (clarify.md § Orientation)
      "pattern_status": "catalog_absent", // copied from azure-resource-clusters.json — catalog_absent until patterns.md exists
      "pattern_id": {
        "disposition": "DETECTED",
        "value": "unclassified",
        "default": "unclassified"
      }
    }
  ],
  "workshop": {},
  "ai_constraints": {}, // ONLY after the AI handoff: bedrock-migration-assessment's AI answers, in that skill's wrapper shape
  "startup_constraints": {} // ONLY after the AI handoff: bedrock-migration-assessment's startup-program answers
}
```

Which fragment owns which section:

| Section                                                      | Fragment                                                                         |
| ------------------------------------------------------------ | -------------------------------------------------------------------------------- |
| `metadata`                                                   | the assembler (`clarify-assemble.md` § Assembly rule 0)                          |
| `global`, `design_constraints.cost_optimization`, `baseline` | `clarify-global.md`                                                              |
| the rest of `design_constraints`, `app_service_plans[]`      | `clarify-compute.md`                                                             |
| `data`                                                       | `clarify-database.md`                                                            |
| `licensing`                                                  | `clarify-licensing.md` (or an N/A stub from the assembler when it does not fire) |
| `identity`                                                   | `clarify-identity.md`                                                            |
| `clusters[]`                                                 | the assembler, from `azure-resource-clusters.json`                               |

## The two rules that carry the most weight

**`ESSENTIAL` + `value: null` is the completion gate.** An essential row has no default _on
purpose_, and the phase must not complete while one is unanswered. This is the only place
the contract can express "shown and not answered", and the assembler's checklist asserts it.

**A value taken from its default stays `PROPOSED`.** Never promote it to `DETECTED`, which
means _read from the estate_, and never to a user decision. Design's rationale prints "you
chose Elastic Beanstalk" differently from "we assumed Elastic Beanstalk", and the report
distinguishes them — but only if this file recorded which happened.

**Correction provenance.** A PROPOSED row the user later corrects — directly at the Decision
gate's assumptions block (`estimate-assemble.md` § Step 2) or through the workshop sidebar
(`workshop-refresh.md` § 3) — keeps `disposition: PROPOSED`, takes the user's `value`, gains
`"source": "user_corrected"`, and its key **leaves `metadata.questions_defaulted[]`**. Both
routes write the same three things, so the assumptions block never re-lists an explicit
choice as an assumption and a scenario snapshot carries the corrected provenance. An entry
in `questions_defaulted[]` therefore always resolves to a PROPOSED row whose `value` equals
its `default` and which carries no `source`. The one exception is a row carrying
`deferred_to_generate: true`: correcting it at the Decision gate is its confirmation, so it
takes the Step 3b write (`"source": "user_confirmed_at_generate"`, `deferred_to_generate:
false`, key removed from both `metadata` lists — see the `db_cutover` bullet below) rather
than `user_corrected`.

## Non-obvious defaults

- **`cpu_architecture` defaults to `x86_64`**, diverging from the repo-wide Graviton default
  on purpose. See SKILL.md § Philosophy. When Windows is present the row is DETECTED rather
  than proposed, because it is not a choice.
- **`data.availability` defaults to `single-az`, explicitly not Aurora** — and becomes
  ESSENTIAL when the source is zone-redundant, because silently downgrading resilience
  someone pays for today is the expensive mistake in both directions.
- **`identity` defaults to a fresh IAM Identity Center re-invite**, not Entra ID federation:
  defaulting to federation would leave the migration depending on the cloud being left.
- **`isolation_split` defaults to `false`**, because splitting multiplies compute cost.
- **`vm_cutover` has no default at all** (ESSENTIAL): MGN versus rebuild selects an entirely
  different runbook, and no inventory fact makes one of them defensible.
- **`db_cutover` has a size-derived default and is deferred, not asked, in Clarify:**
  `dump_restore` when the largest **measured** relational database is ≤ 100 GiB, `dms`
  above that. When no relational server carries a measured size (live enrichment skipped,
  or `storage_mb` unset in Terraform) the default is still `dump_restore` — the runbook with
  no AWS charge, so an unknown size never invents cost — and the row records the
  uncertainty: `largest_relational_db_gib: null`, `size_coverage: "unknown"`, and a
  `default_basis` that says the size was not measured. When only some servers are measured
  the rule applies to the measured maximum with `size_coverage: "partial"` and the basis
  names the unmeasured server(s). A size is never invented. The row is recorded PROPOSED
  with `deferred_to_generate: true`, `default_basis`, `largest_relational_db_gib`, and
  `size_coverage`, and is asked for real at `estimate-assemble.md` § Step 3b when the user
  chooses [C] Generate — the two answers also select different runbooks, which is exactly
  why the question is asked where the runbook is written rather than before the user has a
  number. Step 3b carries the uncertainty into its prompt and asks for the size when
  `size_coverage` is not `"complete"`. **After Step 3b** (or a correction of the row from
  the Step 2 assumptions block, which applies the same write) the row carries the confirmed
  `value`, `"source": "user_confirmed_at_generate"`, `deferred_to_generate: false`
  (explicit, not deleted), and its key is removed from **both** `metadata` lists;
  `default`, `default_basis`, `largest_relational_db_gib`, and `size_coverage` stay for the
  audit trail.
- **`global.user_geography` defaults to `single-region`** when Q-A1 maps one Azure region
  (PROPOSED, correctable). Design reads it for CloudFront / Route 53 (`networking.md` §2.3)
  and Q-D1's Catastrophic branch uses it before writing `data.availability: "multi-region"`.
- **`design_constraints.vertical` is ESSENTIAL-when-asked but defaults to `general`.** CQ0 asks
  it before Q-A1c (`vendored/clarify/clarify-compliance.md`); a skip or an absent field records
  `general`, a no-op across every downstream consumer. It is one of
  `general`/`fintech`/`healthcare`/`govtech`/`edtech`, never inferred from discovery. When
  `≠ general`, `compliance-core.md` Part 2b biases a skipped CQ1–CQ4 answer and Part 3b adds the
  vertical framework → control matrix that rides the regime-gated `compliance.tf`.
  It is the **one** row whose `disposition` is `ESSENTIAL` yet carries a non-null `default`, and
  it is the documented exception to the completion gate: a null `vertical` does **not** trip
  "`ESSENTIAL` + `value: null` is the completion gate" — it resolves to `general` and takes
  `chosen_by: "default"` + `source: "default:CQ0"` on the row (the canonical default marker),
  so `clarify_status` stays `COMPLETE`. It is **not** added to `metadata.questions_defaulted[]`:
  that list is for silently-defaulted `PROPOSED` rows, and its invariant (the Correction
  provenance rule below, and `clarify-assemble.md`'s Validation Checklist) requires every key to
  resolve to a `PROPOSED` row with **no** `source`. `vertical` is an asked ESSENTIAL row that
  carries a `source`, so it is deliberately kept out of that list and those two invariants do
  not apply to it. The disposition still reads `ESSENTIAL`, **not** promoted to `PROPOSED` — it
  is asked on every run, including the fast path — so the "a defaulted row stays PROPOSED" and
  "a corrected row stays PROPOSED" rules (Correction provenance; `estimate-assemble.md` § Step
  2) govern genuine PROPOSED rows and never rewrite `vertical`'s disposition; `vertical` is
  asked-and-defaultable, not proposed.
- **`design_constraints.compliance` is always ESSENTIAL.** Canonical encoding:
  `[]` = explicit none (alias `["none"]` accepted from the AI-only path); `["unknown"]` =
  unconfirmed; named frameworks are strings like `"soc2"`. Never a scalar `"none"`. Never
  `null` once the row has been answered. Design, Estimate, and Generate all read this array.
- **The compliance follow-up rows (`data_classification`, `key_management`,
  `audit_log_retention_years`, `network_isolation`, `compliance_attestation`) are written only
  when `design_constraints.compliance` holds a real regime** (not `[]`/`["unknown"]`). Clarify
  fires `vendored/compliance/compliance-core.md` Part 1 (CQ1–CQ5) batched after the essentials
  and defaults any skipped answer per that file's Part 2 per-regime table; absent a regime the
  rows are omitted (no regime, no extra controls). They drive the `compliance.tf` the Generate
  phase emits, the Estimate `compliance_posture` cost group, and the report's compliance posture
  block.

## Status — build step 5 (infra categories)

The shape above is the real contract and Design is written against it. It has no AI
keys: when `ai-workload-profile.json` exists, bedrock-migration-assessment asks the AI and
startup-program questions, and `bma-handoff.py accept --through clarify` merges its
`ai_constraints` and `startup_constraints` into this file and records where they came from in
`metadata.ai_preferences_source` (`references/shared/ai-handoff.md`). An AI-only run has no
infrastructure rows, so its file takes the assessment's AI-only shape
(`metadata.migration_type: "ai-only"`, wrapper-object rows): the assessment writes it on the
delegate route, with that record added, and `clarify.md` § Step: AI handoff writes it on the
`traditional_ml` route with only `metadata` and the `design_constraints.target_region` and
`design_constraints.compliance` rows. `clusters[]` pattern confirmation waits on `patterns.md`, which is
not on disk.
