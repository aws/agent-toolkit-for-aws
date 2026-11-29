# Graviton (ARM64) Cost Optimization — Azure layer

> **Conditionally loaded.** Load this file during Design, Estimate, and Generate when the inventory contains compute, database, or cache resources. Do not load for billing-only or AI-only runs.

## Load order

1. **Load `references/vendored/design/graviton-core.md` first.** That vendored copy is the canonical, cloud-agnostic core — the savings model, the compatibility tiers and escape path, managed-service compatibility, Terraform emission for Graviton targets, and tooling references. It lives inside this skill; read no other skill's file.
2. **Then apply this file.** It states this skill's architecture policy and says where the Azure → AWS instance pairs live. Nothing here overrides a canonical rule; where this file is silent, the canonical rule applies unchanged.

---

## Architecture policy: `x86_64` by default, Graviton offered as an optimization

This skill diverges from gcp-to-aws and heroku-to-aws on purpose. The policy and its rationale are owned by `SKILL.md` § Philosophy and `references/design-refs/compute.md` § 4 (CPU architecture); this file does not restate them. In brief, for the reader arriving here from the canonical:

- `preferences.design_constraints.cpu_architecture` defaults to `x86_64` (`references/shared/schema-preferences.md` § Non-obvious defaults). When Windows is present the row is DETECTED, not proposed.
- Graviton is **offered**, not defaulted, and only when all of compute.md § 4's conditions hold: Linux, no .NET Framework (modern .NET on Linux is fine), no GPU requirement, and no x86-only binary dependency in the app-code signals. The offer is Clarify's `[B] Graviton (arm64)` option in `references/phases/clarify/clarify-compute.md`.
- The canonical **escape path** (Windows/.NET Framework, GPU/CUDA, RDS SQL Server, x86-only native dependencies) is the reason for the default: it fires routinely on Azure estates, and a withdrawn recommendation costs more trust than one never made.
- **Managed databases and caches default to Graviton families regardless** (`db.t4g`, `db.m6g`, `db.r6g`; `knowledge/design/flexible-server-rds-sizing.json` § `_architecture`). That does not contradict the compute default: there is no code impact. RDS SQL Server stays on `db.t3` (`references/design-refs/database.md`).
- Estimate carries **no assumed arm64 saving** (`knowledge/estimate/estimate-defaults.json` § `_no_graviton_entry`; `references/phases/estimate/estimate-infra.md` § Graviton is not offered by default). An arm64 opportunity is raised in the `workshop` sidebar, where the customer sees both prices (`references/phases/workshop/workshop-sheet.md`).
- Generate emits ARM64 (per the canonical § Terraform emission) **only** when the design explicitly set Graviton (`references/phases/generate/generate-artifacts-infra.md`).

### What this skill does not emit

Unlike gcp-to-aws, this skill emits no `graviton_profile[]` from Discover and no `architecture_comparison` block from Estimate. Compatibility is judged from compute.md § 4's forcing conditions and the app-code signals, per service, at Clarify and on the workshop sheet. The `graviton_profile` / `architecture_comparison` schemas are gcp-to-aws artifacts and are not shipped in this skill.

---

## Azure → AWS instance mapping

There is no mapping table in this file. The source of truth for Azure size → AWS x86 pair and its `graviton_alternative` is:

- `knowledge/design/vm-ec2-sizing.json` — VMs (`sizes.<Standard_…>.aws.instance_type` and `.graviton_alternative`), with the `_selection_rule` and `_unlisted_sizes` rules for sizes not listed
- `knowledge/design/appservice-eb-sizing.json` — App Service plans → Elastic Beanstalk / EC2
- `knowledge/design/flexible-server-rds-sizing.json` — Flexible Server → RDS (Graviton families by default)

Verify exact pricing per target via `pricing-cache.md`; set `pricing_source: "unavailable"` for any family/size not cached.
