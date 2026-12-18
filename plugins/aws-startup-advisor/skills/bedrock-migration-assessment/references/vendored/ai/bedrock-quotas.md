# Bedrock Quota Awareness — Migration Decision Logic

> Canonical Bedrock TPM/RPM quota-risk logic. Source-cloud agnostic: quotas are
> an AWS-account property, assessed from token volume and target model alone.
> Vendored into each consuming skill as
> `references/vendored/ai/bedrock-quotas.md` and kept byte-identical by
> `shared:check`; edit HERE, then run `shared:sync`.

For raw quota documentation, use the AWS MCP Server's `aws___search_documentation` / `aws___read_documentation` tools or see: [Quotas for Amazon Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/quotas.html) | [How tokens are counted](https://docs.aws.amazon.com/bedrock/latest/userguide/quotas-token-burndown.html)

---

## Why This Matters for Migrations

OpenAI and Gemini APIs have high default rate limits for paying customers (OpenAI Tier 4/5: 2M+ TPM). Bedrock default quotas start lower and scale with account history. The quota risk assessment below works **without an AWS account** — it uses the user's current token volume and selected model to flag whether a quota increase will be needed, so teams can plan the request into their migration timeline.

---

## Output-Token Burndown Depends on the Model and Endpoint

Resolve the selected model and endpoint before applying a multiplier. These rates are from [How tokens are counted](https://docs.aws.amazon.com/bedrock/latest/userguide/quotas-token-burndown.html), read 2026-12-06. They apply only on `bedrock-runtime`. `bedrock-mantle` has separate input and output quotas, so burndown does not apply there and the two pools are not added into one TPM number.

On `bedrock-runtime`, one output token consumes:

- **15** quota tokens for Claude 4.8
- **10** for Claude Opus 5.5, Claude Sonnet 5, Claude Opus 5, Claude Fable 5.1, Claude Fable 5.2, and for GPT-5.6 Sol, GPT-5.6 Terra, and GPT-5.6 Luna
- **10** for GPT-6 Astra. This is runtime-specific; do not apply it to mantle or infer Astra mantle quotas from GPT-5.6. Source: [Astra model card, verified 2026-09-16](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-astra.html)
- **10** for GPT-6.1 Terra on runtime. Mantle has separate input/output quotas. Source: [Terra model card, verified 2026-11-03](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-1-terra.html)
- **10** for GPT-6.3 Astra on runtime. Mantle has separate input/output quotas. Source: [GPT-6.3 Astra model card, verified 2026-12-18](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-3-astra.html)
- **2.5** for Claude Mythos 5, Claude Mythos 5.1, and Claude Mythos 5.2
- **5** for Claude Fable 5 and for other Anthropic Claude models at version 4.7 and below. A Claude model newer than 4.8 that is not listed here has no published rate: read its model card and do not assume one
- **1** for every other model unless its model card says otherwise. Nova, Llama, DeepSeek, and Mistral are 1×

Scripts read these rates from `bedrock-quota-burndown.json`, beside this file. Change both together.

GPT-5.6 Terra at 1,000 input tokens per minute and 25,000 output tokens per minute is `1000 + 25000 × 10 = 251,000` weighted TPM, not 26,000.

**Effective TPM by workload type** (at 200K TPM quota on a 5× Claude model):

| Workload Type      | Input:Output Ratio | Effective TPM | vs OpenAI 2M TPM           |
| ------------------ | ------------------ | ------------- | -------------------------- |
| RAG / long context | 80:20              | ~111K         | Need 18× increase to match |
| Balanced chat      | 60:40              | ~77K          | Need 26× increase to match |
| Code generation    | 20:80              | ~48K          | Need 42× increase to match |

Formula: `Effective TPM = TPM_quota / (input_ratio + output_ratio × 5)`

For Astra runtime, replace 5 with 10. A 60:40 workload with a hypothetical 200K TPM quota supports
about 43.5K actual tokens/minute: `200K / (0.6 + 0.4 × 10)`. Check the account's actual quota.

Nova, Llama, DeepSeek, and Mistral models have **1× burndown** (no multiplier). Output-heavy workloads that hit Claude quota limits may benefit from routing to these models for applicable tasks.

---

## Quota Risk Assessment

Apply during Design phase after model selection. Uses `ai_token_volume` from `preferences.json` and the selected model family.

| `ai_token_volume`         | Model Family                           | `quota_risk` | Surface to User                                                                 |
| ------------------------- | -------------------------------------- | ------------ | ------------------------------------------------------------------------------- |
| `"high"` or `"very_high"` | Any                                    | `"high"`     | "Request Bedrock quota increase before migration (allow 1–5 business days)"     |
| `"medium"`                | Claude on bedrock-runtime              | `"medium"`   | "Monitor TPM usage during parallel run; quota increase may be needed at peak"   |
| `"medium"`                | Astra runtime (10× output burndown)    | `"medium"`   | "Calculate weighted peak TPM and verify the selected CRIS quota before cutover" |
| `"medium"`                | Verified 1× models (e.g. Nova / Llama) | `"low"`      | No action                                                                       |
| `"medium"`                | Unverified model/endpoint quota        | `"medium"`   | "Verify quota dimensions before estimating throughput"                          |
| `"low"`                   | Any                                    | `"low"`      | No action                                                                       |

Include `quota_risk` in `aws-design-ai.json` → `ai_architecture`.

**Observed on-demand peak.** The monthly table is the rule when no usage profile has usable peaks. After that table, read the on-demand peak from whichever profile actually has it: `openai-usage-profile.json`, `anthropic-usage-profile.json`, `openrouter-usage-profile.json`, `azure-openai-metrics-profile.json`, or `gcp-publisher-metrics-profile.json`. A usable peak is `peak.peak_input_tokens_per_minute` or `peak.peak_output_tokens_per_minute` on a row whose `batch` is not true and whose `service_tier` is not `batch` and not `unknown`. Apply the model and endpoint rates above before comparing with 200,000 TPM. On `bedrock-runtime`, weighted peak TPM = peak input + (peak output × that model's output burndown). On `bedrock-mantle`, compare the input peak with the input quota and the output peak with the output quota separately. Do not use the 200,000 combined threshold for a mantle target. If the runtime weighted peak is above 200,000, set `quota_risk` to `"high"` even when `ai_token_volume` is `"low"` or `"medium"`. If it is above 50,000 and the monthly table said `"low"`, set `"medium"`. A low monthly volume with a large measured on-demand burst therefore does not keep `"low"`. Batch and spillover rows are excluded. Profiles with no usable peak fields keep the monthly table. Record `quota_risk_basis` as `"observed_on_demand_peak"` when the peak raised the monthly result, otherwise `"monthly_volume"`. Generate reads the value Design wrote. Do not leave the earlier monthly decision in place after this comparison. These thresholds are instruction thresholds from this file's example, not a live account quota.

---

## `max_tokens` Reservation Trap

Bedrock deducts `max_tokens` from TPM quota **at request start**, before any tokens are generated. Unused quota is returned after response completes.

If code sets `max_tokens: 4096` (common OpenAI default) but typical responses are 200 tokens, each request reserves 20× more quota than needed — dramatically reducing concurrency.

**Migration action:** Set `max_tokens` to ~1.5× expected output length. This is a code change that should be flagged in the migration guide when `quota_risk` is `"medium"` or `"high"`.

---

## Cross-Region Inference as Quota Mitigation

Cross-region inference (CRIS) profiles have **separate, higher quotas** because traffic distributes across multiple regions. For production migrations with `quota_risk` = `"high"`:

- Recommend CRIS as the default deployment mode
- No code changes required (use the CRIS inference profile ID instead of the regional model ID)
- Trade-off: slightly higher latency variance, ~10% price premium in some regions

---

## Pre-Migration Quota Checklist

Surface these items in the production readiness checklist (generate phase) when `quota_risk` ≥ `"medium"`:

- [ ] Quota risk assessed (this can be done before having an AWS account — it's based on token volume and model selection)
- [ ] AWS account created and Bedrock model access enabled in target region
- [ ] Current TPM quota checked via Service Quotas console for target model + region
- [ ] Quota increase requested if peak TPM exceeds default (allow 1–5 business days)
- [ ] `max_tokens` set to ~1.5× expected output (not model maximum)
- [ ] Cross-region inference profile evaluated for high-volume workloads
- [ ] Retry configuration uses adaptive mode (`botocore.config.Config(retries={"mode": "adaptive"})`)
- [ ] CloudWatch alarm configured on `ThrottlingException` metric > 0

---

## How to Request a Quota Increase

Include this guidance in migration artifacts when `quota_risk` ≥ `"medium"`. Users may not have an AWS account yet when the plugin assesses risk — these instructions tell them what to do once they do.

**Where:** AWS Console → Service Quotas → Amazon Bedrock → search for the model name (e.g., "Claude Sonnet 4" or "tokens per minute")

**What to request:**

- Find the quota named like: `Tokens per minute for [Model Name]` or `Cross-region model inference tokens per minute for [Model Name]`
- Click "Request increase at account level"
- Enter desired value based on the effective TPM calculation above

**How to calculate the target value:**

```
Target TPM = peak_input_tokens_per_minute + peak_output_tokens_per_minute × output_burndown_multiplier
```

Use the output burndown for the selected runtime model from the section above: 15, 10, 5, 2.5, or 1. The multiplier applies to output tokens, not the total source TPM. For separate mantle input/output quotas, size each quota independently.
If the user doesn't know their peak TPM, estimate total volume below and split it using the measured
input:output ratio:

```
Estimated peak TPM = (daily_tokens / active_hours / 60) × 3  (3× for peak headroom)
```

**Timeline:** Allow 1–5 business days for approval. Request increases during the setup/provisioning stage of migration, not during cutover.

**Alternative — cross-region inference:** If the increase isn't approved in time or the requested value is very high, cross-region inference profiles provide higher aggregate capacity without a quota increase request (traffic distributes across regions automatically).

---

## Integration Points

| Phase    | File                       | What to do                                                                                                    |
| -------- | -------------------------- | ------------------------------------------------------------------------------------------------------------- |
| Design   | `design-ai.md`             | Compute `quota_risk` per table above; include in `aws-design-ai.json`                                         |
| Estimate | `estimate-ai.md`           | If `quota_risk` = `"high"`, add to `complexity_factors[]`: "Bedrock quota increase required before migration" |
| Generate | `generate-artifacts-ai.md` | Add quota check step to `setup_bedrock.sh`; include checklist items above in production readiness             |
| Generate | `generate-ai.md`           | If `quota_risk` ≥ `"medium"`, add "Request quota increase" to Week 1 activities                               |
