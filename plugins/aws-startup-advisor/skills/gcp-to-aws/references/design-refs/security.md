# Security Services Design Rubric

**Applies to:** Secret Manager, Cloud KMS (encryption keys), and encryption/identity-adjacent security resources.

## Account-Wide Security Baseline

The plugin always emits `baseline.tf` with account-wide security controls — GuardDuty, CloudTrail (multi-region, log file validation), IMDSv2 enforcement, EBS encryption by default, S3 public access block, Access Analyzer, and budget alerts. For compliance stacks (soc2/pci/hipaa/fedramp), Config and Security Hub are added conditionally. `compliance: ["unknown"]` (not confirmed in Clarify) adds **no** conditional controls — treat it as the baseline-only case; the report carries the unconfirmed-compliance caveat.

**Do not duplicate these controls in `security.tf` or other domain files.** See `references/phases/generate/generate-artifacts-infra.md` Step 1.5 for the full baseline specification.

---

## Deterministic mappings

| GCP Service Type                       | AWS Service     | Notes                                                                                      |
| -------------------------------------- | --------------- | ------------------------------------------------------------------------------------------ |
| `google_secret_manager_secret`         | Secrets Manager | Create one secret metadata resource.                                                       |
| `google_secret_manager_secret_version` | Secrets Manager | Represent current value as a secret version or migration TODO if plaintext is unavailable. |
| `google_kms_crypto_key`                | KMS             | One `aws_kms_key` + `aws_kms_alias`; `enable_key_rotation = true` when the source key rotates. Key material is non-exportable — new CMK + re-encrypt (see Key migration rules). |
| `google_kms_key_ring`                  | — (skip)        | Organizational container; AWS KMS has no key ring. Its crypto keys map individually; log the ring to `warnings`. |

## Secret migration rules

1. Never place cleartext secrets directly in generated Terraform variable defaults.
2. Generate Secrets Manager resources and reference them from compute/database resources via ARN, not plaintext environment values.
3. If source secret values are not available from discovery inputs, generate TODO placeholders with explicit migration steps.
4. Add least-privilege IAM access scoped to specific secret ARNs.

---

## Key migration rules (Cloud KMS → AWS KMS)

`google_kms_crypto_key` → one AWS KMS customer-managed key (CMK) with an alias. Cloud KMS key *material* is not exportable, so you cannot move the key itself — provision a new CMK and re-encrypt the data it protected during cutover (envelope re-encryption).

1. **New key, re-encrypt** — never attempt to import Cloud KMS key material. Generate the CMK in the target Region and re-encrypt the protected data (S3 objects, RDS/EBS volumes, Secrets Manager secrets) under the new key during migration.
2. **Match the key purpose** — `ENCRYPT_DECRYPT` → symmetric CMK (`SYMMETRIC_DEFAULT`); `ASYMMETRIC_SIGN` / `ASYMMETRIC_DECRYPT` → the matching AWS `key_spec` (`RSA_*` / `ECC_*`) with the right `key_usage`.
3. **Rotation** — a source key with a `rotation_period` → `enable_key_rotation = true` (AWS rotates symmetric CMKs annually; note the source cadence may differ and state it in the plan).
4. **Least-privilege key policy** — scope the key policy to the specific IAM roles that use it (the roles mapped from the GCP service accounts that held `cloudkms.cryptoKeyEncrypterDecrypter`), not account-wide; keep key administration separate from key usage.
5. **Protection level** — a source key with `protection_level = "HSM"` maps to KMS (FIPS 140-2/3 validated HSMs) by default; route to a CloudHSM-backed custom key store only when a compliance regime requires sole tenancy of the HSM (see `references/vendored/compliance/compliance-core.md`).
6. **Multi-region** — default to a single-Region CMK. Emit an AWS KMS multi-Region key only when the design replicates the protected data across Regions.

Generated Terraform: `aws_kms_key` (+ `aws_kms_alias`) with `enable_key_rotation`, a least-privilege `policy`, and `deletion_window_in_days` ≥ 7. Reference the key ARN from the resources that use it (RDS `kms_key_id`, S3 SSE-KMS, Secrets Manager `kms_key_id`) rather than the default AWS-managed key when the source used a CMK.

---

## Security Group Patterns

Apply these patterns when generating `vpc.tf`. Start with no access and add only what is needed.

| Component    | Default Inbound                 | Default Outbound   |
| ------------ | ------------------------------- | ------------------ |
| ALB          | 443 from 0.0.0.0/0; 80 redirect | Fargate SG only    |
| Fargate      | ALB SG only (on app port)       | 443 (HTTPS), DB SG |
| EKS nodes    | ALB SG only (on app port)       | 443 (HTTPS), DB SG |
| RDS/Aurora   | Fargate SG only (on DB port)    | None               |
| ElastiCache  | Fargate SG only (on cache port) | None               |
| Lambda (VPC) | None                            | 443, DB SG         |

**Hard rules:**

- Never emit a security group ingress rule with `cidr_blocks = ["0.0.0.0/0"]` for ports 22 (SSH), 3389 (RDP), or 5900 (VNC). Emit a commented-out placeholder pointing to SSM Session Manager instead.
- ALB port 80 must redirect to 443 — never forward HTTP directly.
- All compute (Fargate, EKS nodes, EC2) must be in private subnets. ALB is the only public-facing component.

---

## IaC Security Scanning

After generating Terraform, recommend running a security scanner before `terraform apply`:

| Tool        | Purpose                                      | Command                   |
| ----------- | -------------------------------------------- | ------------------------- |
| **checkov** | Multi-framework IaC scanner (Terraform, etc) | `checkov -d terraform/`   |
| **tfsec**   | Terraform-specific security scanner          | `tfsec terraform/`        |
| **trivy**   | IaC + container image scanning               | `trivy config terraform/` |

Include this recommendation in the generated `terraform/README.md` under a "Before You Apply" section. Do not block artifact generation on scanner availability — recommend it as a post-generation step.

---

## Costing handoff

When `aws_service = "Secrets Manager"` is selected, estimate:

- Per-secret monthly storage cost
- API call cost (per 10K requests)

When `aws_service = "KMS"` is selected, estimate:

- Per-CMK monthly cost ($1.00/key-month; AWS-managed keys are free)
- API request cost ($0.03 per 10K requests; first 20K/month free)

Use `shared/pricing-cache.md` first; use `estimate-infra.md` MCP fallback recipes only if needed.
