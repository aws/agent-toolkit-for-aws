# Cost Estimate Schema

Schema for `cost-estimate.json`, written to `$MIGRATION_DIR` by Assess A4 (`phases/assess/assess-cost.md`, Step 4b). The Assess plan report (A5) and its validator read it. Every dollar figure in the plan comes from this file, never from memory or chat.

The file holds estimated monthly figures, rates, and pricing provenance only. It never contains secrets, credentials, connection strings, or row data.

**Convention**: Values shown as `X|Y` in the example indicate allowed alternatives. Use exactly one value per field, not the literal pipe character.

---

## `cost-estimate.json`

```jsonc
{
  "schema_version": 1,                                   // REQUIRED
  "generated_at": "2026-05-12T10:00:00Z",                // REQUIRED, ISO 8601
  "currency": "USD",                                     // REQUIRED
  "label": "estimated monthly",                          // REQUIRED, constant. Every figure below is an estimated monthly figure
  "region": "us-east-1",                                 // REQUIRED, from preferences target.region
  "scope": "database_only|database_plus_replacement_services",   // REQUIRED, Q12 and Decision 10
  "pricing_source": {                                    // REQUIRED
    "method": "aws_pricing_mcp|price_list_api|published_rates",  // REQUIRED
    "status": "live|estimate",                           // REQUIRED. estimate means live pricing was unavailable
    "as_of": "2026-05-12",                               // REQUIRED, YYYY-MM-DD
    "note": "..."                                        // optional, except: REQUIRED when any option is approximate, and then it must say so
  },
  "target": {                                            // REQUIRED
    "capacity_model": "provisioned|serverless_v2",       // REQUIRED
    "instance_class": "db.r7g.large",                    // string or null
    "acu_min": 0.5,                                      // number or null. 0 when auto_pause is true
    "acu_max": 4,                                        // number or null
    "auto_pause": false,                                 // OPTIONAL boolean. True prices Serverless v2 with automatic pause (non-production only)
    "awake_hours_per_month": null,                       // OPTIONAL number or null. A number is needed when auto_pause is true, for example 160
    "awake_acu": null,                                   // OPTIONAL number or null. A number is needed when auto_pause is true, for example 0.5
    "multi_az": true,
    "reader_included": false,
    "storage_gb": 4.2,
    "graviton": true
  },
  "source": {                                            // REQUIRED
    "platform": "supabase",
    "plan": "Pro",                                       // "unknown" is allowed
    "current_monthly": 25,                               // number or null. null when the user does not know it
    "current_monthly_status": "provided|unknown",        // REQUIRED. unknown must be flagged in the report
    "current_monthly_source": "mcp|user_stated|unknown"  // OPTIONAL. Where the figure came from. Earlier files without it stay valid
  },
  "component_comparison": [                              // REQUIRED, the Step 4 table of assess-cost.md
    {
      "key": "compute|storage|io|backup|connection_pooling|data_api|secrets_manager|data_transfer|replacement_services",   // data_api and secrets_manager are OPTIONAL: add them only when the Aurora Data API is the connectivity method. Earlier files without them stay valid
      "label": "Compute",
      "source_monthly": 10,                              // number or null. null means included in the plan or unknown
      "source_note": "Included in plan",
      "aurora_monthly": 123,                             // number or null
      "note": ""
    }
  ],
  "options": [                                           // REQUIRED, exactly six, in the order of the key list
    {
      "key": "provisioned_on_demand|provisioned_ri_1yr|provisioned_ri_3yr|db_savings_plan_1yr|serverless_v2|serverless_v2_savings_plan",
      "label": "Provisioned On-Demand",
      "commitment": "none|1_year|3_years",
      "applicable": true,                                // false means the totals are null and notes gives the reason
      "pricing_basis": "live|approximate",               // REQUIRED. live: rates came from the pricing source. approximate: published maximum discounts or other non-live rates
      "monthly_compute": 90,                             // number or null
      "monthly_non_compute": 33,                         // number or null
      "monthly_total": 123,                              // number or null
      "vs_source_pct": 392,                              // number or null. Signed integer percent. null when current_monthly is null
      "notes": ""
    }
  ],
  "recommended": {                                       // REQUIRED
    "option_key": "provisioned_on_demand|provisioned_ri_1yr|provisioned_ri_3yr|db_savings_plan_1yr|serverless_v2|serverless_v2_savings_plan",
    "monthly_total": 98,                                 // must equal the keyed option's monthly_total
    "vs_source_pct": 292,                                // number or null
    "rationale": "...",
    "confidence": "high|medium|low",
    "conditions": ["..."],                               // REQUIRED array, may be empty
    "would_flip_if": ["..."]                             // REQUIRED array, may be empty
  },
  "replacement_services": [                              // Decision 10. Empty when scope is database_only
    {
      "feature": "auth",
      "aws_service": "Amazon Cognito",
      "monthly": 15,                                     // number or null
      "status": "estimated|not_estimated|kept_on_supabase"
    }
  ],
  "unit_rates": [                                        // optional. Lets the report quote a rate and still pass the figure check
    {
      "key": "acu_hour",                                 // documented keys: acu_hour, acu_hour_savings_plan (both are needed when auto_pause is true)
      "label": "Serverless v2 ACU-hour",
      "rate": 0.12,
      "unit": "ACU-hr"
    }
  ],
  "interpretation": {                                    // REQUIRED
    "aurora_costs_more": true,                           // boolean or null. null when the current cost is unknown
    "drivers": ["..."]                                   // from aurora-capabilities.md, weighted by Q4. Non-empty when aurora_costs_more is true
  }
}
```

### Field notes

- `options` always lists the six options from `assess-cost.md` in this order: Provisioned On-Demand, 1yr RI, 3yr RI, DB Savings Plan 1yr, Serverless v2, Serverless v2 with Savings Plan. An option that does not apply (for example, a commitment the user ruled out in Q12) stays in the list with `applicable: false`, null totals, and the reason in `notes`.
- `current_monthly` is `null` and `current_monthly_status` is `unknown` when the user does not know the current Supabase cost. Every `vs_source_pct` is then `null`, and the plan states that savings or increase cannot be stated.
- `current_monthly_source` is OPTIONAL and says where the `current_monthly` figure came from, not where the plan name came from. `mcp`: the figure was determined from a read-only result in this session. In practice that is only the Free plan: the Supabase MCP returned plan `free`, so `current_monthly` is `0` and `source.plan` is `Free` (Supabase documents no subscription fee for it, see `phases/assess/assess-discover.md` § Plan and compute size). A plan name from the MCP with an amount typed by the user is `user_stated`, because the MCP did not supply the figure. `user_stated`: the user answered the cost question (plan and amount, or "Free"). `unknown`: the user did not know and no tool could read it, and `current_monthly` is `null`. A value outside these three is rejected. `preferences.json` carries a copy of the field under `source`, and the two copies must be equal when both files have it (the validator rejects a mismatch). When the field is present the plan states the source in the Costs section and in the Markdown twin.
- A Free plan or any `current_monthly` of `0` is a zero baseline. A percentage of zero is undefined, so every `vs_source_pct` is `null`, `interpretation.aurora_costs_more` is `true` whenever the recommended option costs money, and the plan says that the migration adds cost and never claims savings. For a Free plan the plan also says that Free has no automatic backups or point-in-time recovery and pauses after a week of inactivity, so the Aurora features are a change in what the user gets.
- `source.plan` is recorded as `Free` for the Free plan. The plan renderer and the plan validator also accept `Free tier` and `Free plan`, in any case and with extra spaces. Names such as `Freelance`, `Free trial` and `Pro (free credit)` are not the Free plan, and a value that is not a string is not Free. Both scripts use the same `is_free_plan` test, and a test keeps them in step.
- `pricing_source.status` is `estimate` whenever live pricing was unavailable. The plan then labels every figure as an estimate.
- `pricing_basis` is set per option. `live` means the option's rates came from the pricing source (`pricing_source.method`). `approximate` means the figure uses published maximum discounts or other rates that the pricing source does not return. Database Savings Plan rates are not in the Price List API, so `db_savings_plan_1yr` and `serverless_v2_savings_plan` are `approximate` unless live rates exist. The overall `pricing_source.status` stays `live` when only those options are approximate.
- `recommended.conditions` and `recommended.would_flip_if` are about the Aurora option. Plan-level conditions live in `preferences.json` under `decisions.plan_verdict`.
- Any dollar amount inside `notes`, `note`, `rationale`, `conditions`, `would_flip_if`, `drivers`, or any other string that the plan renders must also exist as a figure in this file. The validator rejects an amount it cannot find. A rate belongs in `unit_rates[]`. Notes should avoid quoting rates and refer to the figure by name instead.
- `target.auto_pause`, `awake_hours_per_month` and `awake_acu` are OPTIONAL, so earlier files stay valid. When `auto_pause` is false or absent, nothing below applies. When it is true, the plan prices a 0 ACU minimum for a non-production database: `acu_min` is 0, the capacity model is `serverless_v2`, and both awake fields are numbers (default 160 hours and 0.5 ACU, shown in the plan as assumption Q17).
- `unit_rates[]` keys `acu_hour` and `acu_hour_savings_plan` hold the ACU-hour rate and the effective discounted rate of the approximate Savings Plan option, so the formula can be checked. The Savings Plan rate is approximate.
- Whole-dollar rounding is applied when the plan is rendered. Store the exact computed figure, or the whole-dollar figure, but be consistent within one file.

---

## Report anchors (`data-cost-key`)

The plan report marks each rendered dollar figure with a `data-cost-key` attribute so the validator can compare it with this file.

| `data-cost-key` | JSON path | Required in the report |
| --------------- | --------- | ---------------------- |
| `aurora_monthly_recommended` | `recommended.monthly_total` | Always, inside the cost section |
| `supabase_monthly_current` | `source.current_monthly` | When not null, inside the cost section |
| `option_monthly_` plus the option key | `options[key].monthly_total` | All six options when `applicable`, inside the cost section |
| `option_pct_` plus the option key | `options[key].vs_source_pct` | Optional. Cross-checked if present |
| `component_` plus the key plus `_aurora` or `_source` | `component_comparison[key].aurora_monthly` or `.source_monthly` | Optional. Cross-checked if present |
| `replacement_` plus the feature | `replacement_services[feature].monthly` | Optional. Cross-checked if present |

---

## Consistency rules

The validator checks these before it compares any rendered figure, so an invented number fails even before rendering.

- Each applicable option has a `monthly_total` within $1 of `monthly_compute` plus `monthly_non_compute`.
- `recommended.monthly_total` equals the `monthly_total` of the option named by `recommended.option_key`.
- `options` has exactly six entries with unique keys.
- Every option has `pricing_basis` set to `live` or `approximate`.
- `db_savings_plan_1yr` and `serverless_v2_savings_plan` are `approximate`.
- When `pricing_source.status` is `estimate`, every option is `approximate`.
- When any option is `approximate`, its Notes cell in the plan starts with `Approximate.` (case-sensitive; the validator rejects a cell that only contains the word), and `pricing_source.note` says that some options are approximate. The plan shows that note under the `Pricing source:` line.
- `current_monthly_status` is `unknown` if and only if `current_monthly` is null.
- When present, `current_monthly_source` is `mcp`, `user_stated` or `unknown`. It is `unknown` if and only if `current_monthly` is null. `mcp` and `user_stated` need a number and `current_monthly_status` `provided`.
- When `current_monthly` is `0`, every `vs_source_pct` is null, and `interpretation.aurora_costs_more` is true when `recommended.monthly_total` is above 0.
- `vs_source_pct` is null on every option and on `recommended` whenever `current_monthly` is null.
- `interpretation.drivers` is non-empty when `aurora_costs_more` is true.
- When `target.auto_pause` is true: `acu_min` is 0; `awake_hours_per_month` and `awake_acu` are numbers; `unit_rates` has `acu_hour` and `acu_hour_savings_plan`; `preferences.json` `business.environment` is not production or business-critical; and each applicable `serverless_v2` and `serverless_v2_savings_plan` option has a `monthly_compute` within $1 of `awake_hours_per_month` times `awake_acu` times the matching rate (times 2 when `reader_included` is true). The `serverless_v2` Notes cell in the plan says automatic pause and resume, Section 12 has a `Q17` row whose value applied shows both awake figures, and a risk row or a condition mentions the resume wait.
- When `auto_pause` is false or absent the validator does not recompute `monthly_compute` from the 0.5 ACU minimum. Compute it from the queried rate as before.
