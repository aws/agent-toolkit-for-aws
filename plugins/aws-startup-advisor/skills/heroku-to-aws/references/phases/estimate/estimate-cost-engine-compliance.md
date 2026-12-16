# Estimate — Compliance Posture Breakdown Entry

> Loaded by estimate-cost-engine.md Part 2B Step 5 only when `preferences.global.compliance` contains a deep-posture regime (one or more of soc2, pci, hipaa, fedramp). Part 2B's observability conventions (estate-wide entry, `usage_assumptions[]` the way the NAT line does) apply here.

Add this entry **only** when `preferences.global.compliance` contains a deep-posture regime — one or more of `soc2`, `pci`, `hipaa`, `fedramp`. `none`, `unknown`, absent, or a list that is only `gdpr`/`ccpa` adds nothing here: this is the same gate `terraform/compliance.tf` and Clarify CQ1–CQ4 use (`gdpr`/`ccpa` alone change retention in `baseline.tf`, not this posture). The entry prices exactly what `compliance.tf` provisions.

Which controls the regime triggers, and their pricing keys, are per Part 5 of `references/vendored/compliance/compliance-core.md` — that file is the method; do not restate its matrix here. Each triggered, uncommented control is a component priced from its `compliance_posture.<key>` block in `references/vendored/pricing/aws-infra-pricing.json`: `config_conformance_pack`, `macie`, `inspector`, `guardduty_protection_plans`, `kms_cmk`, `backup_vault_lock`, `vpc_interface_endpoint`. The CQ1–CQ4 answers decide which fire — `global.data_classification` (Macie), `global.key_management` (the `aws_kms_key.stack` `generate-terraform.md` Step 1.6 emits for `cmk`/`hsm`, priced here as `kms_cmk`; CloudHSM for `hsm` ships commented out, priced as the high-cost opt-in below), `global.audit_log_retention_years` (Backup Vault Lock), `global.network_isolation` (VPC interface endpoints). Any WAF web ACL is already priced on its own line, never here.

For each triggered control write a `usage_assumptions[]` entry (`line: "compliance_posture"`, with `metric`, `value`, `unit`, `source`) the way the NAT line does — never a hidden number — and price the component at the **low** band of `compliance_posture.<key>.typical_monthly_low`–`typical_monthly_high`, naming the band, with two exceptions that have an exact formula instead of a band:

- `kms_cmk`: a single `aws_kms_key.stack` key, so price `compliance_posture.kms_cmk.per_key_month` once (flat, not banded) — this is the stack-wide key, not a per-service count.
- `vpc_interface_endpoint`: price `compliance_posture.vpc_interface_endpoint.per_az_month` × the number of interface endpoints `compliance.tf` emits (one per in-use AWS service, compliance-core Part 3 row 10) × the number of AZs the design uses, stating the endpoint count and AZ count as the `usage_assumptions[]` metric. Do not use `typical_monthly_low` here — it is a generic approximation `per_az_month` already prices exactly.

**Vertical controls (`preferences.design_constraints.vertical` ≠ `general`).** When the vertical is `fintech` or `healthcare`, the Part 3b audit trail adds one new priced line: **CloudTrail data events** (the separate data-events-only trail `generate-terraform.md` Step 1.6 emits on the records/transaction buckets). Price it from the **CloudTrail data events** row in `references/shared/heroku-pricing-cache.md` ($0.10 per 100K events) and state the event count in `usage_assumptions[]` the way the NAT line does — `line: "cloudtrail_data_events"`, `metric: "data_events"`, `value: 1000000`, `unit: "events/month"`, `source: "default"` — never a hidden number. The default event count is **1,000,000 events/month** (≈ $1.00/mo), the stated default in that cache row, so two runs on the same estate price this line identically; use a measured or user-stated figure (with `source` set accordingly) when one exists. Every other vertical control reuses a free or already-priced component (the WORM retention preset adds S3 storage only; FIPS endpoints, CMK, Macie-scope tightening, and VPC endpoints reuse their existing rows), so no other new line. When `vertical` is `general`, add nothing here. Rates are us-east-1 (`region_multipliers.unmultiplied`); state the mismatch.

High-cost opt-in controls (CloudHSM, Network Firewall, Shield Advanced) ship commented out in `compliance.tf`, are **excluded** from every total, and are listed "Available, not enabled". The posture does not change with right-sizing: this entry takes no Multi-AZ uplift and no commitment discount, so it is identical in Premium, Balanced, and Optimized. Rates are us-east-1 (`region_multipliers.unmultiplied`); state the mismatch.

Add to `projected_costs.breakdown`:

```json
{
  "service": "Compliance & security posture",
  "low": "<Σ each triggered, uncommented control's priced figure — typical_monthly_low for a banded control, the exact formula result for kms_cmk and vpc_interface_endpoint>",
  "mid": "<same sum — the known-cost floor, baked into aws_monthly_balanced>",
  "high": "<Σ typical_monthly_high for a banded control; the same formula result (high equals low) for kms_cmk and vpc_interface_endpoint>",
  "accuracy": "±50% (usage-driven — confirm against each service's console estimate)",
  "pricing_source": "cached",
  "components": {"<compliance_posture key>": "<its priced figure, per the rule above>"},
  "volume_source": "heuristic",
  "note": "Regulated-industry controls terraform/compliance.tf provisions for <regime(s)>. Priced at us-east-1 (regional spread not measured). High-cost opt-in controls (CloudHSM, Network Firewall, Shield Advanced) ship commented out and are excluded here. Unchanged across Premium / Balanced / Optimized."
}
```
