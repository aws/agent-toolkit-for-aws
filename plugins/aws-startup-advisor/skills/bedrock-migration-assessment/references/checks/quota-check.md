# Quota check

Compares the measured peak traffic of each Bedrock model in the design with the Amazon Bedrock quotas of the user's AWS account, and drafts the increase request when a quota is too low. It runs on its own: it needs no other phase of this skill to have run in this session, only the inputs below.

It reads one quota listing and makes no other AWS call. It calls no model, costs nothing, and changes nothing in the account. It never submits an increase request.

## When to offer it

- After Design, when a usage profile exists (`openai-usage-profile.json`, `anthropic-usage-profile.json` or `openrouter-usage-profile.json`).
- When the user asks whether their Bedrock limits are enough, or asks for higher limits (tokens per minute or requests per minute).

An account that was just approved for model access has the default quotas for that access level. Approval does not raise them.

## Inputs

1. **Target models.** `$MIGRATION_DIR/aws-design-ai.json`. Without a design, pass each source model and the Bedrock model ID it moves to with `--map`, and use any directory that holds the usage profiles as the run directory.
2. **Measured peaks.** The usage profiles in the run directory. Only rows with a per-minute on-demand peak count. Batch rows are left out.
3. **The account's quotas.** Ask the user before running this read-only command, in the Region the design uses:

   ```bash
   aws service-quotas list-service-quotas --service-code bedrock --region <Region> --output json > "$MIGRATION_DIR/bedrock-quotas.json"
   ```

   It needs the `servicequotas:ListServiceQuotas` permission. When the command fails or the user declines, run the check without `--quotas`: it then reports the measured need and says the account's quota is unknown. Never treat a quota that was not read as enough.

## Run

```bash
python3 <SKILL_BASE>/scripts/quota-check.py $MIGRATION_DIR --quotas $MIGRATION_DIR/bedrock-quotas.json --region <Region> --out $MIGRATION_DIR/quota-check.json
```

Without a design:

```bash
python3 <SKILL_BASE>/scripts/quota-check.py <directory with the usage profiles> --map gpt-4o=us.openai.gpt-5.6-terra --quotas <quota file>
```

Prefix a target with `mantle:` when the workload uses the `bedrock-mantle` endpoint. `--headroom` sets the multiplier on the measured peak (default 1.5). `--region` is the Region the design uses; without it the check takes the target Region from the run's `preferences.json`. The result records it as `design_region`, next to `quota_region`, the Region the quota file was read in.

On a non-zero exit, quote `detail` and stop. Do not work the numbers out yourself.

## What it reports

One entry per target model and quota scope (in-Region on-demand, cross-Region inference profile, Global cross-Region inference profile, or `bedrock-mantle`), with a `status`:

| `status` | Meaning | What to tell the user |
| --- | --- | --- |
| `enough` | The quota covers the measured peak with headroom. | The peak, the quota, and the quota's name. |
| `increase_needed` | A quota is below the measured peak with headroom. | Each line's `request` text. `request_via` says where it goes: `service_quotas` for a `bedrock-runtime` quota, `aws_support_limit_increase_form` for `bedrock-mantle`. A line that says the quota is not adjustable names the alternatives instead. |
| `quota_region_mismatch` | The quota file was read in another Region than the design uses. Bedrock quotas are per Region. | Both Regions and the measured need, and ask for the listing from the design's Region. Do not say the quota is enough. |
| `partly_measured` | The measured source models fit, but another source model that moves to the same target has no measured peak. | Which source models were not measured. Do not say the quota is enough. |
| `quota_not_found` | No quota name matches this model and scope exactly. | That the quota must be looked up by hand, with `near_misses` as a starting point. Do not say the quota is enough. |
| `burndown_unknown` | The model's output-token rate is not published in the vendored table, and the answer differs between the lowest and the highest rate. | Both lines, and that the model card gives the rate. |
| `quota_not_read` | No quota file was supplied. | The measured need on each line (`peak` and `with_headroom`), and that the account's quota is unknown. |
| `no_peak_measured` | No usage profile has a per-minute peak for the source models. | That the check could not run for this model, and why. |

The top-level `status` is the most serious one among the targets.

## How the need is worked out

- On `bedrock-runtime`, one tokens-per-minute quota counts input and output together: input tokens per minute plus output tokens per minute times the model's output-token rate, from `references/vendored/ai/bedrock-quota-burndown.json`. `output_burndown_basis` says whether the rate is listed for the model, is the default for a model the table does not list, or is unknown.
- On `bedrock-mantle`, input and output have separate quotas, each compared on its own, and no rate applies.
- Requests per minute are compared when both the peak and the quota exist.
- The peaks of several source models that move to one target are added together.
- A model that a direct provider profile and the OpenRouter profile both measured is counted once only when the OpenRouter row's `cost_provenance` is `byok_passthrough` and the direct profile has a peak for it: that row is all BYOK traffic, which the direct profile has too, so it is left out and `overlap_excluded` names the row and its provenance. A row that is `mixed`, `uncertain` or `unknown` can carry credit-funded traffic the direct profile never saw, so its peak is added to the direct peak and `overlap_counted` names the row and its provenance. Tell the user that this can overstate the need by the row's BYOK share.

Say these limits with the result: a peak taken from hourly data is an average over the hour, so the busiest minute can be higher; added peaks can overstate the need; a measured input peak can include cached input, which Bedrock does not count against the quota; and Bedrock reserves `max_tokens` against the quota when a request starts, so a large `max_tokens` lowers real throughput below what these numbers suggest.

## After the check

- `increase_needed` on `bedrock-runtime` (`request_via: service_quotas`): the user submits the request in the Service Quotas console, or with `aws service-quotas request-service-quota-increase --service-code bedrock --region <Region> --quota-code <quota_code> --desired-value <with_headroom>`. Use the Region the quotas were read in (`quota_region`): quotas are per Region, and without `--region` the command goes to the user's default Region. Do not run this command for them unless they ask.
- `increase_needed` on `bedrock-mantle` (`request_via: aws_support_limit_increase_form`): Service Quotas shows these quotas but does not process increases for them. The user opens the [AWS Support limit increase form](https://console.aws.amazon.com/support/home#/case/create?issueType=service-limit-increase), selects Amazon Bedrock, and gives the endpoint (`bedrock-mantle`), the Region, the model, the quota name and the requested value. The line's `request` text has all five. Input and output increases for one model can go in one case ([Quotas for the bedrock-mantle endpoint](https://docs.aws.amazon.com/bedrock/latest/userguide/quotas-mantle.html#quotas-mantle-increase), read 2026-12-07).
- Either way, tell them to do it before cutover, because approval is not immediate.
- `increase_needed` does not change the design that is already written: `quota_risk` stays as Design set it, and Estimate, Generate and the report read that. In a standalone run, offer to run Design again so the design takes the measured result (`references/phases/design/design-ai.md` Step 4 reads `quota-check.json` through `quota-check.py --raised-rows`). In a host run the check runs in the host directory and a combined run has no Design-again route, so the measured result goes into the host phase summary only and does not reach the design that `accept` copies. Until the design runs again, say the quota result in the phase summary.
- A model the account cannot call at all is an access problem, not a quota problem: hand off to `bedrock-model-access-for-startups`.
