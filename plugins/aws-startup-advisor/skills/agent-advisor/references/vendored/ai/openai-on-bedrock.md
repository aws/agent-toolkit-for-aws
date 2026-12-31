# OpenAI Models on Amazon Bedrock

**Last verified:** 2026-10-10
**GPT-6.1 Terra verified:** 2026-10-27
**GPT-6.3 Astra verified:** 2026-12-18 against its [model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-3-astra.html); the model-selection catalogs list it as `reference_only`, so automatic selection still targets GPT-6 Astra
**GPT-5.5 / GPT-5.4 re-verified:** 2026-11-06 against their model cards ([GPT-5.4](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-54.html), [GPT-5.5](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-55.html)) — both now list `bedrock-runtime` (Responses, Chat Completions, Converse via `us.`/`global.` CRIS ids), Chat Completions on mantle, a 1.05M context window and a long-context price tier
**Data-handling / ZDR re-verified:** 2026-12-15 — the OpenAI-specific retention facts are stated inline (§ Features With No Bedrock Equivalent → "Data handling"); the full provider-agnostic data-retention mode taxonomy is in `ai-security-core.md` § Data-retention posture (ZDR) in the skills that vendor that file
**Sources:** [OpenAI model cards](https://docs.aws.amazon.com/bedrock/latest/userguide/model-cards-openai.html) (per-model
cards linked below), [GPT-5.6 launch post](https://aws.amazon.com/blogs/machine-learning/get-started-with-openai-gpt-5-6-sol-terra-and-luna-on-amazon-bedrock/),
[GPT-5.6 GA announcement](https://aws.amazon.com/about-aws/whats-new/2026/07/openai-gpt-sol-terra/),
[GPT-5.6 pricing update](https://aws.amazon.com/about-aws/whats-new/2026/07/openai-gpt-terra-luna-pricing-bedrock/),
[GPT-6 Astra What's New](https://aws.amazon.com/about-aws/whats-new/2026/09/openai-gpt-6-astra-on-amazon-bedrock/),
[GPT-6 Sol / Luna launch post](https://aws.amazon.com/blogs/machine-learning/bring-more-intelligence-to-everyday-work-with-gpt-6-sol-and-gpt-6-luna-on-amazon-bedrock/),
[OpenAI API pricing](https://developers.openai.com/api/docs/pricing)

OpenAI's **proprietary** models are available on Bedrock, not just the open-weight `gpt-oss` family. This changes the
default shape of every OpenAI → AWS migration: the source model itself is frequently a Bedrock target, so a
cross-family swap to Claude/Nova is no longer the only option — and is no longer the default.

**This file is the single source of truth for OpenAI-on-Bedrock facts in this plugin.** `ai-openai-to-bedrock.md`
(mapping policy), `design-ai.md` (selection), `estimate-ai.md` (costing), and `ai-migration-guardrails.md` (quota
risk) all defer to it. Do not restate model IDs, regions, or endpoint paths elsewhere — link here.

---

## Model Catalog

| Model               | Model ID (mantle)                        | Launched     | Context | Lifecycle | Model card                                                                                                                                           |
| ------------------- | ---------------------------------------- | ------------ | ------- | --------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| GPT-6 Astra         | `openai.gpt-6-astra`                     | Sep 8, 2026  | 1.05M   | Active    | [card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-astra.html)                                                      |
| GPT-6.1 Sol         | `openai.gpt-6.1-sol`                     | Sep 29, 2026 | 1.05M   | Active    | [card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-1-sol.html)                                                      |
| GPT-6.1 Terra       | `openai.gpt-6.1-terra`                   | Oct 26, 2026 | 1.05M   | Active    | [card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-1-terra.html)                                                    |
| GPT-6.3 Astra       | `openai.gpt-6.3-astra`                   | Dec 11, 2026 | 1.05M   | Active    | [card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-3-astra.html)                                                    |
| GPT-6 Sol           | `openai.gpt-6-sol`                       | Sep 22, 2026 | 1.05M   | Active    | [card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-sol.html)                                                        |
| GPT-6 Luna          | `openai.gpt-6-luna`                      | Sep 22, 2026 | 1.05M   | Active    | [card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-luna.html)                                                       |
| GPT-5.6 Sol         | `openai.gpt-5.6-sol`                     | Jul 13, 2026 | 1.05M   | Active    | [card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-56-sol.html)                                                       |
| GPT-5.6 Terra       | `openai.gpt-5.6-terra`                   | Jul 13, 2026 | 1.05M   | Active    | [card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-56-terra.html)                                                     |
| GPT-5.6 Luna        | `openai.gpt-5.6-luna`                    | Jul 13, 2026 | 1.05M   | Active    | [card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-56-luna.html)                                                      |
| GPT-5.5             | `openai.gpt-5.5`                         | Jun 1, 2026  | 1.05M   | Active    | [card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-55.html)                                                           |
| GPT-5.4             | `openai.gpt-5.4`                         | Jun 1, 2026  | 1.05M   | Active    | [card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-54.html)                                                           |
| gpt-oss-120b        | `openai.gpt-oss-120b`                    | Aug 5, 2025  | 128K    | Active    | open-weight; also on `bedrock-runtime` as `openai.gpt-oss-120b-1:0`                                                                                  |
| gpt-oss-20b         | `openai.gpt-oss-20b`                     | Aug 5, 2025  | 128K    | Active    | open-weight; also on `bedrock-runtime` as `openai.gpt-oss-20b-1:0`                                                                                   |
| GPT OSS Safeguard   | `openai.gpt-oss-safeguard-120b` / `-20b` | —            | —       | Active    | content-moderation / guardrail enforcement, not general chat                                                                                         |
| Daybreak Blue / Red | (gated)                                  | —            | —       | Active    | GPT-5.6 Cyber variants; require Trusted Access for Cyber enrollment — listed so they are not misread as "not on Bedrock"; unlikely migration targets |

**Naming:** GPT-5.6 uses generation number + capability tier. `Sol` = flagship reasoning, `Terra` = balanced
production, `Luna` = high-volume / low-latency. Tiers advance on independent cadences, so a future `Terra` may not
share a generation with a future `Sol`. **GPT-6** carries forward `Sol` and `Luna`, and adds a new top-of-stack
`Astra` tier above Sol. **GPT-6.1 Terra** adds the balanced Terra tier to this family on Bedrock.
**GPT-6.1 Sol** is a point-release upgrade to GPT-6 Sol (same tier, improved capability, a deeper cache-read
discount) — not a new tier name (cite [openai.com/index/introducing-gpt-6-1-sol/](https://openai.com/index/introducing-gpt-6-1-sol/)).

GPT-6 Astra is the newest, most capable OpenAI model that automatic selection targets. GPT-6.3 Astra, the
next generation of GPT-6.2 Astra on its model card, is catalogued as `reference_only`: use it for lookups and
pricing, not as an automatic target. Sol remains an Active,
lower-cost reasoning alternative; Astra does not make existing GPT-5.x sources require a model upgrade.

> **Context-window conflict (resolved):** the GPT-5.6 launch blog states 272K for all three variants; all three
> model cards (re-read 2026-12-29) state 1,050,000 tokens with 128,000 max output. **The model cards are
> authoritative** — use 1.05M for GPT-5.6. The GPT-5.5 and GPT-5.4 cards
> (read 2026-11-06) state 1,050,000 tokens shared between input and output with 128,000 max output; the 272K figure
> recorded earlier is now only their short-/long-context pricing breakpoint. Re-check on refresh; if AWS corrects
> the blog, the cards still win.

**Not on Bedrock (as of this refresh):** GPT-4o, GPT-4.1, GPT-4 / GPT-4 Turbo, GPT-3.5 Turbo, the o-series
(o1/o3/o4-mini), GPT-5 / GPT-5.1 / GPT-5.2, Codex-specific API models (see the Codex note below), and the `*-Pro` variants
(GPT-5.5 Pro, GPT-5.4 Pro). Sources whose model is on this list have no same-model landing target — see
`ai-openai-to-bedrock.md` for the two-option path.

---

## Access Paths — Split by Family

**GPT-6.1 Terra:**

GPT-6.1 Terra supports a **1,050,000-token context window**, **128,000 maximum output tokens**, text/image
input, and text output. It launched on **October 26, 2026**.
Source: [AWS model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-1-terra.html).

| Endpoint          | Model ID                                                  | Reach                                   | Supported APIs                                |
| ----------------- | --------------------------------------------------------- | --------------------------------------- | --------------------------------------------- |
| `bedrock-mantle`  | `openai.gpt-6.1-terra`                                    | In-region, **us-east-1 only**           | Responses, Chat Completions                   |
| `bedrock-runtime` | `us.openai.gpt-6.1-terra` / `global.openai.gpt-6.1-terra` | US Geo / Global CRIS; no in-region form | Responses, Chat Completions, Converse, Invoke |

Both endpoints use `/openai/v1` for OpenAI-compatible APIs. For runtime, select a supported source region
and inference profile from the model card's regional availability tables.
AWS GovCloud is not listed as supported for this model. Only the **Standard** service tier is supported.
Runtime Guardrails and application inference profiles are **Converse-only**. Converse accepts text/image user
content, but rejects document blocks and images inside tool results; use Responses `input_file` for documents.
Test the application's tool calls on the selected API before migration.

Bedrock Standard prices (USD per 1M tokens):

| Context            | In-Region / US Geo (input · cache-write · cache-read · output) | Global CRIS (input · cache-write · cache-read · output) |
| ------------------ | -------------------------------------------------------------- | ------------------------------------------------------- |
| ≤272K input tokens | 1.10 · 1.375 · 0.055 · 5.50                                    | 1.00 · 1.25 · 0.05 · 5.00                               |
| >272K input tokens | 2.20 · 2.75 · 0.11 · 8.25                                      | 2.00 · 2.50 · 0.10 · 7.50                               |

Cache-write prices use a 30-minute retention window. Above 272K input tokens, the full request uses the
long-context rates. For OpenAI/Azure source costs, use measured spend or verified source-provider rates.
Use `references/vendored/ai/bedrock-pricing-cache.md` for the estimator's Bedrock rates.

**GPT-6 Astra has two endpoints; regions reverified 2026-09-30:**

| Endpoint          | Reach                         | Model ID                                              | Supported APIs                        |
| ----------------- | ----------------------------- | ----------------------------------------------------- | ------------------------------------- |
| `bedrock-mantle`  | Standard in-region, **us-east-1 / us-west-2** | `openai.gpt-6-astra`                                  | Responses, Chat Completions           |
| `bedrock-runtime` | CRIS only, no in-region form  | `us.openai.gpt-6-astra` / `global.openai.gpt-6-astra` | Responses, Chat Completions, Converse |

Use `/openai/v1` on either endpoint for the OpenAI-compatible APIs. Astra does **not** support
Invoke or Messages. On runtime, Guardrails and application inference profiles are **Converse-only**;
server-side tool use is unsupported. Runtime supports non-streaming JSON Schema output (reverified
2026-10-03): Chat uses `response_format.json_schema`, Responses uses `text.format`, and Converse
uses `outputConfig.textFormat.type: "json_schema"` with `name` and a JSON-encoded schema string in
`outputConfig.textFormat.structure.jsonSchema`, plus **`additionalModelRequestFields.text.format.strict=true`**.
For Chat/Responses set the format type to `json_schema` and include `name`, `schema` and `strict: true`.
Use an object schema, require every field, set `additionalProperties: false`, validate before calling,
and check refusal/incomplete responses before parsing. Do not claim streamed JSON Schema support.
On mantle, server-side tool calling
is supported, implicit/explicit prompt caching is **Responses-only**, and application inference
profiles are unsupported. Do not copy GPT-5.6's API or feature matrix onto Astra.

The card specifies **1,050,000 context tokens and 128,000 maximum output tokens**, with text/image
input and text output. The launch announcement rounds the input context to 1M; use the card's
exact limits for capacity checks. Browser/computer-use capability does not establish parity with
OpenAI-hosted tools; probe the application's specific tool flow.

**GPT-5.5 and GPT-5.4 have TWO endpoints** (re-verified 2026-11-06 against their model cards; earlier revisions of
this file recorded them as `bedrock-mantle`-only). Both Programmatic Access tables now carry a `bedrock-runtime`
row (In-Region "Not supported"; Geo `us.openai.gpt-5.5` / `us.openai.gpt-5.4`; Global `global.openai.gpt-5.5` /
`global.openai.gpt-5.4`) and a `bedrock-mantle` row (bare id, in-region only). Supported APIs: `Responses`,
`Chat Completions` and `Converse` on `bedrock-runtime`; `Responses` and `Chat Completions` on `bedrock-mantle`;
`Messages` and `Invoke` on neither. The pricing tables still publish the In-Region inference option only.

**GPT-5.6 Sol / Terra / Luna have TWO endpoints** (verified 2026-08-21 — this changed after this file's original
2026-08-10 verification; the Refresh Checklist predicted it):

| Endpoint          | Reach                         | Model id form                                                                           | Base URL                                                   |
| ----------------- | ----------------------------- | --------------------------------------------------------------------------------------- | ---------------------------------------------------------- |
| `bedrock-mantle`  | In-region only                | `openai.gpt-5.6-sol` / `-terra` / `-luna`                                               | `https://bedrock-mantle.{region}.api.aws/openai/v1`        |
| `bedrock-runtime` | CRIS only (no in-region form) | Geo `us.openai.gpt-5.6-*` (Terra/Luna also `in.`, `us-gov.`), Global `global.openai.gpt-5.6-*` | `https://bedrock-runtime.{region}.amazonaws.com/openai/v1` |

The GPT-5.6 model cards now carry an explicit tip: _"Whenever possible, we recommend using the `bedrock-runtime`
endpoint for new applications."_

Constraints that still break naive assumptions:

1. **The path segment is `/openai/v1` on BOTH endpoints** — a bare `/v1` 404s. Every GPT model card states the
   mantle path explicitly, and the runtime example gives `bedrock-runtime.{region}.amazonaws.com/openai/v1`.
2. **The endpoints take different model-id forms.** Mantle takes the bare `openai.gpt-5.6-*` id and has no CRIS;
   `bedrock-runtime` takes ONLY a CRIS inference-profile id (`us.` or `global.` prefixed; Terra and Luna also have `in.` for India Regions and `us-gov.` for GovCloud) and has no
   in-region form. `bedrock:ListInferenceProfiles` returns the CRIS profiles (5.6, and `us.`/`global.` for
   GPT-5.5 / GPT-5.4 per their cards, plus `us-gov.` for GPT-5.4 in GovCloud); it never returns the bare mantle ids.
3. **API surfaces differ by endpoint.** The 5.6 cards list `Responses`, `Chat Completions`, `Invoke`, and
   `Converse` as supported APIs, with runtime-side feature splits (cards read 2026-11-08): **Guardrails and
   application inference profiles are Converse-only; implicit prompt caching applies on all four APIs and explicit
   caching is Responses-only; JSON Schema structured outputs are documented for non-streaming Responses and Chat
   Completions calls**; server-side tool use is NOT supported on runtime (server-side tool calling IS supported on
   mantle). The GPT-5.5 / GPT-5.4 cards (read
   2026-11-06) list `Responses`, `Chat Completions` and `Converse` on runtime (no `Invoke`) and `Responses` and
   `Chat Completions` on mantle; on runtime they list Guardrails and application inference profiles as
   Converse-only, and implicit prompt caching and structured outputs as Responses-only. Chat Completions is a
   documented surface for GPT-5.5 / GPT-5.4 on both endpoints — probe it in the target account like any other.

### GPT-6 family: Ultrafast tier

GPT-6 Astra and GPT-6.1 Sol support a new **Ultrafast** service tier (`service_tier: "ultrafast"`) at 6x Standard
pricing, in addition to Standard — confirmed on both model cards' "Service Tiers" sections. GPT-6 Sol, GPT-6
Luna, GPT-6.1 Terra, and GPT-6.3 Astra's model cards list only Standard. **None of the six GPT-6 models support Priority, Flex, or Reserved** —
same as the GPT-5.6 family. This supersedes the blanket "Priority and Flex are not supported for these models"
line elsewhere in this file for the GPT-6 family specifically: treat tier support as per-model, not blanket, going
forward.

GPT-6 Astra's `bedrock-mantle` endpoint is available in **both us-east-1 and us-west-2** (Standard in both;
Ultrafast in us-east-1 only). GPT-6 Sol, GPT-6 Luna, GPT-6.1 Sol, GPT-6.1 Terra, and GPT-6.3 Astra's `bedrock-mantle` is **us-east-1 only**. All
six additionally reach a broad set of commercial regions via `bedrock-runtime` CRIS (`us.` / `global.` prefixes),
matching the GPT-5.6 CRIS-breadth pattern. API support is NOT uniform across the six: GPT-6 Sol,
GPT-6 Luna, GPT-6.1 Sol, GPT-6.1 Terra, and GPT-6.3 Astra support `Responses`, `Chat Completions`, `Converse`, AND `Invoke` on
`bedrock-runtime` (Invoke is NOT available on `bedrock-mantle` for any of the six — mantle supports
only `Responses` and `Chat Completions` across the whole GPT-6/5.6 family). **GPT-6 Astra does NOT
support `Invoke` on either endpoint** — Astra's `bedrock-runtime` surface is `Responses`, `Chat
Completions`, and `Converse` only, and its `bedrock-mantle` surface is `Responses` and `Chat
Completions` only (no `Converse`, no `Invoke`). GPT-6.3 Astra's card, unlike GPT-6 Astra's, lists `Invoke` on
`bedrock-runtime`. Do not assume uniform API support across the GPT-6
family — verify per-model, per-endpoint on the model card before approving an `InvokeModel` call
path for any GPT-6 model.

### Client setup

Requires the OpenAI SDK at **>= 2.45.0**. The default client targets `bedrock-runtime` (`runtime_openai_cris`) and
auto-refreshes a short-term Bedrock token through a callable `api_key`:

```python
from aws_bedrock_token_generator import provide_token
from openai import OpenAI

region = "us-east-1"
client = OpenAI(
    base_url=f"https://bedrock-runtime.{region}.amazonaws.com/openai/v1",
    api_key=lambda: provide_token(region=region),
    max_retries=6,
)

response = client.responses.create(
    model="us.openai.gpt-5.6-terra",  # the CRIS inference-profile id, never the bare id, on runtime
    input="...",
    reasoning={"effort": "medium"},
)
```

Keep the API the source app already calls (`responses.create` or `chat.completions.create`); the runtime endpoint
serves both for these models.

**Mantle form (only when Design recorded a `mantle_selector`):** the `BedrockOpenAI` client targets
`bedrock-mantle` with the bare model id:

```python
from aws_bedrock_token_generator import provide_token
from openai import BedrockOpenAI

region = "us-east-1"
client = BedrockOpenAI(
    aws_region=region,
    bedrock_token_provider=lambda: provide_token(region=region),
    max_retries=6,
)

response = client.responses.create(
    model="openai.gpt-5.6-terra",
    input="...",
    reasoning={"effort": "medium"},
)
```

The alternative on either endpoint — `api_key=os.environ["AWS_BEARER_TOKEN_BEDROCK"]` — uses a key
that expires within 12 hours and is not refreshed. Do not recommend it for production.

**IAM:** on the mantle path, the managed policy `AmazonBedrockMantleInferenceAccess` grants what inference needs,
including `bedrock-mantle:CreateInference` and `bedrock-mantle:CallWithBearerToken` — `bedrock:InvokeModel` does not
authorize mantle calls. On the GPT-5.6 / GPT-5.5 / GPT-5.4 `bedrock-runtime` path the usual `bedrock:InvokeModel*`
against the CRIS inference-profile ARN applies, as for any other runtime model, and every runtime Responses /
Chat Completions target additionally needs `bedrock:InvokeModel` on the account's default project
(`arn:aws:bedrock:{region}:{account-id}:project/default`): the Responses API authorizes the default project
separately from the inference target
(<https://docs.aws.amazon.com/bedrock/latest/userguide/inference-responses-api.html>, read 2026-11-07), and the
GPT-5.6 Sol / Terra / Luna cards as well as the GPT-5.5 / GPT-5.4 cards (read 2026-11-07) repeat it for their
runtime CRIS ids. A Converse-only route needs no project grant.

**Reasoning effort:** the five GPT-5.x models accept `none`, `low`, `medium`, `high`, `xhigh`, `max`. Astra's card
does not enumerate these values; verify its accepted settings rather than inheriting the GPT-5.x list. Because these models reason
before responding, the model's output items (which may include reasoning items) must be passed back in the next
request for multi-turn and tool-calling flows.

---

## Regional Availability — Endpoint-Aware

**The mantle in-region matrix** (the in-region option for every proprietary GPT model; GPT-5.5 / GPT-5.4 rows
re-verified 2026-11-06):

| Model         | us-east-1 | us-east-2 | us-west-2 | us-gov-west-1 | us-gov-east-1 |
| ------------- | --------- | --------- | --------- | ------------- | ------------- |
| GPT-6 Astra   | yes       | —         | yes       | —             | —             |
| GPT-6 Sol     | yes       | —         | —         | —             | —             |
| GPT-6 Luna    | yes       | —         | —         | —             | —             |
| GPT-6.1 Sol   | yes       | —         | —         | —             | —             |
| GPT-6.1 Terra | yes       | —         | —         | —             | —             |
| GPT-6.3 Astra | yes       | —         | —         | —             | —             |
| GPT-5.6 Sol   | yes       | yes       | —         | —             | —             |
| GPT-5.6 Terra | yes       | yes       | yes       | yes           | yes           |
| GPT-5.6 Luna  | yes       | yes       | yes       | yes           | yes           |
| GPT-5.5       | yes       | yes       | —         | —             | —             |
| GPT-5.4       | yes       | yes       | yes       | yes           | —             |

GPT-5.6 Terra and Luna reached AWS GovCloud (US-West, US-East) in August 2026 — newer than the rest of this matrix.

**Astra runtime availability** (card re-read 2026-12-29): US Geo CRIS can be called from `us-east-1`, `us-east-2`, `us-west-1`,
`us-west-2`, `ca-central-1`, and `ca-west-1`. Global CRIS additionally supports `eu-central-1`, `eu-north-1`,
`eu-west-1`, `eu-west-2`, `eu-west-3`, `ap-northeast-1`, `ap-northeast-2`, `ap-northeast-3`,
`ap-south-1`, `ap-southeast-1`, `ap-southeast-2`, and `sa-east-1`. No EU/India Geo profile or
GovCloud region is listed on the Astra card. A Canada caller using US Geo still routes to the US.
GPT-6.3 Astra's card adds `ca-west-1` to the US Geo sources and lists Global CRIS from 31 commercial
Regions (every runtime Region on its card except `me-south-1`); it has no EU/India Geo profile or GovCloud Region either.
**GPT-6 Astra's mantle reach is us-east-1 and us-west-2; GPT-6 Sol, GPT-6 Luna, GPT-6.1 Sol, GPT-6.1 Terra, and GPT-6.3 Astra are us-east-1
only.** All six additionally reach broad commercial regions via `bedrock-runtime` CRIS (`us.` / `global.`
inference profiles), same as GPT-5.6 — a region outside the mantle matrix does not block the same-model path for
any GPT-6 model, it just means using the runtime endpoint with a CRIS id. The GPT-6 Sol, GPT-6 Luna and
GPT-6.1 Sol cards (re-read 2026-12-29) list US Geo sources `us-east-1`, `us-east-2`, `us-west-1`, `us-west-2`,
`ca-central-1` and `ca-west-1`; GPT-6 Sol and GPT-6 Luna also list Global CRIS from 31 commercial Regions.

**GPT-5.6 additionally reaches most commercial regions via `bedrock-runtime` CRIS** (Geo `us.`, plus `in.` and
`us-gov.` for Terra and Luna; Global `global.` inference profiles; the Sol card's runtime footprint spans 30+ regions). So a region outside the mantle
matrix does NOT make the same-model path unavailable for GPT-5.6 — it means using the runtime endpoint with a CRIS
id, with the data-residency implications of cross-region routing.

**GPT-5.5 / GPT-5.4 runtime availability** (model cards read 2026-11-06): US Geo CRIS (`us.openai.gpt-5.5` /
`us.openai.gpt-5.4`) can be called from `us-east-1`, `us-east-2`, `us-west-1`, `us-west-2`, `ca-central-1` and
`ca-west-1`. Global CRIS (`global.openai.gpt-5.5` / `global.openai.gpt-5.4`) is listed in those six plus
`mx-central-1`, every EU region (`eu-central-1/2`, `eu-north-1`, `eu-south-1/2`, `eu-west-1/2/3`), `ap-east-2`,
`ap-northeast-1/2/3`, `ap-south-1/2`, `ap-southeast-1` through `-7`, `il-central-1`, `me-central-1`, `me-south-1`,
`af-south-1` and `sa-east-1` (33 regions). No runtime in-region form and no EU/India Geo profile. The GPT-5.4
card (re-read 2026-12-29) also lists `us-gov.openai.gpt-5.4` for `us-gov-east-1` and `us-gov-west-1`; GPT-5.5
has no GovCloud runtime row. So the mantle matrix is no longer a hard gate for GPT-5.5 / GPT-5.4; only a strictly in-region
requirement outside the mantle matrix blocks the same-model path.

Verify current footprints per model card / `aws___get_regional_availability` (AWS MCP Server) — the CRIS lists move faster than this file.

## Pricing

GPT-5.x rates read off the model cards, 2026-08-31; Astra rates verified 2026-09-09. All rates per 1M tokens, Standard tier (Priority and Flex are NOT supported
for these models). Sol rates reflect the Aug 21, 2026 reduction (−20% input / −33% output vs launch rates), which
the AWS What's New announcement lists as promotional through at least Nov 21, 2026. **Pricing now has an
inference-option dimension:**

- **GPT-5.6 In-Region and Geo CRIS: 1.10x OpenAI's standard list price** (parity with OpenAI's _data residency_ tier).
- **Global CRIS: OpenAI's standard list price** — cost parity for the GPT-5.6 rates verified above, and only when the
  workload has no data-residency constraint.

So the honest cost statement is conditional, not flat: a same-model GPT-5.6 move on Global CRIS is
**cost-neutral**; the same move in-region or Geo is **~10% more expensive**. The GPT-5.5 / GPT-5.4 cards publish
**commercial In-Region pricing only** (no Geo/Global rows as of 2026-11-07; the cards say "Commercial In-Region
prices include a 10% fee over OpenAI rates"), so for them the ~10% premium is verified for the In-Region (mantle)
option alone — nothing establishes a Geo (`us.`) or Global CRIS price. For a GPT-5.5 / GPT-5.4 CRIS plan, source the
Geo/Global rate separately (the card's inference-option table or the Bedrock pricing page, with URL and read date)
or report the comparison unavailable; an In-Region rate used as a proxy is an **unverified planning assumption**,
labelled as such, and must not be turned into a verified premium or savings percentage. Never report parity for
them. The same Global-CRIS-is-cost-neutral / in-Region-and-Geo-is-~10%-more pattern applies to the GPT-6 family below.
Never state either number without stating the inference option it belongs to.

### GPT-6 Astra / Sol / Luna / 6.1 Sol / 6.3 Astra — short context (≤272K)

Read off each model's own AWS Bedrock model card (fetched 2026-10-10; GPT-6.3 Astra read 2026-12-18) and OpenAI's own pricing page
([developers.openai.com/api/docs/pricing](https://developers.openai.com/api/docs/pricing)). Global CRIS rates
equal OpenAI's own standard rates (stated explicitly on every GPT-6 model card); In-Region and Geo/US-CRIS carry
the familiar 10% premium.

| Model       | In-Region/Geo-CRIS (in · cache-write · cache-read · out) | Global CRIS (in · cache-write · cache-read · out) |
| ----------- | ---------------------------------------------------------- | ---------------------------------------------------- |
| GPT-6 Astra | 11.00 · 13.75 · 1.10 · 55.00                                | 10.00 · 12.50 · 1.00 · 50.00                         |
| GPT-6 Sol   | 2.20 · 2.75 · 0.22 · 11.00                                  | 2.00 · 2.50 · 0.20 · 10.00                           |
| GPT-6 Luna  | 0.11 · 0.1375 · 0.011 · 0.55                                | 0.10 · 0.125 · 0.01 · 0.50                           |
| GPT-6.1 Sol | 2.20 · 2.75 · 0.11 · 11.00                                  | 2.00 · 2.50 · 0.10 · 10.00                           |
| GPT-6.3 Astra | 8.80 · 11.00 · 0.44 · 44.00                               | 8.00 · 10.00 · 0.40 · 40.00                          |

GPT-6.1 Sol's cache-read rate is deeper (0.05x vs the 0.10x of GPT-6 Astra, Sol and Luna; GPT-6.3 Astra also
uses 0.05x) — this is the one real pricing differentiator between Sol and 6.1 Sol beyond the base model upgrade;
input/output are identical between the two.

### GPT-6 Astra / Sol / Luna / 6.1 Sol / 6.3 Astra — long context (>272K input; full request repriced)

| Model       | In-Region/Geo-CRIS (in · cache-write · cache-read · out) | Global CRIS (in · cache-write · cache-read · out) |
| ----------- | ---------------------------------------------------------- | ---------------------------------------------------- |
| GPT-6 Astra | 22.00 · 27.50 · 2.20 · 82.50                                | 20.00 · 25.00 · 2.00 · 75.00                         |
| GPT-6 Sol   | 4.40 · 5.50 · 0.44 · 16.50                                  | 4.00 · 5.00 · 0.40 · 15.00                           |
| GPT-6 Luna  | 0.22 · 0.275 · 0.022 · 0.825                                | 0.20 · 0.25 · 0.02 · 0.75                            |
| GPT-6.1 Sol | 4.40 · 5.50 · 0.22 · 16.50                                  | 4.00 · 5.00 · 0.20 · 15.00                           |
| GPT-6.3 Astra | 17.60 · 22.00 · 0.88 · 66.00                              | 16.00 · 20.00 · 0.80 · 60.00                         |

Context window is **1.05M tokens** for all five models (confirmed on every model card); a workload above 272K
context must be priced at this long-context tier. Max output tokens: 128,000 (GPT-6 Astra, Sol, Luna) / 131,072
(6.1 Sol) / 130,000 (6.3 Astra).

Astra cache-write rates use a **30-minute cache-write** window. Verify the source
provider rate before claiming savings or parity for the selected context tier.

### GPT-5.6 — short context (272K)

| Model | In-Region / Geo (in · out) | Global CRIS (in · out) | Cache write / read (In-Region) |
| ----- | -------------------------- | ---------------------- | ------------------------------ |
| Sol   | 4.40 · 22.00               | 4.00 · 20.00           | 5.50 / 0.44                    |
| Terra | 2.20 · 13.20               | 2.00 · 12.00           | 2.75 / 0.22                    |
| Luna  | 0.22 · 1.32                | 0.20 · 1.20            | 0.275 / 0.022                  |

### GPT-5.6 — long context (>272K input): 2.0x input / 1.5x output of short-context, per option

| Model | In-Region / Geo (in · out) | Global CRIS (in · out) |
| ----- | -------------------------- | ---------------------- |
| Sol   | 8.80 · 33.00               | 8.00 · 30.00           |
| Terra | 4.40 · 19.80               | 4.00 · 18.00           |
| Luna  | 0.44 · 1.98                | 0.40 · 1.80            |

A workload above 272K context must be priced at the long-context tier.

### GPT-5.5 / GPT-5.4 — In-Region pricing only; short- and long-context tiers (model cards read 2026-11-06)

The cards publish only the commercial In-Region inference option (the `us.` / `global.` runtime CRIS ids exist but
carry no separate price row). A `runtime_openai_cris` plan priced from this table is an unverified planning
assumption, not a verified rate — `bedrock_pricing.lookup()` returns `available: false` for these CRIS ids on
purpose. Long-context rates apply to all input and output tokens of a request above 272K input tokens.

| Model   | Short context ≤272K (in · cache read · out) | Long context >272K (in · cache read · out) | Notes                                    |
| ------- | ------------------------------------------- | ------------------------------------------ | ---------------------------------------- |
| GPT-5.5 | 5.50 · 0.55 · 33.00                         | 11.00 · 1.10 · 49.50                       | no cache-write rate published            |
| GPT-5.4 | 2.75 · 0.275 · 16.50                        | 5.50 · 0.55 · 24.75                        | GovCloud (US-West) short: 3.30 · 0.33 · 19.80 (price list, authoritative; card still lists 3.375 · 0.3375 · 20.25 — live conflict) |

> **The Luna "blog discrepancy" resolved differently than first recorded.** The AWS News Blog's 0.20 / 1.20 is not
> an error — it is the **Global CRIS** rate, now published on the Luna card. An earlier revision of this file said
> global pricing was unpublished and treated the blog figure as wrong; both statements are corrected here.
> Separately, the **AWS Price List API still carries no GPT-5.x rows** (checked 2026-08-04):
> a missing or empty price-list result must not be read as "model unavailable."

### Prompt caching — GPT-5.6 details

For GPT-6.1 Terra, use its dedicated price table above and its model card's API-specific caching rules; do not inherit the GPT-5.6 prefix, breakpoint, or quota-exemption rules.

Astra separately lists implicit and explicit caching on mantle Responses, with rates above, and implicit
caching on every runtime API and on mantle Chat Completions (card re-read 2026-12-29).
Its card does not establish the GPT-5.6 minimum-prefix, breakpoint, or quota-exemption rules below.

Listed as a supported feature on the GPT-5.6 Sol/Terra/Luna model cards and on all six GPT-6 model cards (Astra,
Sol, Luna, 6.1 Sol, 6.1 Terra, 6.3 Astra — confirmed by the cache-write/cache-read columns in the GPT-6 pricing tables above). The
GPT-5.5 and GPT-5.4 cards (read 2026-11-06) list **implicit prompt caching on `bedrock-runtime` Responses only**
(automatic, no request parameters) with a cache-read rate and no cache-write rate; explicit caching is unsupported
and the mantle feature list carries client-side tool calling in that slot instead. Do not assume caching on
5.5/5.4 mantle, and do not inherit the GPT-5.6 prefix/breakpoint rules below for them.

| Property          | Value                                                        |
| ----------------- | ------------------------------------------------------------ |
| Cached input read | 90% discount vs uncached input                               |
| Cache write       | 1.25x the uncached input rate                                |
| Minimum prefix    | 1,024 tokens (below this nothing caches, `cached_tokens`= 0) |
| Breakpoints       | up to 4 per request                                          |
| Retention         | at least 30 minutes                                          |
| Modes             | implicit (on by default) and explicit (cache breakpoints)    |

Explicit mode uses `prompt_cache_options={"mode": "explicit"}` plus a `prompt_cache_breakpoint` on the content block
ending the reusable prefix; a stable `prompt_cache_key` improves match reliability. Cached input tokens **do not
count against the input-TPM quota**, which compounds the benefit at scale.

---

## Quotas

**Astra runtime:** the model card specifies TPM accounting with **10x output-token burndown**.
Do not reuse the GPT-5.x mantle quota accounting below for Astra without verifying its quota rules.

Inference on `bedrock-mantle` is governed by **two per-model, per-region quotas: input tokens per minute and output
tokens per minute. There is no requests-per-minute quota.** Exceeding a TPM quota returns HTTP 429.

This corrects two claims that were previously applied to all Mantle traffic in this plugin:

- There is **no shared 10,000 RPM account limit** governing these models — the quota dimension is TPM, per model,
  per region.
- "Switch to `bedrock-runtime`" is **not a free throughput escape hatch**. For GPT-5.6, GPT-5.5 and GPT-5.4 the
  runtime path exists (CRIS only; see Access Paths above — GPT-5.5 / GPT-5.4 re-verified 2026-11-06), so moving
  there is a legitimate option — but treat it as an endpoint/architecture choice with its own quota family and
  residency implications.

The supported mitigations are: exponential backoff with a bounded retry count (`max_retries` on the OpenAI SDK),
spreading load across minutes rather than bursting, ramping request rate gradually, and prompt caching (cached input
is exempt from the input-TPM quota). For sustained volume beyond that, pursue a quota increase.

The model cards now state tier support in text: pricing shown is Standard, and **Priority and Flex are not
supported for these models**. Do not recommend Flex as a cost lever for any GPT model here; Reserved is
account-level via the AWS account team.

---

## Features With No Bedrock Equivalent

These are the remaining legitimate reasons to keep a workload on OpenAI's own API. Cost is no longer one of them.

| OpenAI capability                                                           | Status on Bedrock                                                 |
| --------------------------------------------------------------------------- | ----------------------------------------------------------------- |
| Realtime API                                                                | No equivalent                                                     |
| Image generation (gpt-image)                                                | Not an OpenAI model on Bedrock; use Stability AI (see lifecycle)  |
| Whisper (STT) / TTS                                                         | Amazon Transcribe / Polly — different service, API, pricing model |
| Embeddings (`text-embedding-3-*`)                                           | No OpenAI embedding model on Bedrock; use Titan Embeddings v2     |
| Assistants API with file search, vector stores, code interpreter            | No direct equivalent — see the decision tree in the mapping guide |
| A model not in the catalog above (GPT-4o, o-series, `*-Pro`, GPT-5/5.1/5.2) | No same-model target; cross-family or upgrade required            |

**Data handling:** OpenAI models on Bedrock run under OpenAI's third-party terms. Classifier-flagged traffic for
OpenAI models (except the open-weight `gpt-oss` family) is retained up to 30 days for automated abuse detection;
retained inputs/outputs are stored and processed within the AWS boundary, are **not** shared with OpenAI, and
prompts/completions are not used to train the models. Calls run under the customer's IAM policies, inside their VPC,
logged to CloudTrail, and in-region inference keeps data in-region. **ZDR (retention mode `none`) is not the default
for OpenAI models:** it becomes available only after **OpenAI ZDR** enrollment (preview; per Region/endpoint at org
scope); **OpenAI Private Safety Processing (PSP)** (preview) instead keeps review inside a customer-managed S3 bucket
with your own KMS key under the `default` mode; and **GPT-6 Cyber cannot use ZDR at all**. `abuse-detection.html` is
the authoritative list of which OpenAI models require retention. For the full provider-agnostic retention-mode
taxonomy and the account/project/Region/endpoint scope, see `ai-security-core.md` § Data-retention posture (ZDR)
in the skills that vendor that file.

**Codex on Bedrock: the agent, not a model.** OpenAI's Codex coding agent can send its model requests to Bedrock
with the GPT-5.6 models (Sol, Terra, Luna): runtime CRIS ids such as `us.openai.gpt-5.6-sol`, or the bare mantle id
([AWS Machine Learning Blog, 2026-11-11](https://aws.amazon.com/blogs/machine-learning/openai-codex-on-amazon-bedrock/)).
There is no separate Codex model on Bedrock: it is not on the
[OpenAI model card index](https://docs.aws.amazon.com/bedrock/latest/userguide/model-cards-openai.html) (checked
2026-11-16), and no Codex rate exists on the Bedrock pricing page or in `references/vendored/ai/bedrock-pricing-cache.md`.
So a coding-agent source that keeps the Codex agent is a same-model GPT-5.6 plan, priced at the GPT-5.6 model it
calls. A source that calls a Codex-specific API model has no same-model target: treat it as "a model not in the
catalog above" (see the table in this section), plan a cross-family target (GPT-5.6 Sol / Terra are the coding-agent
tier fits) and price that target, or report `pricing_source: "unverified"` with no dollar figure. Never attach a
Codex rate to an estimate.

---

## Refresh Checklist

This model family is moving fast (two GA waves and a repricing inside 10 weeks). On each refresh:

1. Re-read the [OpenAI model card index](https://docs.aws.amazon.com/bedrock/latest/userguide/model-cards-openai.html)
   for models added or removed, and each per-model card for lifecycle state and EOL date.
2. Recheck the region matrix AND the CRIS footprints for every proprietary GPT model — the runtime/CRIS path
   usually covers a region outside the mantle matrix; only a strictly in-region requirement there is blocking.
3. Recheck rates on the Bedrock pricing page OpenAI tab, and resolve any row still marked _unverified_.
4. Recheck whether the Price List API has gained GPT-5.x coverage; if it has, drop the caveat above and let
   `estimate-ai.md` price these models from the MCP.
5. Recheck whether Chat Completions and `bedrock-runtime` support have been added or clarified.
6. Feed any lifecycle change into `ai-model-lifecycle.md` and any Bedrock rate change into
   `references/vendored/ai/bedrock-pricing-cache.md` through its canonical shared source.
7. **Re-verify within 14 days of any merge touching this file.** Item 5's prediction fired on 2026-08-21: between
   2026-08-10 and 2026-08-21 the GPT-5.6 family gained a `bedrock-runtime`/CRIS path, published Global CRIS pricing
   at standard-price parity, and listed Chat Completions/Converse as supported — invalidating three of this file's
   then-central claims in under two weeks. This family moves faster than a normal refresh cadence.
8. **2026-10-10 refresh — GPT-6 family added.** GPT-6 Astra (GA Sep 8, 2026), GPT-6 Sol and GPT-6 Luna (GA Sep 22,
   2026), and GPT-6.1 Sol (GA Sep 29, 2026) are all confirmed on Bedrock with their own model cards and pricing
   tables. New discovery this refresh: a 6x-Standard **Ultrafast** service tier on Astra and 6.1 Sol only (Sol and
   Luna remain Standard-only) — the first new tier shape since this file started tracking the family.
9. **2026-11-06 refresh — GPT-5.5 / GPT-5.4 re-read.** Item 5 fired again: both cards now list `bedrock-runtime`
   (Responses, Chat Completions, Converse via `us.` / `global.` CRIS ids; no in-region runtime form), Chat
   Completions on `bedrock-mantle`, a 1,050,000-token context window with 128,000 max output, a long-context
   (>272K) price tier, implicit prompt caching on runtime Responses, and a GovCloud (US-West) GPT-5.4 rate of
   3.375 · 20.25. Earlier "mantle-only / no CRIS / 272K / no long-context tier" claims for these two models were
   stale and are corrected throughout this file.
10. **2026-12-17 refresh — GPT-5.4 GovCloud rate re-verified against the price list.** The proprietary OpenAI
    models are now in the AWS Price List API; the GPT-5.4 GovCloud (US-West) short-context rate reads 3.30 · 0.33 ·
    19.80 per 1M tokens (service `AmazonBedrock`, region us-gov-west-1, usage types
    `UGW1-openai.gpt-5.4-mantle-{input,output,cache-read}-tokens-standard`, publication 2026-12-11). The GPT-5.4
    model card, read the same day, still lists 3.375 · 0.3375 · 20.25 (the figure item 9 recorded on 2026-11-06).
    The two AWS sources disagree — a live card-vs-price-list conflict, like GPT-5.6 Sol. The price list is
    authoritative for the billed rate, so the cached GovCloud rate is 3.30 · 0.33 · 19.80; the table above and
    `bedrock-pricing.json` carry the price-list figure.
