# Retain selected cost inputs during Estimate

The version-2 plan export uses retained Estimate evidence. The gcp-to-aws, heroku-to-aws and azure-to-aws web handoffs request it (see Export below); the emitter itself still defaults to version 1. Missing retained inputs must not fail Estimate or change its selected prices.

## Before pricing

You MUST run the existing `emit-plan-json.py` with `--migration-dir "$MIGRATION_DIR" --capture-inputs <estimate-file>` before calculating this route. Locate the emitter in the plugin's scripts directory; a standalone Heroku installation uses the emitter bundled in that skill's scripts directory. Use `uv run --no-project` to execute it. `<estimate-file>` is exactly `estimation-infra.json`, `estimation-billing.json` or `estimation-ai.json`.

The command prints a JSON snapshot of the current run ID, owning skill and input digests. Retain the exact returned object for the route's output. If it prints `INPUT_SNAPSHOT_SKIP`, leave `export_inputs` absent and continue the existing estimate; do not make up a snapshot or recapture old inputs after pricing.

The snapshot covers the route's design and preferences, plus present inventory/billing/AI usage profiles. Digests use parsed JSON with sorted keys, compact separators and ASCII escapes. Preferences exclude only the key paths named here; a skill rewrites them after pricing, and no priced amount or retained row field depends on them. Scenario bookkeeping: `workshop.active`, `workshop.active_scenario_id` and `workshop.last_sheet_at`. Answer bookkeeping, which records who answered, which questions were asked, defaulted or are still to ask, and when the file was written: `sources`, `defaults_applied`, `metadata.timestamp`, `metadata.questions_asked`, `metadata.questions_defaulted`, `metadata.questions_deferred_to_generate`, `metadata.deferred_to_generate`, `data.db_cutover.deferred_to_generate` and `data.db_cutover.source`. Answers that only the Generate phase reads: `global.maintenance_window`, `global.startup_program_status`, `data.migration_method`, `design_constraints.eb_deploy_method`, `data.db_cutover.value` and `data.db_cutover.user_stated_size_gib`. Every other answer and other workshop fields, including CPU architecture, remain covered. Changes to price-relevant inputs require repricing with a fresh snapshot.

## While pricing each selected row

You MUST retain the row's configuration, usage quantities/units, pricing region and upfront evidence as you price it. Keep the same granularity as the selected cost breakdown. Do not add component costs again, choose a recommended/optimized tier instead of Balanced, infer resource joins by service name, or fill missing charges with zero.

Write an optional top-level `export_inputs` object in the route's estimate:

```text
export_inputs:
  snapshot: <exact pre-pricing snapshot object>
  rows:
    <JSON Pointer to the selected amount>:
      monthlyCost: <same selected numeric amount>
      estimateInput:
        regionCode: <recorded pricing region, when known>
        upfrontCost: <explicit plain nonnegative decimal string, when known>
        pricingBasis: <retained explanation of that upfront amount, when known>
        configurationSummary: <priced configuration and usage for this amount, one compact line, when known>
        description: <optional short phrase saying what the row is for>
        source:
          resourceIds: <optional ordered list of explicitly priced resource IDs>
      resourceIdPointers: <JSON Pointers to those ID fields in this route's design>
      configurationPointers: <JSON Pointers to their configuration objects>
```

These are local retention fields. A version-2 exported service row carries only `regionCode`, `upfrontCost`, `configurationSummary` and, when retained, `description` from the typed `estimateInput`. `pricingBasis` and `source` are local-only: the emitter verifies them and leaves them out of the export, because the import does not use them and a smaller row keeps the request small enough for plans with more service rows. Keep retaining them; an entry that retains none of the exported fields leaves its row without inputs. Unknown context fields are omitted. `null` is not an absent value. Heroku's cost-engine fragment MUST pass `export_inputs` to its assembler unchanged.

`configurationSummary` and `description` are exported in every row, so write them for the reader of a cost estimate and keep them short. The lengths here are targets, not limits:

- `configurationSummary` is the one line a reviewer reads next to the amount. State only the configuration that was priced, as one compact sentence or semicolon list: the service or engine (and the version where the price depends on it), instance class or size, count, hours or usage quantity, storage or capacity, the option that set the rate (Multi-AZ or single-AZ, on-demand or reserved), and the region only when it differs from `regionCode`. Leave out the rationale, the source resource, caveats about the design and how the rate was looked up. Aim for under about 200 characters. Good: `RDS PostgreSQL 16, db.m6g.large, Multi-AZ rate, on-demand, 730 hours/month; 128 GiB gp3`. Too long: `RDS for PostgreSQL 16 on db.m6g.large at 730 hours/month with 128 GiB gp3, replacing the source flexible server. Designed single-AZ; the instance and storage rates used are the rate card's Multi-AZ rows, so this amount overstates a single-AZ deployment.` That caveat belongs in the estimate's warnings; the summary keeps the fact that the Multi-AZ rate was priced.
- `description` is optional. Write it only when it adds what the service name and the configuration summary do not: what the row is for, in the customer's terms, as one short phrase such as `Web tier for the storefront`. Aim for under about 120 characters. Leave it out rather than restate the mapping rationale or the configuration.

Use the actual amount pointer: infrastructure uses the first present `monthly`, `mid` or `right_sized_monthly` field of a selected breakdown entry, or the entry itself for a bare number. A `supporting` group without a figure of its own is selected per child, so retain each priced child at `/projected_costs/breakdown/supporting/<child>` (bare number) or `/projected_costs/breakdown/supporting/<child>/<field>`; a `supporting` entry with its own figure is one row, and a group marked `excluded_from_total` or carrying an `exclusion_reason` has no rows. Billing uses the original `/aws_projection/services/<index>/aws_mid` index before filtering. AI uses `/cost_comparison/projected_bedrock_monthly` and retains all models/usage contributing to that aggregate, not only the recommended model. Escape `~` as `~0` and `/` as `~1` in pointer keys.

When a row records `source.resourceIds`, provide matching `resourceIdPointers` and `configurationPointers` in the same order. Each pair must select the ID field and nonempty configuration object of the same design resource. For example, `/services/0/source_resource_id` and `/services/0/aws_config` bind a resource without matching its display name. Include every resource whose usage contributes to an aggregate. Controls or AI aggregates without concrete resource IDs may omit all three lists; retain their actual aggregate configuration/usage instead. Never manufacture an ID or a configuration object to satisfy validation.

On every source platform, a row actually priced on demand, with no upfront payment or commitment, retains the explicit `"0"` upfront amount; a row priced with an upfront payment retains that amount. A tier label such as Balanced alone is insufficient. A row whose upfront amount is unknown retains none, and then lacks one of the three members the import needs on every row. Billing ratios and unknown usage/configuration stay unknown. A target preference does not establish the rate region when the price came from another region.

The emitter verifies the recorded amount against the selected row, validates resource/configuration pointers, and checks the pre-pricing input snapshot. It derives `source.estimateFile` and `source.costPointer` from that verified local row for its own checks; neither is exported. If either was explicitly retained already, it must match. A stale snapshot or malformed context is omitted from the export; the assessment remains usable without a CSV.

## Selected workshop scenario

When workshop selection exists, you MUST preserve matching selected snapshots for preferences, every contributing design and every contributing estimate. The active `scenarios/index.json.active_scenario_id` and `preferences.workshop.active_scenario_id` must agree. Copy the complete estimate, including `export_inputs`, into the scenario snapshot. Do not modify retained evidence to disguise an older estimate as the current scenario.

The emitter compares the selected snapshots with the working files, checks any recorded `workshop.scenario_id`, and requires a retained `source.scenarioId` to equal the proven selected scenario ID; the ID is not exported. An absent/conflicting snapshot leaves that route's context unavailable. An AI track in a mixed workshop run needs its own matching design and estimate snapshots.

## Export

The Estimate and Generate handoff commands of gcp-to-aws, heroku-to-aws and azure-to-aws request version 2 with `--schema-version 2`. The emitter itself still defaults to version 1. A local v2 export uses:

```text
uv run --no-project <path-to-emit-plan-json.py> --migration-dir <run-directory> --schema-version 2
```

V2 preserves the selected scope, row order, `awsMonthlyBasis` and numeric monthly fields. FULL sums the selected base and AI amounts with decimal arithmetic; an exact sum that cannot round-trip through the numeric wire type falls back to the valid v1 summary. An oversized v2 file also falls back to v1. Read the produced `schemaVersion`; requesting v2 does not guarantee a v2 file or CSV eligibility.

Retained text limits are the maxima the emitter accepts, not lengths to aim for. They are UTF-16 code units, checked whether or not the field is exported: region 64, pricing basis 1024, configuration summary 4096, optional description 1024, source pointer 1024, scenario ID 128, and up to 100 resource IDs of 256 units each. Upfront is a plain decimal string of at most 128 characters, between zero and 100,000,000 inclusive. Keep the complete file within 512 KiB and the selected breakdown within 100 rows. Missing context or inconsistent totals leave CSV unavailable; do not repair prices to make the file eligible.
