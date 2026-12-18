# Schema: preferences.json (AI-only)

Clarify phase output (`references/phases/clarify/clarify-ai-only.md`). Design (`references/phases/design/design-ai.md`), Estimate (`references/phases/estimate/estimate-ai.md`), and Generate (`references/phases/generate/generate-ai.md`) read it.

---

## Wrapper object (required fields)

Every key in `design_constraints`, `ai_constraints`, and `startup_constraints` (when present) MUST be an object with:

| Field                | Type   | Required | Description                                                                                                                                                              |
| -------------------- | ------ | -------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `value`              | any    | yes      | Interpreted constraint value                                                                                                                                             |
| `chosen_by`          | string | yes      | `"user"` \| `"default"` \| `"extracted"` \| `"derived"`                                                                                                                  |
| `prompt`             | string | yes      | Question shown to the user, or a short detection label when skipped                                                                                                      |
| `design_consequence` | string | yes      | One sentence: how this choice shaped the AWS design, estimate, or plan                                                                                                   |
| `question_id`        | string | no       | AI-only catalog ID (`Q1`–`Q11`, `Q1.5`, `Q10.5`, `AQ1`, `AQ2`) when mapped; omit for derived values                                                                        |
| `source`             | string | no       | Raw provenance signal. Required when `chosen_by` is `"extracted"` (prefix `ai-profile:`) or `"default"` (`"default:<Qid>"`). Q3 and Q7 answered by measured usage are `"extracted"` with the artifact-file prefix `migration-preview.json:measured_usage` instead. Omit for `"user"` and `"derived"`, except a host answer in combined mode, which keeps `host:<host_skill>` whatever its `chosen_by` (see below). |

**Do not write null values.** Omit keys that produce no constraint.

### `prompt` by `chosen_by`

| `chosen_by` | `prompt` content                                                                         |
| ----------- | ---------------------------------------------------------------------------------------- |
| `user`      | Verbatim question text from `clarify-ai-only.md` (blockquote body, without answer options) |
| `extracted` | Detection label, e.g. `"Detected: gpt-4o (openai via openai_api, high confidence)"`      |
| `default`   | Question text + `" (default applied)"`                                                   |
| `derived`   | The specific derivation rule, e.g. `"Derived from compliance: gdpr → eu-west-1"`         |

### `design_consequence`

Use the **Impact** row for the selected answer from `clarify-ai-only.md` when the user answered. For extracted/default/derived, use the catalog below or synthesize one sentence tied to the actual `value`.

---

## Top-level shape

```json
{
  "metadata": {
    "migration_type": "ai-only",
    "clarify_mode": "full",
    "timestamp": "<ISO 8601>",
    "discovery_artifacts": ["ai-workload-profile.json"],
    "questions_asked": ["Q2"],
    "questions_defaulted": ["Q3"],
    "questions_extracted": ["Q5"],
    "report_caveats": ["Compliance requirements were not confirmed by the user"]
  },
  "design_constraints": {
    "<key>": {
      "value": "<answer or default>",
      "chosen_by": "user|default|extracted|derived",
      "prompt": "<question text shown>",
      "design_consequence": "<one line: what this decides>",
      "question_id": "<Qn — optional>",
      "source": "<provenance — optional>"
    }
  },
  "ai_constraints": {
    "<key>": {
      "value": "<answer or default>",
      "chosen_by": "user|default|extracted|derived",
      "prompt": "<question text shown>",
      "design_consequence": "<one line: what this decides>",
      "question_id": "<Qn — optional>",
      "source": "<provenance — optional>"
    }
  },
  "startup_constraints": {
    "<key>": {
      "value": "<answer or default>",
      "chosen_by": "user|default|extracted|derived",
      "prompt": "<question text shown>",
      "design_consequence": "<one line: what this decides>",
      "question_id": "<Qn — optional>",
      "source": "<provenance — optional>"
    }
  }
}
```

`metadata.report_caveats` is present only when a caveat was added (Q1.5 or Q10.5 default).

In combined mode (`clarify-ai-only.md` § Combined mode), `metadata.questions_from_host` lists `"Q1.5"` when the host answered compliance and `"Q11"` when the host answered credits, and each host answer in `design_constraints` or `startup_constraints` carries `source: "host:<host_skill>"` with any `chosen_by` and no `question_id`.

---

## Constraint catalog (prompt + consequence templates)

| Key                      | Section               | `question_id` | Default `prompt` (user-asked)                                 | `design_consequence` template                                                                     |
| ------------------------ | --------------------- | ------------- | ------------------------------------------------------------- | ------------------------------------------------------------------------------------------------- |
| `target_region`          | `design_constraints`  | —             | Derived from the compliance answer                            | Bedrock resources deploy in `[value]`; model availability is checked for this region              |
| `compliance`             | `design_constraints`  | Q1.5          | Do you have any compliance or regulatory requirements?        | `[value]` gates Bedrock models, regions, and logging. `["unknown"]` requires a report caveat      |
| `ai_regime`              | `design_constraints`  | AQ1           | EU AI Act applicability and risk tier                         | `[value]` sets the EU AI Act obligations surfaced in the report and generated artifacts (high-risk: logging retention + human oversight + system card + conformity-assessment handoff; limited: user disclosure; minimal/none: none) |
| `data_retention_mode`    | `design_constraints`  | AQ2           | Provider data-retention mode (Zero Data Retention)           | `[value]` is the ZDR eligibility gate: `none` excludes Covered-Model targets (annotated past a trusted program) and sets each row's `retention_posture`; `unknown` asserts no ZDR and carries a report caveat |
| `ai_framework`           | `ai_constraints`      | Q1            | Which AI framework or orchestration layer are you using?      | `[value]` determines migration effort (gateway config vs SDK swap vs agent framework migration)   |
| `ai_monthly_spend`       | `ai_constraints`      | Q3            | Monthly AI spend with your current AI providers?              | `[value]` band sets token volume and model tier assumptions                                       |
| `ai_model_baseline`      | `ai_constraints`      | Q5            | Current model in use?                                         | `[value]` is the quality/latency baseline for Bedrock comparison                                  |
| `ai_vision`              | `ai_constraints`      | Q6            | What input types must the model accept?                       | `[value]` requires vision- or audio-capable Bedrock models when not text-only                     |
| `ai_token_volume`        | `ai_constraints`      | Q7            | Monthly AI usage volume                                       | `[value]` sets on-demand vs provisioned throughput and caching analysis                           |
| `mantle_requirements`    | `ai_constraints`      | Q10.5         | Mantle-only requirements (asynchronous inference, provider-run tools, Projects/Workspaces, single-Region processing) | `[value]` entries with a selector route that workload to `bedrock-mantle`; no entry keeps `bedrock-runtime` with an explicit assumption |
| `startup_program_status` | `startup_constraints` | Q11           | Have you applied for AWS Activate credits?                    | `[value]` picks Generate's one-line Activate credits note                                         |

---

`ai_priority`, `cross_cloud`, `ai_latency`, `ai_complexity` and `ai_critical_feature` are no longer written: Clarify's Q2, Q4, Q8, Q9 and Q10 were removed when Design began choosing models by rule. A file that still has them is valid, and no phase reads them. `ai_monthly_spend` is present only when spend was measured or the user stated it.

`ai_regime` (AQ1) has an **object** `value`: `{ "eu_ai_act_tier": "high_risk" | "limited" | "minimal" | "none", "applies": <boolean> }`. `applies` is `true` only when the EU AI Act is in scope (a high-risk or limited-risk tier, or a minimal-risk system the user says is deployed in the EU); it is `false` for `none` and for the default "not sure / N/A". Design, Estimate, Generate and the report read it from `design_constraints.ai_regime`; a `preferences.json` without the key is treated as `{eu_ai_act_tier: "none", applies: false}` and carries no EU AI Act obligations. An explicit "not sure / N/A" (AQ1 option 4) and an AQ1 skip/default both record `{eu_ai_act_tier: "none", applies: false}` — option 4 with `chosen_by: "user"`, a skip/default with `chosen_by: "default"`, `source: "default:AQ1"` — and both append the caveat "EU AI Act applicability was not confirmed by the user" to `metadata.report_caveats[]`, which the report surfaces under Assumptions.

`data_retention_mode` (AQ2) has a **string** `value` ∈ `"none" | "default" | "aws_review" | "unknown"` — the required Bedrock data-retention mode, the ZDR eligibility gate (`vendored/ai/ai-security-core.md` § Data-retention posture (ZDR)). Design, Generate and the report read it from `design_constraints.data_retention_mode`; a `preferences.json` without the key is treated as `"unknown"`. An explicit "not sure / N/A" (AQ2 option 4) and an AQ2 skip/default both record `"unknown"` — option 4 with `chosen_by: "user"`, a skip/default with `chosen_by: "default"`, `source: "default:AQ2"` — and both append the caveat "Provider data-retention mode was not confirmed by the user" to `metadata.report_caveats[]`. **Fail closed:** an absent or `"unknown"` mode never resolves to ZDR, so Design never marks a target `zdr_enforced` on an unread mode.

## Validation (Clarify Step 3 self-check)

Before marking Clarify complete:

1. Every written constraint has `value`, `chosen_by`, `prompt`, and `design_consequence`.
2. No empty strings for `prompt` or `design_consequence`.
3. `question_id` present when the constraint maps to a catalog question, except a host answer in combined mode, which has none.
4. `source` present on every constraint where `chosen_by` is `"extracted"` or `"default"`. Omit for `"user"` and `"derived"`, except a host answer in combined mode, which keeps `host:<host_skill>` whatever its `chosen_by`.
