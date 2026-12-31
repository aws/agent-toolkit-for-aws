# Resolve Bedrock Model ID

Migration plans are authored ahead of execution. By the time the execute agent
runs, plan-supplied Bedrock inference-profile IDs may be stale, use the wrong
regional prefix (`us.` / `global.` / `eu.`), or never existed. This skill
takes an input ID, checks the applicable live model/profile catalog, and returns a validated ID — asking
the user to choose when the match is ambiguous.

## Input

- `plan_model_id`: normally the target_model_id from the migration plan
  (e.g., `anthropic.claude-sonnet-4-6-20250514-v1:0` — a plausible-looking ID
  that does NOT exist; broken inputs like this are exactly what this helper
  repairs, so this example is intentionally invalid). **Can also be a
  free-text friendly name** (e.g., `anthropic claude haiku`, `Nova Micro`) when
  the caller is collecting a user-typed model request rather than reading a
  plan (see `llm-to-bedrock/references/access-only.md` AC2/AC3.5) — Step 3's ranking handles
  both shapes, see the note there.
- `region`: the AWS region from your context (e.g., `us-east-1`)

## Procedure

### Step 0: Resolve documented bare-ID routes before profile lookup

**Opus 5.5 runtime in-region.** When `plan_model_id` is exactly
`anthropic.claude-opus-5-5` and `region` is exactly `eu-west-2` or `ap-northeast-2`, validate the
foundation-model catalog of that `region` instead of looking for that bare ID in an inference-profile list.
The [model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-opus-5-5.html)
documents this in-region runtime route in both Regions (London verified 2026-10-03, Seoul 2026-12-29);
the shared model catalog's `runtime_in_region_regions` for Opus 5.5 is the authoritative list.

```bash
aws bedrock list-foundation-models \
  --region <region> \
  <add --profile <profile> when your context has an `AWS profile` line> \
  --query "modelSummaries[?modelId=='anthropic.claude-opus-5-5' && modelLifecycle.status=='ACTIVE'].modelId" \
  --output json
```

- If the returned array contains the exact bare ID, return it unchanged and stop this helper.
  B4 remains the account-invocation check; catalog presence alone does not prove access.
- An empty result, malformed result or CLI/permission failure returns `blocked` with
  `reason: model_unresolvable` and the exact error/region in `detail`. Do not substitute
  an EU or Global profile for an in-region target.
- This exception applies only to the exact model and the two regions above. Explicit profile IDs
  continue through Steps 1–5. Bare Opus 5.5 IDs in other regions are not runtime in-region
  targets and must not be admitted by this exception.

**OpenAI proprietary GPT IDs.**

**Check this before Step 1.** Route by family and endpoint (GPT-5 verified 2026-08-21; Astra regions verified 2026-09-30; see
`skills/bedrock-migration-assessment/references/vendored/ai/openai-on-bedrock.md`):

**Case A — bare GPT-5.5 / GPT-5.4 ids (`openai.gpt-5.5`, `openai.gpt-5.4`) when the plan targets the mantle
endpoint: bare mantle id, not an inference profile.** The inference-profile path below cannot resolve the bare form —
`list-inference-profiles` returns only the CRIS-prefixed ids (`us.openai.gpt-5.5`, `global.openai.gpt-5.5`,
`us.openai.gpt-5.4`, `global.openai.gpt-5.4`, per the model cards read 2026-11-06), never the bare mantle id — and
Step 3's token ranking would end in a spurious `blocked` for a perfectly valid id. (When the plan targets
`bedrock-runtime` for GPT-5.5 / GPT-5.4, the CRIS id flows through Case B and Steps 1–5 like GPT-5.6.) Validate the
bare id against the model catalog instead:

```bash
aws bedrock list-foundation-models \
  --region <region> \
  <add --profile <profile> when your context has an `AWS profile` line> \
  --query "modelSummaries[?starts_with(modelId, 'openai.')].[modelId,modelName]" \
  --output json
```

- **Exact match** on `plan_model_id` → return it unchanged. Do not add a regional prefix or a `-v1:0`-style suffix;
  the mantle id form is the literal `openai.gpt-5.5` shape.
- **No exact match, but `plan_model_id` is a free-text friendly name (see § Input)** — apply Step 3's token-ranking
  procedure (same tokenizer: split on `.`/`-`/`_`/`/`/whitespace, lowercase, drop date/version-stamp tokens) against
  this catalog's `modelId` + `modelName` pairs instead of against inference profiles. **Do this check before
  falling through to Step 1** — a friendly name like `"OpenAI GPT-5.5"` (tokens `{openai, gpt, 5}`) has full token
  overlap with `openai.gpt-5.5`'s own id (`{openai, gpt, 5}`) and would otherwise fall through to Step 1's
  `list-inference-profiles`, which never lists a bare mantle id — the free-text input would then reach Step 3's
  ranking with zero candidates and dead-end at `blocked` with no matches shown, even though the foundation catalog
  had the exact model the whole time. A single candidate with full token overlap on the model-identifying tokens
  (excluding generic tokens like a bare `gpt`) → surface it as the ONE candidate through Step 4 exactly as an
  inference-profile candidate would be (still never auto-applied — Step 5's confirm-on-ambiguity rule applies
  identically to a foundation-model candidate). Multiple or weak candidates → include them in Step 4's candidate
  list alongside any inference-profile candidates Steps 1–3 separately produce; do not silently drop either source.
- **No match at all (exact or token) and `plan_model_id` looked ID-shaped, not free-text** → not enabled or not
  available in this region. Return `blocked` with `reason: model_unresolvable`, putting the region and the
  `openai.*` ids that _were_ returned in `detail`. Do not silently add an inference-profile prefix to rescue a
  mantle plan: the remedy is a region change, a different model, or a plan change to the `bedrock-runtime` CRIS
  path (`us.` / `global.` ids, Case B) — a decision for the plan, not for this resolver.
- CLI failure / missing `bedrock:ListFoundationModels` → `blocked` with `reason: model_unresolvable` and the exact
  error in `detail`, rather than guessing.

The bare ids need `bedrock-mantle:*` IAM actions (e.g. `AmazonBedrockMantleInferenceAccess`), not
`bedrock:InvokeModel`; resolution success does not imply invoke authorization.

**A free-text name that does NOT token-match this catalog** (e.g. `"anthropic claude haiku"`, `"Nova Micro"`)
continues to Step 1 as before — this catalog check only short-circuits the specific case a bare mantle id would
otherwise be unreachable from free text; it is not a replacement for Step 1's inference-profile search for every
other provider/model.

**Case B — GPT-5.6, GPT-6, and GPT-5.5 / GPT-5.4 on `bedrock-runtime` (`openai.gpt-5.6-sol` / `-terra` / `-luna`,
`openai.gpt-6-astra` / `-sol` / `-luna`, `openai.gpt-6.1-sol` / `-terra`, `openai.gpt-6.3-astra`, `openai.gpt-5.5` / `openai.gpt-5.4` with a
runtime plan, or already `us.` / `in.` / `us-gov.` / `global.` prefixed): BOTH paths exist.** The bare id is the mantle form;
`bedrock-runtime` serves these models through CRIS inference profiles (`us.openai.gpt-5.6-*` / `us.openai.gpt-6-*` /
`us.openai.gpt-5.5` / `us.openai.gpt-5.4`; for GPT-5.6 Terra and Luna only, `in.` in India Regions; `us-gov.` in
GovCloud for GPT-5.6 Terra, GPT-5.6 Luna and GPT-5.4; `global.openai.gpt-5.6-*` /
`global.openai.gpt-6-*` / `global.openai.gpt-5.5` / `global.openai.gpt-5.4`), which `list-inference-profiles` DOES
return. Route on the plan's intent:

- Plan targets the mantle endpoint (`migration_path` starts with `mantle`, or the id is bare) → validate the bare id
  against the model catalog exactly as in Case A.
- Plan targets `bedrock-runtime` (`migration_path: runtime_openai_cris`, or the id already carries a CRIS prefix) →
  continue to Step 1; the normal inference-profile resolution below applies to these ids like any other CRIS
  profile. Note the runtime base URL for these models is `bedrock-runtime.{region}.amazonaws.com/openai/v1`.

The six bare GPT-6 IDs (`openai.gpt-6-astra`, `openai.gpt-6-sol`, `openai.gpt-6-luna`, `openai.gpt-6.1-sol`,
`openai.gpt-6.1-terra`, `openai.gpt-6.3-astra`)
follow Case A's catalog-lookup procedure when the plan targets the bare/mantle endpoint; when the plan targets
`bedrock-runtime` (`migration_path: runtime_openai_cris` or an already-CRIS-prefixed id), they follow this Case's
inference-profile procedure instead — same routing rule as GPT-5.6, just a different id family.

**Case C — GPT-6 Astra: `openai.gpt-6-astra` on mantle, or `us.openai.gpt-6-astra` /
`global.openai.gpt-6-astra` on runtime.** Preserve the plan's endpoint and residency choice:

- A supplied system-profile ARN uses runtime. Validate its `arn:aws:bedrock:<caller-region>:<account>:inference-profile/<profile-id>`
  form and apply the checks below to its profile ID. In Step 2 require the full ARN to match
  `inferenceProfileArn` in the live listing, then return the original ARN unchanged.
  Do not reduce it to a short ID, manufacture another ARN or accept an unverified application profile.
- Bare id → Standard mantle in `us-east-1` or `us-west-2`. Validate the exact id with the Case A catalog query.
  A different region returns `blocked` with `reason: model_unresolvable`; offer Virginia, Oregon, or a supported
  runtime CRIS path through the orchestrator. Do not silently add a prefix or change endpoints.
- `us.` / `global.` id → Step 1, then require an exact live profile match in the caller region.
  Check the Astra runtime matrix in `skills/bedrock-migration-assessment/references/vendored/ai/openai-on-bedrock.md`;
  a Global-only caller region does not satisfy US Geo residency.
- An `in.` / `eu.` prefix, version suffix, partial id, or conflicting endpoint/id pair → `blocked`.
  Do not substitute GPT-5.6 or manufacture an Astra profile.

Astra's bare id needs mantle project permissions; its CRIS ids need runtime foundation-model and
inference-profile permissions. Resolution does not verify account access or API behavior; run preflight.

Other model ids continue to Step 1 unchanged.

### Step 1: List live inference profiles

```bash
aws bedrock list-inference-profiles \
  --region <region> \
  <add --profile <profile> when your context has an `AWS profile` line> \
  --query 'inferenceProfileSummaries[].[inferenceProfileId,inferenceProfileName,inferenceProfileArn]' \
  --output json
```

Parse the JSON. Each entry is an `[id, name, arn]` triple; ranking still uses the ID and name.

### Step 2: Try exact match

If `plan_model_id` exactly matches a listed ID or ARN, return that original value. No user prompt
needed.

### Step 2.5: Try an exact on-demand foundation model

Some targets are invoked by their foundation-model ID and have no inference profile, so
Step 1 never lists them: the embedding and image targets bedrock-migration-assessment
Design writes on `migration_path: direct` (`amazon.titan-embed-text-v2:0`, the Stability
image models) and the `openai.gpt-oss-*` models. Run this step only when Step 2 found no
exact match and `plan_model_id` is an ID, not a free-text name:

```bash
aws bedrock get-foundation-model \
  --region <region> \
  <add --profile <profile> when your context has an `AWS profile` line> \
  --model-identifier <plan_model_id> \
  --query 'modelDetails.[modelId,inferenceTypesSupported]' \
  --output json
```

- The returned `modelId` equals `plan_model_id` exactly AND `inferenceTypesSupported`
  contains `ON_DEMAND` → return `plan_model_id` unchanged and stop this helper. B4 remains
  the account-invocation check; catalog presence alone does not prove access.
- `inferenceTypesSupported` does not contain `ON_DEMAND` (for example only
  `INFERENCE_PROFILE`, as for the Claude and proprietary GPT foundation-model IDs) → the
  bare ID cannot be invoked on `bedrock-runtime`. Continue to Step 3 so the user is offered
  its inference profiles. Do not return the bare ID.
- `ResourceNotFoundException` or `ValidationException` → the Region does not offer that ID.
  Continue to Step 3.
- Any other CLI failure, including a missing `bedrock:GetFoundationModel` permission →
  return `blocked` with `reason: model_unresolvable` and the exact error and Region in
  `detail`, rather than guessing.

`inferenceTypesSupported` values verified live in `us-east-1` on 2026-12-05:
`amazon.titan-embed-text-v2:0` and `openai.gpt-oss-120b-1:0` list `ON_DEMAND`;
`anthropic.claude-sonnet-5` and `openai.gpt-5.6-terra` list only `INFERENCE_PROFILE`.

### Step 3: Token-based ranking when no exact match

Tokenize both `plan_model_id` and each live ID by splitting on `.`, `-`, `_`,
`/`, **and whitespace** (a free-text friendly name like `anthropic claude
haiku` is space-separated, not `.`/`-`/`_`/`/`-separated, so without splitting
on whitespace too it stays one token and matches nothing — see § Input).
Lowercase every token before comparing (a plan ID's tokens are already
lowercase, but a user-typed name like `Nova Micro` is not). Drop tokens that
match the regex `^v?\d{6,}` or `^v\d+$` (these are date stamps like
`20250514` or version tags like `v1`).

For each live profile, build its comparison token set from **both** its
`inferenceProfileId` AND its `inferenceProfileName` (tokenized the same way) —
an ID-only comparison set is fine for an ID-shaped `plan_model_id` (the name's
tokens rarely add new overlap there) but is why a friendly-name input like
`anthropic claude haiku` found nothing: the display name is where "claude"
and "haiku" actually appear as separate words; the ID
(`anthropic.claude-haiku-5-5-...`) has "claude" and "haiku" too, but a
provider name typed as a separate word ("anthropic") only ever appears in the
profile _name_, not the ID, for some providers' listings — do not restrict
matching to the ID alone.

Compute the size of the intersection of each live profile's combined
(ID + name) token set with `plan_model_id`'s token set. Keep the top 3 by
intersection size, breaking ties in this order:

1. Prefer profiles whose ID starts with `us.`
2. Then `global.`
3. Then no prefix
4. Then `eu.` / others

### Step 4: Defer to the orchestration skill

The subagent that loads this skill is non-interactive and cannot prompt the
user. When no exact match exists, return `blocked` with
`reason: model_unresolvable` and put the plan's ID and the top candidates in
`detail`, so the orchestration skill (main session) presents the choice. The
candidate-selection logic above (Steps 1-3) defines what the orchestrator
offers; format `detail` so it can render the choices:

```
The migration plan references Bedrock model '<plan_model_id>', but that ID is
not available in <region>. Closest matches found:
  - <candidate 1 id> (<candidate 1 name>)
  - <candidate 2 id> (<candidate 2 name>)
  - <candidate 3 id> (<candidate 3 name>)
The user may also supply a different inference profile or on-demand model ID, or
abort to fix the plan first.
```

Include fewer candidates if fewer exist. If zero candidates have token overlap

> 0, omit the candidate rows and note only that the user must supply a correct
> ID or abort.

### Step 5: Return

ONLY an exact catalog match in Step 0, an exact profile match in Step 2, or an exact on-demand
foundation-model match in Step 2.5 returns an ID directly. Token ranking (Step 3)
exists solely to produce the candidate list inside Step 4's `blocked` detail —
a token-ranked match is NEVER auto-applied, because silently substituting a
different model than the plan named would make every downstream eval and
rewrite target the wrong model without the user knowing. Anything short of an
exact match returns the `blocked` signal from Step 4 — the orchestration skill
asks the user and re-invokes resolution with the chosen (or pasted) ID, or
stops on abort.

## Notes

- This skill is idempotent: calling it twice with the same already-validated
  ID will hit Step 0 (documented bare-ID route), Step 2 (inference profile) or Step 2.5
  (on-demand foundation model) and return immediately.
- Steps 1–5 assume the target is a `bedrock-runtime` model reachable through an
  inference profile, or, in Step 2.5, an on-demand foundation model. Bare mantle ids (any proprietary GPT model — GPT-5.5/5.4, GPT-5.6, GPT-6 — when the plan
  targets the mantle endpoint), and in-region Opus 5.5 (eu-west-2, ap-northeast-2), are handled entirely in Step 0; GPT-5.6/GPT-6 and
  GPT-5.5/5.4 CRIS ids flow through Steps 1–5 like any other inference profile. See
  `skills/bedrock-migration-assessment/references/vendored/ai/openai-on-bedrock.md` for the authoritative
  family split.
- A `runtime_messages` plan (Anthropic SDK on the `bedrock-runtime` `/anthropic` endpoint)
  resolves exactly like Converse: a supported `us.`/`eu.`/`global.` inference profile through
  Steps 1–5, with a bare id only for the documented eu-west-2 and ap-northeast-2 Opus 5.5 routes (Step 0).
  `mantle_messages` uses the bare `anthropic.claude-*` id (Step 0, mantle endpoint).
- Output of this skill should replace the plan's `target_model_id` in the
  caller's context — downstream phases (evaluator, rewriter) receive the
  validated ID only.
