# Estimate — Compliance Posture Cost Group

> Loaded by estimate-infra.md Part 2C-3 only when `preferences.design_constraints.compliance` resolves to a real regime (one or more of soc2, pci, hipaa, fedramp, gdpr, ccpa). The estate-wide pricing conventions in that file — priced from the design, not from a `services[]` row, exactly like Part 2C and Part 2C-2 — apply here.

**Emit this estate-wide cost group if and only if
`preferences.design_constraints.compliance` resolves to a real regime** — its `value`
(or its `default` when the row is still proposed) contains one or more of `soc2`,
`pci`, `hipaa`, `fedramp`, `gdpr`, `ccpa`. Absent / `[]` / `["none"]` / `["unknown"]` is
no regime: emit nothing here, exactly as a non-regulated estate does today. This is the
same gate Generate uses for `compliance.tf` (`generate-artifacts-infra.md` § Step 1.6);
the estimate prices what that file provisions — which, for `gdpr`/`ccpa`, is the rows
whose trigger does not require the Config recorder (Macie, CMK, VPC endpoints, Backup
Vault Lock), not the Config conformance pack (`compliance-core.md` Part 3 row 1 fires
only for `soc2`/`pci`/`hipaa`/`fedramp`, matching `baseline.tf`'s Config recorder).

The account baseline controls (the section above) stay **unpriced** because this skill
has no rate rows for CloudTrail / base GuardDuty / base Config / Security Hub. The
deeper controls `compliance.tf` adds **do** have rates, under
`references/vendored/pricing/aws-infra-pricing.json` → `compliance_posture`, so the
compliance posture is a **priced** estate-wide group — emitted from the design the way
Part 2C and Part 2C-2 are, not from a `services[]` row.

Build it per `references/vendored/compliance/compliance-core.md` Part 5 — that file is
the method; do not restate it here. Price each **triggered, uncommented** capability
from its `compliance_posture` key: Config conformance pack (`config_conformance_pack`),
Macie (`macie`), Inspector (`inspector`), GuardDuty protection plans
(`guardduty_protection_plans`), dedicated CMKs (`kms_cmk`), Backup Vault Lock
(`backup_vault_lock`), VPC interface endpoints (`vpc_interface_endpoint`), and WAF
managed rule groups (`waf_managed_rule_group`). The base Config recorder and the base
WAF ACL are priced elsewhere (the baseline, and the Part 2 `waf` line); these keys
price only the regime's additions, so do not double-count them.

**Vertical data-events row (`design_constraints.vertical` ∈ {`fintech`, `healthcare`}).**
When the vertical is fintech or healthcare, the Part 3b WORM audit trail adds a
**CloudTrail data events** row (`compliance_posture.cloudtrail_data_events`, `$0.10 per
100K events`) — object-level access logging on the records/transaction buckets, priced
into this same `compliance-posture` line as the one new priced capability the vertical
layer contributes. It is **usage-driven** (treated like the usage bullet below): price it
at the shared compliance-core Part 5 default — the low end of its documented band
(`cloudtrail_data_events.typical_monthly_low`, ~$1/mo as the component figure) — and write one `usage_assumptions[]` entry whose `line` is the
breakdown line this quantity feeds — **`line: "compliance-posture"`** (the `service_id` of
the consolidated line, per `estimation-infra.schema.json`: `line` is the
`projected_costs.breakdown` line, and `cloudtrail_data_events` is a *component* of it, not a
breakdown line of its own), **`metric: "cloudtrail_data_events"`**, a numeric **`value`** = the
shared compliance-core Part 5 default event count (**`1000000`**, i.e. ~$1.00/mo at $0.10 per 100K —
the low end of the $1–$10 band, matching the shared default so two runs on the same estate price
this line identically), **`unit: "events/month"`**, **`source: "default"`**. The reader
sees — and can correct — that event count.

> **`usage_assumptions[]` shape — schema is authoritative.** `estimation-infra.schema.json`
> defines `line` as the `projected_costs.breakdown` line a quantity feeds, so the entry above
> uses `line: "compliance-posture"` with the data-events quantity as its `metric`. The shared
> pricing note (`vendored/pricing/aws-infra-pricing.json` → `compliance_posture.cloudtrail_data_events._note`)
> and `vendored/compliance/compliance-core.md` Part 5 still carry the older example wording
> (`line: "cloudtrail_data_events"`, `metric: "data_events"`), which predates the schema
> reconciliation. Where they disagree, **the schema form here wins** for the emitted artifact —
> the mismatch is label-only (same priced number — both now `value: 1000000` — and the same
> `compliance_posture.cloudtrail_data_events` rate). Correcting the older label wording in the
> shared pricing note / Part 5 example is a separate shared-doc change still outstanding; this
> azure PR does not edit the shared tree.

The WORM Object Lock
preset itself adds **S3 storage only** (no new rate row); FIPS endpoints, CMK and VPC
endpoints reuse their existing rows. When the vertical is `general`, `govtech` or `edtech`,
no data-events row is added.

Emit one consolidated breakdown line, `service_id: "compliance-posture"`,
`cluster_id: null`, carrying `lift_monthly` == `right_sized_monthly` (posture controls
do not change with workload sizing), `pricing_source: "cached"`, a `basis`, and a
`components` object with one figure per enabled capability (its `components` must sum to
the line figure). It IS included in both totals.

- **Usage-driven capabilities** (Config evaluations, Macie, Inspector, GuardDuty plans,
  Backup storage, VPC-endpoint data) have no estate-measured quantity. Price each at the
  capability's documented small-startup band
  (`compliance_posture.<key>.typical_monthly_low`/`_high`, mid as the component figure),
  carry `band_percent` on the line, and write one `usage_assumptions[]` entry per such
  capability (the NAT-gateway convention: `line: "compliance-posture"`, `metric`,
  `source: "default"`), so the reader sees — and can correct — every number that is not
  measured. Never invent a precise quantity.
- **Fixed-rate capabilities** with no typical band (CMKs, WAF managed groups) price from
  a stated default count (`compliance_posture.kms_cmk.per_key_month` × assumed
  dedicated-key count; `compliance_posture.waf_managed_rule_group.per_group_month` ×
  assumed added-group count), each recorded in `assumptions[]`.

**High-cost opt-in controls stay out of the total and do NOT make it a floor.**
CloudHSM, Network Firewall, and Shield Advanced carry `_high_cost_opt_in: true` and are
emitted commented-out in `compliance.tf`. They are a deliberate non-choice, not an
unpriceable line, so they are **not** breakdown lines and carry **no** `exclusion_reason`
(which would wrongly flip `is_floor` per Part 2D). List them on the line's
`available_not_enabled` object with their indicative monthly cost from
`compliance_posture.<key>` (e.g. CloudHSM ~$1,150/mo per HSM, Network Firewall ~$284/mo
per AZ, Shield Advanced $3,000/mo per org), so the reader sees the cost of turning them
on without it entering the total.

The Region treatment is Part 2's: `compliance_posture` is in
`region_multipliers.unmultiplied`, so these rates are us-east-1 and the
`region_rate_mismatch` caveat already covers them — no family factor applies.
