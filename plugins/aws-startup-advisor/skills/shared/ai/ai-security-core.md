# AI Security Core — Bedrock security posture (canonical)

> Canonical, **source-cloud-agnostic** security posture for any workload whose AI
> calls move to Amazon Bedrock. Vendored into each consuming skill as
> `references/vendored/ai/ai-security-core.md` and kept byte-identical by
> `tools/sync-vendored.py`; **edit HERE, then run the sync.** Every AWS fact below
> was verified against the public Amazon Bedrock User Guide and AWS docs on
> 2026-12-10, except the Part 1 **Data-retention posture (ZDR)** facts, verified
> against the AWS Knowledge MCP server on 2026-12-15 (see § Sources).
>
> This file is about **security** (data protection, isolation, access control,
> abuse). It complements — does not duplicate — `ai-migration-guardrails.md`
> (operational: quotas, lifecycle, AgentCore availability) and
> `bedrock-endpoint-policy.md` (endpoint selection). When a compliance regime is
> present, it is driven by `compliance/compliance-core.md`'s CQ answers.

## Why this file exists

Before this file, "AI guardrails" in the plugin meant throughput and lifecycle, not
security. A migration could move prompts containing PII/PHI to Bedrock with no
content filtering, no PrivateLink, no invocation logging, and account-wide
`bedrock:InvokeModel` — fine for a demo, unacceptable for a regulated startup. This
file makes the Bedrock **security posture** a first-class, Terraform-able, priced
design output, mapped to the OWASP LLM Top 10.

---

## Part 1 — The posture (fires when the design includes a Bedrock workload)

Severity/trigger columns say when each control is **required** vs **recommended**.
"Regime" means `compliance/compliance-core.md` reports a real regime; "sensitive"
means its CQ1 `data_classification` is non-empty.

| # | Control | OWASP LLM | Trigger | AWS mechanism |
| - | ------- | --------- | ------- | ------------- |
| 1 | **Bedrock Guardrail** attached to every model call | LLM01/06/09 | Required when `sensitive` or regime; recommended always | A `aws_bedrock_guardrail` with the filters in Part 2; enforce via IAM (Part 4) |
| 2 | **Sensitive-information filter (PII/PHI)** — block or mask | LLM06 | Required when CQ1 ∋ pii/phi/cardholder | Guardrail `sensitive_information_policy_config` (managed PII types + custom regex) |
| 3 | **Prompt-attack filter** (jailbreak/injection/leakage) | LLM01 | Required when regime; recommended always | Guardrail content filter `PROMPT_ATTACK` (Standard tier) |
| 4 | **Contextual grounding/relevance** (RAG hallucination) | LLM09 | Recommended when a knowledge base/RAG is present | Guardrail `contextual_grounding_policy_config` |
| 5 | **Bedrock VPC interface endpoints (PrivateLink)** | LLM02 (egress) | Required when `network_isolation` ∈ {private_preferred, no_public} | `aws_vpc_endpoint` for `bedrock-runtime` (+ `bedrock`, `bedrock-agent-runtime` if used) |
| 6 | **Model invocation logging** to KMS-encrypted S3/CloudWatch | audit | Required when regime (retention per CQ3); recommended always | `aws_bedrock_model_invocation_logging_configuration` + KMS + retention |
| 7 | **Least-privilege IAM** on inference | LLM02/08 | Always | `bedrock:InvokeModel*` scoped to specific model ARNs + `bedrock:GuardrailIdentifier` condition (Part 4) |
| 8 | **CMK encryption** of guardrails, KB, agent memory, customization | — | Required when CQ2 = cmk/hsm | `kms_key_id` on the Bedrock resources; CMK from `compliance-core` row 6 |
| 9 | **Agent tool-scoping + human-in-the-loop** on write tools | LLM08 | When `agentic_profile.is_agentic` and write-capable tools | AgentCore Policy (Cedar) — see `ai-migration-guardrails.md` § AgentCore Policy |
| 10 | **Safety/jailbreak eval** before cutover | — | When regime or `sensitive` | Add a red-team/jailbreak set to the eval harness (Part 6) |
| 11 | **Per-principal token budget + request throttle** | LLM10 | Recommended always | An app-enforced per-principal (per API key / tenant) token budget and request rate limit, backed by the AWS Budgets budget and Cost Anomaly Detection monitor the AI migration already emits (`setup_bedrock.sh`) — caps denial-of-wallet and DoS from unbounded consumption |

**Endpoint tension (must surface).** Bedrock **Guardrails and model-invocation
logging are supported only on `bedrock-runtime`, not `bedrock-mantle`** (verified).
If a workload needs a Mantle-only capability (background inference, server-side
tools, web search — see `bedrock-endpoint-policy.md`) **and** is regulated or
handles sensitive data, flag the conflict in design: the security posture (rows
1–6) cannot be fully applied on the Mantle path. Prefer the `bedrock-runtime` path
whenever the required API is available there; document the residual risk when it is
not.

**Data governance statement (include in the report).** Amazon Bedrock does not use
your prompts or completions to train the base foundation models, and content is
encrypted in transit and at rest — a genuine differentiator for regulated buyers.
Still warn: prompts/responses may contain sensitive data that lands in invocation
logs, so logs must be KMS-encrypted and retention-bounded (row 6).

**Unbounded consumption (row 11, free).** OWASP LLM10 is wallet-drain and denial of
service: a leaked key, a runaway loop, or an abusive tenant can run up unbounded Bedrock
spend or exhaust a shared quota. There is no single Bedrock toggle for it, so treat it as a
security control, not only a cost one: cap tokens and request rate **per principal** (per API
key or tenant) in the application, and lean on the detective guardrail the AI migration
already emits — the AWS Budgets budget and the Cost Anomaly Detection monitor
`setup_bedrock.sh` creates on the Bedrock spend (Part 5 / the Bedrock cost budget). It costs
nothing beyond what is already generated, so recommend it on every workload; name it in the
report alongside the budget line.

### Data-retention posture (ZDR)

Bedrock data retention is the **provider-side data-handling contract** for a model call —
distinct from row 6, which keeps your **own** invocation logs. It is a **mode**, not an on/off
toggle; the mode plus the model's own policy decide whether a workload runs under **zero data
retention (ZDR)**. The **authoritative per-model list of what requires retention is the Bedrock
User Guide's `abuse-detection.html`** — read it when a workload's data classification makes
retention a gating concern; do not hard-code per-model lists here.

**The four modes** (`data-retention.html`):

| Mode | What it means |
| ---- | ------------- |
| `none` | **Zero data retention (ZDR).** No durable storage of inputs/outputs; nothing shared with the model provider (except where legally required, e.g. CSAM reporting). On the OpenAI-compatible Responses API, `store` defaults to false and `store=true` is rejected, and background mode is unavailable. A model that **requires** retention is blocked under `none` unless a trusted access program makes `none` available for it. |
| `default` | The model's own policy. AWS may retain classifier-flagged content for up to ~30 days for automated abuse detection, stored and processed **within the AWS boundary** and not shared with the provider. `store=false` on one request is **not** ZDR — it does not change the account/project mode. |
| `aws_review` | AWS retains content for automated or human review **within the AWS boundary**; the provider never receives it. **Required** by Covered Models whose provider mandates human review. |
| `provider_data_share` | Legacy. Despite the name, Bedrock does **not** share content with providers; use `aws_review` for new configurations. |

**Scope.** The mode is set at **account** or **project** level, **per Region**, and separately
**per endpoint** (`bedrock-runtime` vs `bedrock-mantle`). A Region with no mode configured
**inherits** the model default. Bedrock **Projects** isolate workloads that need different
retention postures (a project's mode applies only in its Region). A model that supports `none` is
ZDR-able regardless of provider.

**Covered Models.** A **Covered Model** requires retention and cannot run under `none` — its
provider mandates review inside the AWS boundary (up to 30-day retention); the provider never
receives the retained content under any mode, so there is **no per-version "provider sharing"
distinction**. The authoritative list is `abuse-detection.html`; as verified December 15, 2026 it is
**all OpenAI models** except the open-weight gpt-oss family (retention by default, `none`-capable
only after the OpenAI ZDR opt-in), **OpenAI GPT-6 Cyber** (retention required, ZDR never available),
and the Anthropic **Claude Fable 5 / 5.1 / 5.2** and **Claude Mythos** Covered Models (`aws_review`
plus human review). Claude models **before** Fable 5 and the gpt-oss models do **not** require
retention. Structured per-model `allowed_modes` live in `ai-model-lifecycle.md` § Data-retention
eligibility; this is why the design never _defaults_ to a Covered-Model target — it is unusable under
ZDR without a trusted-program exception.

**Trusted access programs (the exceptions)** make an otherwise-blocked configuration usable:

- **OpenAI ZDR** (preview) — makes `none` available for supported OpenAI models. Opt in **once at organization scope** from the management account; then set mode `none` in each Region the org uses. Supported models then run under the ZDR-enforcement SCP below with no exception.
- **OpenAI Private Safety Processing (PSP)** (preview) — a customer-managed S3 bucket with your own KMS key, automated review only, under the `default` mode. Because PSP uses `default`, a `none`-only SCP must carry an exception for the enrolled accounts.
- **Enterprise Frontier Safeguards (EFS) / Enterprise Data Controls (EDC)** — the trusted programs for the Anthropic Claude Covered Models (Fable, Mythos). EFS stores retained data in your own S3 bucket + KMS; EDC in Amazon-managed storage. Until they ship, eligible customers can use current **Claude Fable** models (e.g. Fable 5.2) with ZDR for internal use through at least **2027-06-30**.

Cross-Region inference moves the boundary: for a retention-requiring model under a cross-Region
(geo or global) inference profile, content is stored in the **destination** Region that processes
the request — flag it against a GDPR or data-residency requirement, the same concern as the design
phase's cross-region residency rule.

When no ZDR requirement is set (`data_retention_mode` is `default` / `aws_review` / `unknown`), this
subsection **discloses** the posture only: name each target's retention requirement — `aws_review`-required
for a Covered Model, otherwise model-specific and authoritative in `abuse-detection.html` (do not assume
ZDR/`none`; e.g. most OpenAI models reach `none` only via OpenAI ZDR enrollment) — in the design summary
and the Part 6 report so a buyer sees it before cutover.

**ZDR enforcement (when `data_retention_mode: none` is required).** When the customer requires ZDR
(compliance CQ6 / Clarify AQ2), retention becomes a hard requirement: Design excludes Covered Models
that no trusted program covers (`design-ai.md` Step 1), sets each row's `retention_posture`, and
Generate emits the org-wide control as a **reviewable artifact** — this skill never applies it.
Enforcement has three parts:

1. **Set the mode to `none`** in every Region the org uses — at account scope, and on each Bedrock
   **Project** (a create always sets a mode, defaulting to `inherit`, so set it explicitly). Do this
   **before** attaching the SCP, which does not change modes already set:

   ```bash
   aws bedrock put-account-data-retention --region <region> --mode none
   aws bedrock update-project --project-identifier <proj> --data-retention mode=none
   ```

2. **Attach the SCP** that denies any call setting a mode other than `none` on either endpoint
   (`bedrock` and `bedrock-mantle`). The `Null` conditions limit it to calls that set a mode, so
   project renames still work. SCPs do not affect the management account — use IAM policies there.
   Source: `openai-zdr.html` § Control access to ZDR (the current two-statement form; the AWS
   Security Blog's single-statement version is **stale** — it predates `aws_review`, omits the
   `bedrock-mantle` endpoint and the `CreateProject` / `UpdateProject` actions, and has no `Null`
   guard).

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       {
         "Sid": "RequireNoneOnBedrockRuntime",
         "Effect": "Deny",
         "Action": ["bedrock:PutAccountDataRetention", "bedrock:CreateProject", "bedrock:UpdateProject"],
         "Resource": "*",
         "Condition": {
           "StringNotEquals": { "bedrock:DataRetentionMode": "none" },
           "Null": { "bedrock:DataRetentionMode": "false" }
         }
       },
       {
         "Sid": "RequireNoneOnBedrockMantle",
         "Effect": "Deny",
         "Action": ["bedrock-mantle:PutAccountDataRetention", "bedrock-mantle:CreateProject", "bedrock-mantle:UpdateProject"],
         "Resource": "*",
         "Condition": {
           "StringNotEquals": { "bedrock-mantle:DataRetentionMode": "none" },
           "Null": { "bedrock-mantle:DataRetentionMode": "false" }
         }
       }
     ]
   }
   ```

3. **Trusted-program exceptions.** Under this SCP, models that require retention stay unavailable,
   including GPT-6 Cyber. OpenAI models that OpenAI ZDR supports work **without** an SCP change once
   the org opts in (ZDR makes `none` available for them). PSP and the Claude EFS/EDC programs use a
   retaining mode, so to use their models add an exception for the **enrolled accounts** only, and
   gate who may opt in or out with the `bedrock:TrustedAccessProgramOptIn` condition key. A row the
   design keeps on such an exception is `trusted_program_exception`, never `zdr_enforced`.

Surface each target's `retention_posture` (Design Step 4) in the Design Step 8 summary, the
Generate README, and the report's AI security posture appendix so a buyer sees the mode, any
exception, and any excluded model before cutover.

---

## Part 2 — Guardrail design, keyed to data classification

Build one guardrail per application (or per sensitivity tier) and attach it on every
`Invoke`/`Converse` call and via the `ApplyGuardrail` API for non-Bedrock paths.

- **Content filters** — enable Hate, Insults, Sexual, Violence, Misconduct, and
  **Prompt Attack** (jailbreak/injection/leakage; Standard tier). All six categories
  bill as **one** text unit per 1,000 characters.
- **Sensitive-information filter** — when CQ1 ∋ pii → enable managed PII entity types
  relevant to the data (NAME, EMAIL, ADDRESS, SSN, …); phi → add health identifiers;
  cardholder → CREDIT_DEBIT_CARD_NUMBER/CVV/EXPIRY. Action: **block** for regulated
  inputs, **mask/anonymize** for responses/summaries. Regex-based custom entities and
  **word filters are free**.
- **Denied topics** — when the app has an off-limits domain (e.g., "no investment
  advice" for a fintech assistant).
- **Contextual grounding** — enable when a knowledge base/RAG grounds responses;
  set grounding + relevance thresholds.

Record each enabled policy on the design artifact so Estimate can price it (Part 5)
and the report can list it.

---

## Part 3 — Terraform emission

The AI-designing skill (bedrock-migration-assessment, or any skill that generates
Bedrock resources) emits, into its AI migration artifacts, only the triggered rows:

1. `aws_bedrock_guardrail` with the Part 2 policies; `kms_key_id` when CQ2 ≠
   aws_managed. Output the guardrail id/version.
2. `aws_bedrock_model_invocation_logging_configuration` → S3 and/or CloudWatch Logs,
   with a KMS key and a lifecycle/retention matching CQ3. Note it is **account+Region
   scoped** and **runtime-only**.
3. `aws_vpc_endpoint` (interface) for `com.amazonaws.<region>.bedrock-runtime` (+
   `bedrock`, `bedrock-agent-runtime` when agents/KB are used) with a security group
   and private DNS, when network isolation is required.
4. IAM policy (Part 4) for the application role.

High-cost or latency-sensitive items (e.g., PrivateLink endpoints per AZ) carry an
inline cost-disclosure comment, same convention as `compliance.tf`.

---

## Part 4 — Least-privilege IAM (the enforcement that makes the guardrail real)

A guardrail only protects calls that actually pass it. Scope the application role and
**force the guardrail** with a paired `Allow` + explicit `Deny` on the same actions and
resources (the AWS-documented pattern for `bedrock:GuardrailIdentifier`):

```json
[
  {
    "Sid": "BedrockInvokeModelScoped",
    "Effect": "Allow",
    "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
    "Resource": ["arn:aws:bedrock:REGION::foundation-model/MODEL_ID", "arn:aws:bedrock:REGION:ACCOUNT:inference-profile/PROFILE_ID"],
    "Condition": { "ArnLike": { "bedrock:GuardrailIdentifier": "arn:aws:bedrock:REGION:ACCOUNT:guardrail/GUARDRAIL_ID*" } }
  },
  {
    "Sid": "BedrockInvokeModelDenyWithoutGuardrail",
    "Effect": "Deny",
    "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
    "Resource": ["arn:aws:bedrock:REGION::foundation-model/MODEL_ID", "arn:aws:bedrock:REGION:ACCOUNT:inference-profile/PROFILE_ID"],
    "Condition": { "ArnNotLike": { "bedrock:GuardrailIdentifier": "arn:aws:bedrock:REGION:ACCOUNT:guardrail/GUARDRAIL_ID*" } }
  }
]
```

- Scope `Resource` to the **specific** model/inference-profile ARNs the app uses —
  never `*`. The `Allow` and the `Deny` must list the **same** actions and resources.
- The explicit `Deny` is what makes the guardrail un-bypassable. The `Allow` alone only
  grants the guarded call; it does **not** stop a different `bedrock:InvokeModel` grant
  the role may hold (even `*`) from serving an unguarded call. The `Deny` with
  `ArnNotLike` refuses the same call whenever the pinned guardrail is absent, so no
  other permission can get around it — "no matter what other permissions the user might
  have" (`guardrails-permissions-id.html`).
- `bedrock:InvokeModel` and `bedrock:InvokeModelWithResponseStream` are the IAM actions
  that also authorize the Converse and ConverseStream operations, so this two-action pair
  covers all four runtime operations the condition applies to — there are no separate
  `bedrock:Converse*` IAM actions to list.
- The condition uses `ArnLike`/`ArnNotLike` with a trailing `*` on the version-less
  guardrail ARN, which matches **both** the DRAFT version `setup_bedrock.sh` creates and
  any numbered version you later publish (`guardrail/GUARDRAIL_ID:N`) — a `StringEquals`
  pin to the version-less ARN would enforce DRAFT only, denying a published version.
- The condition key is honoured only on those `bedrock:` inference operations. A
  `bedrock-mantle` (OpenAI-compatible Responses) route cannot be IAM-forced; apply the
  guardrail on that path with the `ApplyGuardrail` API in application code (see Part 1's
  endpoint-tension note).
- For regulated accounts, add an SCP denying `bedrock:InvokeModel*` without the
  guardrail condition org-wide (defense-in-depth).
- Separate the logging-config admin permission (`bedrock:PutModelInvocationLoggingConfiguration`)
  from the inference role.

---

## Part 5 — Pricing (cost it out)

Price from the structured rows in `bedrock-pricing.json` → `service_rates` (the per-profile
source of truth; `bedrock-pricing-cache.md`'s Guardrails and Knowledge Base tables are the
human-readable mirror) **in a skill that prices the AI-posture** — the AI-capable migration skills
(azure-to-aws, gcp-to-aws, bedrock-migration-assessment). agent-advisor vendors this file for its
agent-runtime posture design but does **not** price it here — its POC phase records the posture
with no dollar figures (it points to the recommendation doc instead). render-to-aws does not vendor
this file and **defers the AI-posture estimate to bedrock-migration-assessment** rather than pricing
it locally. Dimensions:

- **Guardrails** — `service_rates.guardrails`: per **1,000 text units** (1 unit = 1,000
  characters), billed **per policy type** and **multiplicative across policy types** (content
  filters count as one regardless of categories enabled; **word filters and regex PII are
  free**). Managed rates: content filters $0.15, denied topics $0.15, sensitive-info
  (managed PII) $0.10, contextual grounding $0.10 per 1k text units. **Anchor:** PII
  redaction on responses for ~2M requests/mo (~1 unit each) ≈ **$200/mo** one
  direction, ≈ $400/mo both — use this to sanity-check. Guardrails are priced only in the AI
  estimate, which bedrock-migration-assessment owns (the infra skills hand it their AI track),
  and `estimation-ai.json` has no `usage_assumptions` field — so **state the request volume and
  average text length in the estimate summary**, never a hidden number. Do not prescribe a
  `usage_assumptions[]` entry: no estimate emits a `guardrails` breakdown line for one to attach to.
- **Knowledge Base vector store (RAG)** — when the design has a knowledge base on the default
  **OpenSearch Serverless** store, add `service_rates.knowledge_base_opensearch_serverless`: the
  managed collection's **2-OCU minimum (per AWS's Bedrock cost guidance) at $0.24/OCU-hour ≈ $350.40/mo floor** (730 h),
  charged independent of query volume. This is the single biggest surprise cost for a RAG posture
  — show it as its own flat monthly line. A collection configured with a **0 minimum OCU**
  (scale-to-zero) has no idle floor. An alternative vector store (Aurora `pgvector`, Pinecone,
  Redis) is priced on its own line and is often cheaper at low volume.
- **VPC interface endpoints** — $0.01/AZ-hour (~$7.30/mo/AZ) + $0.01/GB processed, per
  endpoint. Bedrock-runtime endpoint across 2 AZs ≈ $15/mo + data.
- **Invocation logging** — CloudWatch Logs ingestion/storage and/or S3 storage at the
  standard cache rates; typically single-digit $/mo at startup volume, more if
  logging full request/response bodies.
- **CMK** — $1/key-mo + requests (from the infra cache).

Add these to the AI estimate's security line and show them in the report, labeled
"Est." Guardrails are the item most likely to surprise at scale — always show the
volume assumption.

---

## Part 6 — Report + runbook + eval

**Report** — an "AI Security Posture" subsection: guardrail policies enabled, PII
handling (block/mask), network path (PrivateLink or public + why), logging + KMS +
retention, IAM least-privilege, the data-governance statement, and the **data-retention
posture** (each target's retention mode — `aws_review`-required for a Covered Model, otherwise
model-specific per `abuse-detection.html` and not assumed ZDR/`none` — and any
trusted-program exception, per § Data-retention posture (ZDR)). The report's AI security
posture appendix renders this posture — the mode, each target's posture, and the rollup —
whether or not a compliance regime is set; the Design Step 8 summary and the Generate README
carry the full detail. Include the endpoint-tension note when a Mantle-only need exists.

**Runbook** — ordered steps: create the KMS key → create the guardrail → enable
invocation logging → create VPC endpoints → attach the IAM policy with the guardrail
condition → verify a test prompt is filtered (`GUARDRAIL_INTERVENED`) and a PII
prompt is masked/blocked → run the safety eval.

**Safety eval** — extend the existing quality eval harness with a jailbreak/prompt-
injection and a PII-leakage probe set; a cutover is not "passing" on quality alone
when a regime or sensitive data is in scope.

---

## Part 7 — AI-regime obligations (EU AI Act)

Fires when the design includes a Bedrock workload **and** `design_constraints.ai_regime`
(`clarify-ai-only.md` AQ1) reports `applies: true`. The wrapper's `value` is
`{ eu_ai_act_tier, applies }`. When `applies` is `false` (no EU scope, or the user was
unsure), this Part adds nothing. When it applies, the obligations below layer on top of
Parts 1–6 by `eu_ai_act_tier`. They are a **regulatory posture**, mapped to the NIST AI
RMF functions (Govern, Map, Measure, Manage) and the ISO/IEC 42001 management-system clauses
in Part 8, and are not legal advice: the provider stays responsible for its own classification
and conformity assessment.

### High-risk (`eu_ai_act_tier: "high_risk"`)

- **Logging retention (extends Part 1 row 6).** Set the model-invocation-logging retention
  to the AI Act record-keeping window: keep the automatically generated logs for **at least
  six months** (EU AI Act Art. 19), longer where sectoral law requires, and never shorter
  than the CQ3 compliance retention. The log destination stays KMS-encrypted with restricted
  IAM, as row 6 requires (Guardrail masking does not redact the logged content).
- **Data residency / cross-region inference (Map / Manage; supports Art. 19 record-keeping).**
  Bedrock cross-region inference can route a request to another AWS Region. When the design selects
  an **out-of-boundary cross-region inference profile** (`global.`, `us.`, or another geography's
  profile under an EU / high-risk or data-sovereignty regime), pin an in-Region model id or an
  in-boundary geo inference profile (`eu.` under an EU regime), or disable cross-region inference,
  so processing stays in one Region. Design's residency gate (`design-ai.md` Step 1) records this
  in `regional_warnings[]` when it occurs; the obligation here is to apply the in-Region mitigation
  before go-live. (This is the posture statement of the design-time residency check; the gate still
  fires only when an out-of-boundary profile is actually chosen.)
- **Human oversight (Govern / Manage; Art. 14).** Add a report note that a human-oversight
  measure — a reviewer who can interpret the output, override it, and halt the system — must
  be documented and operational before the high-risk use goes live. Bedrock does not provide
  this; it is an application control.
- **Risk-management system (Govern; Art. 9).** Add a report note that a continuous
  risk-management system (identify, evaluate, mitigate, monitor over the lifecycle) must be
  maintained, and point at the safety eval (Part 6) and invocation logging (row 6) as its
  evidence base.
- **System card (Map / Measure).** GENERATE `ai-system-card.md` as a migration artifact (see
  § What a consuming skill supplies). It records the intended purpose, the data the system
  processes, known limitations and residual risks, the human-oversight measure, and the model
  and guardrail configuration (model ids, the guardrail policy set, invocation logging and KMS).
  It is the seed of the Art. 11 / Annex IV technical documentation, not a substitute for it.
- **Conformity-assessment handoff.** The EU AI Act conformity assessment (Art. 43) and the
  technical documentation it requires are outside this assessment. The applicable **procedure
  depends on the use**: most high-risk uses (Annex III points 2–8) follow **internal control**
  (Annex VI), which does **not** involve a notified body, while **biometrics** (Annex III
  point 1) may require one (Art. 43(1)). Add a specialist handoff, modeled on the
  deferred-service pattern: tell the user to **check which procedure applies** and to **engage
  their AWS account team and/or an EU AI Act conformity-assessment partner (a notified body only
  where the biometric procedure applies)**. Do not imply this skill performs the assessment or
  that it is self-serve.

### Limited-risk (`eu_ai_act_tier: "limited"`)

- **AI-interaction notice (Art. 50(1)).** Where end users interact directly with the system,
  they must be told they are dealing with an AI system unless it is obvious from the context.
  Surface this in the report and emit it as a client-code TODO — it is distinct from, and
  additional to, the AI-generated-content disclosure below.
- **Transparency / AI-content disclosure (Art. 50(2)/(4)).** Surface a user-facing disclosure
  requirement — end users must be told the content is AI-generated — in the report, and emit it
  as a client-code TODO in the migration README. Where the target model supports **output
  marking** (a machine-readable watermark or provenance metadata), recommend enabling it; where
  it does not, the disclosure stays a UI/UX obligation on the application.

### Minimal-risk (`eu_ai_act_tier: "minimal"`)

- No extra obligations. Note in the report that the classification was minimal-risk and that
  **re-classifying is the user's duty if the use changes** — a new regulated decision,
  biometric use, or EU market placement can move the system into a higher tier.

## Part 8 — Framework mapping (NIST AI RMF + ISO/IEC 42001)

This Part maps the posture controls (Parts 1–7) to the **NIST AI Risk Management Framework 1.0**
functions and the **ISO/IEC 42001:2023** AI-management-system clauses — the same authoring-level
crosswalk `compliance/compliance-core.md` draws from a regime to its AWS controls. It is governance
**guidance** for the report and the migration README, not a new emitted Terraform resource and
not a certification. A control still fires only on its own Part 1 / Part 7 trigger; this mapping adds
no obligation on its own. When no regime or AI-regime applies, Part 1's optional-hardening framing
is unchanged and this crosswalk is descriptive only.

The two frameworks, briefly:

- **NIST AI RMF** — **Govern** (risk culture, accountability, policy), **Map** (establish the context
  and categorize the system, its use, and its jurisdiction), **Measure** (analyze, benchmark, and
  monitor risk with metrics, evals, and logs), **Manage** (treat, prioritize, and respond to the
  mapped and measured risk).
- **ISO/IEC 42001** — an AI management system: **Clause 6.1** (risk and AI-impact assessment),
  **Clause 8** (operational controls), **Clause 9.1** (monitoring and measurement), and Annex A
  controls **A.5** (AI system impact assessment), **A.6.2** (AI system life cycle), **A.7** (data for
  AI), **A.8** (information for interested parties), **A.9** (responsible use of AI systems).

| Posture control | Source | NIST AI RMF | ISO/IEC 42001 |
| --------------- | ------ | ----------- | ------------- |
| Guardrail content + prompt-attack filters | Part 1 rows 1, 3 | Manage, Measure | A.6.2, 8 |
| Sensitive-information (PII/PHI/cardholder) filter | Part 1 row 2 | Manage, Map | A.7, 8 |
| Contextual grounding / relevance | Part 1 row 4 | Measure | A.6.2 |
| Network isolation (Bedrock VPC endpoints) | Part 1 row 5 | Manage | A.6.2, 8 |
| Model-invocation logging + KMS | Part 1 row 6 | Measure, Govern | 9.1, A.6.2 (event logging) |
| Least-privilege IAM / `GuardrailIdentifier` | Part 1 row 7 / Part 4 | Govern, Manage | 8 |
| CMK encryption of guardrails, KB, agent memory, customization | Part 1 row 8 | Manage | 8, A.7 |
| Agent tool-scoping + human-in-the-loop | Part 1 row 9 | Manage, Govern | A.9 |
| Safety / jailbreak eval | Part 1 row 10 / Part 6 | Measure | 9.1, A.6.2 (verification & validation) |
| Per-principal token budget + throttle (OWASP LLM10) | Part 1 row 11 | Manage | 8 |
| Risk-management system (Art. 9) | Part 7 high-risk | Govern, Map, Measure, Manage | 6.1, A.5 |
| Human oversight (Art. 14) | Part 7 high-risk | Govern, Manage | A.9, 8 |
| System card / technical documentation (Art. 11) | Part 7 high-risk | Map, Measure | A.6.2 (system documentation), A.8 |
| Cross-region-inference residency control | Part 7 high-risk + design residency gate | Map, Manage | A.7 (data provenance & location), 8 |
| AI-interaction + AI-content disclosure (Art. 50) | Part 7 limited | Govern, Map | A.8 |
| Conformity-assessment handoff (Art. 43) | Part 7 high-risk | Govern | Clauses 4–5, external audit |

**Surface it** where the controls are enumerated for the reader: the report's AI-security-posture
section and the migration README's hardening section, each rendered control named with the NIST
function and the ISO clause it serves. (The AI-regulatory-posture section and the high-risk system
card carry the EU AI Act obligations of Part 7, not this per-control crosswalk.) It is a mapping,
not an attestation: an ISO/IEC 42001 certification and a NIST AI RMF profile are organizational
programs outside this assessment.

## What a consuming skill supplies

1. **Trigger** — invoke Part 1 when the design includes a Bedrock workload; read the
   `compliance-core` CQ answers (data classification, key management, network
   isolation, retention) to set the required controls.
2. **Design/Generate** — emit Parts 3–4 from the AI generate step; for `gcp-to-aws`
   and other skills that delegate AI to bedrock-migration-assessment, that skill owns
   emission and this file is vendored there.
3. **Estimate** — price Part 5 into the AI estimate.
4. **Report** — add the Part 6 section, and the Part 7 AI-regulatory-posture section when
   `ai_regime` applies.
5. **AI regime (Part 7)** — read `design_constraints.ai_regime`; when it applies, add the
   tier's obligations to the report and, for high-risk, generate the `ai-system-card.md`
   migration artifact. Row 11 (per-principal token budget) is recommended on every workload,
   free, tied to the Bedrock budget the migration already emits. For high-risk, the cross-region
   residency obligation restates the design-time residency gate (`design-ai.md` Step 1) as posture.
6. **Framework mapping (Part 8)** — when a regime or AI-regime applies, name in the report's
   AI-security-posture section and the migration README the NIST AI RMF function(s) and the
   ISO/IEC 42001 clause(s) each rendered control maps to, per the Part 8 crosswalk. It is guidance,
   not a new resource or an attestation.

Identical for every skill that moves AI to Bedrock, regardless of source cloud.

## Sources (verified 2026-12-10)

All under `https://docs.aws.amazon.com/bedrock/latest/userguide/` or `aws.amazon.com`:

- Guardrail components (content/prompt-attack/denied-topics/word/sensitive-info/
  contextual-grounding) — `guardrails-components.html`
- Guardrail pricing (per-1k-text-unit, multiplicative, word/regex free) — AWS blogs
  "Optimizing costs of generative AI applications" and "Best practices for applying
  Amazon Bedrock Guardrails to code generation workflows"
- Model invocation logging (S3/CloudWatch, KMS, **runtime-only, not mantle**) —
  `model-invocation-logging.html`
- Security Hub CSPM **AI Security Best Practices** standard — `securityhub/latest/userguide/standards-reference.html`
- GuardDuty **AI Protection** plan — `guardduty/pricing/`
- Endpoint capability matrix (Guardrails/logging runtime-only) — `bedrock-endpoint-policy.md` § Public comparison
- OWASP Top 10 for LLM Applications 2025, **LLM10 Unbounded Consumption** (row 11) — `https://genai.owasp.org/llm-top-10/`

## Sources — Data-retention / ZDR (Part 1 § Data-retention posture, verified 2026-12-15)

Verified against the AWS Knowledge MCP server on 2026-12-15. The `*.html` pages are under
`https://docs.aws.amazon.com/bedrock/latest/userguide/`:

- Data-retention modes (`none` / `default` / `aws_review` / `provider_data_share`), account/project/Region/endpoint scope, the `inherit` default, and the "Enforcing retention policy with IAM" SCPs — `data-retention.html`
- **Authoritative per-model list of what requires retention** (Covered Models: all OpenAI models except gpt-oss; GPT-6 Cyber requires retention with ZDR never available; Claude Fable 5 / 5.1 / 5.2 and Claude Mythos require `aws_review`; Claude models before Fable 5 and the gpt-oss models do not) — `abuse-detection.html`
- **The ZDR-enforcement SCP** (the current two-statement, `Null`-guarded form covering `bedrock` and `bedrock-mantle`) and org-scope opt-in + per-Region `none` — `openai-zdr.html` § Control access to ZDR
- OpenAI Private Safety Processing (customer-managed S3 + KMS, `default` mode; needs an SCP exception under a `none`-only policy) — `openai-private-safety-processing.html`
- Enterprise Frontier Safeguards (EFS) / Enterprise Data Controls (EDC) for the Anthropic Claude Covered Models, and the `bedrock:TrustedAccessProgramOptIn` condition key — `anthropic-efs-enterprise-data-controls.html`
- Claude Mythos 5 / 5.2 model cards (same underlying model as Fable; Cyber / Life Sciences Verification programs) — `model-card-anthropic-claude-mythos-5.html`, `model-card-anthropic-claude-mythos-5-2.html`
- **Stale (do not cite for the SCP):** AWS Security Blog "enforce-zero-data-retention-on-amazon-bedrock-with-bedrock-projects-and-service-control-policies" — its single-statement policy predates `aws_review`, omits `bedrock-mantle`, `CreateProject` / `UpdateProject`, and the `Null` guard; superseded by `openai-zdr.html` / `data-retention.html`
- Claude Fable 5.1 / 5.2 launch blogs; Amazon Bedrock model data-use re:Post

## Sources — EU AI Act and AI governance (Part 7, verified 2026-12-12)

- **EU AI Act** — Regulation (EU) 2024/1689: Art. 9 (risk-management system), Art. 11 +
  Annex IV (technical documentation), Art. 12 and Art. 19 (record-keeping / automatically
  generated logs and their retention), Art. 14 (human oversight), Art. 43 + Annex VI
  (conformity assessment — internal control, no notified body for Annex III points 2–8),
  Art. 50(1) (AI-interaction notice) and Art. 50(2)/(4) (AI-generated-content disclosure) —
  `https://eur-lex.europa.eu/eli/reg/2024/1689/oj`
- **NIST AI Risk Management Framework 1.0** (Govern / Map / Measure / Manage) —
  `https://www.nist.gov/itl/ai-risk-management-framework`
- **ISO/IEC 42001:2023** AI management system — `https://www.iso.org/standard/81230.html`
