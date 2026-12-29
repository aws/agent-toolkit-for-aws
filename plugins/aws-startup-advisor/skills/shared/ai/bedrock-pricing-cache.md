# Amazon Bedrock Pricing Cache

**Last updated:** 2026-12-07 (2026-12-18: GPT-6.3 Astra rows added from its model card, no other rate re-read; rate re-verify 2026-12-07 against the AWS Price List API, services `AmazonBedrock` and `AmazonBedrockFoundationModels`, us-east-1 and us-east-2, price-list publications 2026-12-03 / 2026-12-04, Stability AI read for us-west-2: Stable Image Ultra $0.08 → $0.14 and Stable Diffusion 3.5 Large $0.065 → $0.08 per image; GPT-5.6 Sol kept at its model-card rate, with the price-list difference recorded under OpenAI on Bedrock; every other rate the price list carries is unchanged. Not re-read: rows outside us-east-1 / us-east-2 on-demand (GovCloud, Sydney, the Oregon customization and provisioned-throughput tables, other-Region examples) and rows the price list does not carry (Claude Sonnet 4.5 long context, the ‡ batch rates). Lifecycle Status re-verify 2026-12-07 against the legacy lifecycle page: Claude Opus 4.5 → legacy (Legacy since 2026-11-23, EOL 2027-05-23); lifecycle notes added to the Llama 3, Llama 3.1 and Mistral rate tables for the Legacy models they price (EOL 2027-03-30); the Jamba 1.5 rows → `EOL (2026-11-26)`, because their EOL date has passed; the page still lists them under a scheduled EOL date, and `ai-model-lifecycle.md` treats the EOL date as authoritative and lists them under Removed; model cards for models launched on or after 2026-09-07 were not re-read. Prior lifecycle Status re-verify 2026-11-09 against the legacy lifecycle page and model cards: Gemma 3 4B/12B/27B and MiniMax M2/M2.1 → legacy (EOL 2027-03-30); DeepSeek-V3.1 region note removed (eight Regions on its card); Nova 2 Pro → restricted — still a gated preview for Nova Forge customers with no Bedrock model card, so it is never a recommended or backup target; rates unchanged. Prior re-verify 2026-10-26: Stable Image Core N. Virginia source note, Titan Text Embeddings v2 lifecycle check, GPT-6 Luna card re-verify incl. the 272K short/long boundary, Sonnet 5.5 Geo note; added Claude Sonnet 5.5 / Haiku 5.5 Global+Geo rows and DeepSeek V3.2 quick-ref from Bedrock pricing US East (Ohio) + model cards; Haiku 5.5 ≤100K / >100K long-context tiers + cache; lifecycle Status refresh — Claude Sonnet 4 → past EOL; Opus 4.1 → excluded; Llama 4 Maverick/Scout, Llama 3.3 70B, DeepSeek-R1/V3.1, Claude Sonnet 4.5 → legacy; Marengo 3.0 replacement scoped to non-Seoul; other rates unchanged from the 2026-10-05 pricing re-verify)
**Region:** us-east-1
**Currency:** USD
**Accuracy:** ±15-25% for AI/Bedrock models and services (sourced from public pricing pages)

> Prices may vary by region and change over time. Use for estimation only; there is no live pricing lookup — for the latest rates, check the public AWS pricing pages (e.g. https://aws.amazon.com/bedrock/pricing). **Amazon Nova** figures often reference **US East (Ohio)** and **inference mode** (global vs geo); retain those qualifications when estimating.
> **Staleness warning:** If today's date is more than 30 days after the **Last updated** date above, treat AI model prices as potentially stale (±15-25% accuracy may widen). When staleness is detected, keep `pricing_source.status: "cached"` (the schema enum is `cached | cached_fallback | unavailable` — there is no `cached_stale` status) and record the staleness in the dedicated `pricing_source.fallback_staleness` object: set `is_stale: true` and `staleness_warning: "Pricing cache is more than 30 days old — AI model prices may have changed. Verify against [aws.amazon.com/bedrock/pricing](https://aws.amazon.com/bedrock/pricing/)."` Surface that same warning to the user in the estimate output.
>
> **Lifecycle is not a cached price field.** The `Status` column below is a dated snapshot, not permission to skip the lifecycle check. Before selecting any model, call `GetFoundationModel` or `ListFoundationModels` and read `modelLifecycle.status`. For a model launched on or after 2026-09-07, also read its model card: its Legacy period may be 45 days rather than 6 months, and it will never appear in the Legacy/EOL table. See `vendored/ai/ai-model-lifecycle.md`.

---
## Bedrock Models (On-Demand)

**Opus selection policy:** Recommend Opus 5.5 for new Opus migration targets. Opus 4.8
rates are retained for existing deployments only; do not recommend it as a new target
or automatic fallback. The separately documented Opus 4.6 Batch exception remains.

**Opus 5.5 rates verified: 2026-09-24.** Source: AWS Price List API, service
`AmazonBedrockFoundationModels`, filter `servicename = Claude Opus 5.5 (Amazon Bedrock Edition)`
and the source `regionCode`; see [Bedrock pricing](https://aws.amazon.com/bedrock/pricing/).
The Opus 5.5 rows below are Standard on-demand, per 1M tokens: Global **$4/$20**;
commercial Geo and Mantle in-region **$4.40/$22**; GovCloud **$4.80/$24**.
For example, us-east-1 input/output SKUs are `KVG5FBPDJPKF5TJY` / `MWH4TD2A4D5CEBAP`
(Global) and `J9QFZT8WAQABG9ZX` / `FCRGDQ596BG7EQKH` (Geo/Mantle).
The [model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-opus-5-5.html) lists Active lifecycle, 1M context, 128K output,
and **no Batch**. Runtime uses `us.`/`eu.`/`au.`/`jp.` Geo or `global.` CRIS,
or the bare ID in `eu-west-2` (in-region model-card and pricing verification: 2026-10-03);
Global is not available in GovCloud. Mantle uses the bare ID only in `us-east-1`,
`ap-southeast-4`, and `us-gov-west-1`. Choose the price row by region and inference
profile; a generic model name alone is insufficient. Other cache rows retain the
full-cache date at the top of this file.

**Anthropic Claude (Standard on-demand)** figures below match **US East (N. Virginia)** on [Amazon Bedrock pricing](https://aws.amazon.com/bedrock/pricing/) as of cache refresh. **Recommend defaults (new migrations):** Claude Sonnet 5 (flagship), Claude Opus 5.5 (demanding reasoning), Claude Haiku 5.5 (cost/speed). Do not default to any Claude Fable / Mythos frontier model (Fable 5, Fable 5.1, and successors). **Claude Fable 5** and **Claude Fable 5.1** (GA Sep 1, 2026) are the most expensive Anthropic models (Mythos-class). Fable 5 is $10/$50 per 1M tokens, Global/base. Fable 5.1 is served via CRIS only (no in-region/bare-id form), with two supported profiles: **Global** (`global.anthropic.claude-fable-5-1`) at $10/$50 — supported from commercial `us-east-1` and a real option when there is no residency constraint — and **Geo US** (`us.anthropic.claude-fable-5-1`) at $11/$55 (~10% above Global), for workloads with US-only residency requirements. Quote whichever profile matches the actual deployment target; do not default to Geo pricing for a Global deployment. Fable 5.1's cache read is $0.25 (Global; 0.025x of Global input) or $0.275 (Geo); Fable 5's cache read is $1.00 (Global). Bedrock lists no batch rate for either. **Claude Fable 5.2** (launched Nov 9, 2026; Active; 1M context) is priced **below** Fable 5 / 5.1 and is also CRIS only, with two profiles: **Global** (`global.anthropic.claude-fable-5-2`) at $8/$40 and **Geo US** (`us.anthropic.claude-fable-5-2`) at $8.80/$44; its cache read is $0.20 (Global) or $0.22 (Geo), and Bedrock lists no batch rate for it. All three are Anthropic **Covered Models**: using them requires opting the account into the `aws_review` data-retention mode. In-region (non-CRIS) access for Fable 5.1 exists only in AWS GovCloud (US); Fable 5.2's model card lists no In-Region endpoint. Claude Mythos 5.1 is a gated Preview for vetted cyber/bio research organizations and is not a migration target. **Claude Opus 4.8** keeps the same $5/$25 rate as Opus 4.6/4.7. **Claude Sonnet 5** launched June 30 at $2/$10; that launch rate became the standard price on Sep 1, 2026 (the scheduled increase to $3/$15 was cancelled), so Sonnet 5 is now both newer and cheaper than Sonnet 4.6 ($3/$15). **Claude Opus 4.7** lists the same headline on-demand input/output as **Opus 4.6** on that page; confirm **batch** availability per model (Opus 4.7 batch was **not** listed on the global cross-region table when this row was added). **Claude Opus 4.1** entered **Legacy** on Jul 8, 2026 (EOL Jan 8, 2027). **Batch**, **prompt cache** (5m / 1h write + cache read), and **geo / in-region cross-region** rows on that page can differ; e.g. **US East (Ohio)** cross-region inference for Claude Sonnet 4.6 is listed at **$3.30 / $16.50** per 1M input/output (≈10% above N. Virginia). Long-context SKUs **do not** all use the same multiplier: **Sonnet 4.6** and **Opus 4.6** long-context modes share the same on-demand rates as the non–long-context rows on the standard table; **Sonnet 4.5** and **Sonnet 4** long-context rows are priced higher on that same table.

> **Geo vs. Global inference pricing.** Sonnet 5, Opus 4.8, Sonnet 4.6, and Haiku 4.5 cannot be
> invoked on-demand with their bare model ID in **US regions** on `bedrock-runtime` — they require
> a cross-Region inference profile ID there (see
> `llm-to-bedrock/references/helpers/bedrock-known-fixes/references/bedrock-inference-profile-model-id.md`).
> This is per-model and per-region, not universal: Haiku 4.5's model card states the bare ID is
> never supported for on-demand throughput on any `bedrock-runtime` region. Sonnet 5 and Sonnet
> 4.6, by contrast, DO support true in-Region (bare-ID) invocation — but only from **eu-west-2
> (London)**; every US region (and every other region checked) shows In-Region unsupported for
> both models. Opus 4.8 behaves like Haiku 4.5: no in-Region support anywhere. Confirm the
> target model's actual In-Region/Geo/Global support table on its model card before assuming
> either outcome.
>
> The **Geo** profile (`us.`/`eu.`/`au.`/`jp.`/`in.` prefix) carries a ~10% price premium over
> **Global** (`global.` prefix) — the US East (Ohio) cross-region row cited above for Sonnet 4.6
> ($3.30/$16.50) is this same Geo premium. AWS documents Global cross-Region inference as saving
> "approximately 10%... compared to geographic cross-Region inference." The table below's bare-id
> rows are the **Global/base** rate; for a **Geo** (`us.`-prefixed) deployment, multiply
> input/output by 1.10 — Sonnet 5 and Sonnet 5.5 Geo are $2.20/$11.00 (Sonnet 5.5 Geo is listed directly on the pricing table, not derived), Opus 4.8 Geo is $5.50/$27.50, Sonnet 4.6
> Geo is $3.30/$16.50, Haiku 4.5 Geo is $1.10/$5.50. The per-profile source of truth is
> `bedrock-pricing.json` (in this directory): it keys each model's verified rate by inference
> profile prefix (`bare` = Global/base, `us`, `eu`, `global`, ...) and lists long-context tiers.
> Read the rate from that file, not this table, when a migration plan pins a specific inference
> profile. A prefix that file does not price is unverified; do not derive it with the 1.10
> multiplier. Every model id this table lists must agree with that file
> (`tests/test_bedrock_pricing_data.py`).
>
> Opus 5.5 rows already specify Global, Geo, Mantle, London, Seoul or GovCloud pricing; do not apply another 1.10 multiplier.

**Sonnet 5.5 / Haiku 5.5 (`anthropic.claude-sonnet-5-5` / `anthropic.claude-haiku-5-5` on Bedrock), rates verified 2026-10-25.** Source: [Amazon Bedrock pricing](https://aws.amazon.com/bedrock/pricing/), Anthropic models table, Global and Geo/In-region Cross-region Inference, US East (Ohio); model cards confirm Active lifecycle and 1M context. Per 1M tokens — **Sonnet 5.5** Global: input $2.00, output $10.00, 5m cache write $2.50, 1h cache write $4.00, cache read $0.10; Geo (US): $2.20 / $11.00, 5m $2.75, 1h $4.40, cache read $0.11. The bare ID as the London in-Region runtime endpoint (eu-west-2; model card re-read 2026-12-29) bills $2.20 / $11.00, cache read $0.11 (AWS Price List, `AmazonBedrockFoundationModels` eu-west-2 Standard, verified 2026-12-29); `bedrock-pricing.json` carries it as an eu-west-2 `region_rates` row. **Haiku 5.5** uses **tiered long-context pricing** at a **100,000-token prompt boundary** ([model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-5-5.html#model-card-anthropic-claude-haiku-5-5-pricing); Bedrock pricing "Claude Haiku 5.5 - Long Context" row). Prompt length counts all input tokens including cache reads and cache writes. When the prompt exceeds 100,000 tokens, the higher Long Context rates apply to the **whole qualifying request** (input, output, and cache read/write) — not only the tokens past the boundary. Per 1M tokens — **≤100K** Global: input $0.10, output $0.50, 5m cache write $0.125, 1h cache write $0.20, cache read $0.01; US Geo: $0.11 / $0.55, 5m $0.1375, 1h $0.22, cache read $0.011. **>100K** Global: $0.50 / $2.50, 5m $0.625, 1h $1.00, cache read $0.05; US Geo: $0.55 / $2.75, 5m $0.6875, 1h $1.10, cache read $0.055. When per-request prompt size is unknown, do **not** silently quote the ≤100K row — follow the existing unavailable / dual-scenario handling in `estimate-ai.md` (flag `pricing_tier: "approximate — request-size distribution unknown"` and present both ≤100K and >100K rows, or set `pricing_source: "unavailable"`). Batch is N/A for both Sonnet 5.5 and Haiku 5.5. **Cache-read note:** Sonnet 5.5 cache read is reduced 50% from the prior rate starting October 7, 2026 (prior Global $0.20). Sonnet 5 keeps its own $0.20 Global cache-read row. Do not silently reuse Sonnet 5 or Haiku 4.5 rates for 5.5 estimates. Read the [Sonnet 5.5 migration guide](https://platform.claude.com/docs/en/models/sonnet-5-5/migration-guide) before recommending Sonnet 5.5 request/response handling.

**GPT-6.1 Terra rates verified 2026-11-02.** Source: [AWS model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-1-terra.html).
The quick-reference row is Standard pricing for requests with at most 272,000 input tokens,
using Mantle in-region in us-east-1 or runtime US Geo CRIS. Global CRIS is $1.00/$5.00
per 1M input/output tokens. Above 272,000 input tokens, reprice the full request:
In-Region/US Geo $2.20/$8.25, Global $2.00/$7.50. The context window is 1,050,000 tokens,
not 272K. Cache write/read rates per 1M tokens are $1.375/$0.055 (short In-Region/Geo),
$1.25/$0.05 (short Global), $2.75/$0.11 (long In-Region/Geo), and $2.50/$0.10 (long Global).
Cache writes retain the prefix for 30 minutes. These rates already include the applicable
inference-option premium; do not apply another 1.10 multiplier. If request-size distribution
is unknown, show both context scenarios or mark the estimate unavailable. Source-provider
prices require separate verification; do not infer them from these Bedrock rates.

### Multi-provider quick reference (per 1M tokens)

See `vendored/ai/ai-model-lifecycle.md` for lifecycle details. **Do not recommend Legacy models for new migrations.** Rows whose Status is `restricted (…)` are never `recommended_model` / `backup_model` and never a default (Covered Models, gated previews). A Covered Model's `restricted` string is the human-readable flag; its structured zero-data-retention classification (`allowed_modes`) lives in `vendored/ai/ai-model-lifecycle.md` § Data-retention eligibility, which the Design ZDR filter reads.

| Model                            | Model ID                                 | Provider  | Input $/1M | Output $/1M | Context | Tier      | Status                                                       |
| -------------------------------- | ---------------------------------------- | --------- | ---------- | ----------- | ------- | --------- | ------------------------------------------------------------ |
| Claude Fable 5                   | anthropic.claude-fable-5                 | Anthropic | 10.00      | 50.00       | 1M      | frontier  | restricted (Covered Model; `aws_review` opt-in)              |
| Claude Fable 5.1                 | global.anthropic.claude-fable-5-1        | Anthropic | 10.00      | 50.00       | 1M      | frontier  | restricted (Covered Model; `aws_review` opt-in; CRIS only; Global rate shown — see note below for the `us.` Geo alternative at $11/$55) |
| Claude Fable 5.2 (Global)        | global.anthropic.claude-fable-5-2        | Anthropic | 8.00       | 40.00       | 1M      | frontier  | restricted (Covered Model; `aws_review` opt-in; CRIS only; Global CRIS) |
| Claude Fable 5.2 (US Geo)        | us.anthropic.claude-fable-5-2            | Anthropic | 8.80       | 44.00       | 1M      | frontier  | restricted (Covered Model; `aws_review` opt-in; CRIS only; US Geo) |
| Claude Sonnet 5                  | anthropic.claude-sonnet-5                | Anthropic | 2.00       | 10.00       | 1M      | flagship  | active ($2/$10 made the standard price Sep 1, 2026)          |
| Claude Sonnet 5.5 (Global)       | global.anthropic.claude-sonnet-5-5       | Anthropic | 2.00       | 10.00       | 1M      | flagship  | active (Global CRIS; ACTIVE per model card; source US East (Ohio) pricing table) |
| Claude Sonnet 5.5 (US Geo)       | us.anthropic.claude-sonnet-5-5           | Anthropic | 2.20       | 11.00       | 1M      | flagship  | active (US Geo; source US East (Ohio) pricing table)         |
| Claude Opus 5.5 (Global)          | global.anthropic.claude-opus-5-5         | Anthropic | 4.00       | 20.00       | 1M      | premium   | active (Global CRIS; no Batch; verified 2026-09-24)                      |
| Claude Opus 5.5 (US Geo)          | us.anthropic.claude-opus-5-5             | Anthropic | 4.40       | 22.00       | 1M      | premium   | active (commercial US Geo; no Batch; verified 2026-09-24)                |
| Claude Opus 5.5 (EU Geo)          | eu.anthropic.claude-opus-5-5             | Anthropic | 4.40       | 22.00       | 1M      | premium   | active (EU Geo; no Batch; verified 2026-09-24)                           |
| Claude Opus 5.5 (AU Geo)          | au.anthropic.claude-opus-5-5             | Anthropic | 4.40       | 22.00       | 1M      | premium   | active (AU Geo; no Batch; verified 2026-09-24)                           |
| Claude Opus 5.5 (JP Geo)          | jp.anthropic.claude-opus-5-5             | Anthropic | 4.40       | 22.00       | 1M      | premium   | active (JP Geo; no Batch; verified 2026-09-24)                           |
| Claude Opus 5.5 (Mantle)          | anthropic.claude-opus-5-5                | Anthropic | 4.40       | 22.00       | 1M      | premium   | active (commercial Mantle Messages; no Batch; verified 2026-09-24)       |
| Claude Opus 5.5 (London in-region) | anthropic.claude-opus-5-5 | Anthropic | 4.40 | 22.00 | 1M | premium | active (eu-west-2 runtime only; no Batch; verified 2026-10-03) |
| Claude Opus 5.5 (Seoul in-region) | anthropic.claude-opus-5-5 | Anthropic | 4.40 | 22.00 | 1M | premium | active (ap-northeast-2 runtime only; no Batch; AWS Price List AmazonBedrockFoundationModels APN2 standard, verified 2026-12-29) |
| Claude Opus 5.5 (GovCloud Geo)    | us.anthropic.claude-opus-5-5             | Anthropic | 4.80       | 24.00       | 1M      | premium   | active (us-gov-east-1/us-gov-west-1 only; no Batch; verified 2026-09-24) |
| Claude Opus 5.5 (GovCloud Mantle) | anthropic.claude-opus-5-5                | Anthropic | 4.80       | 24.00       | 1M      | premium   | active (us-gov-west-1 Mantle only; no Batch; verified 2026-09-24)        |
| Claude Opus 4.8                  | anthropic.claude-opus-4-8                | Anthropic | 5.00       | 25.00       | 200K    | premium   | active                                                       |
| Claude Sonnet 4.6                | anthropic.claude-sonnet-4-6              | Anthropic | 3.00       | 15.00       | 200K    | flagship  | active                                                       |
| Claude Sonnet 4.6 — Long Context | anthropic.claude-sonnet-4-6              | Anthropic | 3.00       | 15.00       | 200K+   | flagship  | active                                                       |
| Claude Opus 4.6                  | anthropic.claude-opus-4-6-v1             | Anthropic | 5.00       | 25.00       | 200K    | premium   | active                                                       |
| Claude Opus 4.6 — Long Context   | anthropic.claude-opus-4-6-v1             | Anthropic | 5.00       | 25.00       | 200K+   | premium   | active                                                       |
| Claude Opus 4.5                  | —                                        | Anthropic | 5.00       | 25.00       | 200K    | premium   | legacy (EOL May 23, 2027)                                    |
| Claude Sonnet 4.5                | anthropic.claude-sonnet-4-5-20250929-v1:0 | Anthropic | 3.00       | 15.00       | 200K    | flagship  | legacy (EOL Apr 8, 2027)                                     |
| Claude Sonnet 4.5 — Long Context | anthropic.claude-sonnet-4-5-20250929-v1:0 | Anthropic | 6.00       | 22.50       | 200K+   | flagship  | legacy (EOL Apr 8, 2027)                                     |
| Claude Haiku 4.5                 | anthropic.claude-haiku-4-5-20251001-v1:0 | Anthropic | 1.00       | 5.00        | 200K    | fast      | active                                                       |
| Claude Haiku 5.5 (Global)        | global.anthropic.claude-haiku-5-5        | Anthropic | 0.10       | 0.50        | ≤100K   | fast      | active (Global CRIS; ≤100K prompt) |
| Claude Haiku 5.5 (Global) — Long Context | global.anthropic.claude-haiku-5-5 | Anthropic | 0.50       | 2.50        | 100K+   | fast      | active (Global CRIS; >100K prompt — whole request at LC rates) |
| Claude Haiku 5.5 (US Geo)        | us.anthropic.claude-haiku-5-5            | Anthropic | 0.11       | 0.55        | ≤100K   | fast      | active (US Geo; ≤100K prompt) |
| Claude Haiku 5.5 (US Geo) — Long Context | us.anthropic.claude-haiku-5-5   | Anthropic | 0.55       | 2.75        | 100K+   | fast      | active (US Geo; >100K prompt — whole request at LC rates) |
| Claude Opus 4.1                  | anthropic.claude-opus-4-1-20250805-v1:0  | Anthropic | 15.00      | 75.00       | 200K    | premium   | excluded (EOL Jan 8, 2027)                                   |
| Claude Sonnet 4                  | anthropic.claude-sonnet-4-20250514-v1:0  | Anthropic | 3.00       | 15.00       | 200K    | flagship  | EOL (Oct 14, 2026)                                           |
| Llama 4 Maverick                 | meta.llama4-maverick-17b-instruct-v1:0   | Meta      | 0.24       | 0.97        | 1M      | mid       | legacy (EOL Mar 30, 2027)                                    |
| Llama 4 Scout                    | meta.llama4-scout-17b-instruct-v1:0      | Meta      | 0.17       | 0.66        | 10M     | efficient | legacy (EOL Mar 30, 2027)                                    |
| Llama 3.3 70B                    | meta.llama3-3-70b-instruct-v1:0          | Meta      | 0.72       | 0.72        | 128K    | mid       | legacy (EOL Mar 30, 2027)                                    |
| Llama 3.2 90B                    | meta.llama3-2-90b-instruct-v1:0          | Meta      | 0.72       | 0.72        | 128K    | mid       | EOL (Jul 7, 2026)                                            |
| Nova 2 Lite                      | amazon.nova-2-lite-v1:0                  | Amazon    | 0.33       | 2.75        | 1M      | mid       | active                                                       |
| Nova 2 Pro (Preview)             | amazon.nova-2-pro-v1:0                   | Amazon    | 1.375      | 11.00       | 1M      | flagship  | restricted (gated preview — Nova Forge early access only; no model card; verified 2026-11-09)                                                       |
| Nova Pro                         | amazon.nova-pro-v1:0                     | Amazon    | 0.80       | 3.20        | 300K    | mid       | active                                                       |
| Nova Pro (latency optimized)     | —                                        | Amazon    | 1.00       | 4.00        | 300K    | mid       | active                                                       |
| Nova Lite                        | amazon.nova-lite-v1:0                    | Amazon    | 0.06       | 0.24        | 300K    | fast      | active                                                       |
| Nova Micro                       | amazon.nova-micro-v1:0                   | Amazon    | 0.035      | 0.14        | 128K    | budget    | active                                                       |
| Nova Premier                     | amazon.nova-premier-v1:0                 | Amazon    | 2.50       | 12.50       | 1M      | reasoning | EOL (2026-09-14)                                             |
| Mistral Large 3                  | mistral.mistral-large-3-675b-instruct    | Mistral   | 0.50       | 1.50        | 256K    | flagship  | active                                                       |
| DeepSeek-R1                      | deepseek.r1-v1:0                         | DeepSeek  | 1.35       | 5.40        | 128K    | reasoning | legacy (EOL Mar 30, 2027)                                    |
| DeepSeek-V3.1                    | deepseek.v3-v1:0                         | DeepSeek  | 0.58       | 1.68        | —       | mid       | legacy (EOL Mar 30, 2027)                       |
| DeepSeek V3.2                    | deepseek.v3.2                            | DeepSeek  | 0.62       | 1.85        | 164K    | mid       | active (US East N. Virginia/Ohio + Oregon; prefer over V3.1 for US) |
| gpt-oss-20b                      | openai.gpt-oss-20b-1:0                   | OpenAI    | 0.07       | 0.30        | 128K    | budget    | active                                                       |
| gpt-oss-120b                     | openai.gpt-oss-120b-1:0                  | OpenAI    | 0.15       | 0.60        | 128K    | efficient | active                                                       |
| GPT-6 Astra                      | openai.gpt-6-astra                       | OpenAI    | 11.00      | 55.00       | 272K    | frontier  | active (mantle in-region us-east-1/us-west-2 + runtime CRIS; Global CRIS 10.00/50.00; 1M-tier 22.00/82.50; Ultrafast 6x available) |
| GPT-6.3 Astra                    | openai.gpt-6.3-astra                     | OpenAI    | 8.80       | 44.00       | 272K    | frontier  | active, reference_only in the model-selection catalogs (mantle in-region us-east-1 + runtime US Geo/Global CRIS; Global CRIS 8.00/40.00; >272K In-Region/Geo 17.60/66.00, Global 16.00/60.00; Standard only) |
| GPT-6.1 Sol                      | openai.gpt-6.1-sol                       | OpenAI    | 2.20       | 11.00       | 272K    | flagship  | active (mantle in-region us-east-1 + runtime CRIS; Global CRIS 2.00/10.00; 1M-tier 4.40/16.50; Ultrafast 6x available) |
| GPT-6.1 Terra                    | openai.gpt-6.1-terra                     | OpenAI    | 1.10       | 5.50        | 272K    | balanced  | active (Mantle us-east-1 or US Geo CRIS; Global 1.00/5.00; >272K In-Region/Geo 2.20/8.25, Global 2.00/7.50; Standard only) |
| GPT-6 Sol                        | openai.gpt-6-sol                         | OpenAI    | 2.20       | 11.00       | 272K    | flagship  | active (mantle in-region us-east-1 + runtime CRIS; Global CRIS 2.00/10.00; 1M-tier 4.40/16.50) |
| GPT-6 Luna                       | openai.gpt-6-luna                        | OpenAI    | 0.11       | 0.55        | 272K    | fast      | active (mantle in-region us-east-1 + runtime CRIS; Global CRIS 0.10/0.50; 1M-tier 0.22/0.825; rates and the 272K short/long boundary re-verified against the [model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-luna.html) 2026-10-26) |
| GPT-5.6 Sol                      | openai.gpt-5.6-sol                       | OpenAI    | 4.40       | 22.00       | 272K    | frontier  | active (mantle in-region + runtime CRIS; 1M tier 8.80/33.00) |
| GPT-5.6 Terra                    | openai.gpt-5.6-terra                     | OpenAI    | 2.20       | 13.20       | 272K    | flagship  | active (mantle in-region + runtime CRIS; 1M tier 4.40/19.80) |
| GPT-5.6 Luna                     | openai.gpt-5.6-luna                      | OpenAI    | 0.22       | 1.32        | 272K    | fast      | active (mantle in-region + runtime CRIS; 1M tier 0.44/1.98)  |
| GPT-5.5                          | openai.gpt-5.5                           | OpenAI    | 5.50       | 33.00       | 272K    | frontier  | active (commercial In-Region price; runtime us./global. CRIS ids exist but carry no published rate; 1M tier 11.00/49.50; card read 2026-11-07) |
| GPT-5.4                          | openai.gpt-5.4                           | OpenAI    | 2.75       | 16.50       | 272K    | flagship  | active (commercial In-Region price; runtime us./global. CRIS ids exist but carry no published rate; 1M tier 5.50/24.75; card read 2026-11-07)  |
| Gemma 4 31B                      | google.gemma-4-31b                       | Google    | 0.14       | 0.40        | 256K    | mid       | active (Mantle only)                                         |
| Gemma 4 26B-A4B                  | google.gemma-4-26b-a4b                   | Google    | 0.13       | 0.40        | 256K    | efficient | active (Mantle only)                                         |
| Gemma 4 E2B                      | google.gemma-4-e2b                       | Google    | 0.04       | 0.08        | 128K    | budget    | active (Mantle only)                                         |
| Gemma 3 4B IT                    | google.gemma-3-4b-it                     | Google    | 0.04       | 0.08        | 128K    | budget    | legacy (EOL Mar 30, 2027)                                                       |
| Gemma 3 12B IT                   | google.gemma-3-12b-it                    | Google    | 0.09       | 0.29        | 128K    | budget    | legacy (EOL Mar 30, 2027)                                                       |
| Gemma 3 27B IT                   | google.gemma-3-27b-it                    | Google    | 0.23       | 0.38        | 128K    | efficient | legacy (EOL Mar 30, 2027)                                                       |
| MiniMax M2                       | minimax.minimax-m2                       | MiniMax   | 0.30       | 1.20        | 1M      | mid       | legacy (EOL Mar 30, 2027)                                                       |
| MiniMax M2.1                     | minimax.minimax-m2.1                     | MiniMax   | 0.30       | 1.20        | 196K    | mid       | legacy (EOL Mar 30, 2027)                                                       |
| MiniMax M2.5                     | minimax.minimax-m2.5                     | MiniMax   | 0.30       | 1.20        | 196K    | mid       | active                                                       |
| Jamba 1.5 Large                  | ai21.jamba-1-5-large-v1:0                | AI21 Labs | 2.00       | 8.00        | —       | mid       | EOL (2026-11-26)                                             |
| Jamba 1.5 Mini                   | ai21.jamba-1-5-mini-v1:0                 | AI21 Labs | 0.20       | 0.40        | —       | efficient | EOL (2026-11-26)                                             |

### Embeddings — Bedrock (per 1M input tokens, US East)

Embedding models are **input-only** — priced per 1M input tokens, no output charge. Use for
`embedding` capability workloads (RAG corpora, semantic search, FAQ retrieval). A migration from
an OpenAI/Azure embedding deployment lands on one of these; note the **dimension** must match (or
the corpus must be re-embedded and any similarity threshold recalibrated).

| Model                        | Model ID                     | Provider | Input $/1M | Dimensions        | Tier     | Status |
| ---------------------------- | ----------------------------- | -------- | ---------- | ----------------- | -------- | ------ |
| Titan Text Embeddings v2     | amazon.titan-embed-text-v2:0 | Amazon   | 0.02       | 1024/512/256      | default  | active (Active per [model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-titan-text-embeddings-v2.html); not on the pre-2026-09-07 lifecycle page as of 2026-10-26) |
| Titan Text Embeddings v1     | amazon.titan-embed-text-v1   | Amazon   | 0.10       | 1536              | legacy   | active (Active per [model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-titan-embeddings-g1---text.html), read 2026-11-18; EOL no sooner than 2024-11-29 with no EOL date announced; the Tier column means older generation, not the Legacy lifecycle state; not on the pre-2026-09-07 lifecycle page) |
| Cohere Embed v4              | cohere.embed-v4:0            | Cohere   | 0.12       | 1536/1024/512/256 | flagship | active |
| Cohere Embed English v3      | cohere.embed-english-v3      | Cohere   | 0.10       | 1024              | mid      | active |
| Cohere Embed Multilingual v3 | cohere.embed-multilingual-v3 | Cohere   | 0.10       | 1024              | mid      | active |

**Default target for a migrating OpenAI/Azure embedding workload:** Titan Text Embeddings v2
(`amazon.titan-embed-text-v2:0`) — cheapest, configurable dimensions (1024 default; 512/256 for
cost/latency). Choose Cohere Embed v4 when the source used a large-dimension model and matrix
compatibility or multilingual quality matters. Titan v2 output dimension is configurable, so map
`text-embedding-3-large` (3072-dim) or `-small` (1536-dim) to Titan 1024 and **re-embed** — there
is no dimension-preserving swap. See `references/vendored/ai/ai-openai-to-bedrock.md`.

### Stability AI — Image Generation (per image, US East (N. Virginia))

Active image generation models on Bedrock. Priced **per image** (not per token). Use for `image_generation` capability workloads.

| Model                      | Model ID                          | Price/image | Resolution | Tier     | Status |
| -------------------------- | --------------------------------- | ----------- | ---------- | -------- | ------ |
| Stable Image Ultra         | stability.stable-image-ultra-v1:1 | $0.14       | up to 4MP  | premium  | active |
| Stable Diffusion 3.5 Large | stability.sd3-5-large-v1:0        | $0.08       | up to 1MP  | flagship | active |
| Stable Image Core          | stability.stable-image-core-v1:1  | $0.04       | up to 1MP  | fast     | active |

**Stable Image Core source:** $0.04 per generated image, on-demand, from the AWS Stability AI price table on [Amazon Bedrock pricing](https://aws.amazon.com/bedrock/pricing/), which lists Stable Image Core for **US East (N. Virginia)** (verified 2026-10-25); the [Stable Image Core 1.0 model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-core-1-0.html) reads Active, Model EOL date N/A (verified 2026-10-26). Gemini's image-generation price for comparison: Gemini 3.1 Flash Image (Nano Banana 2) output is $30 per 1M image tokens — $0.0336 per 1K (1024×1024) image standard, $15 per 1M ($0.0168 per 1K image) batch — per [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing) (verified 2026-10-26); token-to-image equivalence with a 1MP Stable Image Core render is _unverified_.

**Stable Image Ultra and Stable Diffusion 3.5 Large source:** $0.14 and $0.08 per generated image, on-demand, from the AWS Price List API (service `AmazonBedrockFoundationModels`, `regionCode` us-west-2, price-list publication 2026-12-03, read 2026-12-07). Revisions of this table before 2026-12-07 carried $0.08 and $0.065.

**Model ID source:** `stability.stable-image-core-v1:1` and `stability.stable-image-ultra-v1:1` are the `bedrock-runtime` Model IDs in the Programmatic Access tables of the [Stable Image Core 1.0](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-core-1-0.html) and [Stable Image Ultra 1.0](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-ultra-1-0.html) model cards (verified 2026-10-27); both are in-Region `us-west-2` only, no Geo/Global inference profile, Active, Model EOL date N/A. The earlier `v1:0` suffix is not listed on any Bedrock model card or lifecycle table — do not emit it.

Image editing services (inpaint, erase, upscale, etc.) are priced at $0.03–$0.60/operation. See [Bedrock pricing](https://aws.amazon.com/bedrock/pricing/) for full list.

> **Cost comparison note:** DALL-E 3 (OpenAI) charges $0.04–$0.12/image depending on resolution. Google Imagen charges per generated image (`source-provider-pricing.md`, Google Imagen). When comparing, use per-image cost directly — do not convert Stability AI prices to per-token equivalents.

### Anthropic Claude — batch & prompt cache (Standard, US East N. Virginia)

Per 1M tokens unless noted. See [Bedrock pricing](https://aws.amazon.com/bedrock/pricing/) for full regional and tier tables.

> **Batch support verified 2026-09-02** against the
> [supported Regions and models for batch inference](https://docs.aws.amazon.com/bedrock/latest/userguide/batch-inference-supported.html)
> table: **Opus 4.6, Sonnet 4.6, Opus 4.5, Sonnet 4.5, Sonnet 4.5 — LC, and Haiku 4.5 are listed** (via cross-region
> inference profiles; batch is 50% of on-demand per the pricing page, matching the rows below). **Fable 5, Sonnet 5,
> and Opus 4.8 are NOT on that table** — Sonnet 5 and Opus 4.8's batch cells below are **unverified (‡)**: do not build a batch-discount
> TCO on them; price on-demand and note batch as a possible future saving pending the docs table listing them.
> Fable 5 / 5.1 / 5.2 instead carry **N/A** per the separate verification below.
> Prompt-cache columns are unaffected (caching support is independent of batch).
> **Batch rate vs. cross-region inference (CRIS):** the confirmed rows show 50% of the **N. Virginia** on-demand
> price. Where batch is only reachable through a CRIS profile that lists above N. Virginia (e.g. Sonnet 4.6 in US East
> (Ohio) at ≈10% higher — see the on-demand section), the effective batch rate is 50% of that CRIS price, i.e. ≈10%
> above the cells here. Re-derive from the profile's on-demand rate for a region-specific quote.
> **Do not cross-check these rows against the AWS Pricing Calculator** — as of Sep 2026 the calculator carries no
> batch metered IDs for Opus 4.6 / Sonnet 4.6 and collapses other batch/cache SKUs (known calculator defect, not a
> pricing-page signal). The pricing page and the docs table above are the sources of truth.

| Model                    | Batch in | Batch out | 5m cache write | 1h cache write | Cache read |
| ------------------------ | -------- | --------- | -------------- | -------------- | ---------- |
| Claude Fable 5           | N/A      | N/A       | 12.50          | 20.00          | 1.00       |
| Claude Fable 5.1         | N/A      | N/A       | 12.50          | 20.00          | 0.25       |
| Claude Fable 5.2 (Global) | N/A     | N/A       | 10.00          | 16.00          | 0.20       |
| Claude Fable 5.2 (US Geo) | N/A     | N/A       | 11.00          | 17.60          | 0.22       |
| Claude Sonnet 5          | 1.00 ‡   | 5.00 ‡    | 2.50           | 4.00           | 0.20       |
| Claude Sonnet 5.5 (Global) | N/A    | N/A       | 2.50           | 4.00           | 0.10       |
| Claude Sonnet 5.5 (US Geo) | N/A    | N/A       | 2.75           | 4.40           | 0.11       |
| Claude Haiku 5.5 (Global)  | N/A    | N/A       | 0.125          | 0.20           | 0.01       |
| Claude Haiku 5.5 (Global) — LC | N/A | N/A       | 0.625          | 1.00           | 0.05       |
| Claude Haiku 5.5 (US Geo)  | N/A    | N/A       | 0.1375         | 0.22           | 0.011      |
| Claude Haiku 5.5 (US Geo) — LC | N/A | N/A       | 0.6875         | 1.10           | 0.055      |
| Claude Opus 5.5 (Global)                | N/A      | N/A       | 5.00           | 8.00           | 0.20       |
| Claude Opus 5.5 (commercial Geo/Mantle/London runtime) | N/A      | N/A       | 5.50           | 8.80           | 0.22       |
| Claude Opus 5.5 (GovCloud)              | N/A      | N/A       | 6.00           | 9.60           | 0.24       |
| Claude Opus 4.8          | 2.50 ‡   | 12.50 ‡   | 6.25           | 10.00          | 0.50       |
| Claude Sonnet 4.6 (+ LC) | 1.50     | 7.50      | 3.75           | 6.00           | 0.30       |
| Claude Opus 4.6 (+ LC)   | 2.50     | 12.50     | 6.25           | 10.00          | 0.50       |
| Claude Opus 4.5          | 2.50     | 12.50     | 6.25           | 10.00          | 0.50       |
| Claude Haiku 4.5         | 0.50     | 2.50      | 1.25           | 2.00           | 0.10       |
| Claude Sonnet 4.5        | 1.50     | 7.50      | 3.75           | 6.00           | 0.30       |
| Claude Sonnet 4.5 — LC   | 3.00     | 11.25     | 7.50           | 12.00          | 0.60       |

_Batch: the Bedrock pricing page lists **N/A** for Claude Fable 5 and Fable 5.1 in both the Global and the Geo / In-region Anthropic tables (read 2026-09-03). Anthropic's first-party API offers a 50% batch discount on these models; Bedrock does not list one — do not assume a batch rate for Fable-class models. Claude Fable 5.2: the AWS Price List (`AmazonBedrockFoundationModels`, us-east-1) carries only Standard on-demand and prompt-cache SKUs for it, and it is not on the batch-supported models table (both read 2026-12-15)._

‡ Not listed on the batch-supported models table as of 2026-09-02 — rate is the standard 50%-of-on-demand
projection, not a confirmed SKU. Mark these batch cells `_unverified_` in estimate output; the `unverified` gate in
`estimate-ai.md` (§ Pricing source caveat) treats any `_unverified_` row as blocking for a quoted figure — resolve
from the Bedrock pricing page first.

### AI21 Labs

**On-demand**, **US East (N. Virginia)** per [Amazon Bedrock pricing](https://aws.amazon.com/bedrock/pricing/). Prices per 1M input / output tokens.

| Model            | Input $/1M | Output $/1M |
| ---------------- | ---------- | ----------- |
| Jamba 1.5 Large  | 2.00       | 8.00        |
| Jamba 1.5 Mini   | 0.20       | 0.40        |

> **Lifecycle note:** Jamba 1.5 Large and Mini are **past EOL** (2026-11-26) and listed under Removed in `ai-model-lifecycle.md`. Do not list them in recommendation or comparison tables. Rates above are historical, retained so users who were on them can see what they paid.

_Jurassic-2 Mid/Ultra and Jamba-Instruct are not offered on Amazon Bedrock and are not priced here; AWS's [AI21 Labs model cards](https://docs.aws.amazon.com/bedrock/latest/userguide/model-cards-ai21-labs.html) list only Jamba 1.5 Large and Mini (verified 2026-11-18). A source workload on any of those three models has no Bedrock price: map it to an Active model from the main table._

### Mistral AI

Per [Amazon Bedrock pricing](https://aws.amazon.com/bedrock/pricing/) (Mistral AI). **Priority** tier ≈ **+75%** vs Standard; **Flex** ≈ **−50%** vs Standard on the same page.

#### US East (Ohio) — Pixtral (on-demand + batch header from page)

| Model                 | Input $/1M | Output $/1M | Batch in | Batch out |
| --------------------- | ---------- | ----------- | -------- | --------- |
| Pixtral Large (25.02) | 2.00       | 6.00        | N/A      | N/A       |

#### On-demand — US East (N. Virginia), US East (Ohio), US West (Oregon)

Prices per 1M input / output tokens.

| Model               | Input $/1M | Output $/1M |
| ------------------- | ---------- | ----------- |
| Devstral 2 123B     | 0.40       | 2.00        |
| Magistral Small 1.2 | 0.50       | 1.50        |
| Voxtral Mini 1.0    | 0.04       | 0.04        |
| Voxtral Small 1.0   | 0.10       | 0.30        |
| Ministral 3B 3.0    | 0.10       | 0.10        |
| Ministral 8B 3.0    | 0.15       | 0.15        |
| Ministral 14B 3.0   | 0.20       | 0.20        |
| Mistral Large 3     | 0.50       | 1.50        |

> **Lifecycle note:** Devstral 2 123B, Voxtral Mini 1.0 (`mistral.voxtral-mini-3b-2507`) and Voxtral Small 1.0 (`mistral.voxtral-small-24b-2507`) are **Legacy** (EOL Mar 30, 2027) and tracked in `ai-model-lifecycle.md`. Do not select them for a new migration. For Devstral 2 prefer **Mistral Large 3** or **Claude Sonnet 5**; the Voxtral models have no Active replacement in that registry.

_Rates differ in **Asia Pacific (Mumbai)**, **São Paulo**, **Tokyo**, **Europe (Ireland/Milan/London)**, **Sydney**, **Jakarta**, **Frankfurt**, **Stockholm** (e.g. Mistral Large 3 Mumbai **$0.59 / $1.76**). **Devstral 2 123B** appears in Jakarta / Frankfurt / Stockholm at **$0.48 / $2.40** on the same page._

### DeepSeek (Amazon Bedrock)

Per [Amazon Bedrock pricing](https://aws.amazon.com/bedrock/pricing/) (DeepSeek).

#### US East (Ohio) — Standard tier

> **Note:** DeepSeek-V3.1 is no longer listed for US East regions on the Bedrock pricing page as of May 2026. Use DeepSeek-V3.2 for US East deployments. DeepSeek-V3.1 remains available in Asia Pacific (Sydney).

| Model       | Input $/1M | Output $/1M |
| ----------- | ---------- | ----------- |
| DeepSeek-R1 | 1.35       | 5.40        |

#### US East (N. Virginia), US East (Ohio), US West (Oregon)

| Model         | Input $/1M | Output $/1M |
| ------------- | ---------- | ----------- |
| DeepSeek v3.2 | 0.62       | 1.85        |

#### Other regions (examples on same page)

- **Asia Pacific (Mumbai)**, **São Paulo**, **Jakarta**, **Tokyo**, **Stockholm**: DeepSeek v3.2 **$0.74 / $2.22** per 1M.
- **Asia Pacific (Sydney)**: DeepSeek v3.1 **$0.5974 / $1.7304**; v3.2 **$0.6386 / $1.9055** (and **Priority** / **Flex** tiers listed separately on the page).

### OpenAI on Bedrock (GPT-6, GPT-5.6, and gpt-oss)

See `references/vendored/ai/openai-on-bedrock.md` for model IDs, endpoint paths, regions, quotas, and caching rules. **Bedrock
in-region is priced at parity with OpenAI's _data residency_ tier — exactly 1.10x OpenAI's standard list price** — so
a same-model migration costs about 10% MORE, not the same. Do not describe it as cost-neutral.

#### GPT-6 family — short context (≤272K)

GPT-6 Astra, GPT-6 Sol, GPT-6 Luna, GPT-6.1 Sol, and GPT-6.3 Astra are priced the same In-Region/Geo-CRIS vs. Global-CRIS way as
GPT-5.6: In-Region and Geo-CRIS carry the ~10% data-residency premium over OpenAI's standard rate, while Global
CRIS is published at OpenAI's standard list price (cost parity). Figures below are in · cache-write · cache-read · out, per 1M tokens.

| Model         | In-Region/Geo-CRIS (in · cache-write · cache-read · out) | Global CRIS (in · cache-write · cache-read · out)   |
| ------------- | ------------------------------------------------------- | --------------------------------------------------- |
| GPT-6 Astra   | 11.00 · 13.75 · 1.10 · 55.00                            | 10.00 · 12.50 · 1.00 · 50.00                        |
| GPT-6 Sol     | 2.20 · 2.75 · 0.22 · 11.00                              | 2.00 · 2.50 · 0.20 · 10.00                          |
| GPT-6 Luna    | 0.11 · 0.1375 · 0.011 · 0.55                            | 0.10 · 0.125 · 0.01 · 0.50                          |
| GPT-6.1 Sol   | 2.20 · 2.75 · 0.11 · 11.00                              | 2.00 · 2.50 · 0.10 · 10.00                          |
| GPT-6.3 Astra | 8.80 · 11.00 · 0.44 · 44.00                             | 8.00 · 10.00 · 0.40 · 40.00                         |

GPT-6.1 Sol's cache-read rate is deeper (0.05x vs the 0.10x of GPT-6 Astra, Sol and Luna; GPT-6.3 Astra also uses 0.05x) — this is the one real pricing
difference from GPT-6 Sol beyond capability.

#### GPT-6 family — long context (>272K; 1.05M context window)

Full request — input, cache, and output — is repriced at 2x input/cache and 1.5x output above 272K input tokens.

| Model         | In-Region/Geo-CRIS (in · cache-write · cache-read · out) | Global CRIS (in · cache-write · cache-read · out)   |
| ------------- | ------------------------------------------------------- | --------------------------------------------------- |
| GPT-6 Astra   | 22.00 · 27.50 · 2.20 · 82.50                            | 20.00 · 25.00 · 2.00 · 75.00                        |
| GPT-6 Sol     | 4.40 · 5.50 · 0.44 · 16.50                              | 4.00 · 5.00 · 0.40 · 15.00                          |
| GPT-6 Luna    | 0.22 · 0.275 · 0.022 · 0.825                            | 0.20 · 0.25 · 0.02 · 0.75                           |
| GPT-6.1 Sol   | 4.40 · 5.50 · 0.22 · 16.50                              | 4.00 · 5.00 · 0.20 · 15.00                          |
| GPT-6.3 Astra | 17.60 · 22.00 · 0.88 · 66.00                            | 16.00 · 20.00 · 0.80 · 60.00                        |

GPT-6 Astra and GPT-6.1 Sol also support a 6x-Standard **Ultrafast** service tier (`service_tier: "ultrafast"`),
confirmed on both model cards' "Service Tiers" sections; GPT-6 Sol, GPT-6 Luna, GPT-6.1 Terra, and GPT-6.3 Astra are Standard-only. None of the
six GPT-6 models support Priority, Flex, or Reserved. See `references/vendored/ai/openai-on-bedrock.md` for the full breakdown,
including per-model Ultrafast availability by region.

#### Proprietary GPT models — short context (272K), in-region

Regions (mantle): us-east-1 / us-east-2 for all five; us-west-2 additionally carries Terra, Luna and GPT-5.4; AWS GovCloud us-gov-west-1 / us-gov-east-1 carry Terra and Luna, us-gov-west-1 also GPT-5.4 (at its own rate below). Rates reflect the July 30, 2026 reduction (Luna −80%, Terra −20%) and the Aug 21, 2026 Sol reduction (−20% input / −33% output, promotional through at least Nov 21, 2026; the GPT-5.6 Sol model card still lists the reduced rate on 2026-12-07, see the source conflict below).

| Model         | Input $/1M | Output $/1M | Cache write $/1M | Cache read $/1M |
| ------------- | ---------- | ----------- | ---------------- | --------------- |
| GPT-5.6 Sol   | 4.40       | 22.00       | 5.50             | 0.44            |
| GPT-5.6 Terra | 2.20       | 13.20       | 2.75             | 0.22            |
| GPT-5.6 Luna  | 0.22       | 1.32        | 0.275            | 0.022           |
| GPT-5.5       | 5.50       | 33.00       | —                | 0.55            |
| GPT-5.4       | 2.75       | 16.50       | —                | 0.275           |

#### Long context (>272K input tokens) — GPT-5.6 at 2.0x input / 1.5x output; GPT-5.5 / GPT-5.4 per their model cards

| Model         | Input $/1M | Output $/1M | Cache read $/1M |
| ------------- | ---------- | ----------- | --------------- |
| GPT-5.6 Sol   | 8.80       | 33.00       | —               |
| GPT-5.6 Terra | 4.40       | 19.80       | —               |
| GPT-5.6 Luna  | 0.44       | 1.98        | —               |
| GPT-5.5       | 11.00      | 49.50       | 1.10            |
| GPT-5.4       | 5.50       | 24.75       | 0.55            |

A workload above 272K input tokens must be priced at the long-context tier, applied to all input and output tokens
of the request. GPT-5.5 and GPT-5.4 rows read from their model cards on 2026-11-06
([GPT-5.4](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-54.html),
[GPT-5.5](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-55.html)); both cards state a
1,050,000-token context window (128,000 max output) and list `us.`/`global.` CRIS ids on `bedrock-runtime`, but
publish the In-Region inference option only. Global CRIS is published at OpenAI's standard list price (cost parity,
GPT-5.6 only — see `openai-on-bedrock.md`). GovCloud (US-West) GPT-5.4 short-context is 3.30 / 19.80 (cache read
0.33) per the AWS Price List API (service `AmazonBedrock`, us-gov-west-1, publication 2026-12-11, verified
2026-12-17); the GPT-5.4 model card still lists 3.375 / 20.25 (0.3375). The two AWS sources disagree — a live
card-vs-price-list conflict, like GPT-5.6 Sol above; the price list is authoritative for the billed rate, so the
cached rate is 3.30 / 19.80 / 0.33.

> **One source conflict (GPT-5.6 Sol).** The proprietary GPT models are now in the AWS Price List API (service
> `AmazonBedrockFoundationModels`, us-east-1, price-list publication 2026-12-03, read 2026-12-07), and every
> short- and long-context rate above matches it except GPT-5.6 Sol. The price list shows 5.50 / 33.00 In-Region
> and 5.00 / 30.00 Global CRIS for GPT-5.6 Sol, the rate before the Aug 21, 2026 reduction; the
> [GPT-5.6 Sol model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-56-sol.html),
> read the same day, still shows 4.40 / 22.00 and 4.00 / 20.00. The two AWS sources disagree; this table keeps
> the model-card rate. (Earlier revisions recorded these models as absent from the price list, publication
> 2026-08-04, and flagged the AWS News Blog's Luna 0.20 / 1.20 as conflicting; it is the Global CRIS rate, not
> an error.)

**Prompt caching (GPT-5.6 only):** cached input read at a 90% discount, cache write at 1.25x uncached input, minimum
1,024-token prefix, up to 4 breakpoints, ≥30-minute retention. Cached input is exempt from the input-TPM quota.
GPT-5.5 and GPT-5.4 list only implicit prompt caching on `bedrock-runtime` Responses (automatic, no request
parameters; cache-read rate above, no cache-write rate) and none on mantle (model cards read 2026-11-06).

#### Open-weight gpt-oss

| Model        | Region                | Input $/1M | Output $/1M |
| ------------ | --------------------- | ---------- | ----------- |
| gpt-oss-20b  | US East (Ohio)        | 0.07       | 0.30        |
| gpt-oss-120b | US East (Ohio)        | 0.15       | 0.60        |
| gpt-oss-20b  | Asia Pacific (Sydney) | 0.0721     | 0.3090      |
| gpt-oss-120b | Asia Pacific (Sydney) | 0.1545     | 0.6180      |

_The Bedrock page also lists **Flex**, **Priority**, **Batch**, **GPT OSS Safeguard**, and **model customization** pricing for other regions._

### Meta Llama (Amazon Bedrock)

Per [Amazon Bedrock pricing](https://aws.amazon.com/bedrock/pricing/) (Meta). Prices per 1M input / output tokens unless noted.

#### Llama 4 — US East (Ohio), on-demand and batch

| Model                | On-demand in | On-demand out | Batch in | Batch out |
| -------------------- | ------------ | ------------- | -------- | --------- |
| Llama 4 Maverick 17B | 0.24         | 0.97          | 0.12     | 0.485     |
| Llama 4 Scout 17B    | 0.17         | 0.66          | 0.085    | 0.33      |

#### Llama 3.3 — US East (Ohio), on-demand and batch

| Model                    | On-demand in | On-demand out | Batch in | Batch out |
| ------------------------ | ------------ | ------------- | -------- | --------- |
| Llama 3.3 Instruct (70B) | 0.72         | 0.72          | 0.36     | 0.36      |

#### Llama 3.2 — US East (Ohio), on-demand and batch

> **Lifecycle note:** All Llama 3.2 Instruct models reached **EOL on Jul 7, 2026** and are no longer available for inference on Bedrock. Do not select for any migrations. Prefer **Nova Micro / Lite** or **Claude Haiku 4.5** (Llama 4 Scout / Maverick are now Legacy — EOL Mar 30, 2027). See `vendored/ai/ai-model-lifecycle.md`.

| Model                    | On-demand in | On-demand out | Batch in | Batch out |
| ------------------------ | ------------ | ------------- | -------- | --------- |
| Llama 3.2 Instruct (1B)  | 0.10         | 0.10          | N/A      | N/A       |
| Llama 3.2 Instruct (3B)  | 0.15         | 0.15          | N/A      | N/A       |
| Llama 3.2 Instruct (11B) | 0.16         | 0.16          | N/A      | N/A       |
| Llama 3.2 Instruct (90B) | 0.72         | 0.72          | N/A      | N/A       |

#### Llama 3.2 — customization & provisioned throughput (US West Oregon)

**Fine-tuning** (per 1M tokens trained / month storage / no-commit PT per model unit-hour):

| Model                    | Train 1M tokens | Store / month | Infer / unit-hr (no commit) |
| ------------------------ | --------------- | ------------- | --------------------------- |
| Llama 3.2 Instruct (1B)  | $0.50           | $1.95         | $23.00                      |
| Llama 3.2 Instruct (3B)  | $1.10           | $1.95         | $23.00                      |
| Llama 3.2 Instruct (11B) | $3.50           | $1.95         | $23.00                      |
| Llama 3.2 Instruct (90B) | $7.90           | $1.95         | $30.00                      |

**Provisioned throughput** ($/hour per model unit):

| Model                    | No commit | 1-mo commit | 6-mo commit |
| ------------------------ | --------- | ----------- | ----------- |
| Llama 3.2 Instruct (1B)  | $23.00    | $20.30      | $12.54      |
| Llama 3.2 Instruct (3B)  | $23.00    | $20.30      | $12.54      |
| Llama 3.2 Instruct (11B) | $23.00    | $20.30      | $12.54      |
| Llama 3.2 Instruct (90B) | $30.00    | $26.48      | $16.35      |

#### Llama 3.1 — US East (Ohio), on-demand and batch

> **Lifecycle note:** Llama 3.1 405B Instruct reached **EOL on Jul 7, 2026** and is no longer available for inference on Bedrock. Do not select for any migrations. Prefer **Nova Pro** or **Claude Sonnet 5** (Llama 4 Maverick is now Legacy — EOL Mar 30, 2027). Llama 3.1 Instruct 8B and 70B are **Legacy** (EOL Mar 30, 2027); do not select them for a new migration. See `vendored/ai/ai-model-lifecycle.md`.

| Model                                              | On-demand in | On-demand out | Batch in | Batch out |
| -------------------------------------------------- | ------------ | ------------- | -------- | --------- |
| Llama 3.1 Instruct (8B)                            | 0.22         | 0.22          | 0.11     | 0.11      |
| Llama 3.1 Instruct (70B)                           | 0.72         | 0.72          | 0.36     | 0.36      |
| Llama 3.1 Instruct (405B)                          | 2.40         | 2.40          | 1.20     | 1.20      |
| Llama 3.1 Instruct (70B) (latency optimized inf.)  | 0.90         | 0.90          | N/A      | N/A       |
| Llama 3.1 Instruct (405B) (latency optimized inf.) | 3.00         | 3.00          | N/A      | N/A       |

#### Llama 3.1 — customization & provisioned throughput (US West Oregon)

| Model                    | Train 1M tokens | Store / month | Infer / unit-hr (no commit) |
| ------------------------ | --------------- | ------------- | --------------------------- |
| Llama 3.1 Instruct (8B)  | $1.49           | $1.95         | $24.00                      |
| Llama 3.1 Instruct (70B) | $7.99           | $1.95         | $24.00                      |

| Model                    | No commit | 1-mo commit | 6-mo commit |
| ------------------------ | --------- | ----------- | ----------- |
| Llama 3.1 Instruct (8B)  | $24.00    | $21.18      | $13.08      |
| Llama 3.1 Instruct (70B) | $24.00    | $21.18      | $13.08      |

#### Llama 3 — US East (N. Virginia), on-demand

> **Lifecycle note:** Llama 3 Instruct 8B and 70B are **Legacy** (EOL Mar 30, 2027) and tracked in `ai-model-lifecycle.md`. Do not select them for a new migration; prefer **Nova Micro / Nova Lite** (8B) or **Nova Lite / Nova Pro** (70B).

| Model                  | Input $/1M | Output $/1M |
| ---------------------- | ---------- | ----------- |
| Llama 3 Instruct (8B)  | 0.30       | 0.60        |
| Llama 3 Instruct (70B) | 2.65       | 3.50        |

#### Llama 2 — US East (N. Virginia) and US West (Oregon), on-demand

| Model              | Input $/1M | Output $/1M |
| ------------------ | ---------- | ----------- |
| Llama 2 Chat (13B) | 0.75       | 1.00        |
| Llama 2 Chat (70B) | 1.95       | 2.56        |

#### Llama 2 — customization & provisioned throughput

**Fine-tuning:** Llama 2 Pretrained (13B) **$1.49** per 1M tokens trained, **$1.95**/month storage, **$23.50**/unit-hr no-commit infer; (70B) **$7.99** / **$1.95** / **$23.50**.

**Provisioned throughput** (per model unit-hour): 13B and 70B — **$21.18** (1-mo commit), **$13.08** (6-mo commit). Pretrained Llama 2 is **provisioned throughput only after customization** per AWS.

### Amazon Nova

All figures from [Amazon Bedrock pricing](https://aws.amazon.com/bedrock/pricing/) (Amazon Nova sections). Nova pricing depends on **inference deployment** (e.g. **Global cross-region** vs **Geo cross-region and in-region**), **tier** (Standard, Priority, Flex, Batch), **modality** (text / image / video / audio), and **AWS Region**. The quick-reference table above uses **Geo cross-region inference and in-region**, **Standard tier**, **US East (Ohio)**, **text + image + video** rates where a single input price applies to all three. Confirm the page before estimates.

**Cache read (Nova):** AWS states cache read input tokens are **75% below** the on-demand input price for the applicable tier/modality.

#### US East (Ohio) — Standard tier, text + image + video (Geo cross-region inference and in-region)

Per 1M input / output tokens unless noted.

| Model                                    | Input $/1M | Output $/1M |
| ---------------------------------------- | ---------- | ----------- |
| Amazon Nova 2 Lite                       | 0.33       | 2.75        |
| Amazon Nova Micro                        | 0.035      | 0.14        |
| Amazon Nova Lite                         | 0.06       | 0.24        |
| Amazon Nova Pro                          | 0.80       | 3.20        |
| Amazon Nova Pro (latency optimized inf.) | 1.00       | 4.00        |
| Amazon Nova Premier                      | 2.50       | 12.50       |

#### US East (Ohio) — Standard tier, Global cross-region inference (text + image + video)

| Model              | Input $/1M | Output $/1M |
| ------------------ | ---------- | ----------- |
| Amazon Nova 2 Lite | 0.30       | 2.50        |

#### US East (Ohio) — Standard tier, text / image / video / audio (Geo cross-region and in-region)

Per 1M tokens. **Nova 2 Omni** and **Nova 2 Pro** are **Preview** (Nova 2 Pro is gated to Nova Forge early-access customers — `restricted`, never a recommended target). Image column is **output** image pricing where listed.

| Model                        | Text in | Image in | Video in | Audio in | Text out | Image out |
| ---------------------------- | ------- | -------- | -------- | -------- | -------- | --------- |
| Amazon Nova 2 Omni (Preview) | 0.30    | 0.30     | 0.30     | 1.10     | 2.80     | 44.00     |
| Amazon Nova 2 Pro (Preview — restricted, gated preview, not a target) | 1.375   | 1.375    | 1.375    | 1.375    | 11.00    | N/A       |

**Global cross-region inference (Ohio), Standard** uses different multimodal numbers on the same page — e.g. **Nova 2 Omni (Preview)** audio in **$1.00**, text out **$2.50**, image out **$40.00** (text/image/video in **$0.30** each). Use the Bedrock pricing page for the deployment you select.

#### US East (Ohio) — Nova 2 Lite by tier (text + image + video)

##### Global cross-region inference

| Tier     | Input $/1M | Output $/1M |
| -------- | ---------- | ----------- |
| Standard | 0.30       | 2.50        |
| Priority | 0.525      | 4.375       |
| Flex     | 0.15       | 1.25        |
| Batch    | 0.15       | 1.25        |

##### Geo cross-region inference and in-region

| Tier     | Input $/1M | Output $/1M |
| -------- | ---------- | ----------- |
| Standard | 0.33       | 2.75        |
| Priority | 0.5775     | 4.8125      |
| Flex     | 0.165      | 1.375       |
| Batch    | 0.1595     | 1.342       |

#### US East (Ohio) — Batch tier (text + image + video), selected models

| Model               | Input $/1M | Output $/1M |
| ------------------- | ---------- | ----------- |
| Amazon Nova 2 Lite  | 0.1595     | 1.342       |
| Amazon Nova Micro   | 0.0175     | 0.07        |
| Amazon Nova Lite    | 0.03       | 0.12        |
| Amazon Nova Pro     | 0.40       | 1.60        |
| Amazon Nova Premier | 1.25       | 6.25        |

#### On-demand inference (listed rates, cache read column)

| Model                | Input $/1M | Cache read $/1M | Output $/1M |
| -------------------- | ---------- | --------------- | ----------- |
| Amazon Nova 2.0 Lite | N/A        | N/A             | N/A         |
| Amazon Nova Micro    | 0.035      | N/A             | 0.14        |
| Amazon Nova Lite     | 0.06       | N/A             | 0.24        |
| Amazon Nova Pro      | 0.80       | N/A             | 3.20        |

#### Built-in tools — Web grounding (US East Ohio)

| Model                        | Price                  |
| ---------------------------- | ---------------------- |
| Amazon Nova 2 Omni (Preview) | $30.00 per 1K requests |
| Amazon Nova 2 Pro (Preview — restricted, gated preview, not a target) | $30.00 per 1K requests |

#### Creative — US East (N. Virginia)

> **Lifecycle note:** Nova Canvas v1 and Nova Reel v1 are **past EOL** (2026-09-30) and listed under Removed in `ai-model-lifecycle.md`. Inference requests fail. Do not list them in recommendation or comparison tables. Rates below are historical, retained so users who were on them can see what they paid. See `vendored/ai/ai-model-lifecycle.md`.

**Amazon Nova Canvas** (on-demand, per image): up to **1024×1024** — Standard **$0.04**, Premium **$0.06**; up to **2048×2048** — Standard **$0.06**, Premium **$0.08**.

**Model customization (Nova Canvas):** **$0.005** per image seen; **$1.95**/month per custom model stored; provisioned inference per model unit per hour (no commit / 1-mo / 6-mo) **$60.50 / $55.00 / $30.25**.

**Amazon Nova Reel** (video): **720p, 24 fps** — **$0.08** per second of video generated.

#### Speech — US East (N. Virginia)

> **Lifecycle note:** Nova Sonic v1 reached **EOL on 2026-09-14** and its requests now fail. Rates are retained only to explain the migration to **Nova 2 Sonic**. See `vendored/ai/ai-model-lifecycle.md`.

Per 1M tokens.

| Model               | Modality | Input $/1M | Output $/1M | Status           |
| ------------------- | -------- | ---------- | ----------- | ---------------- |
| Amazon Nova Sonic   | Speech   | 3.40       | 13.60       | EOL (2026-09-14) |
| Amazon Nova Sonic   | Text     | 0.06       | 0.24        | EOL (2026-09-14) |
| Amazon Nova 2 Sonic | Speech   | 3.00       | 12.00       | active           |
| Amazon Nova 2 Sonic | Text     | 0.33       | 2.75        | active           |

#### Multimodal embeddings — US East (N. Virginia)

| Offering                                      | Text $/1M | Std image / doc image / video sec / audio sec    |
| --------------------------------------------- | --------- | ------------------------------------------------ |
| Amazon Nova Multimodal Embeddings (On-demand) | 0.135     | $0.00006 / $0.0006 / $0.0007 / $0.00014 per unit |
| Amazon Nova Multimodal Embeddings (Batch)     | 0.0675    | $0.00003 / $0.00048 / $0.00056 / $0.000112       |

_On-demand inference for **custom Nova** models matches **base Nova** inference pricing per AWS._

---

## Amazon Bedrock Guardrails

> **Structured source of truth:** the machine-readable rates for Guardrails and the Knowledge
> Base vector-store floor live in `bedrock-pricing.json` → `service_rates` (in this directory).
> The estimate phase reads that object; the tables below are the human-readable mirror and must
> agree with it. Read the JSON, not this table, when pricing the posture.

Billed **per 1,000 text units** (1 text unit = 1,000 characters), **per policy type**, and
**multiplicative across the policy types enabled** on a guardrail: a single `ApplyGuardrail`
or guarded `Converse`/`InvokeModel` call is metered on every managed policy that is turned on.
**Word filters and regex-based (custom) PII are free.** Rates are US commercial regions.

| Policy type (managed)                        | Price per 1K text units | Notes                                                               |
| -------------------------------------------- | ----------------------- | ------------------------------------------------------------------- |
| Content filters (hate/insults/violence/etc.) | $0.15                   | One charge regardless of how many categories are enabled            |
| Denied topics                                | $0.15                   | Per 1K text units                                                   |
| Sensitive information — managed PII          | $0.10                   | Managed PII entities; **regex-based PII and word filters are free** |
| Contextual grounding + relevance             | $0.10                   | Per 1K text units                                                   |

**Sizing anchor:** PII redaction applied to responses for ~2M requests/month at ~1 text unit
each ≈ **$200/mo** one direction (output only), ≈ **$400/mo** if applied to both input and output.
Guardrails are the AI-security item most likely to surprise at scale — always state the
request volume and average text length as an assumption in the estimate summary, and show it
in the report (Guardrails are priced in the AI estimate, which has no `usage_assumptions[]` field).

**Other AI-security posture costs** (not Bedrock-metered — price these from the infra cache
`pricing-cache.md`): VPC interface endpoints for `bedrock-runtime` (~$7.30/mo per AZ + $0.01/GB),
model-invocation logging (CloudWatch Logs / S3 at standard rates), and the KMS CMK ($1/key-mo +
requests). See `ai-security-core.md` Part 5 for how these roll into the AI estimate's security line.

**Source:** Amazon Bedrock pricing page — Guardrails section; rates mirror the MCP-verified values
in `ai-security-core.md` Part 5 and the structured `bedrock-pricing.json` → `service_rates.guardrails`
(AWS Price List API, service `AmazonBedrock`, policyType SKUs, us-east-1, verified 2026-12-17).
Re-verify before quoting to a customer.

---

## Bedrock Knowledge Base — vector store (OpenSearch Serverless)

**The surprise cost for RAG.** When Bedrock creates the **default** vector store (Amazon
OpenSearch Serverless) for a Knowledge Base, AWS's Bedrock cost guidance sizes it with a **2-OCU
minimum** — one for indexing, one for search — each billed at **$0.24 per OCU-hour** whenever the
minimum is provisioned, independent of query load. That sets a **monthly floor of ≈ $350.40/mo**
(2 OCU × $0.24 × 730 h, the hour basis the infra cache uses; AWS's own pattern guidance also cites
≈ $345.60 on a 720-hour month), **before** any document volume, managed storage ($0.024/GB-mo), or
query load. An embedding model and S3 document storage are billed separately.

The floor is **not unconditional**: OpenSearch Serverless supports **scale-to-zero** — a collection
group configured with a **0 minimum OCU** (indexing and search) has no idle floor and bills per
OCU-hour actually used ([serverless-scale-to-zero.html](https://docs.aws.amazon.com/opensearch-service/latest/developerguide/serverless-scale-to-zero.html)).
Alternative vector stores (Aurora PostgreSQL `pgvector`, Pinecone, Redis, Neptune Analytics) are
priced on their own lines and are often cheaper at low volume. Price the 2-OCU floor as a flat
monthly line for the default managed collection, and note that a 0 minimum removes it.

| Dimension                    | Rate            | Notes                                                               |
| ---------------------------- | --------------- | ------------------------------------------------------------------- |
| OCU-hour (index / search)    | $0.24           | 2-OCU minimum → ≈ $350.40/mo floor (730 h); 0 minimum (scale-to-zero) removes it |
| Managed storage              | $0.024 / GB-mo  | Vector + index storage; separate from the OCU floor                 |

**Structured source of truth:** `bedrock-pricing.json` → `service_rates.knowledge_base_opensearch_serverless`.
**Source:** AWS Price List API, service `AmazonES`, productFamily `Amazon OpenSearch Service
Serverless` (`USE1-IndexingOCU` / `USE1-SearchOCU`), us-east-1 (verified 2026-12-17). Re-verify
before quoting to a customer.

---
