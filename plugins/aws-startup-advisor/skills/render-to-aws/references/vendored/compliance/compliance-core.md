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
duplicate the baseline. Do not re-emit CloudTrail, GuardDuty (detector), Config
recorder, or the FSBP/PCI Security Hub subscription here — those stay in
`baseline.tf`.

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

## Part 4 — Terraform emission

The consuming skill's Generate phase emits a **`compliance.tf`**
(sibling to `baseline.tf`), wrapped in
`########## Compliance Posture ##########` / `########## End Compliance Posture ##########`
dividers, only when Part 1's firing rule holds. Rules:

1. Read the normalized `compliance` array (Step 1.5 item 0) and the four CQ answers
   from `preferences.json`. Emit one capability per Part 3 row whose trigger holds.
2. **Do not duplicate `baseline.tf`.** CloudTrail, the Config recorder, GuardDuty
   detector, and the FSBP/PCI Security Hub subscription stay there. `compliance.tf`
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

---

## Part 5 — Estimate (cost it out — no surprises)

The consuming skill's Estimate phase prices every **triggered, uncommented**
capability from its pricing cache (Part 3's pricing column names the rows) and
adds a **"Compliance & security posture"** cost group to `estimation-*.json`, shown
as its own line in the report so a founder sees exactly what the regime adds. Rules:

- Usage-driven controls (Macie, Inspector, GuardDuty plans, Guardrails) use a
  **stated assumption** in `usage_assumptions[]` (data volume, event counts) exactly
  like the existing NAT-gateway assumption — never a hidden number.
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

**Runbook** — add ordered steps to `MIGRATION_GUIDE.md`:

1. Apply `baseline.tf` then `compliance.tf` (order matters — the conformance pack
   needs the Config recorder from `baseline.tf`).
2. Confirm Security Hub CSPM standards show `READY` (not `INCOMPLETE` — requires the
   Config recorder active).
3. Run the first Macie classification job on the data buckets; review findings.
4. Validate CMK key policies and that data stores reference the CMK (not the default
   AWS-managed key).
5. Confirm Backup Vault Lock is in **compliance mode** and the retention matches CQ3.
6. **Engage the humans the tool cannot replace**: a PCI QSA (`pci`), a HIPAA auditor
   with a signed AWS BAA (`hipaa`), or your authorizing official and AWS account
   team (`fedramp`). State plainly which activities are theirs, not the skill's.

---

## Part 7 — Caveats (always emit)

- **Not certification.** Config conformance packs and Security Hub standards are
  *sample mappings* and automated checks — they do **not** certify compliance. AWS
  says so on every conformance-pack template; repeat it. The customer is responsible
  for their own assessment.
- **Humans required.** HIPAA needs a signed AWS BAA and a qualified auditor; PCI
  needs a QSA; FedRAMP needs an authorizing official and is realistically a
  specialist engagement, not a self-serve migration.
- **`["unknown"]` compliance adds nothing.** Only an explicit regime fires this file.
- **Regions are owned by Q1 + `clarify-compliance.md`**, not this file.

## What a consuming skill supplies

1. **Firing** — call Part 1 from the Clarify assembler when Q2 has a real regime;
   write the four CQ answers to `preferences.json` per the skill's
   preferences schema.
2. **Design** — carry the CQ answers into the design artifact so Generate can read
   them (no new mapping logic; this is posture, not resource mapping).
3. **Generate** — emit `compliance.tf` per Part 4 from the skill's
   infra-generation step, and the report/runbook content per Part 6.
4. **Estimate** — price Part 3 from the skill's pricing cache and add the
   posture cost group per Part 5. The skill's cache must carry the rows Part 3 names
   (Config conformance pack, Macie, Inspector, GuardDuty plans, CloudHSM, Backup,
   VPC endpoint, Network Firewall, Shield); copy them from the reference cache block
   in this file's sibling PR if absent.
5. **AI** — when the skill designs or hands off an AI workload, wire
   `ai/ai-security-core.md` alongside this file.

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
