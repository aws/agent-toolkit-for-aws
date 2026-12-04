# Estimate — Pricing Mode Selection (canonical Step 0)

> Canonical pricing-mode procedure for estimate cost engines, vendored into
> each skill (`references/vendored/estimate/pricing-mode.md`) and kept
> byte-identical by hand — copy this file over every vendored copy in the same
> change (see `references/vendored/README.md`). The `cached_stale` enum bug happened because
> two copies of this logic evolved separately — do not fork this text again.
> Skill cost engines execute this file AS their Step 0, then own everything
> after it (baseline rungs, service formulas, tiers).

## Step 0a: Load the pricing cache

Read `references/vendored/pricing/aws-infra-pricing.json`. Check
`_meta.last_updated` against `_meta.staleness_days` (default 30):

- Within the window: **cached prices are the primary source.** No MCP calls
  needed for services in the file. Set `pricing_source: "cached"`.
- Past the window: infrastructure prices remain reliable. Use cached rates as
  fallback with `pricing_source: "cached_stale"`. A cache-miss now goes
  straight to `estimated` (if the engine states the formula rate) or
  `unavailable` — never to a live lookup.

Each service object carries its rates and (where relevant) a
`multi_az_handling` key. Look rates up from the file — never hardcode them.

## Step 0b: Display the pricing mode

Before any calculation, surface the status:

- Cache fresh + all services covered: "Pricing source: cached (updated
  [date], ±5-10% accuracy). No live pricing API required."
- Cache stale + services covered: "Pricing source: stale cache (updated
  [date], ±5-10% accuracy for infrastructure). No live pricing API available."
- Service not in cache: "Some services not in pricing cache. Those services
  will show `pricing_source: unavailable` in the estimate."

## Step 0c: Apply the target-Region factor

Every rate in the pricing file is `_meta.region` (us-east-1). Read the design's
`target_region` (`preferences.json` → `global.target_region`; in render-to-aws the key is
`global.aws_region`). When it differs:

1. Look up `region_multipliers.factors[<target_region>]`. When the Region is listed,
   multiply each priced line by the factor of its family — `compute`, `database`,
   `cache` or `networking` per `region_multipliers.families` — before summing.
   A pricing key named in `region_multipliers.lines` (RDS and Aurora storage, Aurora I/O,
   EBS gp3, NAT per GB, S3 Standard storage) takes `region_multipliers.line_factors[<target_region>][<line>]`
   instead of its family factor: those ratios are measured on the line, not borrowed from
   an instance-hour basket. Services in `region_multipliers.unmultiplied` keep the
   us-east-1 rate.
2. Record it on the artifact: `pricing_source.region_factor = { "target_region",
   "basis_region": "us-east-1", "factors": {family: factor}, "line_factors": {line: factor},
   "applied": true }`. `line_factors` lists only the lines the design priced, and is
   omitted when it priced none.
   Widen `accuracy_confidence` by one step only when a recorded factor is other than 1.00
   (us-east-2 and us-west-2 are 1.00, so the band stays); the family factors are basket
   means, see the file's `_comment`. Say next to every total: "Priced at us-east-1
   rates × the <region> factors (compute ×1.15, database ×1.16, …; NAT per GB ×1.16, …)".
3. When the Region is **not** listed: price at us-east-1, set
   `pricing_source.region_factor.applied = false` with the Region named, widen the band,
   and state the mismatch next to every total. Never present us-east-1 figures as
   another Region's estimate without that sentence.

Same Region as the file: no factor, no note.

## Pricing hierarchy (per-service lookup order)

| Priority | Source                                               | Condition                                                                          | `pricing_source` value |
| -------- | ---------------------------------------------------- | ---------------------------------------------------------------------------------- | ---------------------- |
| 1        | `references/vendored/pricing/aws-infra-pricing.json` | Service found in the pricing file                                                  | `"cached"`             |
| 2        | Formula constants / well-known published rate        | NOT in file, but the cost engine's own formulas carry the rate (state it verbatim) | `"estimated"`          |
| 3        | Unavailable                                          | NOT in file, no formula constant                                                   | `"unavailable"`        |

Row 2 is the documented home of the `services_by_source.estimated` bucket the
shared schema and assemblers carry: a service priced from a rate the cost
engine itself states (never a guessed or remembered number) is `"estimated"`,
always accompanied by a warning naming the rate and its source. Only a service
with no cache entry AND no stated formula rate is `"unavailable"` and
excluded from totals.
