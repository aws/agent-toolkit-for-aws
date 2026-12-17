---
_fragment: global
_of_phase: clarify
_contributes:
  - preferences.json (global section, design_constraints section; created here, finalized by the assembler)
---

# Category A — Global/Strategic (Always Fires)

> **Fragment unit.** See `clarify.md` for how it is composed into the phase.
>
> **This fragment asks nothing.** It reads discovery, resolves what it can, assigns a
> disposition per row, and returns rows. `clarify-assemble.md` presents them.

These foundational constraints gate everything downstream — region selection, service
catalog, data residency, credits eligibility, compute platform, availability topology, and
migration strategy.

**Five of these questions are canonical, shared with `azure-to-aws`** — see
`references/vendored/clarify/`. Read the linked file for the question text, options, and
interpretation rule; this fragment supplies only GCP's auto-extraction signal, default, and
disposition escalation. Q3 (GCP spend) and Q3.5 (CUDs) are GCP-specific — no shared file, no
Azure equivalent (Azure's commitment story is Reservations/Savings Plans, framed as a finding
in Estimate rather than a Clarify question — see `estimate-infra.md`).

## Step 1: Extract before proposing

Resolve from discovery first — a DETECTED row costs the user nothing to confirm, and a
question discovery could have answered is a question that should not have been asked.

| Read from discovery                                                                                                | Resolves                                                                              |
| ------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------- |
| GCP regions across all PRIMARY compute/database resources in `gcp-resource-inventory.json`                         | single-region vs multi-region — the input to Q1 / Q1b                                 |
| `billing-profile.json → summary.total_monthly_spend`                                                               | GCP spend band (Q3)                                                                   |
| `billing-profile.json → commitments.has_active_cuds`                                                               | whether Q3.5 fires at all                                                             |
| each `google_sql_database_instance`'s `availability_type` / `config.availability_type`                             | context for the availability question (Q6) — **never the answer**, same rule as Azure |
| Cloud Run `min_instance_count` / `min_instances` (context only, not extracted here — see `clarify-compute.md` Q10) | whether Category C's traffic question can auto-resolve                                |

## Step 2: The rows

### Q1 — Target AWS region + user geography

Canonical question: `references/vendored/clarify/clarify-region.md`.

**Disposition:** DETECTED when the inventory has a **single** GCP region among PRIMARY
compute/database resources — map it with the region table below and record
`chosen_by: "extracted"`. **ESSENTIAL** when multiple regions are present, or when there is
no infrastructure inventory at all (billing-only or AI-only mode reaching this fragment).
**Region mapping:** reduce the resource's location to a bare region name, look it up in
`knowledge/design/gcp-region-map.json`, and use the row's `aws` value. A zone
(`asia-southeast1-b`) is its region plus a trailing `-<letter>`; a zone or region URL
(`.../zones/asia-southeast1-b`) is its last path segment; an upper-case location
(`ASIA-SOUTHEAST1`) is lower-cased; a Spanner regional configuration
(`regional-us-central1`, or `.../instanceConfigs/regional-us-central1`) loses its `regional-`
prefix. App Engine names two Regions differently from the rest of GCP: `us-central` is
`us-central1` and `europe-west` is `europe-west1`. Do not pick the "closest" AWS region by
judgment: `asia-southeast1` is `ap-southeast-1`, and an invented or wrong Region makes every
downstream price wrong.

- A row with `same_country: false` crosses a border. Say so in the row's
  `design_consequence` and point the user at Q2 (compliance) instead of resolving it silently.
- A row whose note says the AWS Region is opt-in: say in `design_consequence` that the account
  must enable it before use.
- A GCP region the file does not list: derive it from geography, prefer the same country, and
  say in `design_consequence` that it was derived rather than looked up. Never invent a Region name.
- Only resources whose classifier `tier` is `compute` or `database` decide Q1
  (`classification-rules.md`: Cloud Run, GKE, Compute Engine, Cloud Functions, App Engine,
  Cloud SQL, Spanner, Firestore, Bigtable, Memorystore for Redis). Storage-tier resources never do:
  a Cloud Storage bucket, a BigQuery dataset or a Filestore instance is PRIMARY but
  `tier: "storage"`, so one in the `US` or `EU` location does not make Q1 ESSENTIAL.
- A `compute` or `database` resource in a multi-region or dual-region location has no row, so
  Q1 is ESSENTIAL. These are Spanner multi-region and dual-region configurations (`nam3`,
  for example) and Firestore multi-region locations (`nam5`, `eur3`, `nam7`). An App Engine app in `us-central` or `europe-west` is one region
  (`us-central1`, `europe-west1`). The default Firestore database and bucket App Engine creates
  for it are in the `nam5`/`eur3` and `US`/`EU` multi-region locations. A `(default)` Firestore
  database in `nam5` beside an App Engine app in `us-central`, or in `eur3` beside one in
  `europe-west`, is that app's own database: it counts as the app's region and does not make Q1
  ESSENTIAL. Any other Firestore database in a multi-region location still does.
- `global.target_region` from the user always wins over the table.

**GCP's auto-extraction shortcut:** unlike Azure (which asks a separate user-geography
question whenever the map alone can't decide a CDN strategy), GCP treats a single detected
GCP region as sufficient to resolve BOTH the region mapping AND `user_geography:
"single-region"` in one extraction — this is a documented shortcut, not a claim that GCP has
independently verified where end users are. State this on the sheet row's source field
(`"terraform:single-region-assumed-single-geography"`) rather than a bare `"extracted"`, so a
reader can tell the assumption apart from a genuine multi-signal confirmation.

**Default when ESSENTIAL and skipped:** answer 1 (single region, the table's AWS region for
the GCP region present in the inventory). With several GCP regions the default is the table's
AWS Region for the **primary** region: the region that holds the most `database`-tier
resources, ties broken by the most `compute`-tier resources (data gravity, which the inventory
shows; where the users are, it does not). When the regions that lead (the primary, or every
region tied for primary) all map to the same AWS Region (`europe-west3` and `europe-west10` are
both `eu-central-1`) that is the answer whichever of them is primary, a tie included. When the
tied regions map to different AWS Regions (there is no primary), when a `compute` or `database`
resource is in a multi-region location (other than an App Engine app's own `(default)` Firestore
database, which counts as the app's region), or when there is no inventory, no table row decides it:
default `target_region` to `us-east-1` (the `SKILL.md` Defaults value) and say so in
`design_consequence`. A default that leaves the source country (a European estate on
`us-east-1`, or a row with `same_country: false`) also says so in `design_consequence` and
points the user at Q2.

### Q2 — Compliance and regulatory requirements — **ESSENTIAL, always**

Canonical question: `references/vendored/clarify/clarify-compliance.md`. No GCP-specific
auto-extraction signal exists (compliance status is never inferable from Terraform), so this
fragment supplies no override to the canonical file's disposition, options, or default. Ask
it exactly as written there — always ESSENTIAL, never skipped, never silently defaulted to
"none."

**Vertical question (CQ0, asked before Q2).** The canonical compliance file also carries
**CQ0** ("What industry or sector does this workload primarily serve?"). The assembler
presents it **before** Q2 and uses its answer to **pre-highlight** the matching Q2 option(s)
— fintech → PCI (if cardholder data) + a SOX/GLBA note, healthcare → HIPAA, govtech →
FedRAMP, edtech → no regime but FERPA/COPPA may apply. The highlight is a hint; it **never**
auto-confirms Q2, which the user still answers explicitly (the firing discipline above is
unchanged). CQ0 is ESSENTIAL-when-asked but defaultable to `vertical: "general"`, and never
inferred from discovery. When `vertical ≠ general`, `compliance-core.md` Part 2b biases any
skipped CQ1–CQ4 answer and Part 3b adds the vertical framework → control matrix (WORM
retention, CloudTrail data events, FIPS endpoints, …) that Generate emits and Estimate prices.

**Compliance follow-up sub-flow (fires only when Q2 selects a real regime).** When
`compliance` resolves to one or more real regimes (not `[]`/`none`/`unknown`), run
`references/vendored/compliance/compliance-core.md` Part 1 — the source-cloud-agnostic follow-up
questions CQ1 (data classification), CQ2 (key management), CQ3 (audit-log retention), CQ4
(network isolation), CQ5 (attestation, optional). The assembler presents them batched after Q2;
they are ESSENTIAL-when-fired but defaultable to that file's Part 2 per-regime defaults. Record
each under `design_constraints` (`data_classification`, `key_management`,
`audit_log_retention_years`, `network_isolation`, `compliance_attestation`) per
`references/shared/schema-preferences.md`. They drive the compliance service matrix (Config
conformance pack, Macie, Inspector, GuardDuty plans, CMK, Backup Vault Lock, VPC endpoints, …)
that Generate emits (`compliance.tf`) and Estimate prices. Skip the sub-flow entirely for
`[]`/`none`/`unknown` — no regime, no extra controls.

### Q3 — Approximately how much are you spending on GCP per month in total? — GCP-specific

**Auto-extract signal:** If `billing-profile.json` exists **with non-empty `services[]`**,
map `summary.total_monthly_spend` to the spend band below and **skip Q3** when unambiguous
(`chosen_by: "extracted"`). A **skip-record** `billing-profile.json` (empty `services[]`,
non-empty `warnings[]` — every billing file was an unrecognized non-GCP export, per
`discover-billing.md`) is NOT usable spend: its `total_monthly_spend` is `0` because nothing
was parsed, not because spend is actually zero. Extracting from it would silently tell the
founder their GCP spend is "<$1K/month" when billing was never read. Treat a skip-record
profile the same as absent billing — ask Q3. If billing is absent, a skip record, or
ambiguous, ask Q3.

| Monthly USD   | `gcp_monthly_spend` |
| ------------- | ------------------- |
| < 1,000       | `"<$1K"`            |
| 1,000–4,999   | `"$1K-$5K"`         |
| 5,000–19,999  | `"$5K-$20K"`        |
| 20,000–99,999 | `"$20K-$100K"`      |
| ≥ 100,000     | `">$100K"`          |

**Rationale:** Total GCP spend is the primary input for ARR estimation, which determines
credits eligibility tier. Also provides a sanity check for cost estimates when billing data is
not uploaded.

> Total GCP spend helps me estimate AWS credits eligibility and provides a cost baseline for
> the migration plan.
>
> 1. < $1,000/month
> 2. $1,000–$5,000/month
> 3. $5,000–$20,000/month
> 4. $20,000–$100,000/month
> 5. $100,000/month
> 6. I don't know

**Billing enrichment (when Q3 is not skipped):** If `billing-profile.json` exists **with
non-empty `services[]`** but extraction was skipped due to ambiguity, show:

> Your billing data shows ~$[total_monthly_spend]/month. Does this match your expectation?

(A skip-record profile has no `total_monthly_spend` worth showing — do not run this
enrichment for one; just ask Q3 per the rule above.)

| Answer                 | Recommendation Impact                                                                              |
| ---------------------- | -------------------------------------------------------------------------------------------------- |
| < $1,000/month         | Entry-tier migration funding programs may apply; cost estimates use conservative ranges            |
| $1,000–$5,000/month    | Migration funding review may apply; cost estimates use mid-range assumptions                       |
| $5,000–$20,000/month   | Migration funding review may apply; reserved pricing options are evaluated in cost recommendations |
| $20,000–$100,000/month | Migration funding and support program review may apply; savings commitment options are evaluated   |
| > $100,000/month       | Enterprise migration program review may apply; dedicated migration support path may be recommended |

Interpret:

```
1 -> gcp_monthly_spend: "<$1K" — entry-tier funding review; conservative cost assumptions
2 -> gcp_monthly_spend: "$1K-$5K" — funding review; mid-range cost assumptions
3 -> gcp_monthly_spend: "$5K-$20K" — funding review; reserved pricing recommendations
4 -> gcp_monthly_spend: "$20K-$100K" — funding/support review; savings commitment analysis
5 -> gcp_monthly_spend: ">$100K" — enterprise program/support review
6 -> gcp_monthly_spend: "unknown" — no confirmed spend band
```

**Default when skipped:** `gcp_monthly_spend: "unknown"`. An explicit "I don't
know" is a user answer, not consent to a monetary estimate: retain
`chosen_by: "user"` and do not substitute a spend band in the recap or saved
preferences. Estimate may calculate a separately labelled inventory baseline.

### Q3.5 — Do you have active GCP Committed Use Discounts (CUDs)? — GCP-specific

**Conditional:** Only fires if `billing-profile.json` exists AND
`commitments.has_active_cuds == true`. N/A otherwise. GCP's CUD product has no Azure
analogue in Clarify — Azure's Reservations/Savings Plan continuity is surfaced as a finding
in `estimate-infra.md` Part 6, not a question here, because AHUB/Reservations are
architecturally different from GCP CUDs (see that file for why).

**Rationale:** Active CUDs affect migration timing and cost comparison accuracy. If a
customer has unexpired CUDs, they'll continue paying commitment fees even after migrating —
this is a sunk cost that affects the migration ROI timeline. Also determines whether to
compare against GCP list price or committed rate.

> Your billing data shows active Committed Use Discounts (~[effective_discount_percent]%
> effective discount). CUD timing affects migration ROI — commitment fees continue regardless
> of usage until the term expires.
>
> 1. Yes, and they expire within 6 months
> 2. Yes, and they expire in 6–12 months
> 3. Yes, and they have more than 12 months remaining
> 4. Yes, but I'm not sure when they expire
> 5. No active CUDs
> 6. I plan to let them expire and not renew
> 7. I don't know whether there are active CUDs

| Answer                        | Recommendation Impact                                                                                                 |
| ----------------------------- | --------------------------------------------------------------------------------------------------------------------- |
| Expire within 6 months        | Migration timing favorable — plan migration to coincide with CUD expiration for clean cost transition                 |
| Expire in 6–12 months         | Consider phased migration starting now; some overlap cost is acceptable for operational benefits                      |
| More than 12 months remaining | Factor CUD overlap cost into ROI analysis; migration still viable if operational benefits justify dual-payment period |
| Not sure when they expire     | Recommend customer check GCP console (Billing → Commitments) before finalizing migration timeline                     |
| No active CUDs                | No commitment overlap concern; migrate on any timeline                                                                |
| Plan to let them expire       | Align migration completion with CUD expiration date for optimal cost transition                                       |

Interpret:

```
1 -> cud_status: "expiring_soon" — Align migration with CUD expiration
2 -> cud_status: "expiring_medium" — Phased migration acceptable; some overlap cost
3 -> cud_status: "long_remaining" — Factor overlap into ROI; justify with operational benefits
4 -> cud_status: "unknown_expiry" — Recommend checking GCP console
5 -> cud_status: "none" — No constraint
6 -> cud_status: "not_renewing" — Align migration completion with expiration
7 -> cud_status: "unknown" — Commitment status is unconfirmed
```

**Default when skipped:** `cud_status: "unknown"`. A user-supplied unknown status
must remain unknown even when the billing-only question would otherwise be N/A;
do not turn missing billing evidence into proof of no commitments.

### Q5 — Multi-cloud portability

Canonical question: `references/vendored/clarify/clarify-multicloud.md`. **Disposition:**
PROPOSED when compute resources are present; N/A otherwise. **Default:** per the canonical
file — no constraint, full compute decision tree.

GCP's early exit skips `clarify-compute.md`'s **Q8** (Kubernetes sentiment) and **Q7b**
(App Engine compute-operational-model) — App Engine routes to EKS instead of its normal
Elastic Beanstalk default, overriding the Q7b default the same way it overrides Q8's.

### Q6 — Availability / downtime tolerance

Canonical question: `references/vendored/clarify/clarify-availability.md`.

**Disposition:** DETECTED when all Cloud SQL PostgreSQL/MySQL instances agree on the mapped
`availability_type`; **ESSENTIAL** on conflict or when `availability_type` is missing on any
instance; PROPOSED when no Cloud SQL signal exists but a database resource is present some
other way.

**GCP's auto-extraction signal** (per the canonical file's "what a consuming skill supplies"
§1): read each `google_sql_database_instance`'s `availability_type` (or
`config.availability_type`):

| GCP value  | `availability` extracted |
| ---------- | ------------------------ |
| `ZONAL`    | `"single-az"`            |
| `REGIONAL` | `"multi-az"`             |

Resolve this question only when **all** Cloud SQL PostgreSQL/MySQL instances agree on the
same mapped value. `multi-az-ha` and `multi-region` are **never** auto-extracted — those
require this question's Mission-Critical / Catastrophic answers. Cloud SQL `REGIONAL` maps to
`multi-az` (RDS Multi-AZ), not `multi-az-ha` (Aurora) — GCP's `REGIONAL` HA is not the same
tier as Aurora's HA.

**GCP's default (per the canonical file's §2 — a deliberate, documented choice, not
convergence with Azure's Single-AZ default):** **Multi-AZ** (answer 2) when unanswered. This
is a conservative middle ground: GCP customers arriving with no HA signal at all (billing-only
mode, or Cloud SQL absent) are defaulted to a safer tier than Azure's Single-AZ default,
because GCP's typical inbound estate (Cloud Run / Cloud Functions-heavy) carries less
already-provisioned HA context to escalate against than Azure's VM/Flexible-Server-heavy
estates do.

**GCP's escalation rule (per the canonical file's §3):** when Cloud SQL instances disagree, or
when `availability_type` is missing on any instance, escalate to ESSENTIAL rather than
defaulting — the multi-instance conflict handling in `clarify-assemble.md` covers the
per-instance breakdown presentation.

### Q7 — Maintenance window / cutover strategy — **ESSENTIAL, always**

**No GCP↔Azure canonical file** — GCP asks this as one unified question (a single cutover
decision governs both compute and database cutover); Azure splits it into two ESSENTIAL
questions (VM cutover in `clarify-compute.md` Q-C6, DB cutover in `clarify-database.md` Q-D2)
because Azure's VM-replication runbook (MGN) and its database-replication runbook (DMS) are
different tools answering different questions. GCP's compute targets (Cloud Run, GKE, Cloud
Functions) do not have an Azure-VM-style "replicate the guest" option, so one cutover question
suffices here. This divergence is intentional, not drift — do not unify these into a shared
file; the underlying decision shapes are different.

**Rationale:** Determines cutover strategy and which database migration tooling is
recommended. Zero-downtime migrations require significantly more complex infrastructure
(blue/green, traffic shifting). With a maintenance window, databases can be taken offline
briefly and migrated with native tools — without one, Generate marks the online database migration HOLD (live replication via DMS is a separate validated workflow, not generated today).

**Database migration tooling notes:**

- Use the **in-flight resolved Q13b value** (`db_size` — resolved in `clarify-database.md`)
  to select the right tool. Do NOT read `preferences.json` here: mid-Clarify it does not exist
  yet, and on a re-run any file present is a prior run's stale answers. If Q13b is not yet
  resolved, fall back to the size thresholds below.
- For PostgreSQL databases `db_size: "<10GB"` or unknown-small: **pg_dump/pg_restore** is
  sufficient.
- For PostgreSQL databases `db_size: "10-100GB"` or `"100-500GB"`: **pgcopydb** offers parallel
  table copying and index rebuilding, significantly reducing migration time within the same
  maintenance window.
- For PostgreSQL databases `db_size: ">500GB"`: **AWS DMS strongly recommended** regardless of
  maintenance window — single-pass export/import at this scale is high-risk. Generate marks the data step HOLD (DMS is not generated today).
- The generated pgcopydb template performs a single offline copy and does not configure CDC.
  Any online (CDC) migration needs logical decoding enabled on Cloud SQL and is a separate
  validated workflow.

> The maintenance window determines your migration cutover strategy and which database
> migration tooling we recommend. Zero-downtime migrations require significantly more complex
> infrastructure.
>
> 1. Yes — weekly maintenance window (e.g., Sunday 2–4am)
> 2. Yes — monthly maintenance window only
> 3. No — zero downtime required, must use blue/green or rolling deployment
> 4. Flexible — we can schedule one if needed
> 5. I don't know

| Answer         | Recommendation Impact                                                                                                                                                                                                                                       |
| -------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Weekly window  | Standard cutover with DNS switchover during window; **pg_dump/pg_restore** for PostgreSQL <10GB; **pgcopydb** for larger databases — parallel copying cuts migration time significantly; no DMS licensing, no replication lag risk                          |
| Monthly window | Cutover timed to monthly window; pg_dump/pg_restore or **pgcopydb** depending on DB size; blue/green for application layer                                                                                                                                  |
| Zero downtime  | **Recorded; online database migration is HOLD** (Generate lists the DMS prerequisites for a PostgreSQL or MySQL source, and other sources get only the HOLD; AWS DMS/CDC is a separate validated workflow, not generated today); blue/green deployment for application layer; **RDS blue/green deployments** (RDS path per Q6) or **Aurora blue/green deployments** (Aurora path per Q6); Route 53 weighted routing for traffic shifting |
| Flexible       | Recommend scheduling a weekly window to enable pg_dump/pgcopydb approach; falls back to an offline copy in the next available window; online migration remains HOLD                                                                                                                                    |

Interpret:

```
1 -> cutover_strategy: "maintenance-window-weekly" — pg_dump/pg_restore or pgcopydb recommended; standard cutover with DNS switchover
2 -> cutover_strategy: "maintenance-window-monthly" — pg_dump/pg_restore or pgcopydb recommended; blue/green for app layer
3 -> cutover_strategy: "zero-downtime" — recorded; Generate marks the online database migration HOLD [zero-downtime-requested] (with the DMS prerequisites for a PostgreSQL or MySQL source, and the HOLD alone for other sources; DMS/CDC is a separate validated workflow); blue/green deployment; Route 53 weighted routing
4 -> cutover_strategy: "flexible" — Recommend scheduling weekly window for pg_dump approach; falls back to an offline copy in the next available window; online migration remains HOLD
5 -> same as default (4) — assume flexible
```

**Default:** 4 — `cutover_strategy: "flexible"`.

## Step 3: Rows returned

```jsonc
"global": {
  "target_region":     { "disposition": "DETECTED", "value": "us-west-2", "default": "us-west-2",
                         "source": "terraform:single-region-assumed-single-geography" },
  "user_geography":    { "disposition": "DETECTED", "value": "single-region", "default": "single-region",
                         "source": "terraform:single-region-assumed-single-geography" }
},
"design_constraints": {
  "vertical":          { "disposition": "ESSENTIAL", "value": null, "default": "general" },
  "compliance":        { "disposition": "ESSENTIAL", "value": null, "default": null },
  "availability":      { "disposition": "DETECTED", "value": "single-az", "default": "multi-az",
                         "source": "terraform:availability_type=ZONAL" },
  "compute":           { "disposition": "PROPOSED", "value": null, "default": null,
                         "reason": "no multi-cloud requirement stated" },
  "cutover_strategy":  { "disposition": "ESSENTIAL", "value": null, "default": "flexible" }
},
"baseline": {
  "gcp_monthly_spend": { "disposition": "DETECTED", "value": "$1K-$5K", "default": "$1K-$5K",
                         "source": "billing:summary.total_monthly_spend" },
  "cud_status":        { "disposition": "N/A", "value": null, "default": null,
                         "reason": "no active CUDs in billing-profile.json" }
}
```

`cpu_architecture` is **not** here — it belongs to `clarify-compute.md`, same reasoning as
Azure's fragment: whether it is a question at all depends on which compute is present.

## Who consumes these

| Row                 | Consumer                                                                              |
| ------------------- | ------------------------------------------------------------------------------------- |
| `target_region`     | Design's region selection; every downstream cost figure                               |
| `user_geography`    | Design's CDN / Route 53 strategy, and the availability question's Catastrophic branch |
| `vertical`          | CQ0 pre-highlights a Q2 regime (never auto-confirms); when ≠ `general`, drives compliance-core Part 2b (biases skipped CQ1–CQ4) and Part 3b (vertical framework → control matrix) that Generate emits / Estimate prices |
| `compliance`        | Design's service catalog, region gate, security-baseline defaults, and (when a real regime) the compliance-core follow-up sub-flow (CQ1–CQ5) + service matrix / `compliance.tf` |
| `availability`      | `clarify-database.md`'s RDS-vs-Aurora family selection (post-rubric override)         |
| `compute`           | `clarify-compute.md`'s Q7b/Q8 early-exit check                                        |
| `cutover_strategy`  | Generate's migration runbook shape, and the zero-downtime HOLD and the copy-tool choice         |
| `gcp_monthly_spend` | Estimate's migrate-vs-stay comparison and Activate credits tier                       |
| `cud_status`        | Estimate's commitment-overlap ROI framing                                             |

## Status — build step 5 (restructure)

Implemented. Restructured from the pre-fragment monolithic `clarify.md` into the
fragment-returns-rows / assembler-owns-conversation pattern shared with `azure-to-aws`. Five
of these seven questions (region, compliance, availability, multi-cloud, cost-appetite — the
last lives in Category E below, not in this fragment, per
`references/vendored/clarify/clarify-cost-appetite.md` § "What a consuming skill supplies")
now read their question text and options from the canonical `references/vendored/clarify/`
files instead of carrying an independent copy. Q3/Q3.5/Q7 remain GCP-owned with no shared
file, because they have no Azure equivalent or a genuinely different decision shape.
