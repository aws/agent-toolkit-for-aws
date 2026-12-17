# Clarify — Compliance & Regulatory Requirements (canonical)

> Canonical compliance question for Clarify's Global/Strategic category,
> vendored into each skill that runs a full-migration Clarify phase
> (`references/vendored/clarify/clarify-compliance.md`) and kept
> byte-identical by `shared:sync`. This question is **source-cloud-agnostic**
> — the compliance regime a customer is under does not depend on whether they
> are leaving GCP, Azure, or Heroku, so the question, its options, and its
> defaulting semantics are identical everywhere. **This question ALWAYS
> FIRES for a full-infrastructure migration** — no skill may skip it, default
> it silently to "none", or gate it behind a detected signal. Compliance gates
> the entire service catalog and region choice; it is exactly the kind of
> requirement that cannot be inferred from Terraform/ARM/Bicep.

## Why this file exists

`gcp-to-aws` asks this question as an always-fires ESSENTIAL (its Q2). Before
this file, `azure-to-aws`'s infrastructure Clarify flow asked no compliance
question at all — its Estimate phase had to carry a permanent
`compliance: null` (never confirmable) special case and a permanently-true
condition in its complexity-tier logic as a result. That is a product gap, not
a design choice: an Azure customer with HIPAA or PCI obligations got no
compliance gate on their infrastructure migration. Promoting GCP's question
into this shared file and wiring it into Azure's `clarify-global.md` closes
that gap without inventing new wording.

## CQ0 — Vertical / industry sector (asked **before** Q2)

A skill **that wires the vertical layer** — its Clarify phase presents CQ0 and its
Generate phase emits the Part 8 evidence artifact (`compliance-evidence.json`) —
presents this one terse question **before** Q2, so its answer can _suggest_ — never
confirm — the likely regime. The condition is **source-cloud-agnostic**: it is keyed
on the skill's **own phase wiring**, not on which cloud the workload is leaving, so CQ0
fires for exactly those skills whose Clarify and Generate phases wire it — no more, no
less. It is **ESSENTIAL-when-asked but defaultable**: a skip records
`vertical: "general"`, which adds no vertical controls, so downstream is identical to a
run that never asked. A skill that vendors `compliance-core.md` but does **not** wire
those phase files (no CQ0 in its Clarify phase, no evidence artifact in its Generate
phase) omits CQ0 entirely — vendoring the reference is not itself the trigger; Q2's
behaviour and default are unchanged either way.

> What industry or sector does this workload primarily serve?
>
> 1. General SaaS / consumer / developer tools
> 2. Financial services / fintech
> 3. Healthcare / life sciences
> 4. Government / public sector / defense
> 5. Education / children's services
> 6. Other / prefer not to say

| Answer | `vertical` | Regime the assembler **pre-highlights** at Q2 (a hint, never auto-confirmed) |
| ------ | ---------- | ---------------------------------------------------------------------------- |
| 1 General SaaS / consumer / dev tools | `general` | none — no highlight |
| 2 Financial services / fintech        | `fintech`   | **PCI DSS** if the workload handles cardholder data, plus a **SOX / GLBA** note |
| 3 Healthcare / life sciences          | `healthcare`| **HIPAA** |
| 4 Government / public sector / defense | `govtech`  | **FedRAMP** |
| 5 Education / children's services      | `edtech`    | no formal regime, but **FERPA / COPPA** may apply |
| 6 Other / prefer not to say            | `general` | none — no highlight |

### Interpret

```
1 -> vertical: "general"    — no vertical controls; downstream identical to today
2 -> vertical: "fintech"    — suggest PCI (if cardholder data) + SOX/GLBA note at Q2
3 -> vertical: "healthcare" — suggest HIPAA at Q2
4 -> vertical: "govtech"    — suggest FedRAMP at Q2
5 -> vertical: "edtech"     — no regime to suggest; surface FERPA/COPPA as app-layer
6 -> vertical: "general"    — explicit decline; chosen_by "user", no suggestion
```

**Regime-suggestion discipline (critical).** CQ0's answer **pre-highlights** the
matching Q2 option(s) and adds the note above; it **never** auto-selects or
auto-confirms Q2. Q2 remains the always-fires ESSENTIAL question the user answers
explicitly — the firing discipline below is unchanged. A fintech workload that says
it stores no cardholder data, or a founder who picks "None" at Q2 despite the
highlight, gets no regime. The highlight is a prompt, not a decision.

**When `vertical ≠ general`**, `compliance-core.md` fires two additive layers: its
**Part 3b** vertical → framework → control matrix (on top of the Part 3 regime
matrix), and its **Part 2b** per-vertical bias of any CQ1–CQ4 answer the user skips.
`vertical: "general"` fires neither. The vertical never gates Region and never
emits a control on its own — a regime (Q2) or a CQ answer still has to hold.

**Write to `preferences.json`** under `design_constraints.vertical` as one wrapper
object (`value`/`chosen_by`/`prompt`/`design_consequence`), per the consuming skill's
preferences schema. `value` is one of `general`/`fintech`/`healthcare`/`govtech`/`edtech`.

**Default:** `vertical: "general"` — reachable only via an explicit skip
("use defaults for the rest"); record `chosen_by: "default"` with a `source` naming
this question. Never infer a vertical from discovery — industry is not in Terraform.

## The question

> Compliance requirements determine which AWS services, regions, and configurations are
> available to you. This gates the entire architecture.
>
> 1. None — No specific compliance requirements
> 2. SOC 2 / ISO 27001 — Security and availability standards
> 3. PCI DSS — Payment card data handling
> 4. HIPAA — Healthcare data
> 5. FedRAMP / Government — Federal compliance
> 6. GDPR / Data residency — EU data sovereignty requirements
> 7. CCPA / CPRA — California Consumer Privacy Act / California Privacy Rights Act
> 8. I don't know
>
> _(Multiple selections allowed)_

| Answer            | Recommendation Impact                                                                                                                                                                                                                                                                                                                                          |
| ----------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| None              | Full service catalog available, any region                                                                                                                                                                                                                                                                                                                     |
| SOC 2 / ISO 27001 | CloudTrail, Config, Security Hub enabled by default; encryption at rest required                                                                                                                                                                                                                                                                               |
| PCI DSS           | CloudTrail, Config, Security Hub + PCI DSS standard enabled by default; dedicated VPC with strict segmentation; WAF required; no shared tenancy for cardholder data; specific RDS encryption config                                                                                                                                                            |
| HIPAA             | CloudTrail, Config, Security Hub (FSBP only — Security Hub does not provide a HIPAA-specific standard) enabled by default; BAA-eligible services only; encryption in transit and at rest mandatory; specific logging requirements; us-east-1/us-west-2 preferred; engage a qualified HIPAA auditor for end-to-end posture validation                           |
| FedRAMP           | CloudTrail, Config, Security Hub (FSBP only — NIST 800-53 is the target control set but is not directly subscribable in Security Hub the way PCI DSS is; engage your AWS account team for agency-level attestation) enabled by default; GovCloud regions required (us-gov-east-1, us-gov-west-1); GovCloud-specific service endpoints; limited service catalog |
| GDPR              | EU regions required (eu-west-1, eu-central-1), data residency constraints, no cross-region replication outside EU without explicit consent                                                                                                                                                                                                                     |
| CCPA / CPRA       | Consumer privacy posture: data inventory, access/deletion workflows, opt-out of sale/sharing where applicable, retention minimization, encryption and audit logging (CloudTrail); prefer documenting data flows and subprocessors — confirm target regions with legal/compliance (often US)                                                                    |

### Interpret

```
1 -> compliance: [] (no constraint written — user explicitly confirmed no requirements; full service catalog, any region)
2 -> compliance: ["soc2"] — CloudTrail, Config, Security Hub enabled; encryption at rest required
3 -> compliance: ["pci"] — Dedicated VPC, WAF required, strict segmentation
4 -> compliance: ["hipaa"] — BAA-eligible services only, encryption mandatory, us-east-1/us-west-2 preferred
5 -> compliance: ["fedramp"] — GovCloud regions required (us-gov-east-1, us-gov-west-1)
6 -> compliance: ["gdpr"] — EU regions required (eu-west-1, eu-central-1), data residency constraints
7 -> compliance: ["ccpa"] — CCPA/CPRA: logging, retention, consumer-request readiness; document data flows; align region/subprocessor choices with legal review
8 -> compliance: ["unknown"] — not confirmed; verify with compliance team before production
```

**Defaulted / "I don't know" semantics:** When this question resolves without an explicit
user selection — answer 8, or "use defaults for the rest" — write `compliance: ["unknown"]`
(`chosen_by: "user"` for 8, `"default"` with a `source` naming this question for defaults).
**Never silently record "no requirements".** Downstream, `["unknown"]` behaves exactly like
"none" for architecture and service selection (no speculative BAA-only stack), but it
triggers the report's compliance caveat and counts as unverified in decision confidence.

**Default:** `compliance: ["unknown"]` — unconfirmed, with report caveat. Only reachable via
an explicit skip ("use defaults for the rest"); this question is otherwise always asked and
never silently defaulted to "none".

## What a consuming skill supplies

Each skill's `clarify-global.md` (or equivalent) supplies:

1. **Firing rule** — for a full-infrastructure migration this question is
   **always ESSENTIAL, no exceptions**. A skill's AI-only path may reuse this
   same file with skill-specific framing about where compliance applies when
   the customer's infrastructure stays on the source cloud and only AI calls
   move to Bedrock, plus its own Bedrock-specific impact table, which
   supplements (does not replace) the impact table above.
2. **Cross-check with other answers** — e.g. GCP's flow cross-checks a GDPR
   answer against the region-geography question jointly.
3. **Vertical question (optional, reusable).** A skill that **wires the
   vertical layer** — its Clarify phase presents CQ0 and its Generate phase
   emits the Part 8 evidence artifact — presents **CQ0** before Q2 and uses its
   answer to pre-highlight the matching Q2 option(s) (never to auto-confirm
   Q2). It records `design_constraints.vertical`; a skip defaults to
   `general`. A skill that vendors `compliance-core.md` but does not wire those
   phase files omits CQ0.
4. **Compliance follow-up (optional, reusable).** A skill that also vendors
   `compliance/compliance-core.md` presents its CQ1–CQ4 data-handling
   follow-up (data classification, key management, audit-log retention,
   network isolation) **only when this question resolves to a real regime**
   (not `["unknown"]` or `[]`). This follow-up pre-dates the vertical layer and
   is **independent of CQ0**: it fires for any regime-bearing run that vendors
   `compliance-core.md`, whether or not the skill wires CQ0. Those answers drive
   the skill's `compliance.tf`, its Estimate `compliance_posture` cost group, and
   the report's compliance posture block. A skill that does not vendor
   `compliance-core.md` simply omits the follow-up — this question's behaviour
   and default are unchanged either way. When
   `vertical ≠ general`,
   `compliance-core.md` Part 2b biases any CQ1–CQ4 answer the user skips and
   Part 3b adds the vertical control matrix.
