# Design Phase: Infrastructure Mapping

> Loaded by `design.md` when `gcp-resource-inventory.json` and `gcp-resource-clusters.json` exist.

**Execute ALL steps in order. Do not skip or optimize.**

## Step 0: Validate Inputs

Read `preferences.json`. If missing: **STOP**. Output: "Phase 2 (Clarify) not completed. Run Phase 2 first."

Read `gcp-resource-clusters.json`.

## Step 1: Order Clusters

Sort clusters by `creation_order_depth` (lowest first, representing foundational infrastructure).

## Step 2: Two-Pass Mapping per Cluster

For each cluster, process `primary_resources` first, then `secondary_resources` (as classified during discover phase — see `gcp-resource-clusters.json`).

### Pass 1: Fast-Path Lookup (Direct Mappings table only)

For each PRIMARY resource in the cluster:

1. Extract GCP type (e.g., `google_sql_database_instance`)
2. Look up in `design-refs/fast-path.md` → **Direct Mappings** table (not the Preferred Target table — that applies later in Pass 2).
3. If found, evaluate the row's **Conditions** column:
   - `Always` → conditions met.
   - Conditional rows (e.g., `google_app_engine_application` requires (`compute_model` absent or `"managed_platform"`) **and** `compute` ≠ `"eks"`): read `preferences.json → design_constraints.compute_model.value` and `design_constraints.compute.value`. If the condition is NOT met (e.g., user chose `"container_orchestration"` or `"serverless"`, **or** `compute: "eks"` from Q5 = multi-cloud), treat as **not found** — proceed to Pass 2. Under `compute: "eks"`, the rubric routes App Engine to **EKS** (portability override, same as GKE); the EB fan-out below does **not** run.
4. If found and conditions match: assign AWS service with confidence = **`deterministic`**. Set `human_expertise_required: false` (no Direct Mapping row requires it).
   - **App Engine fan-out (`google_app_engine_application` only; EB path only — skipped when `compute: "eks"` routed App Engine to EKS or when `compute_model` is `"container_orchestration"`/`"serverless"`):** the parent resource carries no workload config — `runtime`, `instance_class`, `env_variables`, and scaling live on the `google_app_engine_standard_app_version` / `google_app_engine_flexible_app_version` resources. Execute these sub-steps in order:

     1. **Locate the version resources.** They do **not** reference the parent by ID (App Engine allows one app per project, so the link is the shared `project`), so they are **not** reliably in the parent's cluster or `serves[]`. Scan the **entire `gcp-resource-inventory.json`** across all clusters for app_version resources — do not rely on cluster membership.
     2. **Attribute them to this parent.** If there is exactly **one** `google_app_engine_application` in the inventory, all app_version resources belong to it. If there are **multiple** parents, match each app_version to the parent with the same `project`; if `project` is absent on the resources (provider-level in Terraform) with multiple parents, you cannot attribute reliably — map each parent to a single EB environment, add a `warnings` entry naming the ambiguity, and skip sub-steps 4–6 for the ambiguous parents.
     3. **If none were found** (billing-only or partial Terraform): emit a single EB environment, detect the platform from app source, note the assumption in `warnings`, and skip the remaining sub-steps.
     4. **Group by `service`.** An app_version with no `service` argument belongs to service `"default"` (App Engine semantics). Multiple versions of the same service (e.g. `v1` and `v2`, both `service = "myapp"`) are **one** service → **one** EB environment. Pick the config-source version per service: prefer the version with `serving_status = "SERVING"`; if several (or none) are SERVING, pick the highest `version_id` by case-insensitive lexical order, and add a `warnings` entry noting the tie-break so the choice is reproducible.
     5. **Emit one mapping per distinct `service`**, all under a single EB application named for the parent. Give each mapping a **unique `gcp_address`** of the form `<parent gcp_address>#<service>` — where `<parent gcp_address>` is the parent's Terraform address (e.g. `google_app_engine_application.example#default`, `google_app_engine_application.example#worker`) — so per-service mappings don't collide; keep `gcp_type: "google_app_engine_application"`. These per-service mappings **replace** the parent's single mapping — do **not** also emit a bare-parent-address mapping (no `#service` suffix); the parent is represented only by its per-service environments, so the output has exactly one resource per App Engine service, not N+1. Derive each field **from that service's own version config** (see `design-refs/elastic-beanstalk.md` Sizing Defaults): `runtime` → EB platform, written to `aws_config.platform` as `<Family> <version> running on 64bit Amazon Linux 2023`: when the version's platform branch is retired (`design-refs/elastic-beanstalk.md` Retired language versions; `python39` → Python 3.9, retired 2026-08-13), write the lowest supported branch of the family instead (Python 3.11 when this was written) and add a `warnings[]` entry naming the service, the source version and the branch chosen; scaling block (`automatic_scaling` / `basic_scaling` / `manual_scaling`) → EB `environment_type` (multi-instance/autoscaled → LoadBalanced, single/manual-1 → SingleInstance) and **both** `min_instances` and `max_instances` so Generate can emit ASG MinSize/MaxSize. Read the min/max from the correct provider field for the scaling block present: Standard `automatic_scaling.standard_scheduler_settings.{min_instances,max_instances}`; Standard `basic_scaling.max_instances` (min 1); Standard/Flexible `manual_scaling.instances` (min = max = that count); Flexible `automatic_scaling.{min_total_instances,max_total_instances}`. Default max to min when the block declares no maximum. `instance_class` (Standard) or `resources` (Flexible) → `instance_type` (Graviton `t4g.*` default); `env_variables` → carry into `aws_config.env_variables` so Generate can emit the `aws:elasticbeanstalk:application:environment` settings. Do **not** use Q6 availability for EB sizing — that governs databases only.
     6. **Finalize.** Each emitted per-service mapping keeps `confidence: "deterministic"`, `human_expertise_required: false`, a non-empty `rationale` (e.g. `"Direct Mapping: App Engine service <service> → Elastic Beanstalk environment"`), and records the source `service` in `aws_config`. The `*_app_version` resources themselves are Skip Mappings — **not** emitted as separate output resources (config sources, no standalone cost). This step **owns their `warnings[]` entry**: add one per consumed version naming the version and the EB environment it fed (see `fast-path.md` → Skip Mappings + Secondary Behavior Lookups). Step 3 handles only versions this step did **not** consume, so there is no double-warning.
5. If `gcp_type` is `google_sql_database_instance` with PostgreSQL or MySQL engine: **always proceed to Pass 2** (Cloud SQL is not in Direct Mappings — see `fast-path.md`). Confidence = **`inferred`** after rubric.
6. If not found (or conditions not met): proceed to Pass 2 (confidence will be **`inferred`** after rubric, or **`billing_inferred`** on the billing-only path).

**Definitions:** See the top of `design-refs/fast-path.md` for **`deterministic` vs `inferred` vs `billing_inferred`** and the note that **index.md “Typical AWS target” ≠ deterministic**.

### Pass 2: Rubric-Based Selection

For resources not covered by fast-path:

**0. BigQuery specialist gate (mandatory — before rubric):** If `gcp_type` **starts with** `google_bigquery_` (e.g. `google_bigquery_dataset`, `google_bigquery_table`, `google_bigquery_routine`, `google_bigquery_data_transfer_config`, `google_bigquery_job`, `google_bigquery_ml_*`):

1. **Do not** recommend a specific AWS analytics or warehouse service (Athena, Redshift, Glue, EMR, Lake Formation, or a prescribed “data lake on S3” architecture).
2. Set `aws_service` to **`Deferred — specialist engagement`**, `human_expertise_required` to **`true`**, `confidence` to **`inferred`**, and `aws_config` to include `specialist_engagement` (text: engage **AWS account team** and/or **data analytics migration partner** before choosing any AWS target) and `no_automated_aws_target`: `true`. Set `rubric_applied` to `["BigQuery specialist gate — no automated AWS service target"]`.
3. **Skip** rubric steps 1–6 and the Preferred AWS target check for this resource.

4. Determine service category (via `design-refs/index.md`):
   - `google_compute_instance` → compute
   - `google_cloudfunctions_function` → compute
   - `google_sql_database_instance` → database
   - `google_storage_bucket` → storage
   - `google_compute_network` → networking
   - etc.

   **Catch-all for unknown types (never hard-stops):** If the resource type is not found in `index.md`:
   - Check the resource name pattern (e.g., "scheduler" → orchestration, "log"/"metric" → monitoring). Use that category **only when a `design-refs/<category>.md` rubric file exists**.
   - Otherwise (no pattern match, or the matched category has no rubric file), emit an **Unmapped placeholder** and continue — do **not** STOP, do **not** ask the user to file an issue mid-run. Set `aws_service` = **`Unmapped — manual review required`**, `human_expertise_required` = **`true`**, `confidence` = **`inferred`**, and `aws_config` with `no_automated_aws_target: true` and `unmapped_reason: "<gcp_type> not in fast-path.md or index.md"`. Set `rubric_applied` = `["Unknown-type fallback — no automated AWS service target; flagged for manual review"]` and a non-empty `rationale` naming the type. Add one `warnings[]` entry naming the `<gcp_type>` and `<gcp_address>`.
   - This mirrors the BigQuery specialist gate: Estimate prices it as `pricing_source: "unavailable"` (excluded from totals), Generate writes **no** Terraform for it and records it in a `terraform/README.md` note (generate-artifacts-infra.md, Unmapped resources), and Present Summary step 5 surfaces it. The run always completes — an unknown type is never a hard stop. If the type is common, the fix is to add it to `fast-path.md` / `index.md`, not to block the migration.

5. Load rubric from corresponding `design-refs/*.md` file (e.g., `compute.md`, `database.md`)

6. Evaluate 6 criteria (1-sentence each):
   - **Eliminators**: Feature incompatibility (hard blocker)
   - **Operational Model**: Managed vs self-hosted fit
   - **User Preference**: From `preferences.json` design_constraints (includes `compute_model`, `kubernetes`, `cost_sensitivity`)
   - **Feature Parity**: GCP feature → AWS feature availability
   - **Cluster Context**: Affinity with other resources in this cluster
   - **Simplicity**: Prefer fewer resources / less config

7. Select best-fit AWS service. Confidence = `inferred`

7b. **Cloud SQL Q6 gate (mandatory — after rubric):** For `google_sql_database_instance` (PostgreSQL or MySQL), read `preferences.json` → `design_constraints.availability` and **enforce**:

| `availability`          | Required `aws_service`                                                                                                                                                                                                                |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `single-az`             | `RDS PostgreSQL` or `RDS MySQL` (engine match)                                                                                                                                                                                        |
| `multi-az`              | `RDS PostgreSQL` or `RDS MySQL` + `multi_az: true`                                                                                                                                                                                    |
| `multi-az-ha`           | `Aurora PostgreSQL` or `Aurora MySQL`                                                                                                                                                                                                 |
| `multi-region`          | `Aurora PostgreSQL` or `Aurora MySQL` Global Database                                                                                                                                                                                 |
| absent / null / missing | **Do not proceed** — Cloud SQL PostgreSQL/MySQL is present but Q6 was not answered. Return to Clarify to ask Q6 (or apply the documented Q6 default) before assigning RDS/Aurora topology. Do not infer Aurora from the rubric alone. |

**IaC extraction note:** Only `single-az` and `multi-az` can be auto-extracted from Terraform (`ZONAL` / `REGIONAL`). **`multi-az-ha` and `multi-region` are never inferred from IaC** — they require explicit user intent via Q6 (Mission-Critical / Catastrophic). Cloud SQL `REGIONAL` maps to `multi-az` (RDS Multi-AZ), not `multi-az-ha` (Aurora).

If rubric or fast-path would select Aurora when `availability` is `single-az` or `multi-az`, **replace with RDS**. If rubric would select RDS when `availability` is `multi-az-ha` or `multi-region`, **replace with Aurora**. Add `"User Preference: availability=<value>"` to `rubric_applied`. Q12/Q13 must not override this gate.

1. **Set `human_expertise_required`**: If the BigQuery specialist gate applied, already `true`. Otherwise set `false` unless another rubric explicitly requires it. This field is REQUIRED on every resource in the output.

1. **Preferred AWS target check**: **Skip** if `aws_service` is **`Deferred — specialist engagement`**. **Skip Aurora substitution** for Cloud SQL when Q6 availability is `single-az` or `multi-az` (RDS is correct). **Skip EB substitution** for App Engine when `compute_model` is `"container_orchestration"` or `"serverless"` (the eliminator's Fargate/Lambda target is correct — the PaaS row's condition is false, see `fast-path.md` enforcement exemption), **or when `compute` is `"eks"`** (Q5 = multi-cloud — the rubric's EKS target is correct; the PaaS row's `compute` ≠ `"eks"` condition is false, see `fast-path.md` multi-cloud enforcement exemption). Otherwise verify the selected `aws_service` aligns with the Preferred AWS Target Services table in `design-refs/fast-path.md`. If a non-preferred service is selected (e.g., App Runner for containerized workloads), substitute the preferred alternative (e.g., Fargate). Add a note to the rationale: "Preferred target: [alternative] selected for stronger ecosystem integration."

## Step 3: Handle Secondary Resources

For each SECONDARY resource:

0. **App Engine version resources** (`google_app_engine_standard_app_version` / `google_app_engine_flexible_app_version`): these are **Skip Mappings** — config sources for the App Engine → EB mapping with no standalone AWS target (see `fast-path.md`). If the App Engine fan-out (Pass 1 step 4) already consumed this version, it has already logged the `warnings[]` entry — do nothing here. Otherwise (the fan-out did not run — `container_orchestration`/`serverless` path, `compute: "eks"` multi-cloud path, ambiguous attribution, or no parent), skip it now: **do not** emit it to `aws-design.json`, **do not** send it through `index.md`/rubric, and add one `warnings[]` entry for it. Either way it never reaches the Pass 2 unknown-type catch-all — so no path STOPs on it, and each version is warned exactly once.
1. Use `design-refs/index.md` for category
2. Apply fast-path (most secondaries have deterministic mappings)
3. If rubric needed: apply the **BigQuery specialist gate** (Pass 2 step 0) first when `gcp_type` starts with `google_bigquery_`; otherwise apply the same 6-criteria approach as Pass 2

### Finalize measured sizing (every EC2 and RDS mapping)

After Pass 1, Pass 2 and Step 3 have run, run `$PLUGIN_ROOT/skills/gcp-to-aws/scripts/size-from-utilization.py` once against `gcp-resource-inventory.json` and `preferences.json` (command and rule in `design-refs/compute.md` § Measured sizing; Cloud SQL half in `design-refs/database.md` § Measured sizing) and copy each decision onto its mapping: `aws_config.instance_type` or `instance_class` (plus `allocated_storage` ← the decision's `storage.allocated_gib`, `iops`, `throughput_mbps`, `rds_proxy` for RDS — `allocated_storage` is the one storage key Estimate prices), `sizing_provenance`, `like_for_like`, and `declared_reason` / `sizing_note` / `sized_from` when present; append the decision's `warnings[]` to the design's `warnings[]`. For an EC2 mapping whose `graviton.target_architecture` is `x86_64`, take all of those fields from the decision's `x86_equivalent` block (the full x86 decision), not from the top-level Graviton decision, so `instance_type`, `like_for_like` and `sized_from` all name x86 sizes. Every `google_compute_instance` → EC2 and `google_sql_database_instance` → RDS mapping leaves Design with `sizing_provenance` set, `"declared"` when the inventory carries no `utilization` at all. This step sets fields on the mapping; it never changes `aws_service`, `confidence`, or the Q6 topology.

For each `google_compute_instance` mapped to **EC2**, also set `aws_config.root_volume` from the boot disk per `design-refs/compute.md` § Boot disk → EC2 root volume (`knowledge/design/disk-ebs-sizing.json`). A VM mapped to Fargate/Lambda gets no `root_volume` (ephemeral storage); an EKS node gets none **yet** either — `estimate-infra.md` has no EKS worker-node pricing row, so a `root_volume` there would be data no line consumes. `root_volume` is `aws_config` on the compute row, never a separate `services[]`/cluster resource.

### Finalize `ecs_mode` (every Fargate mapping — fast-path and rubric alike)

After Pass 1, Pass 2, and Step 3 have run for a cluster, and after sizing (`aws_config.cpu` / `memory_mb`) and the Graviton block are set, walk **every** mapping in the cluster with `aws_service: "Fargate"` — `google_cloud_run_service` and `google_cloud_run_v2_service` from the `Always` direct path, Cloud Functions or App Engine routed to Fargate by the rubric, GKE workloads under `kubernetes: "ecs-fargate"` — and apply `design-refs/compute.md` § ECS Fargate Mode to set `aws_config.ecs_mode` (`"express"` | `"standard"`) and `aws_config.ecs_mode_reason`. This step runs regardless of whether `compute.md` was loaded for a rubric decision: a v2-only Cloud Run inventory never enters Pass 2, so this is the only place its mode is decided. No Fargate mapping leaves Design without `ecs_mode`; Estimate and Generate read it, and both treat a design saved without the key (pre-dating this step) as `"standard"`. Deterministic service selection is unchanged — this step sets a field on the mapping, it never changes `aws_service` or `confidence`.

## Step 3.5: Validate AWS Architecture (using AWS MCP Server)

If `aws_service` is **`Deferred — specialist engagement`** or **`Unmapped — manual review required`**, **do not** validate it against concrete AWS SKUs (it names no real service); add a `warnings[]` entry (specialist engagement / manual review required). Such a string is not in the region catalog, so `references/vendored/region/region-availability.md` records it as `unverified` (`no_catalog_row`) with no lookup — non-blocking, and the design still completes.

**Validation checks** (if AWS MCP Server available):

For each mapped AWS service, verify:

1. **Regional Availability**: run `references/vendored/region/region-availability.md` once the
   design is final. It looks the services up by their exact catalog names, derives a status per
   service from the raw answers, and writes `region-availability.json`. Do not call
   `aws___get_regional_availability` here with names of your own: the tool rejects any spelling that
   is not exactly the catalog's, and a cfn-only answer is not confirmation. A `blocked` verdict is
   not "informational": tell the user and stop at the offer in that procedure's Step 5, because
   Generate does not run on it.

2. **Feature Parity**: Do required features exist in AWS service?
   - Match GCP features from `preferences.json` design_constraints
   - Check AWS feature availability via `aws___search_documentation`
   - If feature missing: add warning, suggest alternative service

3. **Service Compatibility**: Are there known issues or constraints?
   - Check best practices and gotchas via `aws___search_documentation`
   - Add to warnings if applicable

**If AWS MCP Server unavailable:** the regional-availability check still runs, and records
every service as `unverified` with reason `mcp_unavailable` (never `ok`). For the other checks:

- Set `validation_status: "skipped"` in output
- Note in summary: "Architecture validation unavailable (non-critical)"
- Continue with design (validation is informational, not blocking)

**If validation succeeds:**

- Set `validation_status: "completed"` in output
- List validated services in summary

## Step 4: Write Design Output

**Capacity and availability:** You MUST preserve explicit application replica
requirements separately from database availability. For Fargate, write the
per-task `cpu` and `memory` and an integer `aws_config.desired_count`. An explicit
application requirement to run across two AZs needs at least two running tasks,
not merely two subnets. Do not divide the requested per-task CPU across replicas.
When count is unknown, label the chosen count as an assumption in `rationale`.
Estimate and Generate consume this same count.

On a workshop refresh, you MUST update every explanation affected by the edited
knob, including `rationale`, `rubric_applied`, warnings and recommendation notes.
For example, changing RDS to `multi_az: false` must remove claims that the selected
database is Multi-AZ. A database-only edit must not change an explicitly retained
application replica requirement.

**File 1: `aws-design.json`**

```json
{
  "clusters": [
    {
      "cluster_id": "compute_instance_us-central1_001",
      "gcp_region": "us-central1",
      "aws_region": "us-east-1",
      "resources": [
        {
          "gcp_address": "google_compute_instance.web",
          "gcp_type": "google_compute_instance",
          "gcp_config": {
            "machine_type": "n2-standard-2",
            "zone": "us-central1-a",
            "boot_disk_size_gb": 100,
            "boot_disk_type": "pd-balanced"
          },
          "aws_service": "Fargate",
          "aws_config": {
            "cpu": "0.5",
            "memory": "1024",
            "desired_count": 1,
            "region": "us-east-1"
          },
          "confidence": "inferred",
          "human_expertise_required": false,
          "rationale": "Rubric: Compute Engine → Fargate (this Compute Engine example uses Pass 2; Cloud Run follows its Direct Mappings row)",
          "rubric_applied": [
            "Eliminators: PASS",
            "Operational Model: Managed Fargate",
            "User Preference: Speed (q2)",
            "Feature Parity: Full (always-on compute)",
            "Cluster Context: Standalone compute tier",
            "Simplicity: Fargate (managed, no EC2)"
          ]
        }
      ]
    }
  ],
  "warnings": [
    "service X not fully supported in us-east-1; fallback to us-west-2"
  ]
```

This VM mapped to **Fargate**, so it carries no `root_volume` (ephemeral storage). Had the rubric chosen **EC2**, the same boot disk would add an `aws_config.root_volume` (`design-refs/compute.md` § Boot disk → EC2 root volume):

```json
{
  "aws_service": "EC2",
  "aws_config": {
    "instance_type": "m7g.large",
    "region": "us-east-1",
    "root_volume": {
      "volume_type": "gp3",
      "size_gib": 100,
      "size_source": "declared",
      "source_disk_type": "pd-balanced",
      "baseline_iops": 3000,
      "baseline_throughput_mib_s": 125
    }
  }
}
```

## Output Validation Checklist

- `clusters` array is non-empty
- Every cluster has `cluster_id` matching a cluster from `gcp-resource-clusters.json`
- Every cluster has `gcp_region` and `aws_region`
- Every resource has `gcp_address`, `gcp_type`, `gcp_config`, `aws_service`, `aws_config`
- Every resource has `human_expertise_required` (boolean) — `true` for all `google_bigquery_*` resources (specialist gate); `false` for others unless a rubric explicitly requires it
- Every `google_bigquery_*` resource has `aws_service` exactly **`Deferred — specialist engagement`** (not Athena, Redshift, Glue, etc.)
- Any resource whose GCP type is not in `fast-path.md` or `index.md` and matches no category with a rubric file has `aws_service` exactly **`Unmapped — manual review required`** with `human_expertise_required: true`, `aws_config.no_automated_aws_target: true`, and a matching `warnings[]` entry — Design never STOPs on an unknown type
- Every `google_sql_database_instance` resource has `aws_service` ∈ {`RDS PostgreSQL`, `RDS MySQL`, `Aurora PostgreSQL`, `Aurora MySQL`} with non-empty `rationale` citing Q6 availability value. If `availability` is `single-az` or `multi-az`, `aws_service` MUST be RDS (not Aurora). If `multi-az-ha` or `multi-region`, MUST be Aurora.
- All `confidence` values are either `"deterministic"` or `"inferred"`
- All `rationale` fields are non-empty
- Every `aws_service: "Fargate"` resource has `aws_config.ecs_mode` ∈ {`"express"`, `"standard"`} and a non-empty `aws_config.ecs_mode_reason` (Finalize `ecs_mode` step — both Cloud Run API versions included)
- Every resource from every evaluated cluster appears in the output
- No duplicate `gcp_address` values across clusters
- Output is valid JSON

## Completion Handoff Gate (Fail Closed)

Before returning control to `design.md`, require:

- `aws-design.json` exists and passes the Output Validation Checklist above.
- When `services[]` is non-empty: `region-availability.json` exists, validates against its contract, and is current (its `target_region` equals `preferences.json` `design_constraints.target_region.value` and its `services[].aws_service` values are exactly the distinct `aws_service` strings of `services[]`). When `services[]` is empty: no `region-availability.json` exists.

If this gate fails: STOP and output: "design-infra did not produce a valid `aws-design.json` and `region-availability.json`; do not complete Phase 3."

## Present Summary

After writing `aws-design.json`, present a concise summary to the user:

1. Total resources mapped and cluster count
2. Per-cluster table: GCP resource → AWS service (one line each). For how each mapping was chosen, use **plain English** from `design-refs/fast-path.md` → **User-facing vocabulary** — **Standard pairing** (`deterministic`), **Tailored to your setup** (`inferred`), or **Estimated from billing only** (`billing_inferred`). Lead with the bold phrase; include the JSON value in parentheses only if the user is technical.
3. Any warnings (regional fallbacks; call out **Tailored to your setup** rows that deserve extra review)
4. If any resource has **`Deferred — specialist engagement`**: state **prominently** that **no AWS analytics target was chosen**. Direct the user to **their AWS account team and/or a data analytics migration partner**. Do **not** recommend Athena, Redshift, Glue, or EMR in the chat summary.
5. If any resource has **`Unmapped — manual review required`**: list each one (GCP type + address) **prominently** under a "Needs manual review" line, state that no automated AWS target was chosen and that it was **excluded from the cost estimate**, and invite the user to name the intended AWS service (answer in chat and re-run Design, or proceed and map it by hand). These do **not** block completion.

Keep it under 20 lines. The user can ask for details or re-read `aws-design.json` at any time.
