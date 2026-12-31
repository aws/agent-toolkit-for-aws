---
_fragment: governance
_of_phase: clarify
_contributes:
  - preferences.json
---
# Clarify data governance and budget
Run after the vendored compliance and cost-appetite questions. These rows narrow them only when a data store or a budget limit can change a design.

## Vertical / industry sector (CQ0, asked before Q2)

The vendored `references/vendored/compliance/compliance-core.md` is accompanied by **CQ0** ("What industry or sector does this workload primarily serve?"), which the compliance questions ask **before** Q2 (the regime question). Use its answer to **pre-highlight** the matching Q2 regime option(s) — fintech → PCI (if cardholder data) plus a SOX/GLBA note, healthcare → HIPAA, govtech → FedRAMP, edtech → no regime but FERPA/COPPA may apply. The highlight is a prompt, not a decision: CQ0 **never** auto-selects or auto-confirms Q2, which the user still answers explicitly. Record CQ0 as a `questions[]` entry (topic `global`, provenance `user` when asked, `default` when defaulted) and surface its resolved value in `global.vertical` (enum `general`/`fintech`/`healthcare`/`govtech`/`edtech`). CQ0 is essential-when-asked but **defaults to `general`**, and is **never inferred from discovery**. When `global.vertical ≠ general`, compliance-core Part 2b biases any skipped CQ1–CQ4 answer (strongest-wins; a user-given answer always wins) and Part 3b adds the vertical framework → control matrix — WORM records retention, a separate CloudTrail data-events trail, FIPS endpoints, the data-minimization lifecycle — that `generate-artifacts-baseline.md` emits into `compliance.tf` and `estimate-infra.md` prices. `global.vertical: "general"` fires neither Part 2b nor Part 3b and leaves output identical to a run that never answered CQ0.

| `question_id` | Resource | Topic | Ask when | Default and consequence | `decision_changed` | Consumer |
| --- | --- | --- | --- | --- | --- | --- |
| `global.vertical` | none | `global` | always, before Q2 (CQ0) | `general` (never inferred from discovery): pre-highlights a Q2 regime, never auto-confirms it. When `≠ general`, fires compliance-core Part 2b (biases a skipped CQ1–CQ4) and Part 3b (vertical control matrix). | The pre-highlighted Q2 regime, and the Part 3b vertical controls Generate emits / Estimate prices | Generate `compliance.tf` (WORM, CloudTrail data events, FIPS, data-minimization) and the report Vertical-posture block; Estimate CloudTrail-data-events component. |

| `question_id` | Resource | Topic | Ask when | Default and consequence | `decision_changed` | Consumer |
| --- | --- | --- | --- | --- | --- | --- |
| `data.regulated_data` | each PostgreSQL, Key Value, persistent disk | `data` | compliance is anything other than the explicit answer `none` | none. Unresolved until the user says which stores hold regulated or personal data. | Customer-managed KMS key and in-Region-only backups for that store | Design data store configuration; Estimate KMS line; Generate guide Prerequisites. |
| `cost.budget_guardrail` | none | `global` | always, as one line | `no_budget_limit`: the baseline budget is created at the default `max(50, ceil(1.2 * balanced monthly estimate))`; the report recommends no separate alert. A stated number replaces that limit. | The AWS Budgets limit in `baseline.tf` and the report's alert threshold | Estimate explanation (known-cost floor against the limit); Generate baseline budget (`generate-artifacts-baseline.md`); Generate guide Known limitations. |

When compliance is `none`, mark every `data.regulated_data` row `not_applicable` with that fact as evidence.

## Regime depth — compliance follow-up (CQ1–CQ4)

When `global.compliance` contains a deep-posture regime (`soc2`, `pci`, `hipaa` or `fedramp` — `gdpr`/`ccpa` alone take the baseline-retention treatment in `generate-artifacts-baseline.md` and no deep posture, the same gate `compliance.tf` and Estimate use), capture the four-question compliance follow-up (CQ1–CQ4) and the optional attestation per `references/vendored/compliance/compliance-core.md` Part 1, so the posture controls `compliance.tf` provisions are driven by stated answers rather than guessed. Record each as a `questions[]` entry (topic `global`; provenance `user` when asked, `default` when taken from the regime default) and surface its resolved value in `global` for Design, Estimate, and Generate. `schema-render-preferences.json` types `global.audit_log_retention_years` as an integer, so when CQ3's answer 1 ("regime default") is chosen, resolve it immediately to the Part 2 per-regime integer (1 / 3 / 6 years) and write that integer to `global.audit_log_retention_years` — never the literal string `"regime_default"` compliance-core's answer notation shows. A skipped or "not sure" answer takes the regime default from compliance-core Part 2 (strongest across multiple regimes) with `disposition: defaulted`. When `global.compliance` holds none of those four (absent, `none`, `unknown`, or only `gdpr`/`ccpa`), mark each of these rows `not_applicable` with that fact as evidence (emit no controls), exactly as the `data.regulated_data` rows above.

| `question_id` | Resource | Topic | Ask when | Default and consequence | `decision_changed` | Consumer |
| --- | --- | --- | --- | --- | --- | --- |
| `global.data_classification` | none | `global` | a deep-posture regime | compliance-core Part 2 regime default (e.g. `["cardholder"]` for `pci`, `["phi"]` for `hipaa`), refined per store by `data.regulated_data` above. | Whether Macie sensitive-data discovery is provisioned | Generate `compliance.tf` (Macie); Estimate compliance components. |
| `global.key_management` | none | `global` | a deep-posture regime | Part 2 default (`cmk` for most, `hsm` for `fedramp`). | Customer-managed KMS keys vs CloudHSM vs AWS-managed | Generate `kms.tf` (KMS CMK) and `compliance.tf` (CloudHSM); Estimate CMK / HSM components. |
| `global.audit_log_retention_years` | none | `global` | a deep-posture regime | Part 2 default (1 / 3 / 6 years by regime). | Backup Vault Lock retention and S3 Object Lock immutability | Generate `compliance.tf` (Backup Vault Lock, log immutability); Estimate Backup component. |
| `global.network_isolation` | none | `global` | a deep-posture regime | Part 2 default (`private_preferred`, or `no_public` for `pci` / `hipaa` / `fedramp`). | VPC interface endpoints and Network Firewall segmentation | Generate `compliance.tf` (VPC endpoints, Network Firewall); Estimate endpoint / firewall components. |
| `global.compliance_attestation` | none | `global` | a deep-posture regime | Optional free-text; never blocks, report hand-off only. | Report compliance posture hand-off line | Generate report posture section. |

These depth answers plus the regime drive the per-regime service matrix in compliance-core Part 3 (the controls `compliance.tf` emits) and the compliance components Estimate attaches to scenario lines.
