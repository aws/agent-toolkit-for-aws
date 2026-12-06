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
python3 <SKILL_BASE>/scripts/quota-check.py $MIGRATION_DIR --quotas $MIGRATION_DIR/bedrock-quotas.json --out $MIGRATION_DIR/quota-check.json
```

Without a design:

```bash
python3 <SKILL_BASE>/scripts/quota-check.py <directory with the usage profiles> --map gpt-4o=us.openai.gpt-5.6-terra --quotas <quota file>
```

Prefix a target with `mantle:` when the workload uses the `bedrock-mantle` endpoint. `--headroom` sets the multiplier on the measured peak (default 1.5).

On a non-zero exit, quote `detail` and stop. Do not work the numbers out yourself.

## What it reports

One entry per target model and quota scope (in-Region on-demand, cross-Region inference profile, Global cross-Region inference profile, or `bedrock-mantle`), with a `status`:

| `status` | Meaning | What to tell the user |
| --- | --- | --- |
| `enough` | The quota covers the measured peak with headroom. | The peak, the quota, and the quota's name. |
| `increase_needed` | A quota is below the measured peak with headroom. | Each line's `request` text, to paste into a Service Quotas increase request. A line that says the quota is not adjustable names the alternatives instead. |
| `partly_measured` | The measured source models fit, but another source model that moves to the same target has no measured peak. | Which source models were not measured. Do not say the quota is enough. |
| `quota_not_found` | No quota name matches this model and scope exactly. | That the quota must be looked up by hand, with `near_misses` as a starting point. Do not say the quota is enough. |
| `burndown_unknown` | The model's output-token rate is not published in the vendored table, and the answer differs between the lowest and the highest rate. | Both lines, and that the model card gives the rate. |
| `quota_not_read` | No quota file was supplied. | The measured need only. |
| `no_peak_measured` | No usage profile has a per-minute peak for the source models. | That the check could not run for this model, and why. |

The top-level `status` is the most serious one among the targets.

## How the need is worked out

- On `bedrock-runtime`, one tokens-per-minute quota counts input and output together: input tokens per minute plus output tokens per minute times the model's output-token rate, from `references/vendored/ai/bedrock-quota-burndown.json`. `output_burndown_basis` says whether the rate is listed for the model, is the default for a model the table does not list, or is unknown.
- On `bedrock-mantle`, input and output have separate quotas, each compared on its own, and no rate applies.
- Requests per minute are compared when both the peak and the quota exist.
- The peaks of several source models that move to one target are added together.

Say these limits with the result: a peak taken from hourly data is an average over the hour, so the busiest minute can be higher; added peaks can overstate the need; a measured input peak can include cached input, which Bedrock does not count against the quota; and Bedrock reserves `max_tokens` against the quota when a request starts, so a large `max_tokens` lowers real throughput below what these numbers suggest.

## After the check

- `increase_needed`: the user submits the request in the Service Quotas console, or with `aws service-quotas request-service-quota-increase --service-code bedrock --quota-code <quota_code> --desired-value <with_headroom>`. Tell them to do it before cutover, because approval is not immediate. Do not run this command for them unless they ask.
- A model the account cannot call at all is an access problem, not a quota problem: hand off to `bedrock-model-access-for-startups`.
