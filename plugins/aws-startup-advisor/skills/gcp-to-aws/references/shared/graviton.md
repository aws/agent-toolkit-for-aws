# Graviton (ARM64) Cost Optimization — GCP layer

> **Conditionally loaded.** Load this file during Design, Estimate, and Generate when the inventory contains compute, database, or cache resources, OR when a `graviton_profile` is present in discovery output. Do not load for billing-only or AI-only runs.

## Load order

1. **Load `references/vendored/design/graviton-core.md` first.** That vendored copy is the canonical, cloud-agnostic core — the savings model, the compatibility tiers and escape path, managed-service compatibility, Terraform emission for Graviton targets, and tooling references. It lives inside this skill; read no other skill's file.
2. **Then apply this file.** It supplies what the canonical leaves to the skill: the GCP → Graviton instance mapping, the measured right-sizing mechanism, this skill's architecture policy (default to Graviton when every service is `ready`), and the per-phase touchpoints. Nothing here overrides a canonical rule; where this file is silent, the canonical rule applies unchanged.

---

## Measured right-sizing (GCP-only savings mechanism)

This skill models one mechanism beyond the canonical savings table:

| Mechanism                                                   | Magnitude                                                                                                                                | Modeled in Estimate?                                                                                                                                                                                                                                                                                             |
| ----------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Measured right-sizing** (`sizing_provenance: "measured"`) | per resource: `utilization.cpu.p95` / `memory.p95` × `headroom_factor` against `knowledge/design/instance-catalog.json` | **Yes** — a different mechanism from the uplift. Estimate prices the right-sized pick in its right-sized band and rebuilds the like-for-like band from `sized_from.like_for_like` (`estimate-infra.md` Part 2D). The canonical "never counted" rule is scoped to the architecture uplift and does not apply to measured right-sizing |

Right-sizing beyond what the measured rule in `design-refs/compute.md` § Measured sizing produces requires benchmarking.

---

## Design behavior per tier (this skill's policy)

| Tier           | Design behavior                                                                          |
| -------------- | ---------------------------------------------------------------------------------------- |
| `ready`        | Default to Graviton; no Clarify question needed                                          |
| `conditional`  | Default to Graviton **with caveat noted**; surface in Clarify if risk signals are strong |
| `incompatible` | Keep x86; never recommend Graviton                                                       |
| `unknown`      | Treat as `conditional`; ask in Clarify before defaulting                                 |

---

## GCP → Graviton instance mapping (starting point)

| GCP machine type              | AWS x86 equivalent       | AWS Graviton equivalent |
| ----------------------------- | ------------------------ | ----------------------- |
| e2-standard-4 / n2-standard-4 | m5.xlarge / m6i.xlarge   | m7g.xlarge              |
| e2-standard-8 / n2-standard-8 | m5.2xlarge / m6i.2xlarge | m7g.2xlarge             |
| c2-standard-8                 | c5.4xlarge / c6i.4xlarge | c7g.4xlarge             |
| n2-highmem-4                  | r5.xlarge / r6i.xlarge   | r7g.xlarge              |
| e2-micro / e2-small           | t3.micro / t3.small      | t4g.micro / t4g.small   |
| e2-medium                     | t3.medium                | t4g.medium              |

These rows are special cases of the **like-for-like anchor** rule in `knowledge/design/instance-catalog.json`: the smallest size in the mapped AWS family whose vCPU **and** memory are both at or above the GCE machine type's declared values. Any machine type not listed (an `n2-standard-16` anchors to `m7g.4xlarge`) resolves through that rule, and `skills/gcp-to-aws/scripts/size-from-utilization.py` applies it. A `c2-standard-8` carries 32 GB on 8 vCPU while `c7g` is 2 GiB per vCPU, so its anchor is `c7g.4xlarge`, not `c7g.2xlarge`; the compute-optimized family is kept because the workload chose it.

Verify exact pricing per target via `pricing-cache.md` (dev-tier rows); set `pricing_source: "unavailable"` for any family/size not cached.

---

## Phase touchpoints

### Discover (`discover-app-code.md`, `discover-iac.md`)

Emit a `graviton_profile` per compute service (schema in `schema-graviton.md`). Populate `tier`, `signals[]`, and `caveats[]` from the detection signals in `schema-graviton.md`. GPU/CUDA → `tier: "incompatible"`, caveat `"route to G5/G6"`.

### Clarify (`clarify-compute.md`)

**Default-when-compatible:** if ALL compute services are `tier: ready`, do NOT ask — default to Graviton (consistent with existing `db.t4g` defaults). Only ask the Graviton question when any service is `conditional`/`unknown` with risk signals. Question wording lives in `clarify-compute.md`.

### Design (`design-refs/compute.md`)

Branch on `preferences.design_constraints.cpu_architecture`:

- `graviton` (or absent + all-ready): emit Graviton instance types in every eligible mapping; Lambda `arm64`; Fargate ARM64; managed-service Graviton families.
- `conditional` services: emit Graviton **and** record caveats + "validate after migration" in the design.
- `incompatible` services: emit x86, record why.
- Containers default to **arm64-only** builds (multi-arch only when the user chose per-service or has x86 holdouts).
  Add the `graviton` block (schema in `schema-graviton.md`) to each compute service in `aws-design.json`.

### Estimate (`estimate-infra.md`)

Model **only** the hourly price discount. Use `pricing-cache.md` Graviton rows when present; otherwise set `pricing_source: "unavailable"` for the affected rows. Emit an `architecture_comparison` block (schema in `schema-graviton.md`). Do **not** add Graviton as a fourth pricing tier — it is the architecture within Balanced/Premium/Optimized. Balanced tier uses Graviton pricing when selected.

### Known limitations (v1 — tracked follow-ups)

- **Database/cache opt-out not yet propagated.** Only `design-refs/compute.md` branches on `cpu_architecture`. Managed databases and caches already default to Graviton families (`db.t4g`, `cache.t4g`) regardless, so there is **no compatibility risk** — but an explicit `x86`/`mixed` choice does not yet flow into `design-refs/database.md` or the cache mapping. Follow-up: have those refs honor `cpu_architecture` for full consistency. (Graviton on managed DB/cache has no code impact, so this is a consistency gap, not a correctness one.)
- **Billing-only Discover** does not yet emit `graviton_profile` (see `schema-graviton.md` § Billing only). The Q11b decision table covers billing-sourced compute by asking when no profile exists.

### Report rendering (follow-up — not yet implemented)

The cost report should surface Graviton savings, but the report generator and its validator (`generate-artifacts-report.md`, `shared/validate-migration-report.md`, `scripts/validate-migration-report.py`) do not cover `architecture_comparison` today. A follow-up should:

- Render `architecture_comparison` in the report's cost breakdown / decision summary (a "Graviton savings" line: `graviton_monthly` vs `x86_equivalent_monthly`, `savings_percent`), reusing the report generator's existing section-ID and table conventions.
- Add a numeric assertion to `validate-migration-report.py` that the rendered Graviton savings match `estimation-infra.json` → `architecture_comparison` (`savings_amount` / `savings_percent`). That validator checks structure and decision-core content but does not yet audit dollar figures, so this is a net-new check, not a modification of existing behavior.

Until then, numeric agreement between report and `architecture_comparison` is a manual self-check.

### Generate (`generate-artifacts-infra.md`)

Emit ARM64 in Terraform per the canonical § Terraform emission for Graviton targets. Include a "Graviton Migration Notes" section in the output docs: services moved to arm64, any `conditional` caveats, and the recommendation to validate with a load test post-migration.

---

## Recommendation rules

**Default to Graviton (no Clarify question)** when ALL services are `ready` — containerized Python/Node/Go/PHP/Ruby/pure-JVM Java, Lambda with no native binary layer, or a Graviton-supported managed service, and the user has not opted out.

**Ask in Clarify** when any service is `conditional` with risk signals (JNI, niche C extensions, native gems, vendor AMIs, recompile-required languages).

**Never recommend Graviton** when the canonical escape path fires (Windows/.NET Framework, GPU/CUDA, RDS SQL Server, x86-only native dependencies without an arm64 alternative) or when the user opted out in Clarify.
