# Graviton (ARM64) Cost Optimization — canonical core

> **Conditionally loaded.** Load this file during Design, Estimate, and Generate when the inventory contains compute, database, or cache resources, OR when the skill's discovery output carries a Graviton compatibility profile. Do not load for billing-only or AI-only runs.

AWS Graviton (ARM64) instances cost **~15–20% less per hour** than same-spec x86 instances. This file is the canonical, cloud-agnostic source for the Graviton savings model and compatibility tiering. It is vendored into each migration skill as `references/vendored/design/graviton-core.md`; the skill's own `references/shared/graviton.md` is a thin layer on top of it that supplies the source-cloud instance mapping, the skill's architecture policy (default-to-Graviton or offered-as-optimization), and the per-phase touchpoints. Load the layer file; it loads this one first. Other files reference these two files; they do not duplicate their tables.

---

## Savings model (keep the mechanisms separate)

| Mechanism                                     | Magnitude                                           | Modeled in Estimate?                                                                                                      |
| --------------------------------------------- | --------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| **Instance-hour price discount**              | 15–20% lower per hour vs x86 at same vCPU/memory    | **Yes** — the only Graviton-specific savings counted in automated math                                                    |
| **Performance uplift** (may allow downsizing) | workload-dependent, up to ~25% more throughput/vCPU | **No** — mention in Design narrative only ("validate with load test; you may be able to downsize further"); the uplift is never counted |

A skill layer may add further savings mechanisms that are modeled from measured data (see the layer file); the "never counted" rule above is scoped to the architecture uplift.

**Why vCPU ≠ capacity:** Graviton vCPUs are physical cores; x86 vCPUs are typically hyperthreaded logical cores. Any instance mapping is a _starting point_, not a capacity guarantee. Right-sizing beyond what the skill's sizing rules produce requires benchmarking.

---

## Compatibility tiers

Compatibility is expressed as one of four tiers. Whether a skill records the tier per compute service (a discovery profile) or applies it as a judgment at Clarify, and what Design does with it (default to Graviton, offer it, or keep x86), is the skill's policy and lives in the layer file.

| Tier           | Meaning                                                                                                                          |
| -------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| `ready`        | arm64-native, no code changes (Python, Node.js, Go, PHP, Ruby, pure-JVM Java, .NET 6+ on Linux)                                  |
| `conditional`  | likely fine but needs verification (JNI deps, niche C extensions, Rust/C/C++ recompile, native gem extensions, vendor AMIs)      |
| `incompatible` | cannot run on Graviton (Windows/.NET Framework, GPU/CUDA → route to G5/G6, RDS SQL Server, heavy SSE/AVX SIMD without NEON port) |
| `unknown`      | architecture not determinable (IaC-only or billing-only signal)                                                                  |

The `incompatible` row is the **escape path**: never recommend Graviton for Windows/.NET Framework, GPU/CUDA (route to G5/G6), RDS SQL Server, or x86-only native dependencies without an arm64 alternative — or when the user opted out.

### Managed services (instance-family swap only — no code impact)

RDS (MySQL/PostgreSQL/MariaDB), Aurora, ElastiCache, OpenSearch, and MSK all support Graviton node/instance families and are **`ready`** by default. ECS Fargate and Lambda support ARM64 via a single config setting. **RDS SQL Server is `incompatible`**; RDS Oracle is `conditional` (version-dependent).

---

## Terraform emission for Graviton targets

When a design selects Graviton for a service, Generate emits ARM64 as follows:

- EC2: `instance_type = "m7g.xlarge"` (etc.)
- ECS Fargate: `runtime_platform { cpu_architecture = "ARM64", operating_system_family = "LINUX" }`
- Lambda: `architectures = ["arm64"]`
- EKS: arm64 AMI node group (single-arch on dev; note optional mixed-cluster module for prod)
- Docker build step in the runbook: `docker build --platform linux/arm64` (not multi-arch by default)

---

## Tooling references (for narrative/docs, not automated math)

- [Porting Advisor for Graviton](https://aws.amazon.com/blogs/compute/using-porting-advisor-for-graviton/) — source scan for arm64 compatibility issues
- [AWS Graviton Getting Started](https://github.com/aws/aws-graviton-getting-started) — language-specific guides, ISV compatibility list
- [AWS Compute Optimizer Graviton guidance](https://aws.amazon.com/blogs/compute/aws-compute-optimizer-supports-aws-graviton-migration-guidance/) — per-instance migration effort ratings (existing AWS customers)
