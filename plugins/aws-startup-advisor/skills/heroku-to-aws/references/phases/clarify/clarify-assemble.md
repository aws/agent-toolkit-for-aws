---
_assemble: assemble-preferences
_of_phase: clarify
_reads:
  - interview (fragment contribution)
_produces:
  - preferences.json
---

# Clarify — Assemble and Validate preferences.json

> **Assembler unit.** Runs after the interview fragment (`clarify-interview.md`)
> has collected and interpreted the answers. It assembles the final
> `preferences.json`, enforces the validation checklist + completion handoff gate,
> and updates `.phase-status.json`. It owns the artifact-level contract for this
> phase (this is a pure validator/finalizer — the interview created the answers,
> the assembler owns the final schema + gate).

---

## Step 4: Assemble and Write preferences.json

Assemble all interpreted answers into the final `$MIGRATION_DIR/preferences.json` from the current session's answers. Set `metadata.timestamp` to the current time.

Write `$MIGRATION_DIR/preferences.json`:

```json
{
  "migration_id": "<from .phase-status.json>",
  "skill": "heroku-to-aws",
  "metadata": {
    "timestamp": "<ISO timestamp>",
    "clarify_mode": "full|fast_path",
    "questions_asked": ["Q1", "Q2", ...],
    "questions_defaulted": ["Q7", "Q8", ...],
    "questions_skipped_extracted": ["Q6", "Q12b", ...],
    "questions_skipped_not_applicable": ["Q6", "Q8", ...],
    "questions_deferred_to_generate": ["Q4", "Q6c", "Q12d"],
    "inventory_clarifications": {"<signal>": "<raw signal>"} // map of the signal that backed an extracted or proposed answer: database_ha ("plan:premium-0"), redis_ha ("plan:mini"), target_region ("space:virginia"). A proposed value is not recorded as extracted.
  },
  "global": {
    "target_region": "<Q1 value>",
    "compliance": "<Q2 value>",
    "data_classification": ["<CQ1: pii|phi|cardholder|other>"], // CQ1; omit unless global.compliance has a deep-posture regime (soc2/pci/hipaa/fedramp)
    "key_management": "<CQ2: aws_managed|cmk|hsm>", // CQ2; omit unless a deep-posture regime
    "audit_log_retention_years": "<CQ3 integer of years>", // CQ3; omit unless a deep-posture regime
    "network_isolation": "<CQ4: public_ok|private_preferred|no_public>", // CQ4; omit unless a deep-posture regime
    "compliance_attestation": "<CQ5 free text>", // CQ5 optional; omit when not given (never written null)
    "availability": "<Q3 value>",
    "maintenance_window": "<Q4 value>",
    "environment_naming": "<Q5 value>",
    "dx_priority": "<Q5c value: critical|important|not_a_factor>",
    "migration_approach": "<Q6b value>",
    "interim_cutover": false,
    "target_exit_date": "<ISO date or null>",
    "ktlo_warning": "<warning text or null>",
    "fir_intent": "<Q11 value or null>",
    "startup_program_status": "<Q17 value: has_credits|eligible_founders|eligible_portfolio|unknown>"
  },
  "data": {
    "database_ha": "<Q6 value>",
    "migration_method": "<Q6c value>",
    "estimated_db_size_gb": "<derived or user-provided>",
    "db_size_source": "live_capture|plan_derived|user_override",
    "redis_ha": "<Q7 value>",
    "kafka_retention_days": "<Q8 value>",
    "dns_strategy": "<Q10 value>",
    "database_sizing_basis": "measured|plan", // Q6d; omit when Q6d did not fire
    "rightsizing_candidates_shown": ["<resource_id of each Postgres add-on listed in the Q6d table>"] // Q6d; omit when Q6d did not fire
  },
  "network": {
    "existing_vpc_id": "<Q9b value or null>",
    "subnet_ids": ["<Q9 values>"],
    "private_space_detected": true|false
  },
  "operational": {
    "container_registry": "<Q12 value>",
    "containerization_status": "<Q12b value>",
    "dockerfile_apps": ["<Q12b follow-up, partial estates only: inventory app names that already have a Dockerfile>"],
    "containerization_method": "<Q12f value: cnb_heroku_builder|dockerfile>",
    "log_retention_days": "<Q13 value>",
    "alerting": "<Q14 value>",
    "cost_optimization": "<Q15 value>"
  },
  "design_constraints": {
    "compute_target": {
      "default": "<Q12c default target: elastic_beanstalk|elastic_beanstalk_cluster|ecs-fargate|eks-managed|eks-or-ecs>",
      "overrides": [
        {
          "formation": "<heroku_app>:<process_type>",
          "value": "<elastic_beanstalk|elastic_beanstalk_cluster|ecs-fargate>",
          "reason": "<why this formation differs from the default>",
          "chosen_by": "user|system_forced"
        }
      ],
      "chosen_by": "user|system_recommended|default",
      "recommendation": {
        "value": "elastic_beanstalk|elastic_beanstalk_cluster|ecs-fargate|eks-managed|eks-or-ecs|mixed",
        "confidence": "high|medium|low",
        "reasons": ["<short reason strings>"],
        "scale_note": "<optional: '{N} formations' when Q12c step 4a flipped the recommendation to Fargate; omit otherwise>"
      }
    },
    "eb_deploy_method": { "value": "<Q12d value; omit when the resolved compute plan has no Beanstalk formations of either mode>", "chosen_by": "user|default" },
    "cluster_process_commands": { "<heroku_app>:<process_type>": "<Q12c Cluster follow-up: start command, or image_default; omit the key when no follow-up was asked>" }
  },
  "commercial": {
    "heroku_contract": {
      "term_start": "<Q16 ISO date>",
      "term_end": "<Q16 ISO date>",
      "lines": [
        {
          "category": "dynos|addon_credits|support|private_spaces|connect|other",
          "label": "<as written on the order form>",
          "total_usd": 0,
          "months": 12
        }
      ],
      "prior_term_annual_usd": null
    }
  },
  "defaults_applied": ["<list of defaulted question IDs>"],
  "sources": {
    "Q1": "user|extracted|default",
    "Q2": "user|extracted|default",
    "Q16": "user|default",
    "Q17": "user|default",
    ...
  }
}
```

`commercial` is OPTIONAL: write it only when Q16 fired and the user supplied an
order form (interview § Q16). Omit the whole object on "none" or when Q16 did not
fire (an invoice was present); `sources.Q16` is then `"default"` when Q16 fired and
was answered "none", and absent when it never fired.

Do **not** write a `workshop` object from Clarify. The what-if workshop
(`references/phases/workshop/`) creates/patches `preferences.workshop` later
(`cpu_architecture`, `active`, `active_scenario_id`, `last_sheet_at`). See
`references/shared/schema-workshop-scenarios.md`.

### Schema Rules

1. The `sources` object records how each question was answered: `"user"` (explicitly answered, corrected on the Assumption Sheet or from the Decision gate's "Assumptions behind this number" block, or changed as a knob in the what-if workshop sheet — `workshop-refresh.md` § 3), `"extracted"` (resolved from the inventory — a Detected sheet row on the full flow, or applied directly on the fast path), `"default"` (system default applied, including skipped questions, sheet-confirmed defaults, "use defaults for the rest", and a fast-path proposed default such as a Common Runtime region or a tier-derived `database_ha` that disagreed with Q3). These three are the complete enum; every ID in `metadata.questions_skipped_extracted` has `sources.<QID>: "extracted"`, and extracted fields carry the catalog's type and enum (interview § Extraction Rules), never a raw signal.
2. `defaults_applied` is the array of question IDs that received default values.
3a. `metadata.questions_deferred_to_generate` records the execution-only questions (Q4 maintenance window, Q6c DB migration method, Q12d EB deploy method — each only when it fires) whose documented default was written here and which are **asked for real at the Decision gate's [C] Generate** (`estimate-assemble.md` § Confirm execution choices) before `generate.md` loads. Nothing before Generate reads these three fields. Their `sources` entry is `"default"` until that step rewrites it to `"user"` and empties the array — or until the user answers one early from the Decision gate's "Assumptions behind this number" block, which rewrites that one entry and removes only that ID (`estimate-assemble.md` § Handling a correction, step 2). An empty or shortened array is a valid state, not a missing field. A `preferences.json` written before this field existed has no array at all; interview Step 0 (reuse) rebuilds it from the `sources` entries (and `eb_deploy_method.chosen_by` for Q12d) instead of re-defaulting answers the user already gave — a question that never fired gets its documented default and `sources.<QID>: "default"` written before it is listed, so every listed ID passes the checklist line below.
3. `metadata.questions_skipped_not_applicable` records questions skipped because their triggering condition was not met (e.g., Q6 skipped because no Postgres). `metadata.questions_skipped_extracted` records questions **Detected** from the inventory (interview Step 2 § Extraction Rules, run in Step 1); a **Proposed default** read from the inventory (Common Runtime region, `mini`/hobby Redis tier) goes in `metadata.questions_defaulted` instead. In both cases the raw signal goes in `metadata.inventory_clarifications` (e.g. `{"database_ha": "plan:premium-0"}`).
4. Only write keys with non-null values. Omit sections/keys that are entirely null.
5. `global.fir_intent` is `null` when no Fir apps detected (Q11 not fired).
6. `network.existing_vpc_id` and `network.subnet_ids` are `null`/empty when no Private Space peering exists.
7. `data.database_ha`, `data.redis_ha`, `data.kafka_retention_days` are omitted entirely when those services are not present in the inventory.
7a. `data.database_sizing_basis` and `data.rightsizing_candidates_shown` are written together, and only when Q6d fired (interview § Q6d). `rightsizing_candidates_shown` lists the `resource_id` of every Postgres add-on shown in the Q6d table; Design 2B step 2a applies the measured basis to those add-ons only. `sources.Q6d` is `"user"` only when the user picked an option; a skipped or fast-pathed Q6d is `"default"` with `database_sizing_basis: "plan"`.
7b. `commercial.heroku_contract` is written only when Q16 was answered with a contract (interview § Q16); "none" or an invoice-backed inventory omits `commercial` entirely.
8. `design_constraints.compute_target` uses the structured Q12c shape (`default`, `overrides`, `chosen_by`, `recommendation`). Existing reused preferences with legacy `compute_target.value` may be read by Design for backward compatibility, but newly assembled preferences MUST write the structured shape. `recommendation.scale_note` is optional: Q12c step 4a writes it (`"{N} formations"`) when the non-release formation count is above 40, and it is preserved unchanged when the user takes option 3 (the Standard override), on reuse (interview Step 0), and in workshop snapshots (`scenarios/scenario-NNN.preferences.json` is a copy of this file). Preferences written before the field existed simply lack it; never synthesize it.
9. `design_constraints.eb_deploy_method` is required when the resolved compute plan includes at least one Beanstalk formation of either mode (`elastic_beanstalk` or `elastic_beanstalk_cluster`); omit it for all-Fargate or all-EKS targets. `"codepipeline"` is valid only when at least one formation resolves to `elastic_beanstalk`: a Cluster environment has no Beanstalk platform for its deploy stage to hand a source tree to, so a Cluster-only plan takes `"github_actions"` or `"manual"`.
10. Omit `workshop` on Clarify assemble — workshop mode owns that object.
11. `operational.dockerfile_apps` is written only when `operational.containerization_status` is `"partial"` (Q12b follow-up): a non-empty array of inventory `apps[].app_name` values that already have a Dockerfile, including every `container`-stack app. Omit it for `containerized` and `buildpack_only`. Generate resolves each app's containerization method as `stack == "container"` or listed here → `dockerfile`, otherwise `operational.containerization_method`; an app's resolution is **never** inferred from its stack alone.
12. `global.startup_program_status` is always written (Q17 fires on both paths) and is one of `"has_credits"`, `"eligible_founders"`, `"eligible_portfolio"`, `"unknown"`. `sources.Q17` is `"user"` only when the founder picked an option; a skipped or "use defaults for the rest" Q17 writes `"unknown"` with `sources.Q17: "default"` and lists `Q17` in `metadata.questions_defaulted`. The report (`references/shared/report-decision-core.md` § Startup credits callout) renders a tier only for `eligible_*` / `has_credits` and neutral wording for `"unknown"`; nothing in Design or Estimate reads this field, so it never moves the number.
13. The compliance-depth fields — `global.data_classification` (CQ1, array), `global.key_management` (CQ2), `global.audit_log_retention_years` (CQ3, integer), and `global.network_isolation` (CQ4) — are written only when `global.compliance` contains a deep-posture regime (`soc2`, `pci`, `hipaa`, or `fedramp`), the same gate `terraform/compliance.tf` and the Estimate compliance posture use. Each holds an answered value (`sources.<CQ>: "user"`) or a default (`"default"`) — either the `references/vendored/compliance/compliance-core.md` Part 2 regime default, or, when `design_constraints.vertical ≠ general`, the strongest of that and the Part 2b per-vertical bias (interview § Vertical bias on a skipped CQ). A biased default keeps `sources.<CQ>: "default"` (the enum in Rule 1 is not widened) and its CQ ID is also listed in `metadata.vertical_biased_defaults` — the array of CQ IDs (a subset of `CQ1`–`CQ4`) whose `"default"` value was raised by the Part 2b bias rather than taken straight from the Part 2 regime default. That array is present (possibly empty) only when `design_constraints.vertical ≠ general` and at least one of CQ1–CQ4 was defaulted; it is omitted otherwise, every ID it lists also appears in `metadata.questions_defaulted` with `sources.<CQ>: "default"`, and the report (`generate-report.md` ⟨compliance_field⟩ Vertical posture) and the evidence artifact read it to attribute the raised default to the vertical. Each `CQ` is listed in `metadata.questions_asked` or `metadata.questions_defaulted`. When `global.compliance` is `"none"`, `"unknown"`, absent, or only `gdpr`/`ccpa`, all four are omitted and `CQ1`–`CQ4` are listed in `metadata.questions_skipped_not_applicable`. `global.compliance_attestation` (CQ5) is optional free text written only when the user gives one (`sources.CQ5: "user"`), never written null; it shapes the report hand-off only and never blocks.

14. `design_constraints.vertical` (CQ0) is a wrapper object (`value`/`chosen_by`/`prompt`/`design_consequence`) whose `value` is one of `general`/`fintech`/`healthcare`/`govtech`/`edtech`. CQ0 is asked **before** Q2 (interview § CQ0) and only pre-highlights the Q2 regime — it never auto-confirms it. It is ESSENTIAL-when-asked but defaultable: an answered value is `sources.CQ0: "user"`; a skip ("use defaults for the rest") writes `value: "general"` with `sources.CQ0: "default"` and lists `CQ0` in `metadata.questions_defaulted`. Never inferred from discovery. A `preferences.json` with no `vertical` field is treated as `general` by every downstream consumer (compliance-core Part 2b/3b add nothing for `general`), so reuse never re-defaults it. When `value ≠ general`, Generate emits the Part 3b vertical controls into `compliance.tf` (only when a real regime is present) and Estimate prices the one new CloudTrail data-events line.

---

## Validation Checklist

Before handing off to Design:

- [ ] `preferences.json` written to `$MIGRATION_DIR/`
- [ ] `global.target_region` is populated with a valid AWS region code
- [ ] `global.availability` is populated
- [ ] If Postgres in inventory → `data.database_ha` is populated
- [ ] If Postgres in inventory → `global.migration_approach` is populated
- [ ] If Postgres in inventory → `data.migration_method` is populated
- [ ] If Q6d fired → `data.database_sizing_basis` is `"measured"` or `"plan"`, `data.rightsizing_candidates_shown` is a non-empty array of inventory `resource_id`s, and `sources.Q6d` is present; `"measured"` only with `sources.Q6d` = `"user"`. If Q6d did not fire → both keys absent
- [ ] If Q16 was answered with a contract → `commercial.heroku_contract` has `term_start`, `term_end` and a non-empty `lines[]`; otherwise `commercial` is absent
- [ ] If `migration_approach` is `interim_cutover_data_first` → `global.target_exit_date` is a valid future ISO date
- [ ] If `migration_approach` is `interim_cutover_data_first` → `global.interim_cutover` is `true`
- [ ] If Private Space peering detected → `network.subnet_ids` contains 1–6 valid IDs
- [ ] If peering detected and VPC ID needed → `network.existing_vpc_id` is populated
- [ ] If Fir apps detected → `global.fir_intent` is populated (not null)
- [ ] `global.startup_program_status` is one of `"has_credits"`, `"eligible_founders"`, `"eligible_portfolio"`, `"unknown"`, and `sources.Q17` is present; an `eligible_*` or `has_credits` value only with `sources.Q17` = `"user"`
- [ ] If `global.compliance` has a deep-posture regime (`soc2`/`pci`/`hipaa`/`fedramp`) → `global.data_classification` (array), `global.key_management`, `global.audit_log_retention_years` (integer), and `global.network_isolation` are present, each with a `sources.CQ1`–`sources.CQ4` entry (`"user"` or `"default"`) and listed in `questions_asked` or `questions_defaulted`; otherwise all four are absent and `CQ1`–`CQ4` are in `metadata.questions_skipped_not_applicable`
- [ ] `design_constraints.vertical.value` is one of `"general"`, `"fintech"`, `"healthcare"`, `"govtech"`, `"edtech"`, and `sources.CQ0` is present; a non-`general` value only with `sources.CQ0` = `"user"` (CQ0 is never inferred from discovery). A `preferences.json` with no `vertical` field is treated as `general`
- [ ] If `design_constraints.vertical.value ≠ "general"` and any of CQ1–CQ4 was defaulted → `metadata.vertical_biased_defaults` is present (an array of CQ IDs, possibly empty), every ID it lists is also in `metadata.questions_defaulted` with `sources.<CQ>` = `"default"`, and no ID in it has `sources.<CQ>` = `"user"`; when `vertical` is `"general"` the field is absent
- [ ] `operational.containerization_status` is populated
- [ ] `operational.log_retention_days`, when present (fresh or reused preferences alike), is an integer 1–3653; Generate maps it to the Elastic Beanstalk `RetentionInDays` domain (smallest accepted value >= the preference — `clarify-interview.md` Q13), so a value outside 1–3653 is rejected here, not rounded
- [ ] `design_constraints.compute_target.default` is one of: `"elastic_beanstalk"`, `"elastic_beanstalk_cluster"`, `"ecs-fargate"`, `"eks-managed"`, `"eks-or-ecs"`
- [ ] `design_constraints.compute_target.chosen_by` is one of: `"user"`, `"system_recommended"`, `"default"`
- [ ] `design_constraints.compute_target.overrides[]` entries, when present, have `formation`, `value`, `reason`, and `chosen_by`
- [ ] `design_constraints.compute_target.overrides[].value` is one of: `"elastic_beanstalk"`, `"elastic_beanstalk_cluster"`, `"ecs-fargate"`
- [ ] `design_constraints.compute_target.overrides[].chosen_by` is one of: `"user"`, `"system_forced"`
- [ ] `design_constraints.compute_target.recommendation.value` is one of: `"elastic_beanstalk"`, `"elastic_beanstalk_cluster"`, `"ecs-fargate"`, `"eks-managed"`, `"eks-or-ecs"`, `"mixed"`
- [ ] `design_constraints.compute_target.recommendation.confidence` is one of: `"high"`, `"medium"`, `"low"`
- [ ] `design_constraints.compute_target.recommendation.reasons` is a non-empty array
- [ ] `design_constraints.compute_target.recommendation.scale_note`, when present, is a string; when present and `chosen_by` is `"system_recommended"`, `compute_target.default` is `"ecs-fargate"` (the accepted recommendation is written, not just described)
- [ ] If the resolved compute plan includes a Beanstalk formation of either mode → `design_constraints.eb_deploy_method.value` is one of: `"github_actions"`, `"codepipeline"`, `"manual"`; and when no formation resolves to `elastic_beanstalk`, it is not `"codepipeline"`
- [ ] If `design_constraints.eb_deploy_method` is present → `design_constraints.eb_deploy_method.chosen_by` is `"user"` or `"default"`
- [ ] If `operational.containerization_method` is `"cnb_heroku_builder"` → `operational.container_registry` is `"ecr"` (Q12 validation; Generate halts on the combination)
- [ ] If `operational.containerization_method` is `"cnb_heroku_builder"` and `design_constraints.eb_deploy_method.value` is `"codepipeline"` → no app with an Elastic Beanstalk formation in the resolved compute plan resolves to CNB per app (an EB app resolves to CNB when its inventory `stack` is not `"container"` and it is not listed in `operational.dockerfile_apps[]` — the Q12d / `pipeline.tf` rule). A container-stack or `dockerfile_apps` EB app on CodePipeline beside a buildpack app on Fargate is valid; an actual CNB EB app on CodePipeline is not (Generate halts on it)
- [ ] If `operational.containerization_status` is `"partial"` → `operational.dockerfile_apps` is a non-empty array of inventory app names that includes every `container`-stack app (a reused file written before the field existed is first completed by the Interview Step 0 legacy-partial confirmation, so it reaches this item with the array present); otherwise the key is absent
- [ ] All entries in `sources` have a value of `"user"`, `"extracted"`, or `"default"`
- [ ] Every ID in `metadata.questions_skipped_extracted` has `sources.<QID>` = `"extracted"`, and its field holds a catalog enum value (`data.database_ha` ∈ `"single-az"` / `"multi-az"` / `"multi-az-ha"`; `operational.containerization_status` ∈ `"containerized"` / `"buildpack_only"` / `"partial"`; `data.redis_ha` Boolean) — never a raw inventory signal such as a Boolean `database_ha`
- [ ] `metadata.clarify_mode` is set to `"fast_path"` or `"full"`
- [ ] `metadata.questions_deferred_to_generate` is present and lists exactly the Generate-time questions that fire on this inventory (Q4; Q6c if Postgres present; Q12d if the resolved compute plan includes EB) **and are still unanswered** — validate the post-answer state, not the fresh-assembly list. An empty array is valid (the Decision gate's "Confirm execution choices" already ran), and so is a shorter list (an ID answered early from the gate's "Assumptions behind this number" block has moved to `metadata.questions_asked` with `sources.<QID>` = `"user"`, per `estimate-assemble.md` § Handling a correction, step 2). On a **fresh assembly** (interview Steps 1–3 ran this session) that is the full list. On **preference reuse** (interview Step 0 case 1) it is whatever Step 0 normalized — a legacy file gets the array rebuilt from its `sources` entries; an emptied or shortened array stays as it is
- [ ] Every ID listed in `metadata.questions_deferred_to_generate` has its field set to the documented default and `sources.<QID>` = `"default"`; no ID with `sources.<QID>` = `"user"` is listed (an already-answered execution choice is never re-asked)
- [ ] Only keys with non-null values are present
- [ ] Output is valid JSON

---

## Completion Handoff Gate (Fail Closed)

The completion checks are declared in this phase's `_postconditions` frontmatter and
enforced per `INTERPRETER.md` § Gate protocol: re-read `preferences.json` from disk, run
the mechanical checks (`_check_file_exists` / `_validate_json`) and the `_assert`
judgment checks (all Validation Checklist items; the Postgres/interim-cutover/Fir/
private-space conditionals), then emit `GATE_FAIL` (STOP; do not patch artifacts) or
`HANDOFF_OK | phase=clarify | artifacts=preferences.json` and advance.

---

## Step 5: Update Phase Status and Hand Off

Only after `HANDOFF_OK`, apply the phase-status update protocol (`INTERPRETER.md` § The interpreter loop) — mark `phases.clarify` completed and advance per `_advances_to` — in the **same turn** as the output message below.

Output to user: "Phase 2 of 6 complete (Clarify). Remaining: Design → Estimate → Generate (+ optional Feedback). Next artifact: aws-design.json. Proceeding to Phase 3: Design AWS Architecture."

_Emit this breadcrumb only after `HANDOFF_OK` — never on a failed gate._
