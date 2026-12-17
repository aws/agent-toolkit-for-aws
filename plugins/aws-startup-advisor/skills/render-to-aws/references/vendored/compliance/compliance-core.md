# Compliance & Regulated-Industry Core (canonical)

> Canonical, **source-cloud-agnostic** posture layer for regulated workloads.
> Vendored into each consuming skill as
> `references/vendored/compliance/compliance-core.md` and kept byte-identical by
> `tools/sync-vendored.py`; **edit HERE, then run the sync.** Every AWS fact below
> was verified against public AWS documentation on 2026-12-10 (see § Sources).
>
> This file turns the single compliance regime answer from
> `clarify-compliance.md` (Q2) into **specific, priced, Terraform-able controls** —
> it never emits generic "follow best practices" guidance. Every row leads to a
> concrete AWS resource, an estimate line item, and a report/runbook step.

## Why this file exists

`clarify-compliance.md` captures *which regime* a customer is under and gates
region + the always-on security baseline. That is necessary but shallow: a HIPAA
customer and a PCI customer get nearly the same stack today. This file adds the
**depth** — a few follow-up questions and a per-regime service matrix — so the
design, estimate, Terraform, report, and runbook reflect what the regime actually
requires. It is deliberately **not** a Well-Architected lens: lenses produce
prose; this produces resources and line items.

**Relationship to the security baseline.** The skill's infra generation
already emits a compliance-conditional `baseline.tf` section (Config + Security
Hub + CloudTrail retention) when `compliance` contains `soc2/pci/hipaa/fedramp`.
This file **extends** that mechanism into a sibling `compliance.tf`; it does not
duplicate the baseline. Do not re-emit the management-events CloudTrail, GuardDuty
(detector), Config recorder, or the FSBP/PCI Security Hub subscription here — those
stay in `baseline.tf`. The one exception is the Part 3b vertical **data-events-only**
trail in item 6: a separate trail scoped to the records buckets, not the baseline trail.

---

## Part 1 — Clarify sub-flow (fires only when a regime is present)

**Firing rule.** Run this sub-flow **only** when `design_constraints.compliance.value`
(from Q2) contains at least one real regime (`soc2`, `pci`, `hipaa`, `fedramp`,
`gdpr`, `ccpa`). Skip entirely for `[]`, `["none"]`, or `["unknown"]` — an
unconfirmed regime adds no controls (the baseline-only case). These questions are
ESSENTIAL-when-fired but **defaultable**: a user who skips gets the per-regime
defaults in Part 2 plus the report's unconfirmed-posture caveat. Present them in
the consuming skill's assembler, batched after Q2, never as a separate wizard.

All four questions are **source-cloud-agnostic** — the data a workload handles and
the key/retention/isolation posture do not depend on whether it is leaving GCP,
Azure, Heroku, or Render.

### CQ1 — Data classification

> What kinds of sensitive data does this workload store or process? This decides
> whether we add data-discovery, redaction, and isolation controls.
>
> 1. Personally identifiable information (PII) — names, emails, addresses, IDs
> 2. Protected health information (PHI) — health/medical records
> 3. Cardholder data (PAN / payment card) — card numbers, auth data
> 4. Other regulated data (government/CJIS, financial records, biometrics)
> 5. None of the above / not sure
>
> *(Multiple selections allowed)*

```
→ data_classification: array of ["pii","phi","cardholder","other_regulated"]; [] for answer 5
```

Drives: Macie (pii/phi/cardholder), Bedrock Guardrails sensitive-information filters
when an AI workload is present (see `ai/ai-security-core.md`), KMS CMK bias,
network-isolation bias, and the report's data-handling section.

### CQ2 — Encryption key management

> How do you need encryption keys managed? Compliance regimes differ on who must
> control the keys.
>
> 1. AWS-managed keys are fine (default encryption, AWS owns the keys)
> 2. Customer-managed keys (CMK) — you own the key policy and rotation
> 3. Dedicated/HSM-backed keys (CloudHSM or external key store) — sole tenancy
> 4. Not sure

```
→ key_management: "aws_managed" | "cmk" | "hsm" | "unknown"
```

Drives: KMS CMK emission and whether data-store resources reference a CMK;
CloudHSM custom key store (answer 3); report key-custody section.

### CQ3 — Audit log retention

> How long must security and audit logs be retained? This sets CloudTrail/Config
> retention and whether we add immutable backup.
>
> 1. Regime default (we pick per your compliance selection)
> 2. 1 year
> 3. 3 years
> 4. 6 years
> 5. 7+ years

```
→ audit_log_retention_years: "regime_default" | 1 | 3 | 6 | 7
```

Drives: `cloudtrail_retention_days` floor in `baseline.tf` (Step 1.5 item 1 already
computes a per-regime max — this answer raises it), S3 Object Lock on the log
buckets, and AWS Backup Vault Lock / logically air-gapped vault when ≥ 3 years.

### CQ4 — Network isolation posture

> Can your data-plane traffic use public endpoints, or must it stay on the private
> network? Regulated designs often forbid public paths to data and model
> endpoints.
>
> 1. Public endpoints are acceptable (TLS, WAF in front)
> 2. Prefer private — add VPC endpoints for AWS services, keep data private
> 3. No public endpoints to data/model planes (PrivateLink only, private subnets)
> 4. Not sure

```
→ network_isolation: "public_ok" | "private_preferred" | "no_public" | "unknown"
```

Drives: VPC interface endpoints (S3/ECR/Secrets Manager/KMS/CloudWatch and, for AI,
Bedrock), the no-public-subnet posture already in the security baseline, and AWS Network
Firewall for segmentation (answer 3 on `pci`/`fedramp`).

### CQ5 — Attestation context (informational, optional)

> Do you have an existing auditor/attestation or a target audit date? (Optional —
> shapes the report hand-off only; add nothing you don't know.)

```
→ compliance_attestation: free-text or omit. Never blocks. Report-only.
```

### CQ6 — Provider data-retention mode (ZDR)

The **provider-side data-handling contract** for a model call — the Bedrock
data-retention *mode*, which with the model's own policy decides whether a
workload runs under **zero data retention (ZDR)**. This is **not** CQ3: CQ3 sets
how long *your own* audit/invocation logs are kept; CQ6 is whether the *provider*
retains inputs/outputs at all. Full posture (the four modes, Covered Models,
trusted programs) is in `ai/ai-security-core.md` § Data-retention posture (ZDR);
do not restate it here.

```
→ data_retention_mode: "none" | "default" | "aws_review" | "unknown"
```

- `none` = ZDR required. `default` / `aws_review` = retention acceptable. `unknown`
  = not stated.
- **Firing is AI-gated, not regime-gated** (unlike CQ1–CQ5): it matters only when
  the design includes a Bedrock/AI workload, because provider retention is an AI
  concern. The **AI-designing skill owns the capture** —
  `bedrock-migration-assessment` asks it in its AI clarify (AQ2) as the third
  eligibility gate beside model access and quota, and a skill that delegates AI
  design to it does not ask CQ6 separately. This CQ defines the shared field and
  its report treatment.
- **Fail closed.** Skip / not-sure ⇒ `unknown` with the report caveat "Provider
  data-retention mode was not confirmed by the user"; `unknown` **never** resolves
  to ZDR. There is **no per-regime default** (Part 2) — an unstated mode stays
  `unknown`, never an inferred `none`, even under `gdpr`/`hipaa`.

Drives: the Design retention filter and the per-row `retention_posture`
(`ai/ai-security-core.md` § ZDR enforcement; `design-ai`), surfaced in the
Design Step 8 summary, the Generate README, and the report's AI security posture appendix.

**Write to `preferences.json`** under `design_constraints`, one wrapper object per
answer (`value`/`chosen_by`/`prompt`/`design_consequence`), per the consuming
skill's preferences schema. Keys: `data_classification`, `key_management`,
`audit_log_retention_years`, `network_isolation`, `compliance_attestation`,
`data_retention_mode`.

---

## Part 2 — Per-regime defaults

When CQ1–CQ4 are skipped (or answered "not sure"), apply these defaults by regime
and record `chosen_by: "default"` with `source: "default:compliance-core"`. On
multiple regimes, take the **strongest** default per field (HSM > CMK > AWS-managed;
longest retention; `no_public` > `private_preferred` > `public_ok`).

| Regime    | `data_classification` default | `key_management` | `audit_log_retention_years` | `network_isolation`  |
| --------- | ----------------------------- | ---------------- | --------------------------- | -------------------- |
| `soc2`    | `[]` (ask)                    | `cmk`            | 1                           | `private_preferred`  |
| `pci`     | `["cardholder"]`              | `cmk`            | 1                           | `no_public`          |
| `hipaa`   | `["phi"]`                     | `cmk`            | 6                           | `no_public`          |
| `fedramp` | `["other_regulated"]`         | `hsm`            | 3                           | `no_public`          |
| `gdpr`    | `["pii"]`                     | `cmk`            | 1                           | `private_preferred`  |
| `ccpa`    | `["pii"]`                     | `aws_managed`    | 1 (365 days, already set)   | `public_ok`          |

Region constraints (GovCloud for `fedramp`, EU for `gdpr`, HIPAA-preferred Regions)
remain owned by `clarify-compliance.md` + Q1 — do not re-decide Region here.

---

## Part 2b — Per-vertical default bias (fires when `vertical ≠ general`)

CQ0 in `clarify-compliance.md` records `design_constraints.vertical` (one of
`general`/`fintech`/`healthcare`/`govtech`/`edtech`). When it is a real vertical and a
CQ1–CQ4 answer is **skipped** (absent or "not sure"), bias that field's default per the
table, then take the **strongest** value per field across the Part 2 per-regime default
and this vertical bias — the same merge rule as Part 2 (HSM > CMK > AWS-managed; longest
retention; `no_public` > `private_preferred` > `public_ok`; the union of
`data_classification` entries). A CQ answer the **user gave** always wins over both
defaults. Record `chosen_by: "default"` with `source: "default:vertical-<vertical>"`.

| `vertical`   | Biases a **skipped**… | to | Why |
| ------------ | --------------------- | -- | --- |
| `fintech`    | CQ3 `audit_log_retention_years` | **`6`** (≥ 6 years) | SEC 17a-4 / FINRA 4511 records retention |
| `healthcare` | CQ2 `key_management` | **`cmk`** | HITRUST / 42 CFR Part 2 key-custody expectations (realizes Part 3b's "CMK bias (via CQ2)" when the regime is not already `hipaa`) |
| `govtech`    | CQ4 `network_isolation` | **`no_public`** | CJIS / DoD IL private data-plane |
| `edtech`     | CQ1 `data_classification` | add **`"pii"`** | FERPA / COPPA minors' personal data |

Only the field named on a row is biased; every other skipped field keeps its Part 2
per-regime default (or the baseline-only behaviour when no regime is present). A vertical
bias changes **only the recorded default** — it never emits a control by itself. A biased
value takes effect through the same Part 3 / Part 3b triggers as a user-given answer (e.g.
govtech's biased `no_public` adds VPC endpoints only where Part 3 row 10's trigger holds),
and Part 3b's Terraform controls still ride on `compliance.tf`, which is emitted only when
a real regime is present (Part 4).

---

## Part 3 — Service matrix (the core)

Each capability lists its **trigger**, the **AWS service + Terraform resource**, the
**pricing dimension** (priced from the consuming skill's pricing cache — see
Part 5), and the **report/runbook note**. Emit a capability only when its trigger
holds. Everything here is additive to `baseline.tf`.

| # | Capability | Trigger | AWS service → Terraform | Pricing dimension |
| - | ---------- | ------- | ----------------------- | ----------------- |
| 1 | **Config conformance pack** | `soc2`/`pci`/`hipaa`/`fedramp` (AWS publishes no Operational-Best-Practices template for `gdpr`/`ccpa`, and `baseline.tf`'s Config recorder — which the pack depends on — is itself gated to these four; see Part 4 rule 2 and the baseline callout above) | AWS Config `aws_config_conformance_pack` with the regime's Operational-Best-Practices template (NIST 800-53 Rev 5 → `fedramp`; PCI DSS → `pci`; HIPAA → `hipaa`; CIS → `soc2`) | $0.0010/rule-evaluation (first 100k/mo), tiers down — see cache |
| 2 | **Security Hub CSPM standard** | regime with a managed standard | `aws_securityhub_standards_subscription` — PCI DSS **v4.0.1** (`pci`), CIS AWS Foundations Benchmark (`soc2`), NIST SP 800-53 Rev 5 (`fedramp`). FSBP already in `baseline.tf`. **No HIPAA standard exists** → use the Config conformance pack (row 1) instead | $0.0010/check (first 100k/mo); pay once per check across standards |
| 3 | **Macie (sensitive data discovery)** | `data_classification` ∋ pii/phi/cardholder | `aws_macie2_account` + `aws_macie2_classification_job` on data buckets | bucket monitoring + GB inspected — usage-driven, see cache |
| 4 | **Inspector (vuln management)** | `pci` or `fedramp`, or any regime with EC2/ECR/Lambda present | `aws_inspector2_enabler` for `["EC2","ECR","LAMBDA"]` present in the design | per-resource, usage-driven — see cache |
| 5 | **GuardDuty protection plans** | any regime | `aws_guardduty_detector_feature` by workload: `S3_DATA_EVENTS` (S3), `RDS_LOGIN_EVENTS` (RDS/Aurora), `EKS_AUDIT_LOGS`+`RUNTIME_MONITORING` (EKS), `LAMBDA_NETWORK_LOGS` (Lambda). Extended Threat Detection is on by default, **no extra cost** | per-plan usage (per 1M events / per vCPU-hr / per GB) — see cache |
| 6 | **KMS customer-managed keys** | `key_management` = `cmk` | `aws_kms_key` (+ alias, rotation, least-privilege policy); set `kms_key_id` on RDS/EBS/S3/Secrets Manager. See the skill's key-migration design rubric | $1.00/key-mo + $0.03/10k req — in cache |
| 7 | **CloudHSM / external key store** | `key_management` = `hsm` | `aws_cloudhsm_v2_cluster` + KMS custom key store — **flag cost prominently** | ~$1.60/HSM-hr (~$1,150/mo/HSM, ≥2 for HA) — see cache |
| 8 | **Immutable backup** | `audit_log_retention_years` ≥ 3, or `hipaa`/`fedramp` | `aws_backup_vault` + `aws_backup_vault_lock_configuration` (compliance mode); **logically air-gapped vault** (`aws_backup_logically_air_gapped_vault`) for ransomware isolation | AWS Backup storage/GB-mo + restore — see cache |
| 9 | **Log immutability** | `audit_log_retention_years` ≥ 1 and `pci`/`hipaa`/`fedramp` | S3 Object Lock (compliance mode) on the CloudTrail/Config log buckets `baseline.tf` emits | negligible (S3 storage only) |
| 10 | **VPC endpoints / PrivateLink** | `network_isolation` ∈ {`private_preferred`,`no_public`} | `aws_vpc_endpoint` (interface) for Secrets Manager, KMS, ECR, CloudWatch Logs, STS (+ gateway endpoints S3/DynamoDB, free); Bedrock endpoints via `ai/ai-security-core.md` | $0.01/AZ-hr + $0.01/GB per interface endpoint — in cache |
| 11 | **Network Firewall (segmentation)** | `network_isolation` = `no_public` **and** (`pci` or `fedramp`) | `aws_networkfirewall_firewall` + policy — **flag cost prominently; often optional for small estates** | $0.395/endpoint-hr (~$284/mo/AZ) + $0.065/GB — see cache |
| 12 | **WAF managed rule groups** | internet-facing ALB/CloudFront **and** (`pci`/`fedramp`) | `aws_wafv2_web_acl` with AWS managed rule groups (Common, KnownBadInputs, SQLi) — WAF base already priced in the skill's Estimate phase | +$1.00/rule-group-mo + WCU — see cache |
| 13 | **Shield Advanced (DDoS)** | explicit user request or `fedramp` with internet-facing resources | `aws_shield_protection` — **flag cost prominently; rarely needed at startup scale** | $3,000/mo per org + data transfer — see cache |

**Dropped on purpose:** **AWS Audit Manager** is **closed to new customers** (verified
2026-12-10) — do **not** recommend it. Its evidence-collection role is covered by the
Config conformance pack (row 1) plus Security Hub CSPM (row 2). State this if a user
asks for Audit Manager.

**AI workloads.** When the design includes a Bedrock/AI workload and a regime is
present, `ai/ai-security-core.md` adds Bedrock Guardrails (PII filters keyed to CQ1),
Bedrock VPC endpoints, invocation logging, and the Security Hub **AI Security Best
Practices** standard. Cross-reference it; do not duplicate its rows here.

---

## Part 3b — Vertical → framework → control matrix (fires when `vertical ≠ general`)

An **orthogonal** layer on top of Part 3. The horizontal regime model (Part 2/Part 3)
decides SOC 2/PCI/HIPAA/FedRAMP/GDPR/CCPA posture; this adds the **industry-specific**
frameworks and controls a vertical implies, keyed off `design_constraints.vertical`
(CQ0). It fires only when `vertical ≠ general`, and it is **additive** — it never
removes or weakens a Part 3 row.

**Emission gate (important).** Part 3b's **EMITTABLE** controls ride on the existing
`compliance.tf`, which the Generate phase emits **only when a real regime (Q2) is
present** (Part 4). CQ0 suggests exactly the regime each vertical usually needs
(fintech → PCI, healthcare → HIPAA, govtech → FedRAMP), so the common path has a
regime and the vertical controls emit. When a vertical is set but Q2 has **no** regime
(a founder who declined the suggestion, or the edtech case where FERPA/COPPA are not
Q2 regimes), no `compliance.tf` is produced, so the vertical's contribution is limited
to: (1) the Part 2b CQ biases (which shape the baseline and any AI guardrails), (2) the
**HUMAN-REQUIRED** items flagged in the report/runbook, and (3) the report's vertical
framework mapping. The tool never manufactures a regime the user did not confirm.

Each control is one of two kinds, and the split is load-bearing — be explicit in the
report/runbook which is which (Part 6 / Part 7):

- **EMITTABLE** — a concrete Terraform resource/attribute `compliance.tf` emits (or a
  Region/provider setting), priced in the `compliance_posture` group where it costs.
- **HUMAN-REQUIRED** — an obligation the tool **cannot** satisfy: a process, an
  attestation, an app-layer workflow, or a personnel/identity decision. The tool
  **flags** it and says plainly it is the customer's to do; it emits nothing for it.

### Fintech

- **Frameworks:** SEC 17a-4, FINRA 4511, SOX, GLBA, DORA.
- **EMITTABLE:**
  - **WORM records retention** — S3 Object Lock **COMPLIANCE**-mode on the
    records/transaction-log buckets (the **WORM retention preset** below). The lock
    window is `max(audit_log_retention_years, 6)` — `audit_log_retention_years` is CQ3
    with `regime_default` already resolved to a number, and `6` is the SEC 17a-4 /
    FINRA 4511 records floor that applies **even when the user picked a shorter CQ3** for
    general audit logs. This is a hard regulatory floor on the *records* buckets, distinct
    from Part 2b's skipped-only bias of CQ3 to 6 (which only sets the *audit-log*
    default). Serves SEC 17a-4 / FINRA 4511.
  - **CloudTrail data events** on those buckets — a **separate, data-events-only**
    `aws_cloudtrail` (`include_management_events = false`) in `compliance.tf` with S3
    data-event selectors scoped to the records buckets, so object-level access is audited.
    Do **not** add selectors to the baseline trail (management-events only): a resource is
    declared once, and a selector referencing the records bucket would break
    `terraform validate` once a user deletes `compliance.tf`. Priced row: CloudTrail
    data events (Part 5 / cache).
  - **Immutable backup** — AWS Backup Vault Lock (compliance mode), already Part 3
    row 8; the fintech 6-yr retention raises its lock window.
  - **DORA resiliency note** — record a multi-AZ expectation for the data tier in the
    report (DORA ICT operational resilience); it shapes the availability posture, it
    does not emit a new resource.
- **HUMAN-REQUIRED (the tool cannot do these):** SOX IT general-control **owners** and
  **segregation-of-duties** review; the DORA **ICT third-party register**. IAM can
  scope *what* a principal may do; it cannot assign a human control owner or certify
  duty separation.

### Healthcare / life sciences

- **Frameworks:** HITRUST CSF, 42 CFR Part 2, FDA 21 CFR Part 11.
- **EMITTABLE:**
  - **21 CFR Part 11 audit trail** — CloudTrail **data events** + **immutable S3**
    (the WORM retention preset) on the records/audit buckets, so every electronic
    record change is logged and the record store is tamper-evident.
  - **Stricter Macie scope** — target the Part 3 row 3 Macie classification job at the
    **42 CFR Part 2 (SUD)** data buckets specifically, so substance-use-disorder
    records get discovery coverage.
  - **CMK bias** — via CQ2 (Part 2b biases a skipped CQ2 to `cmk` for `healthcare`),
    which drives Part 3 row 6.
- **HUMAN-REQUIRED (the tool cannot do these):** a **HITRUST assessor** engagement; the
  21 CFR Part 11 **e-signature** workflow (app-layer — electronic signatures are an
  application concern, not infrastructure); the signed **AWS BAA** (already in the
  HIPAA caveat, Part 7).

### Government / public sector / defense (govtech)

- **Frameworks:** CJIS, ITAR / EAR, StateRAMP, DoD Impact Levels (IL).
- **EMITTABLE:**
  - **GovCloud Region pin** — already owned by Q1 + `clarify-compliance.md` for
    `fedramp`; this layer only restates it in the report (it does not re-decide
    Region).
  - **FIPS 140-2/3 endpoints** — set `use_fips_endpoint = true` on the AWS provider so
    service calls use FIPS-validated endpoints, **only when the target Region offers FIPS
    endpoints** (US / Canada / GovCloud Regions only — see Part 4 item 6 for the canonical
    Region gate and the non-FIPS-Region warning behaviour a skill applies wherever it emits
    this control).
  - **VPC-only data plane** — via CQ4 (Part 2b biases a skipped CQ4 to `no_public` for
    `govtech`), which drives Part 3 rows 10 (VPC endpoints) and 11 (Network Firewall).
- **HUMAN-REQUIRED (the tool cannot do these — state this explicitly):** ITAR / CJIS
  **nationality-gated / screened-personnel** access. IAM scopes **WHAT** a principal
  may do; it has **no notion of WHO is a U.S. person** or who passed a background
  screen — that gate lives in your identity provider and HR process, not in Terraform.
  Also the **authorizing official** (ATO) decision.

### Education / children's services (edtech)

- **Frameworks:** FERPA, COPPA.
- **EMITTABLE:**
  - **Minors' PII guardrail** — Part 2b adds `"pii"` to `data_classification` for
    `edtech`. This is **report/runbook guidance**, not an automatic emission: the AI
    handoff (`bma-handoff.py`) carries only `target_region` and `compliance`, so neither
    the vertical nor a CQ1 `data_classification` answer reaches the Bedrock guardrail.
    The Bedrock Guardrails **sensitive-information (PII) block** in
    `ai/ai-security-core.md` **row 2** fires on its own only when a **real compliance
    regime** is present to drive it. For pure-edtech (no Q2 regime, the common case), the
    report must flag enabling that PII block over minors' data as a **manual step** — do
    **not** claim it is applied automatically, and do **not** modify `ai-security-core.md`.
  - **Data-minimization retention preset** — a short S3 lifecycle `expiration` on the
    minors'-data buckets (collect-and-keep-least). An `expiration` rule **permanently
    deletes objects**, so — unlike the WORM preset, which is emitted LIVE — it is emitted
    **commented-out** in `compliance.tf` (the CloudHSM / Network Firewall treatment) with
    a loud data-loss caution and a `MIGRATION_GUIDE.md` confirm step, and its
    expiration-days variable carries **no default**. The founder opts in only after
    confirming the window with their compliance/legal owner. When no regime is present,
    surface it as a report recommendation only — never auto-emit a destructive lifecycle.
- **HUMAN-REQUIRED (the tool cannot do these):** the COPPA **verifiable parental
  consent** workflow (app-layer); the FERPA **directory-information** disclosure
  policy. Consent and disclosure policy are product/legal decisions, not infrastructure.

### WORM retention preset (SEC 17a-4 / 21 CFR Part 11)

Fintech records retention and the healthcare 21 CFR Part 11 audit trail both need
**immutable, time-bounded** retention. This one named preset serves both. Apply it to
the **records / transaction / audit** buckets (NOT the CloudTrail/Config *log* buckets —
those are Part 3 row 9). Emit it **LIVE** (not commented-out, unlike CloudHSM/Network
Firewall/Shield), with the **same loud irreversibility caution** the Backup Vault Lock
carries:

```hcl
# defense-in-depth — SEC 17a-4 / FINRA 4511 (fintech) or 21 CFR Part 11 (healthcare)
# WORM records retention. Cost: S3 storage only (no premium for Object Lock).
# ⚠ IRREVERSIBLE: a COMPLIANCE-mode retention lock CANNOT be shortened or removed by
#   anyone — including the AWS account root — until each object's retain-until date.
#   `object_lock_enabled` must be set when the bucket is CREATED; it cannot be turned
#   on later. Confirm the retention value with your compliance owner BEFORE apply
#   (MIGRATION_GUIDE.md gate).
resource "aws_s3_bucket" "records" {
  bucket              = var.records_bucket_name
  object_lock_enabled = true
}

resource "aws_s3_bucket_object_lock_configuration" "records" {
  bucket = aws_s3_bucket.records.id
  rule {
    default_retention {
      mode  = "COMPLIANCE"
      years = var.records_retention_years # fintech: max(resolved CQ3, 6); healthcare: resolved CQ3
    }
  }
}

# Declare these in variables.tf (the emitter's variables.tf step) — the WORM block above
# references both, so `terraform validate` fails without them. records_retention_years
# carries NO default: an irreversible lock must be set explicitly, like the contact
# emails. Write the PER-VERTICAL floor into terraform.tfvars.example as the recommended
# value (not as a Terraform default): fintech = max(resolved CQ3, 6) — the SEC 17a-4 /
# FINRA 4511 minimum; healthcare = the resolved CQ3 (21 CFR Part 11 sets no fixed floor).
# The validation below only guards a positive integer, so the shared preset stays correct
# for every vertical; the per-vertical floor is enforced in the computed value above.
variable "records_bucket_name" {
  description = "WORM records/transaction/audit bucket name (SEC 17a-4 / 21 CFR Part 11)"
  type        = string
  validation {
    condition     = !strcontains(var.records_bucket_name, "TODO") && length(var.records_bucket_name) > 0
    error_message = "Set records_bucket_name in terraform.tfvars (see MIGRATION_GUIDE.md fill-in checklist)."
  }
}

variable "records_retention_years" {
  description = "WORM retention (years) — per-vertical floor (fintech max(CQ3,6), healthcare resolved CQ3), written into terraform.tfvars.example. No default: COMPLIANCE-mode Object Lock is IRREVERSIBLE; set explicitly after the MIGRATION_GUIDE.md confirm-before-lock gate."
  type        = number
  validation {
    condition     = var.records_retention_years >= 1
    error_message = "records_retention_years must be a positive whole number of years. Use the per-vertical floor written into terraform.tfvars.example (fintech: max(CQ3, 6) — the SEC 17a-4 / FINRA 4511 minimum of 6 years; healthcare: the resolved CQ3) and confirm it with your compliance owner first; a COMPLIANCE-mode lock cannot be shortened."
  }
}
```

`years` comes from CQ3 / the Part 2b vertical default; never hard-code it into the
resource. The validation guards only `>= 1` (a positive integer) so the shared preset is
correct for every vertical that uses it — **fintech's 6-year SEC 17a-4 floor and
healthcare's resolved CQ3 are applied when Step 1.6 computes the
`terraform.tfvars.example` value**, not by this condition; a hard `>= 6` here would reject
a valid healthcare run whose CQ3 is 1 or 3. `records_retention_years` is declared with
**no Terraform default** (the computed floor goes into `terraform.tfvars.example`, not the
variable block) so an irreversible lock is never applied implicitly. A COMPLIANCE lock
differs from Backup Vault Lock's **grace period** — there is no governance-mode escape, so
the runbook gate (Part 6) requires confirming `records_retention_years` before the first
`apply`.

---

## Part 4 — Terraform emission

The consuming skill's Generate phase emits a **`compliance.tf`**
(sibling to `baseline.tf`), wrapped in
`########## Compliance Posture ##########` / `########## End Compliance Posture ##########`
dividers, only when Part 1's firing rule holds. Rules:

1. Read the normalized `compliance` array (Step 1.5 item 0) and the four CQ answers
   from `preferences.json`. Emit one capability per Part 3 row whose trigger holds.
2. **Do not duplicate `baseline.tf`.** The management-events CloudTrail, the Config recorder,
   GuardDuty detector, and the FSBP/PCI Security Hub subscription stay there — the one new trail is
   the Part 3b data-events-only trail item 6 emits in `compliance.tf`. `compliance.tf`
   adds the conformance pack, the extra standards (CIS/NIST), Macie, Inspector, the
   GuardDuty feature toggles, CMK/HSM, Backup Vault Lock, VPC endpoints, Network
   Firewall, WAF managed rules, and Shield — each only when triggered.
3. Every resource carries an inline **cost-disclosure comment** (the same convention
   `baseline.tf` uses) stating the pricing dimension and a typical monthly band, and
   the literal token `defense-in-depth` on each control.
4. High-cost controls (CloudHSM, Network Firewall, Shield Advanced) are emitted
   **commented-out by default** with a `# UNCOMMENT TO ENABLE — <cost>` header, so a
   startup never silently provisions a $284–3,000/mo resource. The report and runbook
   explain when to enable them.
5. `compliance.tf` is deletable like `baseline.tf`: a user who wants to skip the
   posture can delete the file before `terraform apply`.
6. **Vertical controls (Part 3b), when `vertical ≠ general`.** Emit each triggered Part 3b
   **EMITTABLE** control additively into `compliance.tf` — except **FIPS endpoints**, which set
   `use_fips_endpoint` on the single `main.tf` provider (so deleting `compliance.tf` leaves FIPS on):
   - The **WORM retention preset** on records/transaction/audit buckets (fintech,
     healthcare) — emit it **LIVE** (not commented-out), with the irreversibility
     caution shown in Part 3b; `years` = `max(CQ3, 6)` for fintech (the SEC 17a-4 records
     floor), the resolved CQ3 for healthcare — never hard-coded.
   - **CloudTrail data events** on those buckets (fintech, healthcare) — emit a
     **separate, data-events-only** `aws_cloudtrail` in `compliance.tf`
     (`include_management_events = false`, with S3 data-event selectors scoped to the
     records/transaction/audit buckets) and its **own dedicated log bucket** in
     `compliance.tf`, whose `aws_s3_bucket_policy` scopes `aws:SourceArn` to a **literal**
     trail ARN built from the fixed trail name (never `aws_cloudtrail.<name>.arn`, which
     cycles) and which the trail takes a `depends_on` on. Do **not** add selectors to the
     baseline trail and do **not** point a second trail at the baseline log bucket —
     either makes `compliance.tf` depend on `baseline.tf` and breaks its deletability, and
     a resource may be declared once.
   - **FIPS endpoints** (govtech) — `use_fips_endpoint = true` on the **single** `aws`
     provider in `main.tf` (never a second `provider "aws"` block — a duplicate provider
     configuration fails `terraform validate`), **gated on the target Region having FIPS
     endpoints**. This is the **canonical FIPS Region gate**: it is the single
     authoritative statement of the rule, and a skill that emits the govtech FIPS
     control applies it (`gcp-to-aws` does, via its generate ref). A skill whose
     merged generate path predates this gate — currently `azure-to-aws` and
     `render-to-aws`, which both set `use_fips_endpoint` on govtech+regime alone with
     no Region check — is a known per-skill gap to close against this rule (in a
     follow-up per that skill), not a reason to weaken it. AWS
     publishes FIPS 140-2/3 endpoints only for **US (`us-east-1`, `us-east-2`,
     `us-west-1`, `us-west-2`), Canada (`ca-central-1`, `ca-west-1`) and GovCloud
     (`us-gov-east-1`, `us-gov-west-1`)** Regions. In any other Region,
     `use_fips_endpoint = true` points the provider at a `*-fips` hostname that does not
     exist, so `plan`/`apply` fails even though `validate` passes — so emit **nothing**
     for FIPS there and record the unavailability in the `compliance.tf` header note and
     a `generation-warnings.json` entry (FIPS requested by the govtech vertical but
     unavailable in `<target_region>`; choose a FIPS-enabled Region to use it). FIPS is
     the one Part 3b control that edits `main.tf` rather than `compliance.tf`, so deleting
     `compliance.tf` does **not** turn it off (Part 6 step 7).
   - **Data-minimization lifecycle** (edtech) — a short S3 lifecycle `expiration` on
     minors'-data buckets, emitted **commented-out** (like the high-cost controls in
     item 4) because `expiration` permanently deletes objects: a `# UNCOMMENT TO ENABLE
     — DELETES OBJECTS` header, a `MIGRATION_GUIDE.md` confirm step, and an
     expiration-days variable with no default.
   - Macie scope tightening (healthcare), CMK (healthcare via CQ2), VPC
     endpoints/Network Firewall (govtech via CQ4) reuse their Part 3 rows (3, 6, 10,
     11) — no new resource kind. Carry the `defense-in-depth` token and cost-disclosure
     comment on each, per item 3. **HUMAN-REQUIRED** Part 3b items emit **nothing** —
     they are flagged in the report/runbook only (Part 6/Part 7).
7. **Evidence artifact.** Alongside `compliance.tf`, emit `compliance-evidence.json`
   (+ its CSV view) per **Part 8** — one row per emitted control mapped to the
   framework clause it serves, the CQ/vertical answer that drove it, and the Terraform
   resource address. It is the machine-readable serialization of the Part 6 report
   posture, produced in the same step because that is where the resource addresses are
   known.

---

## Part 5 — Estimate (cost it out — no surprises)

The consuming skill's Estimate phase prices every **triggered, uncommented**
capability from its pricing cache (Part 3's pricing column names the rows) and
adds a **"Compliance & security posture"** cost group to `estimation-*.json`, shown
as its own line in the report so a founder sees exactly what the regime adds. Rules:

- Usage-driven controls (Macie, Inspector, GuardDuty plans) use a
  **stated assumption** in `usage_assumptions[]` (data volume, event counts) exactly
  like the existing NAT-gateway assumption — never a hidden number. Bedrock Guardrails are
  **not** a `usage_assumptions[]` control — they are priced in the AI estimate's summary; see
  the AI-security posture bullet below.
- **AI-security posture (Bedrock Guardrails + RAG vector store).** When the design has a
  Bedrock/AI workload (per `ai/ai-security-core.md`), price the posture add-ons from the
  **structured** rows in `ai/bedrock-pricing.json` → `service_rates`, not from prose. This
  applies in skills that vendor that file (azure-to-aws, gcp-to-aws); **heroku-to-aws and
  render-to-aws have no Bedrock posture in their estimate and skip this** — render-to-aws defers
  the AI-posture estimate to bedrock-migration-assessment. **Guardrails** are per 1,000 text
  units, per policy type, multiplicative (content filters $0.15, denied topics $0.15, managed PII
  $0.10, contextual grounding $0.10; word filters and regex PII free) — Guardrails are priced in
  the AI estimate (bedrock-migration-assessment owns it; no infra estimate emits a guardrails
  line), so **state the request volume and average text length in that estimate's summary**
  (anchor ≈ $200/mo for ~2M PII-redaction requests one direction), never a hidden number. A
  **Knowledge Base** on the
  default OpenSearch Serverless store adds a **2-OCU minimum ≈ $350.40/mo floor** (730 h,
  `service_rates.knowledge_base_opensearch_serverless`) — a flat line, the biggest RAG surprise
  cost; a 0-minimum (scale-to-zero) collection removes the floor. These Bedrock rows are
  **unmultiplied** by Region (priced at us-east-1 with the mismatch stated), the same convention
  as this posture's infra rows.
- **CloudTrail data events** (Part 3b fintech/healthcare — audit trail on the
  records/transaction buckets) is the one new priced row the vertical layer adds.
  Price it from the cache's **CloudTrail data events** row and state the event count in
  `usage_assumptions[]` (`line: "cloudtrail_data_events"`,
  `metric: "data_events"`, `value: 1000000`, `unit: "events/month"`, `source: "default"`)
  — never a hidden number. The shared default is **1,000,000 events/month
  (≈ $1.00/mo at $0.10/100K)**, the low end of the typical band, so two runs on the same
  estate price this line identically; use a measured or user-stated count (with `source`
  set accordingly) when one exists. All other vertical controls reuse free or existing
  rows (WORM = S3 storage only; FIPS endpoints, CMK, Macie-scope, VPC endpoints =
  already priced).
- Commented-out high-cost controls (CloudHSM, Network Firewall, Shield) are **not**
  in the monthly total; list them in a separate **"Available, not enabled"** note
  with their cost, so the founder can opt in with eyes open.
- Worked bands (us-east-1, small estate, steady state) to sanity-check against:

  | Regime | Typical always-on posture add (excl. opt-in high-cost) |
  | ------ | ------------------------------------------------------- |
  | `soc2` | ~$10–40/mo (Config pack + CIS checks + GuardDuty plans) |
  | `pci`  | ~$25–80/mo (+ PCI standard, Macie on cardholder buckets, Inspector, WAF rules) + Network Firewall $284+/mo/AZ **only if enabled** |
  | `hipaa`| ~$30–90/mo (+ HIPAA Config pack, Macie on PHI, CMK, 6-yr retention + Backup Vault Lock) |
  | `fedramp` | ~$40–120/mo baseline **+ CloudHSM ~$2,300/mo (2 HSMs) and Network Firewall if enabled** — flag that FedRAMP realistically needs specialist engagement |
  | `gdpr` | ~$40–130/mo (Part 2 defaults gdpr to `pii`/`cmk`/`private_preferred`, so this is Macie on PII + GuardDuty protection plans + KMS CMK + VPC interface endpoints + EU-region pinning — no Config conformance pack: Part 3 row 1 fires only for `soc2`/`pci`/`hipaa`/`fedramp`) |
  | `ccpa` | ~$5–20/mo (retention + logging; no mandated extra services) |

When `vertical ≠ general`, the vertical layer adds little to the monthly total on top
of the regime band above: the **WORM retention preset** is S3 storage only, FIPS
endpoints / CMK / VPC endpoints are already counted, and the only genuinely new meter
is **CloudTrail data events** (fintech/healthcare), typically a few dollars a month at
startup object-access volumes — stated in `usage_assumptions[]`.

These are **estimates, labeled "Est."** like every other figure, with the standard
±5–10% infra band.

---

## Part 6 — Report section + runbook steps

**Report** — add a **"Compliance & Security Posture"** section to the migration
report (and decision report) that states, per selected regime:

- The controls enabled (one line each, mapped to the regime requirement they serve).
- The CQ1–CQ4 answers and what each drove.
- The **"available, not enabled"** high-cost controls and when to turn them on.
- A prominent **non-certification caveat** (see Part 7).
- The CQ5 attestation hand-off line when provided.
- When an AI workload is present, the **data-retention posture** from CQ6 (the
  chosen `data_retention_mode` and each target's ZDR eligibility), per
  `ai/ai-security-core.md` § Data-retention posture (ZDR) — including the caveat
  when the mode was left `unknown`. The report's AI security posture appendix renders it
  (regardless of whether a compliance regime is set); the Design Step 8 summary and the
  Generate README carry the full detail.

**Vertical sub-section (only when `vertical ≠ general`).** Append a **"Vertical: `<vertical>`"**
block. The vertical's **framework mapping** and **HUMAN-REQUIRED** items are advisory prose
and render whether or not a regime is present; the **EMITTABLE** rows and the evidence
pointer render only when `compliance.tf` was generated (Part 4). It lists, for the vertical's
frameworks (Part 3b):

- Each **EMITTABLE** control mapped to the framework clause it serves and the CQ0/CQ
  answer that drove it (e.g. "WORM records retention → SEC 17a-4 → CQ3 = 6 yr") — **only
  when `compliance.tf` was generated**. When no regime is present (no `compliance.tf` — the
  common edtech case, since CQ0 suggests no Q2 regime), say plainly that **no Terraform
  compliance posture was emitted because no regime was confirmed** and show the frameworks
  and the data-minimization recommendation as guidance only.
- Each **HUMAN-REQUIRED** item under a clear **"The tool cannot do these — your team
  must"** heading (SOX control owners; HITRUST assessor; 21 CFR Part 11 e-signatures;
  ITAR/CJIS screened-personnel access; COPPA parental consent; FERPA directory-info
  policy — whichever the vertical implies), stated plainly as the customer's, not the
  skill's, **in both cases**. For govtech, state explicitly that **IAM scopes what a
  principal may do, not who is a U.S. person or screened** — that gate is the customer's
  IdP/HR process.
- A one-line pointer to the machine-readable **`compliance-evidence.json`** (Part 8) an
  auditor can consume — only when `compliance.tf` was generated (no regime ⇒ no evidence
  file, since there are no emitted controls to attest).

**Runbook** — add ordered steps to `MIGRATION_GUIDE.md`:

1. Apply `baseline.tf` then `compliance.tf` (order matters — the conformance pack
   needs the Config recorder from `baseline.tf`).
2. Confirm Security Hub CSPM standards show `READY` (not `INCOMPLETE` — requires the
   Config recorder active).
3. Run the first Macie classification job on the data buckets; review findings.
4. Validate CMK key policies and that data stores reference the CMK (not the default
   AWS-managed key).
5. Confirm Backup Vault Lock is in **compliance mode** and the retention matches CQ3.
6. **WORM gate (only when the WORM retention preset is emitted — fintech/healthcare).**
   **Before the first `apply`**, confirm `records_retention_years` with your compliance
   owner. A COMPLIANCE-mode Object Lock is **irreversible**: once applied, the retention
   cannot be shortened or removed by anyone — including the account root — until each
   object's retain-until date, and `object_lock_enabled` cannot be turned on after the
   bucket exists. Apply the WORM resources only after this confirmation.
7. **FIPS endpoints (only when emitted — govtech).** `use_fips_endpoint = true` is set on
   the single `provider "aws"` block in `main.tf`, not in `compliance.tf`. It is emitted
   only when the target Region offers FIPS endpoints (US / Canada / GovCloud — Part 4
   item 6); in any other Region nothing is emitted and a `generation-warnings.json` entry
   records that FIPS was requested by the govtech vertical but is unavailable there.
   Deleting `compliance.tf` does **not** turn FIPS off — the provider edit lives in
   `main.tf`; to disable it, remove that line from `main.tf` and re-run `terraform apply`.
8. **Data-minimization expiration (only when emitted — edtech).** The S3 lifecycle
   `expiration` on minors'-data buckets ships **commented-out** because it **deletes
   objects**. Before uncommenting, confirm the retention window and exactly which buckets
   hold minors' data with your compliance/legal owner, then set the expiration-days
   variable; while it stays commented, nothing is scheduled for deletion.
9. **Engage the humans the tool cannot replace**: a PCI QSA (`pci`), a HIPAA auditor
   with a signed AWS BAA (`hipaa`), or your authorizing official and AWS account
   team (`fedramp`), plus the vertical's HUMAN-REQUIRED items above. State plainly which
   activities are theirs, not the skill's.

---

## Part 7 — Caveats (always emit)

- **Not certification.** Config conformance packs and Security Hub standards are
  *sample mappings* and automated checks — they do **not** certify compliance. AWS
  says so on every conformance-pack template; repeat it. The customer is responsible
  for their own assessment.
- **Humans required.** HIPAA needs a signed AWS BAA and a qualified auditor; PCI
  needs a QSA; FedRAMP needs an authorizing official and is realistically a
  specialist engagement, not a self-serve migration.
- **Vertical human-required work the tool cannot do (`vertical ≠ general`).** The tool
  emits infrastructure; it cannot perform a vertical's process, attestation, or
  identity obligations, and must say so:
  - **fintech** — SOX IT general-control owners and segregation-of-duties review; the
    DORA ICT third-party register.
  - **healthcare** — a HITRUST assessor; the FDA 21 CFR Part 11 e-signature workflow
    (app-layer); the signed AWS BAA.
  - **govtech** — ITAR/CJIS nationality-gated / screened-personnel access. **IAM
    scopes WHAT a principal may do; it has no notion of WHO is a U.S. person or who
    passed a background screen** — that gate is the customer's identity provider and HR
    process, never Terraform. Plus the authorizing official (ATO).
  - **edtech** — the COPPA verifiable parental-consent workflow (app-layer); the FERPA
    directory-information disclosure policy.
- **`["unknown"]` compliance adds nothing.** Only an explicit regime fires this file,
  and only `vertical ≠ general` fires Part 2b/Part 3b.
- **Regions are owned by Q1 + `clarify-compliance.md`**, not this file.

---

## Part 8 — Evidence / attestation artifact

During Generate, emit a machine-readable **`compliance-evidence.json`** (plus a flat
**CSV** view, `compliance-evidence.csv`) alongside `compliance.tf`. It is the
**serialization of the Part 6 report posture** — not new logic — and the deliverable an
auditor consumes (it fills the gap left by AWS Audit Manager being closed to new
customers; see Part 3 "Dropped on purpose"). Emit it in the same step that writes
`compliance.tf`, because that is where each control's Terraform resource address is
known. Emit it whenever `compliance.tf` is emitted (a real regime is present); include
vertical (Part 3b) rows when `vertical ≠ general`.

**`controls[]` holds the EMITTABLE controls** — each `emitted: true` with a
`terraform_resource` — plus, as the one exception, any control the tool **would** emit
but **suppressed for an environmental reason it cannot change** (today: the govtech FIPS
control in a non-FIPS Region, Part 4 item 6), carried as an `emitted: false` row with
`terraform_resource: null` and a `reason`. HUMAN-REQUIRED items are listed separately in
`human_required[]`, flagged as not-emitted. Shape:

```json
{
  "schema": "compliance-evidence/v1",
  "generated_for": { "compliance": ["pci"], "vertical": "fintech" },
  "controls": [
    {
      "control": "WORM records retention",
      "layer": "vertical",
      "framework_clause": "SEC 17a-4 / FINRA 4511 (records retention)",
      "driven_by": "CQ3 audit_log_retention_years = 6 (vertical:fintech default)",
      "terraform_resource": "aws_s3_bucket_object_lock_configuration.records",
      "emitted": true,
      "reason": null
    },
    {
      "control": "FIPS endpoints",
      "layer": "vertical",
      "framework_clause": "FIPS 140-2/3 endpoints (govtech)",
      "driven_by": "CQ0 vertical = govtech",
      "terraform_resource": null,
      "emitted": false,
      "reason": "target Region eu-west-1 has no FIPS endpoints (US/Canada/GovCloud only)"
    }
  ],
  "human_required": [
    { "item": "SOX IT general-control owners + segregation-of-duties review",
      "framework_clause": "SOX ITGC", "owner": "customer", "emitted": false }
  ]
}
```

Rules:

- `layer` is `"regime"` (a Part 3 row) or `"vertical"` (a Part 3b row).
- `framework_clause` names the regime/framework requirement the control serves;
  `driven_by` names the Q2/CQ0/CQ1–CQ4 answer (and whether it was user-given or a
  default) that triggered it; `terraform_resource` is the resource **address** in
  `compliance.tf` (or `baseline.tf` for a control that lives there; the vertical
  data-events trail is its own `aws_cloudtrail` in `compliance.tf`, not the baseline trail).
- `reason` is `null` on an emitted row and a one-sentence explanation on an
  `emitted: false` environmental-skip row (naming the condition, e.g. the non-FIPS Region).
- An **environmental-skip** `controls[]` row (`emitted: false`) carries
  `terraform_resource: null` and a non-null `reason`; it is for a control the tool would
  have emitted but the target environment forbids — distinct from `human_required[]`, which
  is work the tool structurally cannot do regardless of environment. It mirrors the matching
  `generation-warnings.json` entry.
- `human_required[]` carries the Part 3b/Part 7 items the tool cannot emit, each with
  `emitted: false` and `owner: "customer"`, so the auditor sees the boundary.
- The CSV view is the same rows flattened to
  `layer,control,framework_clause,driven_by,terraform_resource,emitted,reason`
  (`reason` empty on emitted rows).
- Every `emitted: true` control's `terraform_resource` must resolve to a resource the
  generated Terraform actually contains — the artifact never claims a control that was
  not emitted; every `emitted: false` `controls[]` row has `terraform_resource: null`.

## What a consuming skill supplies

1. **Firing** — present **CQ0** (vertical) before Q2 from the Clarify assembler
   (`clarify-compliance.md`), and call Part 1 when Q2 has a real regime; write
   `design_constraints.vertical` and the four CQ answers to `preferences.json` per the
   skill's preferences schema. When `vertical ≠ general`, apply Part 2b to any skipped
   CQ.
2. **Design** — carry the CQ answers **and `vertical`** into the design artifact so
   Generate can read them (no new mapping logic; this is posture, not resource mapping).
3. **Generate** — emit `compliance.tf` per Part 4 (including the Part 3b vertical
   controls and the WORM retention preset) and the evidence artifact per Part 8 from
   the skill's infra-generation step, and the report/runbook content per Part 6.
4. **Estimate** — price Part 3 from the skill's pricing cache and add the
   posture cost group per Part 5. The skill's cache must carry the rows Part 3 names
   (Config conformance pack, Macie, Inspector, GuardDuty plans, CloudHSM, Backup,
   VPC endpoint, Network Firewall, Shield) **plus the CloudTrail data-events row**
   Part 3b fintech/healthcare use; copy them from the reference cache block
   in this file's sibling PR if absent.
5. **AI** — when the skill designs or hands off an AI workload, wire
   `ai/ai-security-core.md` alongside this file (edtech's minors'-PII guardrail is its
   row 2 — reference it, do not modify it here).

This contract is identical for `gcp-to-aws`, `azure-to-aws`, `heroku-to-aws`, and
`render-to-aws` — the posture is target-cloud (AWS) logic and does not depend on the
source cloud.

## Sources (verified 2026-12-10)

All under `https://docs.aws.amazon.com/` or `https://aws.amazon.com/`:

- Security Hub CSPM standards reference (FSBP, AI Security Best Practices, CIS, NIST
  SP 800-53 Rev 5, PCI DSS v3.2.1 + v4.0.1) — `securityhub/latest/userguide/standards-reference.html`
- AWS Config conformance packs (NIST 800-53 Rev 5, CIS, PCI, HIPAA, FedRAMP templates;
  pay-per-evaluation) — `config/latest/developerguide/` + `config/pricing/`
- AWS Audit Manager **closed to new customers** — `audit-manager/latest/userguide/`
- GuardDuty protection plans + Extended Threat Detection (free) + AI Protection —
  `guardduty/latest/ug/guardduty-extended-threat-detection.html`, `guardduty/pricing/`
- Amazon Macie pricing (bucket monitoring + GB inspected) — `macie/pricing/`
- AWS Backup logically air-gapped vault + Vault Lock compliance mode —
  `aws-backup/latest/devguide/logicallyairgappedvault.html`
- Network Firewall pricing ($0.395/endpoint-hr + $0.065/GB) — `network-firewall/pricing/`
- Shield Advanced ($3,000/mo per org + usage) — `waf/latest/developerguide/ddos-advanced-summary-deciding.html`
- S3 Object Lock (WORM) COMPLIANCE vs GOVERNANCE mode; no per-object premium, S3 storage
  only — `AmazonS3/latest/userguide/object-lock.html`, `AmazonS3/latest/userguide/object-lock-overview.html`
- CloudTrail data events pricing ($0.10 per 100K) + S3 data-event selectors —
  `awscloudtrail/latest/userguide/logging-data-events-with-cloudtrail.html`, `cloudtrail/pricing/`
- AWS FIPS 140-2/3 endpoints (`use_fips_endpoint`) — `general/latest/gr/aws_fips.html`

**Vertical frameworks (Part 3b) — authoritative references, verified 2026-12-10.** The
skill emits infrastructure toward these; it does not certify them.

- SEC Rule 17a-4(f) electronic records (WORM) — `sec.gov` 17 CFR 240.17a-4; FINRA Rule
  4511 (books-and-records retention).
- SOX IT general controls; GLBA Safeguards Rule (16 CFR Part 314); EU DORA (Regulation
  (EU) 2022/2554) ICT risk + third-party register.
- HITRUST CSF; 42 CFR Part 2 (confidentiality of SUD records); FDA 21 CFR Part 11
  (electronic records / electronic signatures).
- CJIS Security Policy; ITAR (22 CFR 120–130) / EAR (15 CFR 730–774); StateRAMP; DoD
  Cloud Computing SRG Impact Levels. AWS GovCloud (US) — `aws.amazon.com/govcloud-us/`.
- FERPA (20 U.S.C. § 1232g); COPPA (16 CFR Part 312, verifiable parental consent).
