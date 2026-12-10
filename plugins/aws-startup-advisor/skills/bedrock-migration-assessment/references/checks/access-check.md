# Access check

Tells whether the account can actually invoke each Bedrock model the design targets — is the model reachable now, and if not, what single step unblocks it — from the read-only `GetFoundationModelAvailability` status the user captured per model. It runs on its own: it needs no other phase of this skill to have run in this session, only the inputs below.

Access is not quota and not IAM: a model can have ample quota and a correct IAM policy and still be unreachable because it was never enabled. This check answers that separate question. It makes no AWS call itself — it reads a status the user captured. It never calls a model, costs nothing, and changes nothing in the account. It never requests access and never submits an agreement.

It never reports a model reachable that it did not see reachable. A target with no captured availability, or whose capture failed, is reported `unknown`, never `enabled`. "Not read" is never "enabled".

## When to offer it

- After Design, once `aws-design-ai.json` names the target Bedrock models.
- When the user asks whether they can actually call the models yet, why a model returns an access or "not authorized" error, or what they must do before cutover to invoke them.

An account that has quota for a model still cannot call it until the model is enabled. Quota and access are approved separately; neither implies the other.

## Inputs

1. **Target models.** `$MIGRATION_DIR/aws-design-ai.json` (`ai_architecture.bedrock_models`). Without a design, pass each source model and the Bedrock model ID it moves to with `--map`, and use any directory as the run directory. Prefix a target with `mantle:` when the workload uses the `bedrock-mantle` endpoint.
2. **The account's captured availability.** Ask the user before running this read-only command, once per target model, in the Region the design uses:

   ```bash
   aws bedrock get-foundation-model-availability --model-id <foundation-model-id> --region <Region> --output json
   ```

   It needs the `bedrock:GetFoundationModelAvailability` permission. Collect the responses into one JSON file: an object keyed by model ID, or a JSON array of the responses (each carries its own `modelId`). When the command fails or the user declines, run the check without `--availability`: every target is then reported `unknown`, and the check says access could not be read. Never treat a model whose access was not read as enabled.

## Run

```bash
python3 <SKILL_BASE>/scripts/access-check.py $MIGRATION_DIR --availability $MIGRATION_DIR/model-availability.json --region <Region> --out $MIGRATION_DIR/access-readiness.json
```

Without a design:

```bash
python3 <SKILL_BASE>/scripts/access-check.py <any directory> --map gpt-4o=us.anthropic.claude-opus-4-5 --availability <availability file>
```

Prefix a target with `mantle:` when the workload uses the `bedrock-mantle` endpoint. `--region` is the Region the design uses; without it the check takes the target Region from the run's `preferences.json` `design_constraints.target_region`. The result records it as `design_region`, next to `availability_region`, the Region the availability was captured in; pass `--availability-region` when the capture was taken in a different Region (it then defaults to `--region`).

On a non-zero exit, quote `detail` and stop. Do not work the status out yourself.

## What it reports

One entry per target model, with a `status`:

| `status` | Meaning | What to tell the user |
| --- | --- | --- |
| `enabled` | The Region serves the model, the account is authorized, and access is enabled: reachable now. | That the model is reachable. This is the only status that means reachable-now. |
| `requested_pending` | Access was requested and is still processing. | To re-capture before cutover; a subscription can take about 15 minutes and an agreement longer. Do not treat it as enabled yet. |
| `not_available_in_region` | Bedrock does not serve this model in the captured Region. | To run the migration in a Region that serves it, or choose another model. |
| `model_not_found` | Bedrock does not list this model ID in the Region (`ResourceNotFoundException`). | To check the model ID and Region, or pick a model the Region serves. |
| `needs_explicit_enable` | The Region serves it and the account is authorized, but access is not enabled yet. | In commercial Regions, to enable it by invoking it once from the Bedrock Model catalog or playground (it auto-subscribes on first use once any Marketplace permissions are present); in AWS GovCloud (US), on the Bedrock console Model access page. |
| `needs_first_use_form` | Not enabled, and this Anthropic model (earlier than Claude Opus 4.7) also needs Anthropic's one-time use-case details per account before invoke. | In commercial Regions, to submit them from the model's Anthropic providers page in the Bedrock console (or via `PutUseCaseForModelAccess`) and then invoke it once; in AWS GovCloud (US), on the Model access page. `bedrock-model-access-for-startups` can help request access and submit that form. |
| `needs_mantle` | The target is a `bedrock-mantle` model; this check reads `bedrock-runtime` foundation-model availability, which does not cover it. | That access must be confirmed separately on the `bedrock-mantle` endpoint (`bedrock-mantle:*` actions); this check cannot read it. |
| `needs_marketplace_perms` | The account is not authorized for this Marketplace-sold model (Claude and GPT are sold through AWS Marketplace). | To grant the Marketplace permissions (`aws-marketplace:Subscribe` / `Unsubscribe` / `ViewSubscriptions`) and invoke it once to subscribe the account; a model behind an agreement or program needs that agreement accepted first. |
| `needs_account_access` | The account is not authorized for the model, and it is not sold through AWS Marketplace (Amazon's own models and providers such as Meta and Mistral AI are not), so Marketplace permissions do not apply. | To confirm the model's access requirements on its Bedrock model card and enable it from the Model catalog; it may need account-level access that Marketplace activation does not grant. |
| `unknown` | The model's availability was not captured, the capture errored, the status combination was unrecognized, or it was captured in a different Region than the design targets. | That access is unknown and must not be assumed enabled; capture it in the design's Region (see Inputs) or confirm in the Bedrock console. |

The top-level `status` is the most serious one among the targets. `unknown` ranks near the most serious on purpose: a model the check could not read is not a model it can vouch for.

## How the status is worked out

- The check splits each target into its endpoint the same way the `llm-to-bedrock` preflight does, reusing the shared model access-probe (`references/vendored/ai/model_access_probe.py`): a `bedrock-mantle` model is `needs_mantle`, since `GetFoundationModelAvailability` covers only `bedrock-runtime` foundation models.
- For a `bedrock-runtime` model it maps the captured `regionAvailability`, `authorizationStatus`, `entitlementAvailability`, and `agreementAvailability.status` to one status. `enabled` requires all four to be favourable; any other combination resolves to the single step that unblocks it, or to `unknown` when the combination is not recognized.
- The First-Time-Use form (`needs_first_use_form`) is required only for Anthropic Claude models earlier than Opus 4.7. A model whose version cannot be parsed is never assumed to need it.
- A capture that errored is read as `{"error": <code>, "message": ...}`: `ResourceNotFoundException` becomes `model_not_found`; any other error (including `AccessDeniedException`) becomes `unknown` with the code quoted, never a pass.

## After the check

- `enabled`: the model is reachable now. Nothing to do before cutover for access; quota is a separate question (see `references/checks/quota-check.md`).
- `needs_explicit_enable`, `needs_first_use_form`, `needs_marketplace_perms`: these are model-access steps, not quota steps, and they are the statuses an early hand-off to `bedrock-model-access-for-startups` addresses. In commercial Regions the user enables the model by invoking it once from the Bedrock [Model catalog](https://console.aws.amazon.com/bedrock/home#/model-catalog) or playground (the first invoke subscribes the account when the model is Marketplace-sold); for `needs_first_use_form` they also submit Anthropic's one-time use-case details from the model's Anthropic providers page (or via `PutUseCaseForModelAccess`). In AWS GovCloud (US) the Model access page applies instead. `bedrock-model-access-for-startups` walks a startup through requesting access, the identity check, and that form. This check never requests access itself.
- `needs_account_access`: the account is not authorized and the model is not Marketplace-sold, so Marketplace permissions will not unblock it. Check the model card for its access requirements; it may need account-level access granted another way. This is not a startup-request status.
- `requested_pending`: wait and re-capture before cutover; do not cut over on a pending request.
- `not_available_in_region` or `model_not_found`: a Region or model-ID problem, not an access grant. Pick a Region that serves the model, or a model the Region serves, then re-run Design.
- `needs_mantle`: confirm access on the `bedrock-mantle` endpoint separately; this check does not read it.
- `unknown`: do not assume the model is enabled. Capture its availability in the design's Region (see Inputs) or confirm it in the Bedrock console before cutover.
