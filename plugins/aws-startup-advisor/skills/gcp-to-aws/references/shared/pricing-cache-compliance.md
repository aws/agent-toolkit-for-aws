# AWS Pricing Cache — Compliance & Security Posture

> Loaded by `estimate-infra.md`'s Compliance-posture row only when `design_constraints.compliance.value` holds a real regime. Split out of `pricing-cache.md` so a non-regulated estimate does not load it; the rates and the freshness contract are unchanged.

**Last updated:** 2026-11-29
**Region:** us-east-1
**Currency:** USD

> **Staleness warning:** If today's date is more than 30 days after the **Last updated** date above, treat these cached rates as potentially stale and schedule a refresh.

---

## Compliance & Security Posture

Additive controls priced by `references/vendored/compliance/compliance-core.md` Part 3
(emitted in `compliance.tf` only when a regime is present). Rates verified via AWS
Pricing pages / Pricing API for us-east-1 on 2026-12-10. **Usage-driven rows carry a
stated `usage_assumptions[]` entry** (data volume / event counts) the same way the NAT
line does — never a hidden number. **High-cost rows (CloudHSM, Network Firewall, Shield
Advanced) are emitted commented-out and excluded from the monthly total** — list them
under "Available, not enabled".

### CloudTrail data events (vertical: fintech / healthcare — audit trail on records buckets)

The Part 3b WORM audit trail (SEC 17a-4 / 21 CFR Part 11) emits a **separate,
data-events-only** `aws_cloudtrail` (`include_management_events = false`) in `compliance.tf`
with S3 **data-event** selectors scoped to the records/transaction/audit buckets, so
object-level access to them is logged (a separate trail keeps `compliance.tf` deletable —
the baseline trail stays management-events only). This is the one new priced row the vertical
layer adds; the WORM Object Lock itself is S3 storage only.

| Metric                | Rate                               | Notes                                                                   |
| --------------------- | ---------------------------------- | ----------------------------------------------------------------------- |
| S3 data events        | $0.10 per 100K events              | First copy of each data event; same $0.10/100K as § CloudTrail Data events |
| Small-startup typical | ~$1–10/mo (default **1,000,000 events/mo ≈ $1.00/mo**) | Usage-driven by object-access volume — state the event count in `usage_assumptions[]` (`line: "cloudtrail_data_events"`, `metric: "data_events"`, `value: 1000000`, `unit: "events/month"`, `source: "default"`). The **1,000,000 events/month** default (≈ $1.00/mo at $0.10/100K) is the shared low-band default (compliance-core.md Part 5), so two runs on the same estate price this line identically; use a measured or user-stated figure (with `source` set accordingly) when one exists |
| Region treatment      | priced at us-east-1 (unmultiplied) | A per-event meter; its regional spread is small, like the other CloudTrail rows — see § Target-Region factors, "Unmultiplied" |

### AWS Config conformance pack

| Metric                      | Rate                      | Notes                                                            |
| --------------------------- | ------------------------- | ---------------------------------------------------------------- |
| Rule evaluation (0–100K/mo) | $0.0010 per evaluation    | A conformance-pack evaluation = one rule evaluating one resource |
| Rule evaluation (100K–500K) | $0.0008 per evaluation    |                                                                  |
| Rule evaluation (500K+)     | $0.0005 per evaluation    |                                                                  |
| Small-startup typical       | ~$5–30/mo                 | One pack (~40–60 rules) over 50–300 resources; plus Config CI cost already in baseline |

### Amazon Macie

| Metric                          | Rate                      | Notes                                                        |
| ------------------------------- | ------------------------- | ------------------------------------------------------------ |
| S3 bucket monitoring            | ~$0.10 per bucket-month   | Up to 10,000 buckets; prorated daily; 30-day free trial      |
| Automated/targeted data inspected | ~$1.00 per GB (tiers down) | Uncompressed bytes analyzed; usage-driven — state assumption |
| Small-startup typical           | ~$5–50/mo                 | Dominated by data volume; confirm via Macie console estimate |

### Amazon Inspector

| Metric                       | Rate                     | Notes                                      |
| ---------------------------- | ------------------------ | ------------------------------------------ |
| EC2 instance scanning        | ~$1.25 per instance-mo   | Averaged; continuous CVE scanning          |
| ECR image scanning           | $0.09 initial + $0.01 rescan | Per image                              |
| Lambda standard / code scan  | ~$0.30 / +$0.60 per fn-mo | 15-day free trial                         |
| Small-startup typical        | ~$5–40/mo                | Usage-driven by resource count             |

### GuardDuty protection plans (base detector priced under Security Baseline)

| Plan                         | Rate                                  | Notes                                            |
| ---------------------------- | ------------------------------------- | ------------------------------------------------ |
| S3 Protection                | per 1M CloudTrail S3 data events      | Volume-discounted                                |
| RDS / Aurora Login Protection | usage-based per protected database    | Monitors login activity                          |
| EKS Protection + Runtime     | per vCPU-hour (runtime agent)         | Container workloads                              |
| Malware Protection           | per GB scanned                        | Triggered scans                                  |
| Lambda Protection            | per 1M invocations' network logs      |                                                  |
| Extended Threat Detection    | $0.00                                 | On by default; no extra charge                   |
| Billing rule                 | charged only when a plan is active    | Plans off = no charge; small posture ~$5–30/mo   |

### KMS CloudHSM (HSM key management — high cost, opt-in)

| Metric          | Rate                | Notes                                                       |
| --------------- | ------------------- | ----------------------------------------------------------- |
| HSM instance    | ~$1.60 per HSM-hour | ~$1,150/mo per HSM; **≥2 for HA → ~$2,300/mo**              |
| Guidance        | commented-out       | Only when `key_management: "hsm"` AND the regime requires sole-tenant HSM; KMS CMK ($1/key-mo) covers FIPS 140-2/3 for most |

### AWS Backup (Vault Lock / logically air-gapped vault)

| Metric                | Rate                      | Notes                                                 |
| --------------------- | ------------------------- | ----------------------------------------------------- |
| Warm backup storage   | ~$0.05 per GB-month       | Varies by resource type; EBS/EFS/RDS snapshots        |
| Restore               | per GB restored           | Event-driven                                          |
| Vault Lock            | $0.00                     | Compliance-mode lock itself is free                   |
| Logically air-gapped vault | storage billed under AWS Backup | AWS-owned key by default; CMK supported         |
| Small-startup typical | ~$5–40/mo                 | Driven by protected data size and retention (CQ3)     |

### VPC interface endpoint (PrivateLink)

| Metric            | Rate                 | Notes                                               |
| ----------------- | -------------------- | --------------------------------------------------- |
| Endpoint per AZ   | $0.01 per AZ-hour    | ~$7.30/mo per AZ per endpoint                        |
| Data processed    | $0.01 per GB         |                                                     |
| Gateway endpoints | $0.00                | S3 and DynamoDB gateway endpoints are free           |
| Typical           | ~$29–44/mo           | 2–3 interface endpoints across 2 AZs + light data    |

### AWS Network Firewall (segmentation — high cost, opt-in)

| Metric           | Rate                   | Notes                                              |
| ---------------- | ---------------------- | -------------------------------------------------- |
| Firewall endpoint | $0.395 per endpoint-hour | **~$284/mo per AZ**; multi-AZ multiplies         |
| Data processed   | $0.065 per GB          |                                                    |
| Guidance         | commented-out          | Only `no_public` + (`pci`/`fedramp`); often skippable when all workloads stay in-VPC |

### WAF managed rule groups (base REGIONAL ACL priced above)

| Metric                   | Rate                  | Notes                                     |
| ------------------------ | --------------------- | ----------------------------------------- |
| Managed rule group       | +$1.00 per group-month | AWS managed rule groups (Common, SQLi, …) |
| WCU                      | included to 1,500 WCU; overage per WCU | Most managed groups fit the base |

### AWS Shield Advanced (DDoS — high cost, opt-in)

| Metric       | Rate                            | Notes                                                     |
| ------------ | ------------------------------- | --------------------------------------------------------- |
| Subscription | **$3,000/mo per org** (1-yr)    | Covers standard WAF on protected resources + L7 auto-mitigation |
| Data transfer | usage-based                    | Per GB out of protected resources                          |
| Guidance     | commented-out                   | Rarely needed at startup scale; explicit user request or `fedramp` internet-facing |
