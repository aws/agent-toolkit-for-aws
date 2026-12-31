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

## Step 0c: Price in the target Region

Every rate in the pricing file is `_meta.region` (us-east-1). Read the design's
`target_region` (`preferences.json` → `global.target_region`; in render-to-aws the key is
`global.aws_region`). When it is a commercial AWS Region, us-east-1 included, load
`references/vendored/pricing/region-rates.md` first and follow it: it offers measured prices for that Region
to a user who signs in to AWS (for us-east-1, a check of the cached rates against the current
price list), records the answer in `$MIGRATION_DIR/region-rates.json`, and never blocks the
estimate. It is the only
live price lookup in Estimate, and it measures only rows this pricing file already has. Then
price each row by the first rule that has an answer for it:

1. **Measured row.** `$MIGRATION_DIR/region-rates.json`, only when its `status` is `measured` and
   its `region` is the target Region → `rates` is keyed by the pricing file's own paths
   (`fargate.per_vcpu_hour`, `rds_postgresql.instances.db.t4g.medium`). A row found there is
   that Region's measured rate: use it as is, with no factor. A row listed under the file's
   `unresolved` was not measured (the Region may not offer that instance class, or its lookup
   failed): do not treat it as measured, take the next rule, and say so if the design prices it.
   With no such file, or one whose `status` is `declined` or `unavailable`, no row is measured.
2. **Line factor.** A pricing key named in `region_multipliers.lines` (RDS and Aurora storage,
   Aurora I/O, EBS gp3, NAT per GB, S3 Standard storage) takes
   `region_multipliers.line_factors[<target_region>][<line>]`. Those ratios are measured on the
   line, not borrowed from an instance-hour basket.
3. **Family factor.** When the Region is in `region_multipliers.factors` (look up
   `region_multipliers.factors[<target_region>]`), multiply the row by the
   factor of its family (`compute`, `database`, `cache` or `networking` per
   `region_multipliers.families`).
4. **Basis rate.** A row none of the rules above reaches is priced at the us-east-1 rate: a
   Region in none of the tables, and a service in `region_multipliers.unmultiplied` (which has
   no factor to apply). These rows are the ones `rows_at_basis` counts.

Record it on the artifact: `pricing_source.region_factor = { "target_region",
"basis_region": "us-east-1", "applied", "measured_rows", "rows_at_basis", "measured_on",
"factors": {family: factor}, "line_factors": {line: factor} }`. `applied` is true when any
row used a measured rate or a factor, and `applied = false` when no rule reached any row.
`measured_rows` counts rows priced by rule 1, `rows_at_basis` counts rows priced by rule 4, and
`measured_on` is `region-rates.json`'s `measured_on`, omitted when no row was measured. `factors`
and `line_factors` list only what the design priced, and are omitted when empty.

Widen `accuracy_confidence` by one step when a row is left at the us-east-1 rate because the Region
is in none of the tables, or when a recorded factor other than 1.00 replaces no measured row
(us-east-2 and us-west-2 are 1.00, so the band stays); the family factors are basket means, see the
file's `_comment`. A row of a service in `region_multipliers.unmultiplied` does not widen the band:
those services have a small regional spread and were always priced at the us-east-1 rate, so a
us-east-2 design with CloudWatch keeps the base band. Say next to every
total how the Region was priced: "Priced at <region> rates measured on <measured_on> for N rows, and at
us-east-1 rates × the <region> factors (compute ×1.15, database ×1.16, …) for the rest", or, with
no measured row, "Priced at us-east-1 rates × the <region> factors (…)". When
`rows_at_basis` is above zero, add that M rows are still at us-east-1 rates. Never present
us-east-1 figures as another Region's estimate without that sentence.

Same Region as the file (us-east-1): rules 2 to 4 do not apply, so there is no factor and no
`pricing_source.region_factor`. Every row is priced at its cached rate, except when
`region-rates.json` is `measured`: rule 1 then prices a row found in `rates` at that rate. It
equals the cached rate for a row that matched, and a row under `price_changes` is priced at its
live rate. Record `pricing_source.live_check = { checked_rows, measured_rows, measured_on, price_changes }`
so Generate and the report can state it. `checked_rows` is the number of rows in the file's
`rates` (the "Checked N of 167" count Step 4 told the user), `measured_rows` the number of those
rows this estimate prices (0 when the design uses none), `measured_on` the file's date, and
`price_changes` only the file's `price_changes` entries for rows this estimate prices (`{}` when
none moved or none is priced). Say next to the total how many cached rows were checked
(`checked_rows`), and name each row under `price_changes` with its live and cached price; when
`region-rates.json` is absent or not measured, add nothing and write no `live_check`.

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
