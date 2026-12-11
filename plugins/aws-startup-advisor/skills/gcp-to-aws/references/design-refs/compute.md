# Compute Services Design Rubric

**Applies to:** Cloud Run (v1/v2), Cloud Functions (Gen 1/Gen 2), Compute Engine, GKE, App Engine

**Table lookup first:** Check `fast-path.md` **Direct Mappings** for this Terraform type.

- `google_cloud_run_service`, `google_cloud_run_v2_service`, `google_cloudfunctions_function`, and `google_cloudfunctions2_function` are currently in Direct Mappings and usually resolve with `confidence: "deterministic"` when row conditions are met.
- `google_app_engine_application` is now in Direct Mappings (→ Elastic Beanstalk, confidence: `deterministic`) **only when `compute_model` is absent/`"managed_platform"` and `compute` ≠ `"eks"`**; under `compute: "eks"` (Q5 = multi-cloud) it falls through to the rubric and routes to EKS (`confidence: "inferred"`).
- `google_compute_instance` and `google_container_cluster` are not direct-mapped in `fast-path.md`; use the rubric below (typically `confidence: "inferred"`).
- If a resource is not eligible for Direct Mappings (or row conditions are not met), use the rubric below.

## Eliminators (Hard Blockers)

| GCP Service     | AWS               | Blocker                                                                                                                                                                                                                                                                                        |
| --------------- | ----------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Cloud Run       | Lambda            | Execution time >30 min → use Fargate                                                                                                                                                                                                                                                           |
| Cloud Run       | Fargate           | GPU workload or >16 vCPU or >120 GB memory → use EC2                                                                                                                                                                                                                                           |
| Cloud Functions | Lambda            | Python version not supported (e.g., Python 2.7) → use custom runtime on Fargate                                                                                                                                                                                                                |
| GKE             | EKS               | Custom CRI incompatible → manual workaround or ECS                                                                                                                                                                                                                                             |
| Any             | App Runner        | **Closed to new customers (April 30 2026).** Do not target App Runner for new migrations. Use Fargate (default), Lambda (event-driven), or EKS (K8s required).                                                                                                                                 |
| App Engine      | Elastic Beanstalk | `compute_model: "container_orchestration"` or `"serverless"` in preferences → do not use EB, fall through to Fargate or Lambda _(preference override, not a technical blocker)_. Also `compute: "eks"` (Q5 = multi-cloud) → do not use EB, route to **EKS** _(top-level portability override)_ |

## Signals (Decision Criteria)

### Cloud Run

- **Always-on** or **cold-start sensitive** → Fargate (not Lambda)
- **Stateless microservice** + **<30 min execution** → Lambda
- **HTTP-only** + **container-native** → Fargate preferred (better dev/prod parity); emit it as **ECS Express Mode** (`aws_config.ecs_mode: "express"`) unless an eliminator in § ECS Fargate Mode applies
- **Cloud Run job, Pub/Sub- or Eventarc-triggered service with no public ingress** → Fargate standard service, no load balancer (`compute_shape: "worker"`)

Note: Cloud Run maps to Fargate via deterministic fast-path ("Always"). The `compute_model` preference does not affect Cloud Run mapping.

### Cloud Functions

- **Event-driven** + **<30 min** + **Python/Node/Go** → Lambda
- **Always-on or long** → run as Container on Fargate or ECS

### Compute Engine (VMs)

- **Always-on workload** → EC2 (reserved or on-demand based on cost sensitivity)
- **Batch/periodic jobs** → EC2 with Auto Scaling (scale to 0 in dev)
- **Windows-only workload** → EC2 (Lambda/Fargate support limited)

### GKE

- **Kubernetes orchestration explicitly required** (`kubernetes = "eks-managed"` or `"eks-or-ecs"` in `preferences.json`) → EKS
- **Default / no explicit K8s preference** (`kubernetes = "ecs-fargate"` or absent):
  - → **Fargate** (absent kubernetes preference resolves to Fargate, not EKS — teams that want EKS answer A or B in Clarify)

### App Engine

- **Multi-cloud portability required** (`compute: "eks"` from Q5) → **EKS** — top-level portability override; takes precedence over the EB default and any `compute_model` preference (Q7b does not fire under multi-cloud). Same override that forces GKE → EKS.
- **Default** → Elastic Beanstalk (PaaS-to-PaaS, preserves managed platform model)
- **User prefers container control** (`compute_model: "container_orchestration"`) → Fargate
- **Event-driven / scale-to-zero required** → Lambda

After selecting Elastic Beanstalk, load `elastic-beanstalk.md` to populate `aws_config` (platform, deployment policy, IAM, VPC, sizing). When `compute: "eks"` routes App Engine to EKS, do **not** run the EB fan-out or load `elastic-beanstalk.md` — the app_version resources are skipped like any other non-EB path.

## ECS Fargate Mode (Express vs standard)

**ECS Express Mode is the default shape for an HTTP(S) web service on Fargate.** Express Mode is a standard ECS service that AWS provisions for you — Fargate cluster, task definition, Application Load Balancer with an HTTPS listener and ACM certificate, security groups, target-tracking auto scaling, CloudWatch log group, canary deployments, and an AWS-provided HTTPS endpoint — with no additional charge beyond the resources ([Express Mode](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/express-service-work.html); it is also AWS's named replacement for App Runner). Up to 25 Express services share one ALB per VPC and scheme. **Express Mode derives the ALB scheme from the task subnets** ([network defaults](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/express-service-work.html#express-service-network-defaults)): public subnets give an internet-facing ALB and public task IPs; private subnets give an internal ALB. So an Express service's placement follows its ingress — a public HTTP service is generated in the **public** subnets (the one accepted exception to the `tf-best-practices` private-subnet rule, recorded in the generator's warnings) and an internal-only service in the private subnets. Record the decision on every Fargate entry as `aws_config.ecs_mode` (`"express"` or `"standard"`), a one-line `aws_config.ecs_mode_reason`, and for `express` the `aws_config.placement` (`"public_subnets"` for a public service, `"private_subnets"` for an internal one) so Estimate groups the shared ALB by scheme and Generate picks the matching subnets.

Select `"standard"` (a hand-written `aws_ecs_service` + ALB/NLB) when **any** of these holds; otherwise select `"express"`:

| Eliminator                                                                                                                    | Source                                                                                              |
| ----------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| Not an HTTP(S) web service — a worker, scheduled job, queue consumer, or anything with no inbound HTTP listener               | `compute_shape != "http_service"` (derived from inventory; Clarify asks only when it cannot be derived) |
| Needs TCP/UDP passthrough, gRPC without HTTP/2 termination, an NLB, or no load balancer at all                                 | `compute_shape == "tcp_or_grpc_passthrough"`                                                        |
| Release process requires rolling or blue/green deployments (Express Mode deploys canary only)                                  | `design_constraints.release_strategy` is `"rolling"` or `"blue_green"`                               |
| Task size outside Express limits: CPU > 4096 units or memory > 8192 MiB                                                        | sizing table / `aws_config.task_cpu`, `aws_config.task_memory`                                      |
| Generated Terraform must own a custom-domain ALB (Route 53 alias to the ALB, customer certificate on the listener)             | skill-specific DNS/cutover preference (heroku: `dns_strategy == "route53"`)                          |
| Sidecars or a custom task definition the generator must author (Express Mode accepts a custom task definition only via the API/CLI, not the Terraform resource) | detected multi-container task                                                 |
| Public HTTP service whose tasks must stay in **private** subnets (a recorded network-isolation requirement, restricted-CIDR ingress, or tasks that must not carry public IPs) — Express cannot give a public ALB to private tasks | public edge with private tasks: Cloud Run `ingress: INTERNAL_AND_CLOUD_LOAD_BALANCING` behind a customer-owned external load balancer, or Cloud Armor / IAP policies on that edge (`ecs_mode_reason: "private_tasks"`) |

Express Mode is a shape of Fargate, not a new service: `aws_service` stays `"Fargate"`, sizing and cost come from the same tables, and the entry is still priced as Fargate tasks plus a share of an ALB (`ceil(count / 25)` per VPC and scheme — see the Estimate phase). A design saved before this section existed has no `ecs_mode`; Estimate and Generate read that as `"standard"`. It does **not** displace Elastic Beanstalk for PaaS sources (App Engine, App Service, Heroku web dynos); it applies once Fargate is the selected target or the source is already a container.

Derive `compute_shape` from the Terraform/live inventory first (Cloud Run `template.containers[].ports` + `ingress`; Cloud Run jobs and non-HTTP Cloud Functions triggers are `worker`; `use_http2` gRPC without edge termination or a TCP forwarding rule is `tcp_or_grpc_passthrough`). Read `preferences.json` → `design_constraints.compute_shape[<service>]` only when Clarify Q10c was asked, and `design_constraints.release_strategy` (default `canary`).

---

## CPU Architecture (Graviton vs x86)

After selecting the AWS compute service, set its CPU architecture. **Load** `references/shared/graviton.md` (tier behavior) and `references/shared/schema-graviton.md` (the `graviton` block schema).

Branch on `preferences.json` → `design_constraints.cpu_architecture.value` (set by Clarify; defaults to `graviton` when all compute services were `tier: ready`):

- **`graviton`** (or absent when the matching `graviton_profile.tier` is `ready`): emit the Graviton instance type for EC2 (e.g., `m7g.xlarge`), Fargate ARM64, Lambda `arm64`, and Graviton families for managed services. Map x86 → Graviton via the table in `graviton.md`.
- **`graviton` with `graviton_profile.tier == "conditional"`**: still target Graviton, but copy the profile's `caveats[]` into the design and add `"validate compatibility with a load test after migration"`.
- **`x86` or `graviton_profile.tier == "incompatible"`**: emit the x86 instance type; record the blocker in the rationale.
- Containers default to **arm64-only** builds; use multi-arch only when `cpu_architecture.value == "mixed"` or the user chose per-service.

Add a `graviton` block (see `schema-graviton.md`) to the service's output. GPU/CUDA workloads are always x86 here and routed to G5/G6 in the rubric eliminators.

## Measured sizing (Compute Engine → EC2 instance type)

Every `google_compute_instance` mapped to EC2 carries a `sizing_provenance`. Live discovery with Cloud Monitoring (`discover-live.md` rows 21a–21n) attaches a `utilization` object to the inventory entry; this section turns it into an instance type. The numbers live in `knowledge/design/instance-catalog.json` (sizes per AWS family, GCE machine-type specs, shared-core `reserved_vcpu`, the `*-custom-{vcpu}-{mb}` parser) and `knowledge/estimate/rightsizing-thresholds.json` (`headroom_factor`, `step_cap`, `coverage_min`, `burstable_caution`). Nothing here is computed from prose: **run the script once per design** and copy its decisions onto the mappings.

```
python3 "$PLUGIN_ROOT/skills/gcp-to-aws/scripts/size-from-utilization.py" \
  --inventory "$MIGRATION_DIR/gcp-resource-inventory.json" \
  --preferences "$MIGRATION_DIR/preferences.json" \
  --output "$MIGRATION_DIR/sizing-decisions.json"
```

It reads `design_constraints.cost_optimization.value` (default `balanced`), `design_constraints.cpu_architecture.value` (default `graviton`) and `sizing_exemptions[]` from `preferences.json`, and emits one decision per VM and Cloud SQL instance (`database.md` consumes the Cloud SQL half). Copy these fields from the decision onto the EC2 mapping: `aws_config.instance_type`, `sizing_provenance`, `like_for_like`, and whichever of `declared_reason`, `sizing_note`, `sized_from` are present; append the decision's `warnings[]` to the design's `warnings[]`. When the mapping's `graviton.target_architecture` is `x86_64` (Graviton-incompatible tier), take **every one** of those fields from the decision's `x86_equivalent` block instead of the top level: `x86_equivalent` is the complete x86 decision (`instance_type`, `aws_family`, `architecture`, `like_for_like`, `sizing_provenance`, `declared_reason`, `sized_from`, `sizing_note`, `warnings`) run on the `m6i`/`c6i`/`r6i`/`t3` lists, so its `like_for_like`, `sized_from.uncapped` and `sized_from.capped` name x86 sizes. Never pair an x86 `instance_type` with the Graviton `like_for_like` or `sized_from`: Estimate prices the like-for-like band from `sized_from.like_for_like`, and mixing architectures would fold the Graviton price discount into the right-sizing delta that `references/vendored/design/graviton-core.md` § Savings model keeps separate. A VM the script lists under `skipped` (machine type not in the catalog) is sized by hand with `sizing_provenance: "declared"` and a warning naming the machine type.

**The rule the script applies** (so a reviewer can check a decision by hand):

1. **Like-for-like anchor.** Resolve the machine type to declared `vcpu`, `memory_gib` and, for shared-core types, `reserved_vcpu`. The anchor is the smallest size in the mapped AWS family (`graviton.md`; `t4g`/`t3` for `e2-micro|small|medium`) whose `vcpu` and `memory_gib` are both at or above the declared values. The anchor is always recorded as `like_for_like`, whatever the provenance, so Estimate can build the like-for-like band.
2. **Gate.** The measured rule runs only when `cost_optimization` is `balanced` or `aggressive`, the VM is not in `sizing_exemptions[]`, `utilization.coverage == "sufficient"`, `utilization.memory` is numeric, `mig_member` is false and `idle` is false. Otherwise `sizing_provenance: "declared"`, `aws_config.instance_type` = the anchor, and `declared_reason` is the first that applies: `conservative`, `user_exempt`, `skipped_group_member`, `insufficient` (coverage `insufficient`, `no_data`, or no `utilization` at all), `memory_unavailable`, `idle`. Right-sizing on CPU alone cannot change the size inside a fixed-ratio family, so `memory_unavailable` is a hard stop, and the warning says to install the Ops Agent.
3. **Requirement.** `required_vcpu = (reserved_vcpu or vcpu) × cpu.p95 × headroom_factor`; `required_memory_gib = memory_gib × memory.p95 × headroom_factor`. Shared-core `cpu.p95` is a fraction of `reserved_vcpu` and may exceed 1.0; it is used as is, never clamped (an `e2-small` at p95 1.22 is 0.61 vCPU of load).
4. **Pick.** `uncapped` = the smallest size at or below the anchor meeting both requirements. Measured sizing **never picks above the anchor**: when nothing at or below it fits, the pick is the anchor with `sizing_note` `memory_bound` (memory requirement above the anchor's), `cpu_bound`, or `burstable_baseline_exceeded` (see 6). When the pick equals the anchor only because memory kept it there (CPU alone would allow smaller), `sizing_note: "memory_bound"`, still `sizing_provenance: "measured"`.
5. **Cap.** `capped = max(uncapped, anchor − step_cap)` by catalog position; `step_cap` is 2 for `balanced` and null (no cap above the family minimum) for `aggressive`. The cap is a floor on how far down the pick may go, so `capped` is always at or above `uncapped` and still meets the requirement. `aws_config.instance_type` is `capped`.
6. **Burstable targets.** When the target family is `t4g`/`t3` (anchor or `burst`), a size is acceptable only when `(reserved_vcpu or vcpu) × cpu.p95 <= target_vcpu × baseline_cpu_fraction` (`burstable_caution`): compare vCPU of load with vCPU of baseline, never the two fractions. When `utilization.burst` is true, prefer the burstable family at the smallest size at or below its own anchor meeting 3 **and** this check (`sized_from.burst_family`, `sizing_note: "burst"`); an `n2-standard-8` at p95 0.10 (0.82 vCPU) fails `t4g.large` (2 × 0.30 = 0.60) and lands on `t4g.xlarge` (4 × 0.40 = 1.6). When no burstable size passes, a fixed size in the mapped family with `sizing_note: "burst_no_burstable_fit"` and an Auto Scaling note.
7. **Record** `sized_from: {cpu_p95, memory_p95, window_days, required_vcpu, required_memory_gib, like_for_like, uncapped, capped, step_cap}` and `sizing_provenance: "measured"`.

Worked examples (`fixtures/gcp-utilization-capture/after-design/sizing-decisions.json`, `balanced`): `n2-standard-8` at cpu 0.12 / memory 0.15 → anchor `m7g.2xlarge`, required 1.26 vCPU / 6.3 GiB → `m7g.large`, exactly two steps, so Balanced and Aggressive agree. cpu 0.08 / memory 0.08 → `uncapped: m7g.medium`, Balanced `capped: m7g.large`, Aggressive takes `m7g.medium`. cpu 0.12 / memory 0.63 → needs 26 GiB → `m7g.2xlarge` = anchor, `memory_bound`. The Graviton ~25% per-vCPU uplift is **not** folded into any of this (`graviton.md`).

## Boot disk → EC2 root volume

Runs **after** the rubric has chosen a compute service, and **only** for a `google_compute_instance` mapped to **EC2**. A VM mapped to Fargate or Lambda gets **no** `root_volume` — those runtimes use ephemeral task/function storage, not EBS — so do not emit the block for them. An EKS node gets **no** `root_volume` **yet** either: `estimate-infra.md` has no EKS worker-node compute pricing row, so a `root_volume` on one would be data no line consumes. Revisit once Estimate prices EKS worker-node compute. **Load** `knowledge/design/disk-ebs-sizing.json`; it maps the GCP persistent-disk type to an EBS type and carries the size across. This is EBS, so it is **CPU-architecture-independent** — the same `root_volume` is emitted for a Graviton or an x86 instance type.

Emit `aws_config.root_volume` from the inventory's `config.boot_disk_size_gb` / `config.boot_disk_type` (Discover, `discover-iac.md` / `discover-live.md`):

- `volume_type` — from `tier_mapping` (`pd-balanced` / `pd-ssd` / `pd-standard` / `hyperdisk-balanced` → `gp3`; `pd-extreme` / `hyperdisk-extreme` → `io2`; **absent type → `gp3`**). A boot disk never maps to `st1`/`sc1` (those are the deferred data-disk path).
- `size_gib` — `boot_disk_size_gb` carried across unchanged; **never shrink** (`size` § `never_shrink`), floor at the EBS minimum for the type (gp3 1 GiB). When `boot_disk_size_gb` is `null` (boot disk present, size unstated) emit `size_gib: null` and `size_source: "image_default_unstated"`; otherwise `size_source: "declared"`. When the inventory carries **no** boot-disk key at all, emit `size_gib: null`, `size_source: "image_default_unstated"`, and a `warnings[]` entry that the boot disk size was not discovered.
- `source_disk_type` — the GCP `boot_disk_type` (or `"unstated"` when absent), for traceability.
- `baseline_iops` / `baseline_throughput_mib_s` — `3000` / `125` for gp3 (the included baseline; v1 does not capture disk IOPS, so a boot disk stays at baseline). For io2, omit the baseline keys and record the provisioned figure only when one is present.

`root_volume` is `aws_config` on the compute row — it is **never** its own `services[]` / cluster resource entry (`root_disk_vs_data_disk`). Estimate prices it on the same line as the instance (`estimate-infra.md` § Compute (EC2) / Elastic Beanstalk).

## 6-Criteria Rubric

Apply in order; first match wins:

1. **Eliminators**: Does GCP config violate AWS constraints, or does a top-level preference override apply? If yes: switch to alternative. **`compute: "eks"` (Q5 = multi-cloud) is a hard override — App Engine (and all compute) → EKS; stop here, do not evaluate the managed-platform/EB branch below.**
2. **Operational Model**: Managed (Lambda, Fargate) vs Self-Hosted (EC2, EKS)?
   - Prefer managed unless: Always-on + high baseline cost → EC2
   - For App Engine sources: Elastic Beanstalk (PaaS-to-PaaS) when `compute_model` is absent or `"managed_platform"` **and `compute` ≠ `"eks"`** (when `compute: "eks"`, the criterion-1 override already selected EKS)
3. **User Preference**: From `preferences.json`: `design_constraints.compute`, `design_constraints.kubernetes`, `design_constraints.cost_sensitivity`?
   - If `compute = "eks"` (Q5 = multi-cloud) → **EKS** for all compute, including App Engine (top-level portability override; overrides EB default and `compute_model`)
   - If `kubernetes = "eks-managed"` → EKS (preserves K8s investment)
   - If `kubernetes = "eks-or-ecs"` → EKS with managed node groups (user is competent with K8s)
   - If `kubernetes = "ecs-fargate"` → Fargate (simpler managed containers)
   - If `kubernetes` is **absent** → Fargate (treat same as `"ecs-fargate"` — do not default to EKS)
   - If `cost_sensitivity` present and high → prefer Fargate (lower operational cost)
4. **Feature Parity**: Does GCP config require AWS-unsupported features?
   - Example: GCP auto-scaling to zero + cold-start-sensitive → Fargate (not Lambda)
5. **Cluster Context**: Are other resources in this cluster using EKS/EC2/Fargate?
   - Prefer same platform (affinity)
6. **Simplicity**: Fewer resources = higher score
   - Fargate (1 service) > EC2 (N services for ASG + monitoring)

## Examples

### Example 1: Cloud Run (stateless API)

- GCP: `google_cloud_run_service` (memory=512MB, timeout=60s, min_instances=1)
- Fast-path: `google_cloud_run_service` → Fargate (Always, condition met)
- → **AWS: Fargate (0.5 CPU, 1 GB memory)**
- Confidence: `deterministic` (Direct Mapping, no rubric needed)

### Example 2a: Cloud Functions (event processor, short-running)

- GCP: `google_cloudfunctions_function` (runtime=python39, timeout=540s)
- Fast-path: `google_cloudfunctions_function` → Lambda (Always, condition met)
- → **AWS: Lambda with EventBridge trigger**
- Confidence: `deterministic` (Direct Mapping, no rubric needed)

### Example 2b: Cloud Functions (long-running, timeout exceeds Lambda limit)

- GCP: `google_cloudfunctions_function` (runtime=python39, timeout=2400s)
- Fast-path: `google_cloudfunctions_function` → Lambda (Always)
- However, Eliminator fires: timeout 2400s > Lambda max 1800s (30 minutes) → **cannot use Lambda**
- Eliminator overrides fast-path → falls through to rubric
- Criterion 2 (Operational Model): Fargate (managed + can handle longer execution)
- → **AWS: Fargate (0.5 CPU, 1 GB memory) with EventBridge trigger**
- Confidence: `inferred` (eliminator forced rubric fallback)

### Example 3: Compute Engine (background job)

- GCP: `google_compute_instance` (machine_type=e2-medium, region=us-central1, startup_script=...)
- Signals: Periodic batch job (inferred from startup script), always-on
- Criterion 1 (Eliminators): PASS
- Criterion 2 (Operational Model): EC2 (explicit compute control)
- Criterion 3 (User Preference): If `design_constraints.gcp_monthly_spend` indicates cost sensitivity, prefer auto-scaling → EC2 + ASG (scale to 0)
- → **AWS: EC2 t4g.medium + Auto Scaling Group (min=0 in dev)** (Graviton default; use t3.medium if `cpu_architecture` is `x86` or the workload is incompatible — see CPU Architecture section)
- Confidence: `inferred`

### Example 4a: App Engine (standard Python web app, default preference)

- GCP: `google_app_engine_application` with one service (`default`) whose `google_app_engine_standard_app_version` has runtime=python39, instance_class=F4, `automatic_scaling`
- Note: `runtime`/`instance_class`/scaling come from the `*_app_version` resource, not the parent. The App Engine fan-out step (`phases/design/design-infra.md`) emits one EB environment per service; `gcp_type` stays `google_app_engine_application`.
- Signals: PaaS deployment, `compute_model` absent or `"managed_platform"`
- Fast-path condition met: `compute_model` not set to `"container_orchestration"` or `"serverless"`
- → **AWS: Elastic Beanstalk (Python, LoadBalanced, t4g.medium, arm64)** — the Python platform version is resolved at Generate per `elastic-beanstalk.md` Supported Platforms (the `python39` branch was retired on 2026-08-13, so Generate names the lowest supported Python 3 branch and records a `warnings[]` entry); LoadBalanced from the version's `automatic_scaling`; t4g.medium from `instance_class` F4; Graviton default (per `elastic-beanstalk.md` Sizing Defaults, which size from the version's own config, not Q6)
- Confidence: `deterministic` (App Engine → EB direct mapping, condition met)

### Example 4b: App Engine (user chose container orchestration)

- GCP: `google_app_engine_application` with one service (`default`), app_version runtime=python39, instance_class=F2
- Signals: PaaS deployment, but `compute_model: "container_orchestration"` in preferences
- Fast-path condition NOT met: falls through to rubric
- Criterion 1 (Eliminators): EB blocked (user chose container orchestration)
- Criterion 2 (Operational Model): Fargate (managed containers)
- → **AWS: Fargate (0.5 CPU, 1 GB memory)**
- Confidence: `inferred` (rubric-based override of default PaaS mapping)

### Example 4c: App Engine (Q5 = multi-cloud portability required)

- GCP: `google_app_engine_application` with one service (`default`), app_version runtime=python39, instance_class=F2
- Signals: PaaS deployment, but `compute: "eks"` in preferences (Q5 = multi-cloud); Q7b did not fire, so `compute_model` is absent
- Fast-path condition NOT met: `compute` = `"eks"`, so the Direct Mapping row does not match — falls through to rubric
- Criterion 1 (Eliminators): EB blocked (`compute: "eks"` multi-cloud override)
- Criterion 3 (User Preference): `compute = "eks"` → EKS (same top-level portability override as GKE)
- → **AWS: EKS** (no EB fan-out; app_version resources skipped like any other non-EB path)
- Confidence: `inferred` (rubric-based override of default PaaS mapping)

## Output Schema

Deterministic (fast-path) mappings omit `rubric_applied`; inferred (rubric-based) mappings include it.

**Deterministic (fast-path) example:**

```json
{
  "gcp_type": "google_cloud_run_service",
  "gcp_address": "example-service",
  "gcp_config": {
    "memory_mb": 512,
    "timeout_seconds": 60
  },
  "aws_service": "Fargate",
  "aws_config": {
    "cpu": "0.5",
    "memory_mb": 1024,
    "region": "us-east-1",
    "ecs_mode": "express",
    "ecs_mode_reason": "http_service; canary release strategy; 512 CPU / 1024 MiB within Express limits"
  },
  "graviton": {
    "compatibility": "ready",
    "target_architecture": "arm64",
    "caveats": []
  },
  "confidence": "deterministic",
  "rationale": "Direct Mapping: google_cloud_run_service → Fargate (Always)"
}
```

**Inferred (rubric-based) example:**

```json
{
  "gcp_type": "google_compute_instance",
  "gcp_address": "batch-worker",
  "gcp_config": {
    "machine_type": "e2-medium",
    "region": "us-central1"
  },
  "aws_service": "EC2",
  "aws_config": {
    "instance_type": "t4g.medium",
    "region": "us-east-1"
  },
  "graviton": {
    "compatibility": "ready",
    "target_architecture": "arm64",
    "caveats": []
  },
  "sizing_provenance": "declared",
  "declared_reason": "insufficient",
  "like_for_like": "t4g.medium",
  "confidence": "inferred",
  "rationale": "Rubric: Compute Engine (always-on batch job) → EC2 with Auto Scaling",
  "rubric_applied": [
    "Eliminators: PASS",
    "Operational Model: EC2 (explicit compute control)",
    "User Preference: cost_sensitivity → Auto Scaling",
    "Feature Parity: Full",
    "Cluster Context: N/A",
    "Simplicity: EC2 + ASG"
  ]
}
```

**Measured sizing fields** (from `size-from-utilization.py`, see § Measured sizing): `sizing_provenance` is `"measured"` or `"declared"` on every EC2 mapping; `declared_reason` (one of `insufficient`, `memory_unavailable`, `idle`, `skipped_group_member`, `user_exempt`, `conservative`) only when declared; `like_for_like` always; `sizing_note` (`memory_bound`, `cpu_bound`, `burst`, `burst_no_burstable_fit`, `burstable_baseline_exceeded`) and `sized_from` only when measured:

```json
{
  "aws_config": { "instance_type": "m7g.large", "region": "us-east-1" },
  "sizing_provenance": "measured",
  "like_for_like": "m7g.2xlarge",
  "sized_from": {
    "cpu_p95": 0.1214,
    "memory_p95": 0.1512,
    "window_days": 30,
    "required_vcpu": 1.26,
    "required_memory_gib": 6.29,
    "like_for_like": "m7g.2xlarge",
    "uncapped": "m7g.large",
    "capped": "m7g.large",
    "step_cap": 2
  }
}
```
