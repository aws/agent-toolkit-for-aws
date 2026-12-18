# Estimate Phase: Infrastructure Cost Analysis

> Loaded by estimate.md when aws-design.json exists.

Before pricing, follow `references/vendored/estimate/cost-export-inputs.md` for
`estimation-infra.json`: capture the input snapshot, retain selected-row evidence
while calculating, and include `export_inputs` in the output when available.
Missing export evidence does not change the existing Estimate completion gates.

**Execute ALL steps in order. Do not skip or optimize.**

## Pricing Mode

The parent `estimate.md` determines pricing source before loading this file.

**Price lookup order for each AWS service in `aws-design.json`:**

1. **`shared/pricing-cache.md` (primary)** — Read once. Set `pricing_source.status: "cached"`. **Before using, check staleness:** compute `days_since_cache = today − cache "Last updated" date`. If `days_since_cache > 30`, keep `status: "cached"` (the schema enum is `cached | cached_fallback | unavailable`; there is no `cached_stale` status) and flag staleness in `pricing_source.fallback_staleness` — set `is_stale: true` and `staleness_warning: "Pricing cache is more than 30 days old — AI model prices may have changed. Verify against aws.amazon.com/bedrock/pricing."` — then prepend that warning to the estimate output. Infrastructure prices (Fargate, RDS, S3, etc.) remain reliable; only AI model prices are affected by staleness. If `days_since_cache ≤ 30`, use the price directly with `is_stale: false`.
2. **Unavailable** — If a service is NOT in the cache, set `pricing_source: "unavailable"`. Add to `services_with_missing_fallback` and warn the user.

**Target-Region pricing.** Every cached rate is us-east-1. When `preferences.json` → `design_constraints.target_region` is any Region other than us-east-1 — a non-commercial target such as a GovCloud Region included, which `estimate.md` Step 0c makes no offer for, so it reaches the fragment's rule that prices an unlisted Region at us-east-1 with the band widened — OR `$MIGRATION_DIR/region-rates.json` has `status` `measured` for the target Region (`estimate.md` Step 0c wrote it), load `estimate-infra-region-rates.md` and follow it to price every row for the target Region, recording `pricing_source.region_factor` or `pricing_source.live_check` as that file directs. Otherwise the target is us-east-1 priced from the cache: every row uses its us-east-1 cached rate directly, with no Region factor.

For typical migrations (Fargate, Aurora/RDS, Aurora Serverless v2, S3, ALB, NAT Gateway, Lambda, Secrets Manager, CloudWatch, ElastiCache, DynamoDB), ALL prices are in `pricing-cache.md`. Zero MCP calls needed.

## Step 0: Validate Design Output

Before pricing queries, validate `aws-design.json`:

1. **File exists**: If missing, **STOP**. Output: "Phase 3 (Design) not completed. Run Phase 3 first."
2. **Valid JSON**: If parse fails, **STOP**. Output: "Design file corrupted (invalid JSON). Re-run Phase 3."
3. **Required fields**:
   - `clusters` array is not empty: If empty, **STOP**. Output: "No clusters in design. Re-run Phase 3."
   - Each cluster has `resources` array: If missing, **STOP**. Output: "Cluster [id] missing resources. Re-run Phase 3."
   - Each resource has `aws_service` field: If missing, **STOP**. Output: "Resource [address] missing aws_service. Re-run Phase 3."
   - Each resource has `aws_config` field: If missing, **STOP**. Output: "Resource [address] missing aws_config. Re-run Phase 3."

If all validations pass, proceed to Part 1.

## Pricing Recipes (Reference Only — Cache Is Primary)

Rates come from the cache. The one live lookup is `estimate.md` Step 0c (optional measured Region rates, a fixed script). The table below is retained as a reference for service codes and
must NOT be used to make any other pricing call.

| AWS Service          | service_code      | filters                                                                                                                                                                                                                                  | output_options                                                                                                                                     |
| -------------------- | ----------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| Fargate              | AmazonECS         | `[{"Field":"productFamily","Value":"Compute"}]`                                                                                                                                                                                          | `{"pricing_terms":["OnDemand"],"product_attributes":["usagetype","location"],"exclude_free_products":true}`                                        |
| Aurora PostgreSQL    | AmazonRDS         | `[{"Field":"databaseEngine","Value":"Aurora PostgreSQL"},{"Field":"deploymentOption","Value":"Single-AZ"}]`                                                                                                                              | `{"pricing_terms":["OnDemand"],"product_attributes":["instanceType","databaseEngine","deploymentOption","location"],"exclude_free_products":true}` |
| RDS PostgreSQL       | AmazonRDS         | `[{"Field":"databaseEngine","Value":"PostgreSQL"},{"Field":"deploymentOption","Value":"Multi-AZ"}]`                                                                                                                                      | `{"pricing_terms":["OnDemand"],"product_attributes":["instanceType","databaseEngine","deploymentOption","location"],"exclude_free_products":true}` |
| Aurora MySQL         | AmazonRDS         | `[{"Field":"databaseEngine","Value":"Aurora MySQL"},{"Field":"deploymentOption","Value":"Single-AZ"}]`                                                                                                                                   | `{"pricing_terms":["OnDemand"],"product_attributes":["instanceType","databaseEngine","deploymentOption","location"],"exclude_free_products":true}` |
| Aurora Serverless v2 | AmazonRDS         | `[{"Field":"usagetype","Value":["Aurora:ServerlessV2Usage","Aurora:ServerlessV2IOOptimizedUsage"],"Type":"ANY_OF"}]`                                                                                                                     | `{"pricing_terms":["OnDemand"],"product_attributes":["usagetype","databaseEngine","location"],"exclude_free_products":true}`                       |
| S3                   | AmazonS3          | `[{"Field":"storageClass","Value":"General Purpose"}]`                                                                                                                                                                                   | `{"pricing_terms":["OnDemand"],"product_attributes":["storageClass","volumeType","location"],"exclude_free_products":true}`                        |
| ALB                  | AWSELB            | `[{"Field":"productFamily","Value":"Load Balancer-Application"}]`                                                                                                                                                                        | `{"pricing_terms":["OnDemand"],"product_attributes":["productFamily","location"],"exclude_free_products":true}`                                    |
| NAT Gateway          | AmazonEC2         | `[{"Field":"productFamily","Value":"NAT Gateway"}]`                                                                                                                                                                                      | `{"pricing_terms":["OnDemand"],"product_attributes":["productFamily","location","group"],"exclude_free_products":true}`                            |
| Lambda               | AWSLambda         | `[{"Field":"group","Value":"AWS-Lambda-Duration"}]`                                                                                                                                                                                      | `{"pricing_terms":["OnDemand"],"product_attributes":["group","location","usagetype"],"exclude_free_products":true}`                                |
| Secrets Manager      | AWSSecretsManager | `[]`                                                                                                                                                                                                                                     | `{"pricing_terms":["OnDemand"],"exclude_free_products":true}`                                                                                      |
| CloudWatch Logs      | AmazonCloudWatch  | `[{"Field":"usagetype","Value":"DataProcessing-Bytes"}]`                                                                                                                                                                                 | `{"pricing_terms":["OnDemand"],"product_attributes":["productFamily","location","usagetype"],"exclude_free_products":true}`                        |
| ElastiCache Valkey   | AmazonElastiCache | `[{"Field":"cacheEngine","Value":"Valkey"},{"Field":"instanceType","Value":"cache.t4g","Type":"CONTAINS"}]`                                                                                                                               | `{"pricing_terms":["OnDemand"],"product_attributes":["instanceType","cacheEngine","location"],"exclude_free_products":true}`                       |
| EC2 (Graviton/x86)   | AmazonEC2         | `[{"Field":"instanceType","Value":"<m7g.xlarge or x86 equivalent>"},{"Field":"operatingSystem","Value":"Linux"},{"Field":"tenancy","Value":"Shared"},{"Field":"preInstalledSw","Value":"NA"},{"Field":"capacitystatus","Value":"Used"}]` | `{"pricing_terms":["OnDemand"],"product_attributes":["instanceType","location"],"exclude_free_products":true}`                                     |
| DynamoDB             | AmazonDynamoDB    | `[]`                                                                                                                                                                                                                                     | `{"pricing_terms":["OnDemand"],"product_attributes":["group","location"],"exclude_free_products":true}`                                            |

**Important notes on MCP filters:**

- **Fargate**: Use `productFamily=Compute`, NOT EC2-style filters (operatingSystem, tenancy, capacitystatus do not exist in AmazonECS)
- **Aurora (PostgreSQL/MySQL)**: Use `deploymentOption=Single-AZ`. Aurora handles multi-AZ replication natively — there is no "Multi-AZ" pricing option for Aurora
- **Lambda**: Filter by `group=AWS-Lambda-Duration` for compute pricing, separate call with `group=AWS-Lambda-Requests` for request pricing
- **CloudWatch**: Filter by specific `usagetype=DataProcessing-Bytes` for log ingestion pricing (avoids pulling all vended log types)

**Batching rule:** If MCP calls are needed, group up to 4 requests in parallel per turn.

---

## Part 1: Calculate Current GCP Costs

Determine the current GCP monthly infrastructure costs. Use the best available source:

1. **`billing-profile.json` (preferred)** — Use actual billing data as the GCP baseline. Highest confidence (±5%). **Only when it has non-empty `services[]`.** A **skip-record** profile (empty `services[]` with non-empty `warnings[]` — every billing file was an unrecognized non-GCP export, per `discover-billing.md`) is **not** usable spend: skip this source and fall through to the inventory rate card below. Never take a $0 baseline from a skip record.
2. **`gcp-resource-inventory.json` (fallback)** — Derive costs from discovered
   resource sizing using `references/shared/gcp-infra-pricing-cache.md` — never
   from remembered GCP prices. Wider range (±20-30%). Procedure:
   - For each inventory resource, apply the matching rate-card derivation
     (Cloud SQL tier decoding × HA multiplier + disk; Memorystore GB × tier
     band; GCE/GKE-node machine types × 730; GKE cluster fee). Config field
     names may be capture-shaped (`settings.tier`, `settings.dataDiskSizeGb`,
     `memorySizeGb`) or Terraform-shaped (`tier`, `disk_size`) — resolve
     either.
   - Resources the rate card marks NOT derivable (Cloud Run, Functions,
     Pub/Sub, buckets, Autopilot, egress) are EXCLUDED from the total with
     reason `"usage_based"`; name each in `warnings[]` with: "usage-based —
     not derivable from sizing; provide a billing export for the full
     baseline." (Exclusion reason enum: `usage_based`, `no_standing_charge`,
     `unpriced_gcp` — nothing else.)
   - A sized resource whose rate is missing from the card → `"unpriced_gcp"`,
     excluded, warned. Never guess a rate. When `settings.dataDiskType` is
     absent, assume `PD_SSD` (the Cloud SQL default) and say so in the
     derivation entry. When `settings.backupConfiguration.enabled` is true,
     add a backup-storage line using the card's backup rate against the
     provisioned disk size as an upper bound, labeled "(backup upper bound)".
   - No-standing-charge resources (VPC networks/subnets, service accounts,
     IAM, secrets at trivial volume) are excluded with reason
     `"no_standing_charge"` — NOT the usage-based warning.
   - Set `current_costs.source: "inventory_estimate"` (the value
     `schema-estimate-infra.md` already enumerates) and
     `current_costs.accuracy: "±20-30%"`.
   - Shape: `current_costs.breakdown` stays the schema's category-keyed map
     (`compute` / `database` / `cache` / `storage` / ...); record the
     per-resource arithmetic in an additive `current_costs.derivation[]`
     array (address, resolved config, calculation string, monthly), and the
     exclusions in `current_costs.excluded_resources[]` +
     `current_costs.warnings[]`.
   - `baseline_note` (mandatory): "Derived from discovered resource sizing ×
     GCP list rates — not a bill. Excludes usage-based services (Cloud Run,
     bandwidth, storage volume), sustained-use/committed-use discounts, and
     credits; your invoice may differ materially."
3. **`preferences.json` → `design_constraints.gcp_monthly_spend.value`** —
   User-provided monthly spend from clarification, only when it is a confirmed
   numeric amount or spend band. `"unknown"` is not zero or a default band; skip
   it as a baseline source. Apply the same rule to `cloud_run_monthly_spend`.
4. **Ask the user** — If none of the above are available and the user has not
   already answered unknown, ask: "I need your current GCP monthly spend to
   produce a meaningful cost comparison. What is your approximate GCP monthly
   infrastructure cost?" Use the user's answer. If the user declines, is unsure,
   or already said unknown, set `current_costs.source: "unavailable"` and
   `current_costs.gcp_monthly: null`, `current_costs.gcp_annual: null`. Set baseline,
   difference, savings, and percentage comparison values to null, not zero.
   Present AWS costs without a GCP comparison and note:
   "GCP baseline unavailable — AWS costs shown without comparison."

Present the GCP baseline as a total and per-service breakdown, noting which source was used.

**Baseline-quality display label (derived from `current_costs.source` — no new field):**

| `current_costs.source` | Display label                                                                                   |
| ---------------------- | ----------------------------------------------------------------------------------------------- |
| `"billing_data"`       | "Measured from your GCP billing (±5%)"                                                          |
| `"inventory_estimate"` | "Estimated from resource configs (±20–30%) — standing charges only; excludes usage-based costs" |
| `"preferences"`        | "Your stated spend band from Clarify (midpoint used)"                                           |
| `"user_provided"`      | "Your stated figure (unverified)"                                                               |
| `"unavailable"`        | "No GCP baseline — AWS costs shown without comparison"                                          |

**Not-comparable rule (hard):** Never present an inventory-only GCP figure side-by-side with a user spend band (or vice versa) as if they measure the same thing — an inventory estimate captures standing charges for discovered resources, not the full bill. When both exist and disagree by more than the accuracy band, show both, labeled, with one line: "These measure different things — the billing figure (or your stated band) is the decision baseline; the inventory figure only covers discovered resources." Every GCP-vs-AWS comparison row states its baseline label.

### CUD-Aware Baseline (when billing data available)

If `billing-profile.json` contains `commitments.has_active_cuds == true`:

1. **Use list price as the GCP baseline**: The `services[].monthly_cost` values already use list price (commitment fee rows excluded by discover phase). Use `cost_basis.total_at_list` as the total GCP baseline for comparison.
2. **Do not include commitment fees in workload costs**: Commitment fee rows are billing artifacts with no AWS equivalent — they are already excluded from `services[]`.
3. **Record the effective discount for Part 3**: Note `commitments.effective_discount_percent` — this is the customer's current GCP discount rate that will be compared against AWS Savings Plan rates.

This ensures the comparison is GCP list price vs. AWS on-demand (both uncommitted baselines), with commitment options presented separately as optimization opportunities.

---

## Part 2: Calculate Projected AWS Costs

**Security baseline coverage (always required):** Add a `security_baseline` entry to `projected_costs.breakdown` with `service: "AWS Security Baseline (Tier 1)"`, low/mid/high estimates of $3/$14.50/$30 per month (mid rounds to $15 for whole-dollar display), `accuracy: "±25%"`, and a `components` sub-object breaking down CloudTrail S3 storage (~$1.50/mo mid), GuardDuty (~~$13/mo mid after free trial), AWS Budgets ($0), and the free controls. If `preferences.json` → `design_constraints.compliance.value` (the canonical location Clarify writes — NOT a top-level `compliance` key, which Clarify never writes) contains any of `soc2`, `pci`, `hipaa`, `fedramp` (treat absent / `none` / `unknown` as empty), also add a sibling `security_baseline_compliance` entry with low/mid/high estimates of $3/$13.50/$25 per month (mid rounds to $14 for display), `accuracy: "±25%"`, `emission_reason` field citing the declared compliance values, and a `components` sub-object breaking down AWS Config (~$6/mo mid continuous), Config S3 storage (~~ $0.50/mo mid), Security Hub + FSBP (~$7/mo mid after free trial), and extra standards (free). Per-unit rates are grounded in the AWS Pricing API for us-east-1 as of 2026-05-04 (Config pricing effective 2025-09-01, Security Hub effective 2026-03-01). Cite source as `references/shared/pricing-cache.md § Security Baseline`. Both line items use the same `mid` as flat additives to each tier total (Premium/Balanced/Optimized). Low/high values describe uncertainty, not purchasable tiers: never turn them into scenario savings or premiums.

For each service in `aws-design.json`, calculate monthly cost using rates from `pricing-cache.md`. Track `pricing_source` per service.

You MUST price the complete selected capacity. For Fargate this is
`desired_count × (vCPU_per_task × vCPU_rate + memory_GiB_per_task × memory_rate) × hours`.
Two subnets do not substitute for two tasks. Preserve the Design count and
per-task size, including an application HA requirement retained during a
database-only workshop edit. If a rate is derived from another cached SKU, mark
the line item's `pricing_source: "estimated"` and list it in
`pricing_source.services_by_source.estimated`; it is not a direct cached quote.

For every line item, store its rate/quantity arithmetic in `calculation` and use
the calculated amount as `monthly`. Recompute component sums and tier totals
with a local script before writing the artifact; round only for display. Facts
read from source belong in `decision_basis.measured`; inferred provider defaults
and pricing approximations belong in `decision_basis.assumed`. An inventory rate
card is an estimate, never a measured bill.

**Secret Manager coverage (mandatory):** If any mapped resource has `gcp_type` of `google_secret_manager_secret` or `google_secret_manager_secret_version`, ensure an `aws_service` entry for **Secrets Manager** is present in the estimate breakdown. Do not collapse this into a generic "supporting" line item.

**BigQuery / deferred analytics (mandatory):** For any resource where `aws_service` is exactly **`Deferred — specialist engagement`** OR `gcp_type` starts with `google_bigquery_`:

- **Do not** apply Athena, Redshift, Glue, or EMR rates as the plugin’s “projected” analytics stack.
- **Exclude** these resources from Premium / Balanced / Optimized **numeric totals** (or list them under a `deferred_services[]` / `excluded_from_totals` section in `estimation-infra.json` with reason: _pending specialist engagement_).
- In the user-facing summary, state that **AWS analytics costs are unknown** until the **AWS account team** and/or **data analytics migration partner** defines the target architecture.

**Unmapped resources (mandatory):** For any resource where `aws_service` is exactly **`Unmapped — manual review required`** (design-infra.md's no-automated-target fallback for a GCP type it could not map): **exclude** it from Premium / Balanced / Optimized numeric totals the same way (list it under `excluded_from_totals` / `deferred_services[]` with reason: _unmapped, pending manual review_ — never priced at $0, which would understate the total). In the user-facing summary, name each one (GCP type + address) and state that no AWS cost could be projected because no automated target was chosen; it is not a BigQuery / specialist-engagement case.

Calculate 3 cost tiers. They are **pricing scenarios for the same design** (the plugin-wide rule in `references/vendored/report/report-decision-core.md` § Cost Comparison), never different builds:

| Tier          | Definition                                                                             | How to derive it for this stack                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| ------------- | -------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Premium**   | Balanced plus the Multi-AZ uplift                                                      | Reprice each single-AZ RDS line at the cached Multi-AZ rate (`shared/pricing-cache.md` § RDS PostgreSQL); ElastiCache ×2 when single-AZ. Aurora, ALB, S3, Lambda get no uplift (intrinsically Multi-AZ); Fargate is task-size driven (no uplift); NAT Gateway and EC2 have no AZ-rate variant. No generation or instance-family skew. Premium equals Balanced when no line qualifies — record that in `scenario_deltas.premium`                                                  |
| **Balanced**  | Right-sized design at on-demand rates (like-for-like when no utilization data exists) | The figure the generated Terraform implements; the primary row vs GCP                                                                                                                                                                                                                                                                                                                                                                                                                |
| **Optimized** | Balanced with a 1-year no-upfront commitment discount on RI/SP-eligible lines only     | Compute Savings Plan at `references/vendored/estimate/commitment-discount-ranges.json` → `rates.compute_savings_plan.rate` (0.30, the 1-year no-upfront mid-point) on Fargate / EC2 and, at its `service_caps.aws_lambda.cap` (0.12), on Lambda duration only (requests get no discount); Database Savings Plan at `rates.database_savings_plan_provisioned.rate` (0.20) on every Database-SP-eligible target this skill designs: provisioned RDS / Aurora and node-based ElastiCache **for Valkey** (Redis OSS and Memcached excluded), and on DynamoDB (Firestore / Datastore targets) at the `service_caps` cap instead of the product rate (0.18 on-demand throughput, 0.12 provisioned capacity). Generation 7+ gate: a provisioned database or cache line takes the Database Savings Plan only when its recorded instance class is Generation 7 or newer (the integer in the family token: `db.t4g` 4, `db.m6g` 6, `cache.t3` 3, `db.r7g` 7) and, for ElastiCache, only on Valkey (`commitment-discount-ranges.json` → `generation_gate`); a line with no recorded class is ineligible, never assumed, and `_optimized_basis` says which lines are ineligible and why, and that a Generation 7+ class would qualify (DynamoDB and serverless offerings are not generation-gated); S3, ALB, NAT Gateway, CloudWatch, Secrets Manager, ECR and the security baseline unchanged. Round each line's discount to whole dollars before summing; state the rate(s) and both subtotals in `projected_costs` (`_optimized_basis`). Eligibility: `references/vendored/estimate/ri-sp-eligibility.md` |

Spot pricing, S3 Infrequent Access and every other consumption-model or storage-class assumption are **never** tier inputs — they are Part 6 `optimization_opportunities` rows with their own `savings_monthly`.
**Per-service calculation approach:**

| Domain                      | Formula                                                                                                                                                                                                                                                                      | Key inputs from aws-design.json                                                       |
| --------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| Compute (Fargate)           | (vCPU × vCPU rate + memory GB × memory rate) × 730 hours × instance count                                                                                                                                                                                                    | `aws_config.cpu`, `aws_config.memory`                                                 |
| Compute (Lambda)            | requests × request rate + (requests × duration × memory GB) × GB-second rate                                                                                                                                                                                                 | Estimated from usage patterns                                                         |
| Compute (EC2)               | EC2 rate for `instance_type` (EC2 pricing rows) × 730 hours × instance count + root-volume EBS: `root_volume.size_gib` × EBS gp3 rate (`pricing-cache.md` § EBS). When `root_volume.size_gib` is `null` (image default unstated), price the instance only — do **not** assume a size (`disk-ebs-sizing.json` § `size.absent_size` rules out substituting a remembered default; a GCE image default can be below the 10 GB GCE disk minimum, so guessing would also understate it). Say so in the line's `calculation` (e.g. "… + root-volume excluded, boot disk size not discovered"): its root-volume cost is excluded because the boot disk size was not discovered, so this line's figure (and the totals) are a floor for that instance. A `root_volume.volume_type` other than `gp3` is priced at the gp3 rate with a caveat (io2/st1/sc1 not cached). One line item per `google_compute_instance` → EC2 mapping. | `aws_config.instance_type`, `aws_config.root_volume`, instance count |
| Compute (Elastic Beanstalk) | EC2 rate for `instance_type` (EC2 pricing rows) × 730 hours × `min_instances` + root-volume EBS (`root_volume.size_gib` × EBS gp3 rate, else EB default 8 GiB) × `min_instances` + ALB fixed monthly + LCU estimate **when `environment_type == "LoadBalanced"`** (SingleInstance has no ALB). EB service fee is $0. One line item per EB environment (per App Engine service). | `aws_config.instance_type`, `aws_config.root_volume`, `aws_config.min_instances`, `aws_config.environment_type` |
| Database (Aurora)           | instance rate × 730 hours × instance count + storage GB × storage rate + I/O estimate                                                                                                                                                                                        | `aws_config.instance_class`, `aws_config.allocated_storage`                           |
| Database (RDS)              | instance rate × 730 hours × instance count + storage GB × storage rate                                                                                                                                                                                                       | `aws_config.instance_class`, `aws_config.allocated_storage`                           |
| Storage (S3)                | GB × per-GB rate + request estimates                                                                                                                                                                                                                                         | `aws_config.storage_gb` or source `gcp_config`                                        |
| Networking (ALB)            | fixed monthly + LCU estimate. **Exclude LoadBalanced Elastic Beanstalk environments** — their ALB is already priced in the EB compute row; do not also count them here (EB manages its own LB, with no standalone `aws_lb` resource).                                        | From compute service count, minus LoadBalanced EB environments                        |
| Security (WAF)              | `waf.web_acl_monthly` + 3 × `waf.rule_monthly` + `waf.per_million_requests` × estimated monthly requests (millions). One ACL per internet-facing ALB the root generates, including each LoadBalanced Elastic Beanstalk environment (tf-best-practices § Internet-facing ALB: three AWS managed rule groups, so 3 rules; the EB compute row prices that ALB and does not price this ACL). A root whose only public service is LoadBalanced EB still gets this line. Requests: use that ALB or EB line's request basis; when none, assume 1M/month and say so in the line's `calculation` ("… × 1M requests/month (assumed, no measured volume)"). Skip Express Mode (`aws_config.ecs_mode: "express"` exposes no load balancer ARN, so no ACL is created) and skip when no associable internet-facing ALB is designed. | One per associable internet-facing ALB, including each LoadBalanced EB environment and excluding Express. Request basis from that ALB or EB line |
| Networking (NAT)            | fixed monthly × count + GB processed × data rate. Data processed: there is no measured runtime egress in the capture, so assume **100 GB/month per NAT gateway** (`source: "default"`), write it to `usage_assumptions[]` (`line: "nat_gateway"`, `metric: "data_processed"`, `unit: "GB/month"`) with a one-line note, and let the report show it so the user can correct the one number that moves this line. Use a measured or user-stated figure instead when one exists and set `source` accordingly. | From VPC design                                                                       |
| Security (Secrets Manager)  | secrets_count × per-secret monthly rate + api_calls_10k × per-10K API rate                                                                                                                                                                                                   | `aws_config.secrets_count`, `aws_config.api_calls_10k` (or inferred defaults)         |
| Supporting                  | Per-unit rates × quantities (secrets, log GB, metrics)                                                                                                                                                                                                                       | Inferred from service count                                                           |
| Compliance posture          | **Only when `design_constraints.compliance.value` has a real regime.** Add a `compliance_posture` cost group per `references/vendored/compliance/compliance-core.md` Part 5: price each triggered, uncommented capability (Config conformance pack, Macie, Inspector, GuardDuty protection plans, CMK, Backup Vault Lock, VPC endpoints, WAF managed rules) from `shared/pricing-cache-compliance.md` (load it only here, when the regime gate fires). Usage-driven rows (Macie, Inspector, GuardDuty plans) each get a stated `usage_assumptions[]` entry (the NAT-gateway convention). When `design_constraints.vertical` ∈ {`fintech`,`healthcare`} the Part 3b vertical controls join this group: price the **CloudTrail data events** row (audit trail on the records/transaction buckets) from `shared/pricing-cache-compliance.md` and state its event count in `usage_assumptions[]` (`line: "cloudtrail_data_events"`, `metric: "data_events"`, `value: 1000000`, `unit: "events/month"`, `source: "default"`) — the default is **1,000,000 events/month (≈ $1.00/mo)**, the shared low-band default (compliance-core.md Part 5), so two runs on the same estate price this line identically; the WORM retention preset adds S3 storage only, and FIPS endpoints/CMK/VPC endpoints reuse their existing rows (no new line). Commented-out high-cost controls (CloudHSM, Network Firewall, Shield Advanced) are listed **"Available, not enabled"** and **excluded from the monthly total**. | `design_constraints.{vertical,compliance,data_classification,key_management,audit_log_retention_years,network_isolation}` |

Show calculation breakdown per service: rate × quantity = cost. Present all 3 tiers side-by-side.

---

## Part 2B: Observability Cost Estimation (CloudWatch)

Every infrastructure estimate represents observability (CloudWatch + X-Ray) as an `observability` entry in `projected_costs.breakdown`, and that entry REPLACES any CloudWatch/log/metric portion that would otherwise appear in the Part 2 "Supporting" row — never double-count. Load `estimate-infra-observability.md` and follow it to size that entry; it draws on inputs no resource-type list captures (per-service custom metrics, alert policies, billing log/trace volume, detected tracing), so run it on every infrastructure estimate. It applies the CloudWatch always-free tier first and records the entry as `$0` only when Step 4 computes `$0` — never as a shortcut from the resource mix.

---

## Part 2C: Architecture Comparison (Graviton vs x86)

_Run only when_ `preferences.json` → `design_constraints.cpu_architecture.value` is `graviton` or `mixed` (i.e., at least one service targets Graviton). Skip entirely for `x86`.

**Load** `references/shared/graviton.md` (savings model) and `references/shared/schema-graviton.md` (the `architecture_comparison` schema).

Model **only the hourly price discount** — never the performance uplift. For the Balanced tier:

1. Sum the Balanced-tier monthly cost of all Graviton-targeted compute (EC2, Fargate, Lambda, Elastic Beanstalk EC2 instances, and Graviton-family managed services) using `pricing-cache.md` Graviton rows. For any family/size not cached, use the EC2 (Graviton/x86) recipe above. This is `graviton_monthly` (the compute portion).
2. Re-price the **same mapping** on the x86 equivalents (use the `x86 equivalent` column in `pricing-cache.md § EC2`, x86 Fargate/Lambda rates, and the x86 managed-service families). This is `x86_equivalent_monthly`.
3. Compute `savings_amount = x86_equivalent_monthly − graviton_monthly` and `savings_percent = savings_amount / x86_equivalent_monthly × 100` (one decimal).

Emit an `architecture_comparison` block in `estimation-infra.json` per the `schema-graviton.md` schema. This is **not** a fourth pricing tier — Graviton is the architecture within the Balanced/Premium/Optimized tiers, and the Balanced tier totals already reflect Graviton pricing when selected.

**Report consistency:** the migration report must render these exact figures (no recomputation in the report layer). Numeric agreement is currently a **manual self-check** — the post-write report validator (`shared/validate-migration-report.md`) gates structure and decision-core content but explicitly does not audit dollar figures. Rendering the Graviton savings in the report and adding an automated `architecture_comparison` numeric assertion to `validate-migration-report.py` are tracked as a **follow-up** (see `shared/graviton.md` → "Report rendering").

---

## Part 2D: Sizing bands (like-for-like vs right-sized)

_Run only when_ at least one `aws-design.json` mapping carries `sizing_provenance: "measured"` (Compute Engine → EC2 or Cloud SQL → RDS sized by `design-refs/compute.md` / `database.md` § Measured sizing). Skip entirely when every mapping is `declared`; the Balanced tier is then the like-for-like figure and no second band is shown.

Two bands, always both when this part runs:

| Band | What it prices | How |
| ---- | -------------- | --- |
| **Like-for-like** (`projected_costs.sizing_bands.like_for_like_monthly`) | Every EC2 and RDS mapping at its `like_for_like` size (the anchor recorded on every decision, measured or declared), plus the unchanged rest of the Balanced tier | Rebuild each measured row from `sized_from.like_for_like` (**not** from `uncapped` or `capped`, which are the right-sized picks); declared rows are already at like-for-like. Price with the EC2 (Graviton/x86) and RDS recipes; `knowledge/design/instance-catalog.json` gives the vCPU/memory of both sides so the row is checkable |
| **Right-sized** (`projected_costs.sizing_bands.right_sized_monthly`) | The design as recommended: `aws_config.instance_type` / `instance_class` (the `capped` pick), `aws_config.allocated_storage` (the same key the RDS recipe above prices). **`aws_config.rds_proxy: true` is not priced** — no RDS Proxy rate exists in this skill and Generate does not emit a proxy; it is a recommendation the report discloses (Appendix I), never a line item in either band | This is the Balanced tier itself (`aws_monthly_balanced`); the band restates it beside the like-for-like figure |

Record `sizing_bands.measured_resources`, `sizing_bands.delta_monthly = like_for_like_monthly − right_sized_monthly`, and `sizing_bands.basis` (one line: window days, `cost_optimization`, step cap). On every `projected_costs.breakdown` entry for an EC2 or RDS mapping add `sizing_basis` (`"measured"` | `"declared"`) and, when measured, `like_for_like_monthly` for that row so the report's Sizing basis column has a per-row source. This is **not** a fourth pricing tier: Premium / Balanced / Optimized stay as they are, and measured right-sizing is counted here and in the Balanced tier (it is a different mechanism from the Graviton performance uplift, which stays uncounted; see `references/vendored/design/graviton-core.md` § Savings model). `pricing_source` is unchanged. Burstable picks (`sized_from.burst_family`) are priced at the `t4g`/`t3` on-demand rate with no Unlimited-mode surcharge, and the report's Known limitations names them.

---

## Part 3: Cost Comparison

Present a side-by-side comparison:

- GCP current monthly total (at list price)
- AWS Premium / Balanced / Optimized monthly totals
- Difference (savings or increase) per tier vs GCP
- Per-service breakdown for the Balanced tier

### Commitment Context (if CUDs detected)

If `billing-profile.json` has `commitments.has_active_cuds == true`, add a `commitment_context` section to the comparison:

- **GCP effective committed rate**: The customer currently pays `effective_discount_percent`% below list via CUDs
- **AWS equivalent**:
  - **Compute Savings Plans** (Fargate, Lambda, EC2): up to 66% vs On-Demand at maximum term/discount; typical 1-year no-upfront **20–40%**
  - **Database Savings Plans** (Aurora, RDS, DynamoDB — any capacity mode, ElastiCache **for Valkey only**, etc.): up to **35%** (serverless) / up to **~20%** (provisioned instances), 1-year no-upfront
  - **RDS Reserved Instances** (alternative to Database Savings Plans on the same workload): up to **69%** (3-year All Upfront); locked to instance family/region — mutually exclusive with Database Savings Plans per workload
- **Fair comparison framing**: Present both an uncommitted comparison (GCP list vs. AWS on-demand) and a committed comparison (GCP net-of-CUD vs. AWS with 1yr commitments where applicable)
- **Migration timing note**: If the customer has active CUDs, note that CUD fees continue regardless of usage — migrating mid-commitment means paying both GCP CUD fees and AWS costs until the CUD term expires. For **Cloud Run → Fargate** or **GKE → Fargate** (re-platform) workloads, recommend establishing a 30–90 day AWS compute baseline before purchasing Compute Savings Plans (see Part 6).

Include in `estimation-infra.json` under `cost_comparison`:

```json
"commitment_context": {
  "gcp_has_active_cuds": true,
  "gcp_effective_discount_percent": 8.2,
  "gcp_monthly_at_list": 2450.00,
  "gcp_monthly_net_of_discounts": 2280.00,
  "aws_compute_savings_plan_discount": "up to 66% (Fargate/Lambda/EC2; max term); typical 20-40% (1yr no-upfront)",
  "aws_database_savings_plan_discount": "up to 35% (serverless) / up to 20% (provisioned) -- covers Aurora, RDS, DynamoDB (any capacity mode), ElastiCache for Valkey only, DocumentDB, Neptune, Keyspaces, Timestream, DMS, OpenSearch",
  "aws_rds_reserved_instance_discount": "up to 69% (specific instance family, 3yr All Upfront)",
  "aws_1yr_savings_plan_typical_discount": "20-40%",
  "aws_3yr_savings_plan_typical_discount": "40-66%",
  "note": "GCP baseline uses list price for apples-to-apples comparison. Customer currently saves 8.2% via CUDs. AWS Savings Plans (compute + database) offer comparable or deeper discounts post-migration. Database Savings Plans and RDS Reserved Instances are mutually exclusive on the same workload. For Cloud Run → Fargate or GKE → Fargate (re-platform), commit Compute Savings Plans after establishing a 30-90 day AWS usage baseline."
}
```

If `commitments.has_active_cuds == false` or the section is absent, omit `commitment_context` from the output.

---

## Part 4: GCP Data Transfer Egress (Vendor Fees Only)

This section covers **GCP vendor/network charges** for outbound data during migration — not human labor or professional-services costs (those are never presented as dollar estimates by this advisor).

**Billing data check:** Before generating this section, check if `$MIGRATION_DIR/billing-profile.json` exists **AND has non-empty `services[]`**. A **skip-record** profile (empty `services[]`, non-empty `warnings[]` — every billing file was an unrecognized non-GCP export, per `discover-billing.md`) does NOT count as billing data being available — there are no service line items to estimate egress volume from. Route a skip-record profile to the "IF billing data is NOT available" branch below (never to the "IS available" branch, even though the file exists on disk).

When `$MIGRATION_DIR/billing-profile.json` has non-empty `services[]`, OR billing is unavailable but the inventory carries database/disk sizes, load `estimate-infra-egress.md` and follow it to produce the `migration_cost_considerations` estimate. When neither a non-empty billing profile nor any sized inventory resource exists (a skip-record billing profile — empty `services[]`, non-empty `warnings[]` — counts as neither), there is no grounding for an egress projection; use the branch below.

### IF neither billing data nor any sized inventory resource exists:

**Omit GCP data transfer fee estimates.** There is no grounding for egress projections. Set `migration_cost_considerations` to:

```json
{
  "categories": [],
  "billing_data_available": false,
  "baseline_available": false,
  "note": "Data transfer cost estimates require GCP billing data. Re-run discovery with a GCP billing export to see GCP egress fee projections."
}
```

In the user-facing summary, when billing data is missing, state: "GCP data transfer egress estimates require billing data. Provide a billing export and re-run discovery to see vendor egress projections."

### Artifact placement

You MUST use the exact keys in `references/shared/schema-estimate-infra.md`.
Keep calculation and pricing provenance on their cost line items; baseline
warnings in `cost_comparison.not_comparable_warning`; financial summary text in
`financial_summary.recommendation`. Do not create parallel aliases such as
`recommendation_summary`. Reuse the recommendation block's conclusion when
summarizing it, rather than generating an independent verdict. Before marking
Estimate complete, check the saved artifact against the canonical schema and
correct any mismatches. Independent repository acceptance enforces this contract;
do not assume repository-only validation tools are installed in the skill runtime.

---

## Part 5: ROI Analysis

Present the monthly and annual cost difference between GCP baseline and each AWS tier (Premium, Balanced, Optimized). This is the recurring savings (or increase) the customer can expect.

- If AWS is cheaper: present the monthly and annual savings for each tier
- If AWS is more expensive: state clearly and note that cost savings alone do not justify migration — operational benefits must be the driver

**Operational efficiency factors to highlight** (qualitative — do not assign dollar values):

- Reduction in operational overhead from managed services (Fargate vs self-managed, RDS vs self-hosted DB)
- Reduced on-call burden from AWS-managed HA, patching, and scaling
- Engineering time freed for product work instead of infrastructure maintenance

**Non-cost benefits to present:** operational efficiency, global reach, service breadth, enterprise integration, vendor diversification, scaling flexibility (auto-scaling, spot instances, savings plans).

**Note:** GCP data transfer egress fees (if estimated in Part 4) are **vendor** one-time charges excluded from recurring ROI calculations — not human migration costs.

---

## Part 6: Cost Optimization Opportunities

**Eligibility, the three-state rendering model, and the required caveats
(baseline-before-committing, Activate credits, mutual exclusion) are defined
in `references/vendored/estimate/ri-sp-eligibility.md`.** Read that file before emitting
`optimization_opportunities[]` — it is the source of truth for which AWS
commitment product (if any) applies to a given service, including the
ElastiCache Valkey-vs-Redis-OSS split and the DynamoDB on-demand-vs-provisioned
split. The tables below cover the gcp-to-aws-specific entry shapes and
migration-source guidance (Cloud Run/GKE sizing caveats); where the two
disagree, `ri-sp-eligibility.md` governs.

**Always render this section**, even when nothing in the design qualifies for
an RI or Savings Plan — per the vendored file's three-state model, state
explicitly which state the design landed in rather than omitting the section.

**Relationship to cost tiers:** Premium / Balanced / Optimized totals in Part 2 are **pricing scenarios** for the same design. The **Optimized** tier already includes the commitment rows (Compute / Database Savings Plans) at their mid-point rate and nothing else. Entries in `optimization_opportunities` are **incremental post-migration actions** beyond the Balanced on-demand baseline — never add their savings on top of Optimized tier totals. Spot and S3-IA rows are opportunities only; no tier assumes them.

**Itemize the scenario deltas (`projected_costs.scenario_deltas` — required with three tiers):** while computing the Premium and Optimized totals, record each concrete difference vs Balanced as a string. Premium deltas are the uplift lines (which line, the Multi-AZ rate applied, the monthly delta, and the consequence — e.g. removes the single-AZ assumption). Optimized deltas are the commitment rows: the commitment ("1-year no-upfront Compute Savings Plan"), the rate and the eligible line, the monthly delta; they cover every eligible target (RDS / Aurora, ElastiCache for Valkey, DynamoDB at its cap), and a Generation 6-or-older database or cache line gets no delta (state in `_optimized_basis` that it is ineligible). Neither tier carries an architectural change (no resource added or removed) — those are `optimization_opportunities` rows. These strings render verbatim in the report's tier table ("vs Balanced, for this stack" column) and in the Present Summary tier table; never present an Optimized total whose embedded architectural changes are not itemized. Schema and examples: `shared/schema-estimate-infra.md` § Cost tiers.

Present applicable optimizations with estimated savings:

| Optimization                   | Savings Range                               | Applies To                                                                                                                                                                                            | When                                            |
| ------------------------------ | ------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------- |
| Compute Savings Plans          | 20–66%                                      | Fargate, Lambda, EC2                                                                                                                                                                                  | Post-migration (after 30–90 day usage baseline) |
| Database Savings Plans         | Up to 35% (serverless) / ~20% (provisioned, Generation 7+ instances only) | Aurora, RDS, DynamoDB (any capacity mode), ElastiCache **for Valkey only**, DocumentDB, Neptune, Keyspaces, Timestream, DMS, OpenSearch                                                               | Post-migration or after instance right-sizing   |
| RDS Reserved Instances         | Up to 69%                                   | RDS, Aurora (provisioned)                                                                                                                                                                             | Post-migration (after architecture stabilizes)  |
| DynamoDB Reserved Capacity     | Up to 54% (1yr) / up to 77% (3yr)           | DynamoDB, **provisioned Standard table class only** — not on-demand or Standard-IA                                                                                                                    | Post-migration (after usage baseline)           |
| ElastiCache Reserved Nodes     | 30–55%                                      | ElastiCache **for Redis OSS or Memcached, node-based (provisioned) only** — the lever when the target engine is not Valkey (Database SP does not cover it); does not exist for ElastiCache Serverless | Post-migration (after usage baseline)           |
| S3 Intelligent-Tiering / S3-IA | 38–50%                                      | S3 storage                                                                                                                                                                                            | During migration                                |
| Spot Instances                 | 60–90%                                      | Batch/non-critical EC2 workloads                                                                                                                                                                      | If batch jobs exist                             |

**RI and Savings Plan / Reserved Capacity are mutually exclusive per workload** (RDS RI vs Database SP on the same instance; DynamoDB reserved capacity vs Database SP on the same table) — never present both as stacking on one resource.

**AWS credits do not cover upfront commitment costs.** Promotional/Activate credits cannot be applied to the upfront cost of Reserved Instances or Savings Plans (Partial Upfront or All Upfront) — they only apply to the ongoing discounted hourly rate. State this once whenever this section is presented (chat summary or report), so a customer on Activate credits does not read "up to 66% off" as free.

**If none of the design's services are RI/SP/Reserved-Capacity/Reserved-Nodes-eligible** (per `references/vendored/estimate/ri-sp-eligibility.md`'s eligibility matrix — e.g. an AgentCore + S3 + Bedrock-on-demand-only design), do not omit this section. State plainly: "No 1-year/3-year commitment product applies to this architecture." When Bedrock is present, add: "Bedrock inference has a separate mechanism (Provisioned Throughput, 1- or 6-month commitment) — evaluate only above sustained high-volume, predictable traffic; it is not a Savings Plan or RI variant." `optimization_opportunities` may be an empty array in this case — do not fabricate an entry to avoid an empty list.

For each applicable optimization:

- **Compute Savings Plans:** emit percent range and post-migration timing; **omit `savings_monthly`** unless 30+ days of AWS usage data exist — do not size commitments from GCP Cloud Run or GKE billing alone (see below).
- **Database Savings Plans / RDS RIs:** may include preliminary `savings_monthly` only when the mapped target instance class is Generation 7 or newer (a `db.t4g` / `db.m6g` / `cache.t3` class is not Database-SP-eligible: percent-only guidance that says a Generation 7+ class would qualify, no dollar saving) **and** projected monthly DB on-demand cost exceeds **$50/month**; otherwise percent-only guidance.
- **S3 / Spot:** calculate before/after monthly cost when quantities are known from design.

Cross-reference Clarify when available: `cloud_run_traffic_pattern = business-hours` strengthens post-migration baseline guidance for compute; `constant-24-7` allows slightly more confidence in floor sizing — still post-migration for Compute Savings Plans.

### Per-service commitment templates

The per-service emit templates and GCP-migration-source guidance — Compute Savings Plans (Fargate/Lambda), Database Savings Plans and RDS Reserved Instances (Aurora/RDS), DynamoDB Database Savings Plans and Reserved Capacity (Firestore/Datastore → DynamoDB), and ElastiCache Database Savings Plans and Reserved Nodes (Memorystore → ElastiCache) — live in `estimate-infra-commitments.md`. When `aws-design.json` includes any RI/SP-eligible service (Fargate, Lambda, EC2, RDS, Aurora, DynamoDB, or ElastiCache), load that file and follow it to emit the matching `optimization_opportunities[]` entries. When the design has no RI/SP-eligible service, emit no commitment entries — the empty three-state case above — and do not load the fragment.

---

## Part 7: Recommendation

Present 3 execution paths:

1. **Migrate with Optimizations (Best ROI)** — optimized service choices, monthly cost, projected annual savings
2. **Phased Migration (Lower Risk)** — cluster-by-cluster per design evaluation order, validate each before proceeding
3. **Stay on GCP** — when the evidence favors staying: AWS materially more expensive without offsetting operational benefit, deep GCP team investment with no AWS-specific need, or migration cost/risk exceeding the projected benefit on this stack. **Do not gate "stay" on "cost is the sole metric"** — any decisive factor suffices.

Include migrate/stay decision factors:

- **Migrate if:** operational efficiency matters, AWS-specific services needed, batch workloads (Spot savings), long-term AWS strategy, growing infrastructure
- **Stay if:** AWS is more expensive without an offsetting benefit for this stack, team deeply experienced with GCP, no need for AWS-specific services

### Decision outcome (write alongside `path`)

The `path` says how a migration would run; `outcome` says whether to run it now. Derive `outcome` from the trigger table, then write both.

**`defer_for_evidence` is expected to be RARE.** AWS almost always has the services, and the AWS-side estimate can almost always be produced — so when in doubt, prefer `conditional_go` with named conditions. Defer only when a responsible verdict is genuinely impossible, not merely incomplete.

**Hard triggers — any one forces `outcome: "defer_for_evidence"`:**

| # | Trigger                                                                                                                                                                                                                                                                                                                     | Evidence to name in `defer` next_steps / `would_flip_if`            |
| - | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------- |
| 1 | Deferred services (e.g. BigQuery) that the user must cut over in the **same window** as app infra AND those services are a **material share of spend or workload** — a verdict on the designed slice would misrepresent the migration                                                                                       | Specialist engagement outcome / analytics target architecture       |
| 2 | GovCloud-class compliance ambiguity: `compliance` contains `"unknown"` AND signals suggest FedRAMP/government requirements (gov data, agency customer, ITAR hints). GovCloud vs commercial changes regions, service catalog, and pricing wholesale — a commercial-region verdict could be flatly wrong, not just incomplete | Compliance confirmation from the user's legal/compliance owner      |
| 3 | The user's **only** stated motivation is cost savings AND no spend signal exists at all (no billing, Q3 declined/unknown) — a "migrate to save money" verdict would have zero evidence for its premise                                                                                                                      | Any spend signal: billing export (preferred) or a confirmed Q3 band |

**Soft triggers — never force defer; add each firing trigger to `conditions[]` (outcome becomes `conditional_go` instead of `go`) and to `would_flip_if[]`:**

| # | Trigger                                                                                                                                                            | Condition wording (adapt to stack)                                                                    |
| - | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------- |
| 4 | No billing baseline on a cost-motivated ask, but a Q3 spend band exists                                                                                            | "Validate the savings figure against your actual GCP bill — comparison uses your stated band"         |
| 5 | Compliance unknown with non-GovCloud regulated signals (e.g. possible HIPAA — AWS supports it; architecture and ~$25/mo of controls change, the decision survives) | "Confirm compliance requirements — controls and region preferences would be added, verdict unchanged" |
| 6 | Active CUDs without an expiration-aligned plan (`cud_status` is `long_remaining`/`unknown_expiry`)                                                                 | "Confirm CUD expiration and overlap cost before committing a start date"                              |
| 7 | Unresolved multi-region HA vs cost conflict (Q6=Catastrophic but Q1 not Global, or user wavered)                                                                   | "Confirm whether global infrastructure is required — it dominates the cost delta"                     |
| 8 | `availability` applied by default, never user-confirmed                                                                                                            | "Confirm database availability — Multi-AZ assumption roughly doubles the database line"               |
| 9 | Pricing staleness beyond the ±15–25% band                                                                                                                          | "Refresh pricing (cache stale) before treating the dollar delta as decision-grade"                    |

**Outcome derivation:**

```
IF any hard trigger fired          -> outcome: "defer_for_evidence"
ELSE IF path == "stay"             -> outcome: "stay"
ELSE IF any soft trigger fired     -> outcome: "conditional_go" (conditions[] = fired soft triggers)
ELSE                               -> outcome: "go"
```

**Per-track outcomes (required for multi-track stacks):** when the stack has more than one track (AI workloads and/or deferred services alongside infrastructure), derive an outcome per track — `compute_database`, `ai_text`, `ai_image`, `ai_agentic`, `analytics` (only tracks that exist in the design) — and write `recommendation.track_outcomes`. Apply the triggers per track: a hard/soft trigger scoped to one track fires on that track's outcome, not the stack's. **A failing or unproven secondary track demotes that track, never the stack** — e.g. an unresolved image-quality eval makes `ai_image` conditional (fallback: keep current provider via the adapter) while compute+database stay `go`. The stack-level `outcome` summarizes: it must not be worse than the compute/database track's outcome on account of a secondary track's condition. Whole-stack `stay_if` is reserved for factors that argue for staying entirely; track-scoped factors go in `conditions[]` with a track prefix. This generalizes the BigQuery deferral principle (never a stay reason unless same-window cutover is required) to every track.

Complexity alone (complex stack, many clusters) selects `path: "migrate_phased"` — it does **not** move `outcome` away from go/conditional_go. Populate `decision_basis` (measured / assumed / unknown) from constraint provenance: `chosen_by: "extracted"` or billing → measured; `"default"` → assumed; `["unknown"]` values and absent evidence → unknown. Populate `would_flip_if[]` with the 1–3 changes most likely to alter the outcome, each with its direction.

**Presenting a defer (lead with what IS established):** a defer verdict must open with what the assessment did determine — "AWS can host this stack; the AWS-side estimate is $X–$Y/mo" (and the designed-slice mapping) — before naming the one piece of missing evidence and how to obtain it. Never present defer as "we can't tell you anything"; it means "everything is known except one named thing, and that thing blocks a responsible verdict."

### Persist recommendation to estimation-infra.json

Part 7 MUST write the following `recommendation` block to `estimation-infra.json`. This is the single source of truth consumed by the HTML migration report (Section 0) and the Estimate chat summary. Do NOT duplicate this logic elsewhere.

```json
"recommendation": {
  "path": "migrate_optimized|migrate_phased|stay",
  "path_label": "Migrate with Optimizations|Phased Migration|Stay on GCP",
  "outcome": "go|conditional_go|defer_for_evidence|stay",
  "outcome_label": "Go|Go, with conditions|Defer — get evidence|Stay on GCP",
  "roi_justification": "string — one-sentence ROI case from Part 5",
  "confidence": "high|medium|low",
  "migrate_if": [
    "string — each factor that favors migration for THIS stack"
  ],
  "stay_if": [
    "string — each factor that favors staying for THIS stack"
  ],
  "conditions": [
    "string — REQUIRED non-empty when outcome is conditional_go; one entry per fired soft trigger"
  ],
  "decision_basis": {
    "measured": ["string — evidence from billing/Terraform/code"],
    "assumed": ["string — defaulted constraints feeding this estimate"],
    "unknown": ["string — unconfirmed inputs (e.g. compliance unknown)"]
  },
  "would_flip_if": [
    "string — 1-3 changes most likely to alter the outcome, with direction"
  ],
  "next_steps": [
    "string — actionable items from Part 7"
  ]
}
```

**Enum normalization for `path`:**

| Scenario                                     | `path` value          | `path_label` (display)         |
| -------------------------------------------- | --------------------- | ------------------------------ |
| AWS cheaper or operational benefits justify  | `"migrate_optimized"` | `"Migrate with Optimizations"` |
| Complex stack, phase-by-phase safer          | `"migrate_phased"`    | `"Phased Migration"`           |
| AWS more expensive AND costs are sole metric | `"stay"`              | `"Stay on GCP"`                |

Use `path` for machine consumption; `path_label` for display in report and chat.

**Required fields:** `path`, `path_label`, `outcome`, `outcome_label`, `confidence`, `migrate_if` (non-empty array), `stay_if` (non-empty array), `next_steps` (non-empty array). `conditions` is required non-empty when `outcome` is `"conditional_go"`. `decision_basis` and `would_flip_if` are required (arrays may be empty when nothing applies). `roi_justification` is optional (omit when `path` is `"stay"`). Readers of pre-extension artifacts must tolerate absent v2 fields (`outcome`, `conditions`, `decision_basis`, `would_flip_if`) and fall back to `path`.

Tailor `migrate_if` and `stay_if` to THIS stack (deferred services, AI cost delta, CUD lock-in, team GCP depth, etc.) — do not copy the generic Part 7 bullets verbatim unless they apply.

**BigQuery / deferred analytics:** Exclude from estimated AWS monthly run-rate totals and mark **`Deferred — specialist engagement`** in design, but **do not** treat BigQuery as a default reason to stay on GCP. Use `migrate_if` bullets such as engaging the AWS account team for analytics **in parallel** with phased infra migration. Use `stay_if` for BigQuery only when the user **must** cut over analytics in the **same window** as app infra and cannot run a phased analytics track with specialist planning.

---

## Output

Read `shared/schema-estimate-infra.md` for the `estimation-infra.json` schema and validation checklist, then write `estimation-infra.json` to `$MIGRATION_DIR/`.

## Completion Handoff Gate (Fail Closed)

Load `shared/handoff-gates.md`. **Re-read from disk** before checking.

Before returning control to `estimate.md`, require:

- `estimation-infra.json` exists and passes `shared/schema-estimate-infra.md` validation.
- `recommendation.path` is one of `migrate_optimized`, `migrate_phased`, or `stay`
- `recommendation.path_label` is non-empty
- `recommendation.outcome` is one of `go`, `conditional_go`, `defer_for_evidence`, `stay`; `conditions` non-empty when `conditional_go`; `outcome: "stay"` only with `path: "stay"`
- `recommendation.migrate_if` and `recommendation.stay_if` are non-empty arrays (Part 7 MUST persist `recommendation`)

**On FAIL:** Emit `GATE_FAIL | phase=estimate | field=<path> | reason=missing`. **Do NOT patch `estimation-infra.json` to pass the gate.** STOP — do not return control to `estimate.md` for phase completion.

**On PASS:** Emit `HANDOFF_OK | phase=estimate | artifacts=estimation-infra.json` (parent `estimate.md` emits the combined handoff after all routes pass).

## Present Summary

After writing `estimation-infra.json`, present a concise summary to the user:

1. **Pricing source and accuracy**: State whether prices came from cache or live API, and the accuracy range (±5-10% for infrastructure from cache/live, ±15-25% if cache is stale). Example: "Estimates based on cached AWS pricing (2026-03-07), accuracy ±5-10%."
2. GCP baseline vs estimated AWS monthly cost (balanced tier) — one-line comparison, **with the baseline-quality display label from Part 1** (e.g. "GCP baseline $165/mo — measured from your billing (±5%)")
3. Three-tier table: **Premium**, **Balanced**, **Optimized** with estimated monthly costs. Under or beside each label, use the **short subtitles**: Premium — _Balanced plus the Multi-AZ / HA uplift_; Balanced — _Right-sized design at on-demand rates; compare GCP to this row first_; Optimized — _Balanced with a commitment discount on RI/SP-eligible lines_. **Per non-Balanced tier, list its `scenario_deltas` (what concretely differs vs Balanced for this stack)** — a reader must be able to answer "what would I buy at Premium / give up at Optimized" without opening the artifact. Add a one-line **How to read**: three figures are **estimated monthly costs** for the same architecture (high → mid → low); **not** three Terraform stacks. When Terraform is generated later, it aligns with **Balanced**.
4. Per-service estimated monthly cost breakdown (balanced tier, 1 line per service)
5. **If billing data available**: Estimated GCP data transfer egress fees. **If billing data NOT available**: "Data transfer cost estimates require GCP billing data."
6. Estimated monthly and annual savings (or increase) vs GCP per tier
7. **Cost optimization:** if `optimization_opportunities` is non-empty, list the top 2-3 with estimated savings amounts. If it is empty (per the vendored eligibility matrix, nothing in this design is RI/SP-eligible), say so in one line instead of skipping the line entirely: "No 1-year/3-year commitment product applies to this architecture" (add the Bedrock Provisioned Throughput mention from Part 6 when Bedrock is present). Either way, when any commitment product is mentioned, add: "Note: Activate credits don't cover RI/Savings Plan upfront costs."
8. **Recommendation:** `recommendation.outcome_label` first ("Go, with conditions"), then `path_label` as the execution shape, one-line ROI justification when present. **Multi-track stacks: add the per-track line** ("By track: compute+DB go; AI text go; AI image conditional — track only; analytics deferred"). When `conditional_go`: list `conditions[]` (track-prefixed where scoped). When `defer_for_evidence`: name the missing evidence and how to get it. Close with `would_flip_if[]` (1–3 bullets) so the user knows what to watch.

**Cost labeling rule:** All dollar figures presented to the user MUST be labeled as "estimated monthly costs" or prefixed with "Est." — never present raw dollar amounts as if they are exact. This applies to chat output, report tables, and summary lines.

Keep it under 25 lines. The user can ask for details or re-read `estimation-infra.json` at any time.

## Generate Phase Integration

The Generate phase (`generate.md`) uses `estimation-infra.json` as follows:

1. **`projected_costs.breakdown`** — Budget allocation per cluster migration phase
2. **`migration_cost_considerations`** — Data transfer egress cost estimates (if billing data available)
3. **`optimization_opportunities`** — Which optimizations to implement and when (some during initial migration, some post-migration)
4. **`cost_comparison`** — Set cost monitoring targets and alerts for each migrated cluster
5. **`recommendation`** — Migrate/stay guidance (`path`, `path_label`, `migrate_if`, `stay_if`, `next_steps`); consumed by HTML report Section 0
6. **Cost tier vs Terraform** — Generated **`terraform/`** implements **one** baseline aligned with the **Balanced** scenario; **Premium** and **Optimized** are **estimate-only** bands unless the user changes IaC. See `generate-artifacts-infra.md` (`terraform/README.md`, `migration_summary` output).

The generated artifacts reference the cost estimates to set per-cluster cost monitoring thresholds and validate that actual AWS spend aligns with projections after each cluster migration.

## ECS Express Mode pricing note

A Fargate entry with `aws_config.ecs_mode: "express"` is priced exactly like a standard Fargate service: task vCPU/GB-hours from the same tables plus its share of an ALB. Express Mode has no service charge, but its ALB is **shared**: up to 25 Express services per compatible group sit behind one ALB, and Express Mode provisions another ALB once a group exceeds 25 ([resource sharing](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/express-service-work.html#express-service-resource-sharing)). Group Express entries by **VPC and ALB scheme** (public-subnet placement → `internet-facing`, private-subnet placement → `internal`; never combine the two in one group), then emit **`ceil(count / 25)`** `alb.monthly_fixed` lines per group (1–25 services → 1, 26–50 → 2, 51 → 3) as one `alb_express_shared` line item with `quantity = ceil(count / 25)`, and attribute LCU estimates per service. Do not emit one ALB fixed charge per Express service, and do not emit a single flat charge regardless of count. Standard-mode HTTP services (including any Fargate entry with no `ecs_mode` key, which is `standard`) keep one ALB line each and never join an Express group.
