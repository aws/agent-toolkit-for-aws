# Part 4: GCP Data Transfer Egress — estimation branches

> Conditional fragment of `estimate-infra.md` — loaded when billing data (non-empty `services[]`) OR sized inventory exists. The "neither available" fallback and artifact-placement rules stay in `estimate-infra.md` Part 4.

## IF billing data IS available (`billing-profile.json` exists with non-empty `services[]`):

**Data transfer** — egress fees from GCP during migration. GCP charges for outbound data transfer; volume depends on database sizes and storage to migrate. Use the billing data to estimate the volume of data that needs to move.

Set `billing_data_available: true` in the output `migration_cost_considerations` object.

## IF billing data is NOT available but the inventory carries database/disk sizes:

You MUST identify the actual source field for each size. A rate-card default
used for a recurring-cost illustration is not a discovered provisioned disk.
Do not describe the user's logical database-data estimate as an authored
provisioned-disk cap. If neither billing nor an actual provisioned/source size is
available, use the unavailable branch below.

Provisioned sizes are an UPPER BOUND on one-time migration egress (actual data
≤ provisioned; #149's sizing caveat applies). Present a bounded estimate, never
a point figure:

Set `migration_cost_considerations` to:

```json
{
  "categories": [
    "GCP data transfer egress (upper bound): ≤ <sum of provisioned DB disk + known storage GB> GB × $0.12/GB ≈ ≤ $<N> one-time"
  ],
  "billing_data_available": false,
  "baseline_available": true,
  "note": "Upper bound from PROVISIONED sizes (actual data is typically smaller). Object-storage volume is unknown without billing data — a billing export tightens this to measured volumes."
}
```
