---
_fragment: interview
_of_phase: clarify
_contributes:
  - preferences.json (interpreted answers; created here, finalized by the assembler)
---

# Clarify Phase: Adaptive Interview

> Self-contained interview sub-file. Runs the prior-run check, determines fast-path
> eligibility, selects the active question set, and presents the questions in
> progressive batches — interpreting answers into `preferences.json` fields. The
> final assembly, validation checklist, handoff gate, and phase-status update are
> owned by the assembler (`clarify-assemble.md`).

**Execute ALL steps in order. Do not skip or deviate.**

---

## Step 0: Prior Run Check

Check `$MIGRATION_DIR/` for existing state:

**Case 1 — Completed preferences exist** (`preferences.json` present):

> "I found existing migration preferences from a previous run. Would you like to:"
>
> 1. Re-use these preferences and skip questions
> 2. Start fresh and re-answer all questions

- If 1: **Normalize legacy metadata, then** skip to the Validation Checklist (`clarify-assemble.md`) with the existing `preferences.json`. The file's answers are the user's — never re-default, re-ask, or reclassify any of them. The only field that may need rebuilding is `metadata.questions_deferred_to_generate`:
  - **Absent** (written before the field existed): add it. For each Generate-time question that fires on this inventory — Q4; Q6c when Postgres is present; Q12d when the resolved compute plan includes EB — decide from its provenance:
    - `sources.<QID>` is `"user"` → already answered: keep the value and provenance, do not list it.
    - `sources.<QID>` is `"default"` → never answered: list it (asked at the Decision gate's **[C] Generate**).
    - `sources.<QID>` is **missing and the field is absent** (the question did not fire on the run that wrote the file — e.g. Postgres has been added since) → write the field's documented default (§ Defaults Table) and `sources.<QID>: "default"`, then list it. Every listed ID must satisfy the checklist's "field at the documented default, `sources.<QID>` = `"default"`" line, so an ID is never listed with its entry still missing.
    - **Q12d** carries its own provenance in `design_constraints.eb_deploy_method.chosen_by`; it wins over a missing `sources.Q12d`. `chosen_by: "user"` → keep the value, write `sources.Q12d: "user"` if missing, do not list. `chosen_by: "default"` → write `sources.Q12d: "default"` if missing, list it.
    - A field holding a value with **no** `sources` entry and no `chosen_by` has no provenance. Do not guess — stop, report which field, and offer option 2 (start fresh). This is the state the Validation Checklist would have rejected anyway; failing here names the field.
  - **Present and empty**: the Decision gate's "Confirm execution choices" already ran and rewrote those `sources` entries to `"user"`. Accept as-is — do not re-list the IDs.
  - **Present and non-empty**: accept as-is.
  - **Legacy partial Dockerfile status.** When `operational.containerization_status` is `"partial"` and `operational.dockerfile_apps` is absent (written before the field existed), ask only the Q12b follow-up (the "Which apps already have a Dockerfile?" prompt below), offering the inventory `container`-stack apps as the pre-filled answer. Store the confirmed list as `operational.dockerfile_apps` with the follow-up's validation, and leave every other answer untouched. If the user declines to answer, write the `container`-stack apps only (the Generate fallback) and say so.
  - **Legacy Activate status.** When `global.startup_program_status` is absent (written before Q17 existed), ask only Q17 (§ Q17 below, same lead-in). Answered → store the value with `sources.Q17: "user"` and add `Q17` to `metadata.questions_asked`. Skipped → write `"unknown"` with `sources.Q17: "default"` and add `Q17` to `metadata.questions_defaulted` (`clarify-assemble.md` rule 12). Never silently write an `eligible_*` or `has_credits` value on reuse.
  - **Legacy compliance depth.** When `global.compliance` holds a deep-posture regime (`soc2`, `pci`, `hipaa`, or `fedramp`) and `global.key_management` is absent (written before CQ1–CQ4 existed), ask only the CQ1–CQ4 follow-up (§ CQ1–CQ4 below, same lead-in), covering all four in one pass. Each answered → store its value with `sources.CQ<n>: "user"` and add `CQ<n>` to `metadata.questions_asked`. Each skipped → write the compliance-core Part 2 regime default (strongest across multiple regimes) with `sources.CQ<n>: "default"` and add `CQ<n>` to `metadata.questions_defaulted`. Leave every other answer untouched. This keeps the Validation Checklist's CQ1–CQ4 presence rule satisfied and gives Estimate and Generate the fields they now read (`global.key_management` for `compliance.tf`'s KMS key, `global.audit_log_retention_years` for Backup Vault Lock and S3 Object Lock, `global.network_isolation` for VPC interface endpoints) — without this follow-up a pre-existing regulated `preferences.json` would reach them silently missing all four.
  This normalization rebuilds a missing index over existing answers; apart from the three legacy follow-ups above (the Q12b Dockerfile list, Q17, and the CQ1–CQ4 compliance depth follow-up, each of which records its own outcome in `questions_asked` / `questions_defaulted` as stated), it writes nothing to `questions_asked` or `questions_defaulted`, and the only values it writes are the documented default and `"default"` provenance for a question that never fired.
- If 2: Delete `preferences.json`, continue to Step 1.

**Case 2 — No prior state**: Continue to Step 1.

---

## Step 1: Read Inventory, Extract Known Answers, Determine Fast-Path Eligibility

Read `$MIGRATION_DIR/heroku-resource-inventory.json`. This artifact must exist (produced by Phase 1: Discover).

**Run the Extraction Rules (Step 2 § Extraction Rules) now, before anything is shown to the user.** Extraction is a property of the inventory, not of the question flow — a question the inventory already answers must never be asked on _either_ path. On the fast path, **Detected** values are applied directly (recorded in `metadata.questions_skipped_extracted`, `sources.<QID>: "extracted"`), while **Proposed default** values (Q1 Common Runtime region, Q7 `mini`/hobby tier) are applied and recorded in `metadata.questions_defaulted` so the Decision gate shows them; on the full flow both surface as rows on the Assumption Sheet. Either way an extracted value is written in the catalog's field type and enum (see § Extraction Rules), and a tier-derived `database_ha` is reconciled with the Q3 answer before it is kept — on the fast path Q3 is asked after the offer, so the offer presents database HA as a signal to check, never as a resolved answer.

### Discovery Summary

Present a discovery summary:

> **Apps discovered:** [total_apps_discovered] Heroku apps
> **Resource types:** [count formations], [count addons], [count spaces], [count pipelines]
> **Top add-on services:** [list top 3–5 add-on services by frequency]
> **Heroku generation:** [Cedar/Fir/Mixed — summarize `heroku_generation` across apps]

**If `billing_profile.available == true`:**

> **Monthly Heroku spend:** $[total_monthly_cost] ([billing_period])
> **Top cost categories:** [top 3 from line_items by cost]

### Fast-Path Gate

After the Discovery Summary, evaluate fast-path eligibility:

```
IF total_apps_discovered < 5
   AND no resource with resource_type == "space" exists
   AND no resource with config.addon_service == "heroku-kafka" exists
THEN eligible for fast-path
ELSE full question flow (Assumption Sheet + progressive batches)
```

**Fast-path question set.** The fast path asks exactly these, minus any already resolved by extraction:

| Fast-path question | Asked when |
| --- | --- |
| **Q1** — region | Only when extraction yields nothing: apps span mixed regions, or no `us`/`eu` Common Runtime signal. (Private Space regions never apply here — a Space fails the eligibility gate.) A Common Runtime `us`/`eu` **proposed default** counts as resolved on the fast path: apply it, record `Q1` in `metadata.questions_defaulted`, and show it in the Estimate-side assumptions block |
| **CQ0** — vertical / industry sector | Always — asked immediately **before** Q2 so it can pre-highlight the likely regime; defaults to `vertical: "general"` (a no-op) on skip |
| **Q2** — compliance | Always |
| **Q3** — availability posture | Always |
| **Q12c** — compute target recommendation | Always |
| **Q11** — Fir intent | Only if a Fir-generation app was detected |
| **Q17** — AWS Activate credits | Always — asked last, as its own one-line follow-up after the technical questions (see § Q17 Presentation) |

These are the questions that change the **number** (availability, compute target) or the **safety posture** (compliance, region). Q17 changes neither; it is on the fast path because the report's credits callout can only name a tier when the founder has answered, and the answer takes 30 seconds. Execution-only questions — **Q4** maintenance window, **Q6c** DB migration method, **Q12d** EB deploy method — are not on either path; they take their documented default here, are listed in `metadata.questions_deferred_to_generate`, and are asked for real at the Decision gate when the user chooses **[C] Generate** (see § Generate-time questions below).

Compute `fast_path_question_count` from this table against the inventory and use that number in the offer — do not quote a fixed range. Worked examples, all on estates the gate admits (no Private Space): a Common Runtime `us` or `eu` app asks **5** (CQ0, Q2, Q3, Q12c, Q17 — region resolved from the runtime signal); apps spanning mixed regions or with no runtime signal ask **6** (+Q1); a Fir-generation app adds **Q11**. CQ0 defaults to `general` on skip, so it never blocks the fast path.

**If fast-path eligible**, present:

> "Your stack looks straightforward — [N] app(s), no Private Spaces, no Kafka. [If region or containerization was extracted: "I already have [region / containerization] from your inventory."] [If a Postgres plan tier was read: "Your Postgres plan tells me about database HA today — I'll check it against the availability you want."]
>
> Want to use smart defaults and answer just [fast_path_question_count] questions? I'll apply documented defaults for the rest and show you what I assumed.
>
> **[Yes — short path]** / **[No — ask me everything]**"

**If user chooses Yes:**

1. Ask only the fast-path question set above, skipping any question already resolved by extraction.
2. Apply documented defaults for ALL other questions. Record each in `metadata.questions_defaulted`.
3. Write `preferences.json` with `metadata.clarify_mode: "fast_path"`. Skip Steps 2–3 batch loop.
4. Proceed to Step 4 (Validation Checklist).

**Fast-path default values applied when skipping questions:**

- `migration_approach`: `full_cutover`
- `migration_method`: `pg_dump_restore`
- `database_sizing_basis`: `plan` (only when Q6d would have fired; write `rightsizing_candidates_shown[]` too and record `Q6d` in `metadata.questions_defaulted` — the measured basis is never applied without the user seeing the list)
- `containerization_status`: `buildpack_only`
- `containerization_method`: `cnb_heroku_builder`
- `database_ha`: matches Q3 availability
- `redis_ha`: `true` (unless § Extraction Rules read a `mini`/hobby Redis tier — then the proposed `false` is the applied default, still recorded under `Q7` in `metadata.questions_defaulted`)
- `dns_strategy`: `route53`
- `log_retention_days`: `30`
- `cost_optimization`: `balanced`
- `container_registry`: `ecr`
- `dx_priority`: `important`

Users are told in one sentence, **without** the list — the defaults are shown next to the estimate, where a correction can be judged against the dollars it moves:

> "Thanks — I've applied [N] documented defaults (migration approach, DB migration method, DNS, log retention, cost posture, registry). You'll see each one, with what it decides and what it costs, right next to the estimate, and you can change any of them there."

`estimate-assemble.md` § Post-Estimate: Decision Gate renders them as the **"Assumptions behind this number"** block from `metadata.questions_defaulted` and `metadata.questions_deferred_to_generate`.

**If user chooses No, or stack is not eligible:** Continue to Step 2.

---

## Step 2: Determine Active Questions

Before generating questions, scan the inventory to determine which questions apply:

### Conditional Question Rules

| Question                             | Condition to Include                                             | Skip When                                 |
| ------------------------------------ | ---------------------------------------------------------------- | ----------------------------------------- |
| Q1 — Target AWS region               | Always                                                           | Never                                     |
| Q2 — Compliance                      | Always                                                           | Never                                     |
| CQ1–CQ4 — Compliance depth           | `global.compliance` holds `soc2`/`pci`/`hipaa`/`fedramp`         | `none`, `unknown`, or only `gdpr`/`ccpa` (lists `CQ1`–`CQ4` in `metadata.questions_skipped_not_applicable`) |
| Q3 — Availability posture            | Always                                                           | Never                                     |
| Q4 — Maintenance window              | **Deferred to Generate** — defaulted here, asked at [C] Generate | Never asked in Clarify                    |
| Q5 — Environment naming              | Always                                                           | Never                                     |
| Q5c — Developer workflow priority    | Always                                                           | Never                                     |
| Q6 — Database HA                     | Postgres add-on present                                          | No Postgres in inventory                  |
| Q6b — Migration approach             | Postgres add-on present                                          | No Postgres in inventory                  |
| Q6c — DB migration method            | **Deferred to Generate** — defaulted here when Postgres present, asked at [C] Generate | No Postgres, or never asked in Clarify |
| Q7 — Redis HA                        | Redis add-on present                                             | No Redis in inventory                     |
| Q6d — Database sizing basis          | Any Postgres add-on is a right-sizing candidate (§ Q6d Right-sizing rule: `data_size_gb > 0`, at or below 25% of the plan's Storage in the pricing cache, AND a smaller same-family plan fits 2× the data) | No measured sizes (`data_size_gb` absent or `≤ 0`), or no database has a smaller fitting plan |
| Q8 — Kafka retention                 | Kafka add-on present                                             | No Kafka in inventory                     |
| Q9 — VPC subnet IDs                  | Private Space with peering detected BUT subnet IDs not available | No Private Space or subnets already known |
| Q9b — VPC ID                         | Peering detected but VPC ID not found in Terraform               | VPC ID already available or no peering    |
| Q10 — DNS strategy                   | Always                                                           | Never                                     |
| Q11 — Fir intent                     | At least one app has `heroku_generation == "fir"`                | No Fir-generation apps                    |
| Q12b — Containerization status       | Always                                                           | Never                                     |
| Q12f — Containerization method       | Q12b answer is `buildpack_only` or `partial`                     | Every app already has a Dockerfile        |
| Q12c — Compute target recommendation | Always                                                           | Never                                     |
| Q12d — EB deploy method              | **Deferred to Generate** — defaulted here when the Q12c plan includes EB, asked at [C] Generate | All-Fargate/EKS plan, or never asked in Clarify |
| Q12e — Release strategy              | Q12c plan routes a `web` formation to Fargate AND `dns_strategy` is `external` AND no Private Space | No Fargate web formation, or `dns_strategy` is `route53`, or a Private Space is detected (standard ECS forced) |
| Q12 — Container registry             | Always                                                           | Never                                     |
| Q13 — Log retention                  | Always                                                           | Never                                     |
| Q14 — Alerting preference            | Always                                                           | Never                                     |
| Q15 — Cost optimization              | Always                                                           | Never                                     |
| Q16 — Heroku contract                | `billing_profile` absent, `null`, or `available != true` (no invoice) | `billing_profile.available == true`, or user says "none" |
| Q17 — AWS Activate credits           | Always — on both the fast path and the full flow                  | Never (a skip records `"unknown"`, it does not drop the question) |

### Extraction Rules (answer from the inventory before asking)

**These rules run in Step 1, before the fast-path offer** — they are referenced from here because they also feed the Assumption Sheet. Resolve what `heroku-resource-inventory.json` already answers. Extracted questions are NOT asked on any path, but the table's **Resolves to** column names two kinds of extraction with two provenance buckets:

- **Detected** — an explicit fact (Private Space region, `premium-*` HA tier, app stack). On the full flow it is a **Detected** row on the Assumption Sheet (Step 2.5); on the fast path it is applied directly. Recorded in `metadata.questions_skipped_extracted` with `sources.<QID>: "extracted"`.
- **Proposed default** — a suggestion read from the inventory (Common Runtime `us`/`eu` region, `mini`/hobby Redis tier). On the full flow it is an **Assumed** row the user confirms, not a Detected row; on the fast path it is applied as the documented default. Recorded in `metadata.questions_defaulted` with `sources.<QID>: "default"` — never in `questions_skipped_extracted`, never as `"extracted"`, so the Decision gate's assumptions block shows it.

Both kinds keep the raw signal in `metadata.inventory_clarifications`.

| Q                       | Extraction signal                                                                                                                                                                                                 | Resolves to                                                                                                                                    | When NOT to extract                                                             |
| ----------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------- |
| Q1 — Region             | Private Space `region` (e.g. `virginia` → `us-east-1`, `oregon` → `us-west-2`, `dublin` → `eu-west-1`, `frankfurt` → `eu-central-1`); Common Runtime apps: `us` → suggest `us-east-1`, `eu` → suggest `eu-west-1` | `global.target_region` — **Detected** for Private Spaces (explicit region); **Proposed default** for Common Runtime (a suggestion, not a fact — on the full flow it is a sheet row the user confirms; on the fast path it is applied and recorded in `metadata.questions_defaulted`, so Q1 is not asked) | Mixed regions across apps/spaces — ask Q1                                       |
| Q6 — Database HA        | Heroku Postgres plan tier: `standard-*` → no HA follower (`database_ha: "single-az"` proposed); `premium-*` / `private-*` / `shield-*` → HA follower included (`database_ha: "multi-az"` detected — a follower is a standby, never Aurora, so never `"multi-az-ha"`) | `data.database_ha` — always one of the Q6 catalog strings (`"single-az"`, `"multi-az"`, `"multi-az-ha"`), never a Boolean; `design-mapping.md` treats anything else as unrecognized and silently falls back to `multi-az`. Reconcile with Q3 — see below | Multiple Postgres add-ons with mixed tiers — ask Q6 with a per-add-on breakdown |
| Q7 — Redis HA           | Redis plan tier: `premium-*` and above → HA (`redis_ha: true` detected); `mini`/hobby tiers → no HA (proposed `false`)                                                                                            | `data.redis_ha` (Boolean — matches the Q7 catalog) — **Detected** `true` for a `premium-*` tier (`sources.Q7: "extracted"`); **Proposed default** `false` for `mini`/hobby, handled like Q1's proposed region: on the full flow it is a sheet row the user confirms; on the fast path it is applied and recorded in `metadata.questions_defaulted` with the tier signal in `metadata.inventory_clarifications` (e.g. `{"redis_ha": "plan:mini"}`), so the Decision gate's assumptions block shows the row ("single-node — your `mini` plan has no HA today; 'yes' adds Multi-AZ failover, ~2x the Redis line") and Q7 is not asked. Never record a proposed value as `"extracted"` — that hides a cost-moving knob from the block | Mixed tiers — ask Q7                                                            |
| Q12b — Containerization | App stack field: `container` stack → `containerization_status: "containerized"` detected; buildpack stacks (`heroku-22`, `heroku-24`) → `"buildpack_only"` detected                                              | `operational.containerization_status` — always one of the Q12b catalog strings (`"containerized"`, `"buildpack_only"`, `"partial"`)             | Mixed stacks across apps — ask Q12b                                             |

**Extracted values use the catalog's field type and enum.** Every extraction writes exactly what the question's **Interpret** block would have written for the matching option — the same string enum (or Boolean for Q7). Design, the workshop sheet, and Generate read these fields with no knowledge of how they were answered; a value outside the catalog enum is not "more precise", it is unrecognized downstream.

**Tier-derived HA is a strong signal, not a requirement statement:** the plan tier says what the customer HAS, not what they NEED. Q3 (availability posture) is always asked and never extracted, and the Q6 documented default is "match Q3". Reconcile the two:

- **Full flow:** present the tier-derived row on the Assumption Sheet with the source shown ("your `standard-0` plan has no HA follower") so the user can correct it if their target posture differs from their current one. A confirmed row stays extracted (`sources.Q6: "extracted"`).
- **Fast path** (no sheet before the number): compare the tier-derived value with the Q3 answer after Q3 is asked. If they **agree**, apply it as extracted (`metadata.questions_skipped_extracted`, `sources.Q6: "extracted"`). If they **differ**, the user's stated target wins over the current plan: write the Q6 documented default (`database_ha` = Q3 value), record `Q6` in `metadata.questions_defaulted` with the tier signal in `metadata.inventory_clarifications` (e.g. `{"database_ha": "plan:standard-0"}`), so the Decision gate's "Assumptions behind this number" block shows the row with both facts ("multi-AZ — matches your availability answer; your `standard-0` plan has no follower today") and the user can change it against the dollars it moves.

### Step 2.5: Assumption Sheet (Mandatory Gate)

**HARD GATE — do NOT ask any batch question until the user responds to this sheet.** Skip the sheet only when nothing was extracted AND no documented default applies (rare).

Present detected values and to-be-assumed defaults as one confirm-or-edit sheet:

```
### Migration assumptions — confirm or correct

**Detected from your Heroku inventory:**

| Setting | Value | Source | What it decides |
| ------- | ----- | ------ | --------------- |
| Region | us-east-1 (Private Space: virginia) | space config | All AWS resources deploy here |
| Database HA | Included (premium-0 plan) | Postgres plan tier | RDS Multi-AZ topology |
| Containerization | Buildpacks only (heroku-24) | app stack | Fargate via buildpack-to-image path |

**Assumed (documented defaults — correct anything that's wrong):**

| Setting | Assumed value | Consequence if left as-is |
| ------- | ------------- | ------------------------- |
| Migration approach | Full cutover | Single cutover event; say "interim/data-first" for phased |
| DB migration method | pg_dump/restore | Fine under ~100GB; larger needs replication tooling |
| Cost optimization | Balanced | No aggressive Spot/reservation assumptions |

Reply:
1. **Confirm all** (or "looks good") — I'll ask only the [N] remaining questions.
2. **Change a setting** — name it ("database ha: no") or describe it in plain words ("we can't take downtime") — I'll map it or ask the full question. Several fixes in one message is fine.
3. **"ask me about [setting]"** — I'll ask the full question with all options.
4. **"ask me everything"** — discard assumptions, run the full batch flow.
```

_Present these as selectable options via the structured question tool (e.g. AskUserQuestion) when the IDE provides one; otherwise the numbered list verbatim. Free-text corrections are always accepted — the menu never replaces them._

Questions resolved on the sheet (confirmed or corrected) are excluded from the batches. User corrections move the question ID from `questions_skipped_extracted`/`questions_defaulted` to `questions_asked`.

---

After determining active questions, organize them into **three progressive batches**:

| Batch | Name                      | Questions              | Content                                                                                                                                               |
| ----- | ------------------------- | ---------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| **1** | Global / Strategic        | Q1, CQ0, Q2, Q3, Q5, Q5c, Q12c   | Region, vertical/industry sector (CQ0 before Q2 — it pre-highlights the regime), compliance, availability, environment naming, developer workflow priority, compute target recommendation (Q5c before Q12c — Q12c reads it)   |
| **2** | Data / Network            | Q6, Q6b, Q6d, Q7–Q10   | Database HA, migration approach, database sizing basis (only when a right-sizing candidate exists), Redis HA, Kafka retention, VPC subnets, DNS strategy |

**Not in any batch — Generate-time questions:** Q4 (maintenance window), Q6c (DB migration method), Q12d (EB deploy method). Nothing before Generate reads their fields; asking them in Clarify makes a user who stops at the decision answer questions they will never use. Clarify writes their documented defaults and lists them in `metadata.questions_deferred_to_generate`; `estimate-assemble.md` § Confirm execution choices asks them when the user chooses **[C] Generate**.
| **3** | Operational / Conditional | Q11, Q12b, Q12f, Q12–Q17 | Fir intent, containerization status, container registry, log retention, alerting, cost optimization, then AWS Activate credits as a one-line follow-up |

**Batch 2 is active** if ANY of: Postgres present, Redis present, Kafka present, Private Space detected, or DNS question is needed (always true → Batch 2 always fires with at least Q10).

**Batch 3 is always active** (Q12–Q15 and Q17 always fire; Q11 fires only if Fir detected; Q16 fires whenever `billing_profile` is absent, `null`, or has `available != true` — Discover omits the section entirely when no billing file was supplied, and that is the common no-invoice case; see Conditional Question Rules).

Record the ordered list of active batches and count questions per batch after filtering. **Exclude questions resolved on the Assumption Sheet** (extracted, defaulted-and-confirmed, or corrected) — batches contain only the questions the user must actually answer.

---

## Step 3: Present Questions in Progressive Batches

### Batch Loop

For each active batch, execute steps 3a–3c:

#### 3a. Present Batch

Use a conversational tone with brief context explaining why each question matters. Number questions within each batch starting from 1. **Cap each turn at 4 questions** — when a batch has more, split it and open each part with "Batch [i] of [k]". Open the first batch with: "That leaves [N] decisions only you can make — then we're ready to design." _Use the structured question tool (e.g. AskUserQuestion) when available, identical option text otherwise; shorthand answers ("1A 2C 3 skip") are accepted in either mode._

**Batch 1 — Global / Strategic (always first):**

```
Before designing your AWS architecture, I have a few sections of questions
to tailor the migration plan. You can answer each, skip individual ones
(I'll use sensible defaults), or say "use defaults for the rest" at any point.

Let's start with your strategic requirements.

--- Global / Strategic ---

[Present active questions Q1–Q3, Q5, Q5c, Q12c in that order — never Q4. Six when nothing was resolved on the sheet; Q5c precedes Q12c because Q12c's presentation reads its answer]
```

**Batch 2 — Data / Network (if active):**

```
Got it — strategic preferences saved.

Next up: [N] questions about your data services and networking.
You can answer each, skip individual ones, or say "use defaults for the rest."

--- Data / Network ---

[Present active questions Q6, Q6b, Q6d, Q7–Q10 — Q6d only when it fired, with its candidate table; never Q6c]
```

**Batch 3 — Operational / Conditional:**

```
[Data/Network preferences saved.]

Last section — [N] questions about operations and platform choices, then we're ready to design.
You can answer each, skip individual ones, or say "use defaults for the rest."

--- Operational / Conditional ---

[Present active questions Q11–Q16 — Q16 only when it is active; it may be answered "none"]
```

Then, once the Q11–Q16 answers are in, ask Q17 on its own with the lead-in from § Q17
Presentation — it is a funding question, not a technical one, and is never mixed into
the numbered technical batch.

#### 3b. Wait for Response

Wait for the user's response to the current batch. Do NOT present the next batch or proceed to Design without a response or an explicit "use defaults for the rest."

**"Use defaults for the rest" handling:** If the user says this at any point:

1. Apply documented defaults for all unanswered questions in the current batch.
2. Apply documented defaults for all questions in remaining batches.
3. Record each defaulted answer with `source: "default"`.
4. Skip directly to Step 4 (write final `preferences.json`).

#### 3c. Interpret Batch Answers and Validate

For each answered question, apply the interpretation rule. For skipped questions within the batch, apply the documented default.

**Input Validation:** If the user provides a response that does not match the valid options for a question:

1. Reject the input.
2. Present an error message indicating the valid options.
3. Re-prompt the same question without advancing.

Example:

> "That's not a valid option for [question topic]. Please choose from: [list valid options]"

**Subnet ID validation (Q9):** If the user provides subnet IDs that do not match the format `subnet-[17 hex characters]`:

> "Invalid subnet ID format. Expected format: `subnet-xxxxxxxxxxxxxxxxx` (subnet- followed by 17 hexadecimal characters). Please provide 1–6 valid subnet IDs, comma-separated."

Re-prompt Q9 until valid input is provided.

**VPC ID validation (Q9b):** If the user provides a VPC ID that does not match the format `vpc-[17 hex characters]`:

> "Invalid VPC ID format. Expected format: `vpc-xxxxxxxxxxxxxxxxx` (vpc- followed by 17 hexadecimal characters). Please provide your existing AWS VPC ID."

Re-prompt Q9b until valid input is provided.

---

## Question Catalog

### Batch 1: Global / Strategic

#### Q1 — Target AWS Region

> Which AWS region should your infrastructure be deployed to?
>
> 1. us-east-1 (N. Virginia) — lowest latency to East Coast, most services available
> 2. us-west-2 (Oregon) — West Coast, good general-purpose choice
> 3. eu-west-1 (Ireland) — Europe, good for EU-based users
> 4. eu-central-1 (Frankfurt) — Central Europe, German data residency
> 5. ap-southeast-1 (Singapore) — Asia-Pacific
> 6. ap-northeast-1 (Tokyo) — Japan
> 7. Other — specify a valid AWS region code

**Interpret:**

- 1 → `target_region: "us-east-1"`
- 2 → `target_region: "us-west-2"`
- 3 → `target_region: "eu-west-1"`
- 4 → `target_region: "eu-central-1"`
- 5 → `target_region: "ap-southeast-1"`
- 6 → `target_region: "ap-northeast-1"`
- 7 → validate user-provided region code; `target_region: "<user value>"`

**Default:** 1 → `target_region: "us-east-1"`

**Valid options:** Any valid AWS region code (e.g., `us-east-1`, `eu-west-1`, `ap-southeast-2`). Reject non-existent region codes.

---

#### CQ0 — Vertical / Industry Sector (asked **before** Q2)

_One terse question asked **before** Q2 so its answer can **pre-highlight** — never confirm —
the likely regime. **ESSENTIAL-when-asked but defaultable**: a skip records
`design_constraints.vertical: "general"`, which adds no vertical controls, so a run that never
answers it behaves exactly like today. Never inferred from discovery — industry is not in
Terraform. Records `design_constraints.vertical`, per
`references/vendored/compliance/compliance-core.md` "What a consuming skill supplies" §1._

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

**Interpret:**

```
1 -> vertical: "general"    — no vertical controls; downstream identical to today
2 -> vertical: "fintech"    — suggest PCI (if cardholder data) + SOX/GLBA note at Q2
3 -> vertical: "healthcare" — suggest HIPAA at Q2
4 -> vertical: "govtech"    — suggest FedRAMP at Q2
5 -> vertical: "edtech"     — no regime to suggest; surface FERPA/COPPA as app-layer
6 -> vertical: "general"    — explicit decline; chosen_by "user", no suggestion
```

**Regime-suggestion discipline (critical).** CQ0's answer **pre-highlights** the matching Q2
option(s) and adds the note above; it **never** auto-selects or auto-confirms Q2. Q2 remains
the always-fires ESSENTIAL question the user answers explicitly — the firing discipline is
unchanged. A fintech workload that says it stores no cardholder data, or a founder who picks
"None" at Q2 despite the highlight, gets no regime. The highlight is a prompt, not a decision.
Never infer a vertical from discovery.

**When `vertical ≠ general`**, `references/vendored/compliance/compliance-core.md` fires two
additive layers: its **Part 2b** per-vertical bias of any CQ1–CQ4 answer the user skips, and its
**Part 3b** vertical → framework → control matrix (WORM records retention, CloudTrail data
events, FIPS endpoints, …) that Generate emits (into `compliance.tf`) and Estimate prices.
`vertical: "general"` fires neither — it adds no vertical controls. The vertical never gates
Region and never emits a control on its own: a regime (Q2) or a CQ answer still has to hold.

**Write to `preferences.json`** under `design_constraints.vertical` as one wrapper object
(`value`/`chosen_by`/`prompt`/`design_consequence`). `value` is one of
`general`/`fintech`/`healthcare`/`govtech`/`edtech`.

**Default:** `vertical: "general"` — reachable only via an explicit skip ("use defaults for the
rest"); record `chosen_by: "default"` and `sources.CQ0: "default"` (matching `clarify-assemble.md`
item 14), and list `CQ0` in `metadata.questions_defaulted`.

---

#### Q2 — Compliance Requirements

> Do you need to meet any compliance frameworks?
>
> 1. None — no specific compliance requirements
> 2. SOC 2 — service organization controls
> 3. HIPAA — healthcare data protection
> 4. PCI DSS — payment card data
> 5. Multiple — specify which ones

**Interpret:**

- 1 → `compliance: "none"`
- 2 → `compliance: "soc2"`
- 3 → `compliance: "hipaa"`
- 4 → `compliance: "pci"`
- 5 → `compliance: [user-specified array]`

**Default:** 1 → `compliance: "none"`

**Design impact:** HIPAA → BAA-eligible services only; PCI → encryption at rest and in transit mandatory; SOC 2 → audit logging required.

---

#### CQ1–CQ4 — Compliance depth (regulated estates only)

> _Fires only when `global.compliance` contains a deep-posture regime — one or more of `soc2`, `pci`, `hipaa`, `fedramp` (a `fedramp` value arrives through Q2 option 5). `none`, `unknown`, or a list that is only `gdpr`/`ccpa` does not fire these — the same gate `terraform/compliance.tf` and the Estimate compliance posture use. When it does not fire, write none of the four `global` fields below and list `CQ1`–`CQ4` in `metadata.questions_skipped_not_applicable`._

When a deep-posture regime is present, ask these as a short follow-up to Q2 so the regulated-industry posture `terraform/compliance.tf` provisions is driven by stated answers, not guessed. A skipped or "not sure" answer takes the regime default from `references/vendored/compliance/compliance-core.md` Part 2 (strongest across multiple regimes) with `sources.<CQ>: "default"`; an answered one is `"user"`. List each in `questions_asked` or `questions_defaulted`.

**Vertical bias on a skipped CQ (compliance-core Part 2b; applied here because the heroku clarify window does not load `compliance-core.md`).** When `design_constraints.vertical ≠ general`, a **skipped** CQ takes the **strongest of** its Part 2 regime default and the Part 2b per-vertical bias below — the user's own answer always wins over both, and a CQ the user answered is never biased. "Strongest" means the more protective value (a longer retention, `cmk` over `aws_managed`, `no_public` over `private_preferred`, a superset of data classes). Record the biased value with `sources.<CQ>: "default"` — the `sources` enum stays `user`/`extracted`/`default` (clarify-assemble § Schema Rules 1) — and list the CQ ID in `metadata.vertical_biased_defaults` (e.g. `["CQ3"]`) so the report row and the evidence artifact can attribute the raised default to the vertical. A biased CQ is still listed in `metadata.questions_defaulted` like any other default. The biases:

| Vertical | Biases a skipped… | to | Why |
| --- | --- | --- | --- |
| `fintech` | CQ3 `audit_log_retention_years` | **`6`** | SEC 17a-4 / FINRA 4511 records floor (stronger than the soc2/pci 1-year default) |
| `healthcare` | CQ2 `key_management` | **`cmk`** | HITRUST / 42 CFR Part 2 key-control expectation |
| `govtech` | CQ4 `network_isolation` | **`no_public`** | CJIS / FedRAMP VPC-only data plane |
| `edtech` | CQ1 `data_classification` | adds **`"pii"`** | FERPA / COPPA minors' PII (union with any regime default) |

The fintech CQ3 → 6 bias here is the _audit-log_ default only; the fintech _records_ buckets carry a separate hard SEC 17a-4 floor of `max(CQ3, 6)` applied in Generate (compliance-core Part 3b WORM preset), independent of this. When `vertical` is `general`, no bias fires and each skipped CQ takes its plain Part 2 default.

| Q | Prompt | Writes | Part 2 default |
| --- | --- | --- | --- |
| CQ1 | Which sensitive data does this workload store or process? (pii / phi / cardholder / other; multiple allowed) | `global.data_classification` (array) | regime default (e.g. `["cardholder"]` for `pci`, `["phi"]` for `hipaa`) |
| CQ2 | How must encryption keys be managed? (aws_managed / cmk / hsm) | `global.key_management` (string) | `cmk`, or `hsm` for `fedramp` |
| CQ3 | How many years must security and audit logs be retained? | `global.audit_log_retention_years` (integer) | 1 / 3 / 6 years by regime |
| CQ4 | May data-plane traffic use public endpoints? (public_ok / private_preferred / no_public) | `global.network_isolation` (string) | `private_preferred`, or `no_public` for `pci` / `hipaa` / `fedramp` |

**CQ5 (optional)** — an existing auditor/attestation or a target audit date → `global.compliance_attestation` (string or null); `sources.CQ5` is `"user"` when given, otherwise omit the field. Shapes the report compliance hand-off only; never blocks.

These answers plus the regime drive the per-regime control matrix in compliance-core Part 3 (what `compliance.tf` emits) and the compliance posture components the Estimate adds to `projected_costs.breakdown`.

---

#### Q3 — Availability Posture

> What availability level does your production workload need?
>
> 1. Single-AZ — development/staging, cost-optimized (no redundancy)
> 2. Multi-AZ — production standard (automatic failover within a region)
> 3. Multi-AZ HA — mission-critical (Aurora, enhanced monitoring, aggressive failover)
> 4. Multi-Region — catastrophic tolerance (global distribution, highest cost)

**Interpret:**

- 1 → `availability: "single-az"`
- 2 → `availability: "multi-az"`
- 3 → `availability: "multi-az-ha"`
- 4 → `availability: "multi-region"`

**Default:** 2 → `availability: "multi-az"`

**Design impact:**

- `single-az` or `multi-az` → RDS PostgreSQL
- `multi-az-ha` or `multi-region` → Aurora PostgreSQL
- Applies to all data services (Postgres, Redis, Kafka broker distribution)

---

#### Q4 — Maintenance Window

> _**Generate-time question.** Not asked in Clarify on either path — the default below is written and `Q4` is listed in `metadata.questions_deferred_to_generate`. Asked for real at the Decision gate's **[C] Generate** (`estimate-assemble.md` § Confirm execution choices). Only `generate-terraform-database.md` and `generate-terraform-cache.md` read `maintenance_window`._
>
> When should AWS perform maintenance operations (patches, minor upgrades)?
>
> 1. Weekday off-hours (Tue–Thu, 02:00–06:00 UTC)
> 2. Weekend early morning (Sat–Sun, 02:00–06:00 UTC)
> 3. Sunday pre-dawn (Sun 03:00–05:00 UTC) — recommended
> 4. Flexible — no preference, use AWS defaults

**Interpret:**

- 1 → `maintenance_window: {"day": "tuesday-thursday", "hour_utc": 3}`
- 2 → `maintenance_window: {"day": "saturday-sunday", "hour_utc": 3}`
- 3 → `maintenance_window: {"day": "sunday", "hour_utc": 4}`
- 4 → `maintenance_window: "flexible"`

**Default:** 4 → `maintenance_window: "flexible"`

---

#### Q5 — Environment Naming

> What should the primary environment be called in AWS resource naming and tags?
>
> 1. production
> 2. prod
> 3. live
> 4. Other — specify

**Interpret:**

- 1 → `environment_naming: "production"`
- 2 → `environment_naming: "prod"`
- 3 → `environment_naming: "live"`
- 4 → `environment_naming: "<user value>"`

**Default:** 1 → `environment_naming: "production"`

---

#### Q5c — Developer Workflow Priority

> Heroku gives your developers a particular workflow: push to deploy, pipelines with a
> promote button, review apps per pull request, `heroku run`, `heroku logs --tail`,
> config vars in one place. AWS does not ship that workflow out of the box; parts of it
> are generated by this migration, parts have a different command, and parts have to be
> built or bought. How important is keeping that workflow?
>
> 1. Critical — developers expect push-to-deploy, promote and review apps to keep working from day one
> 2. Important — new commands are fine as long as build, deploy and logs stay simple (recommended default)
> 3. Not a factor — the platform team will own whatever the deploy path becomes

**Interpret:**

- 1 → `dx_priority: "critical"`
- 2 → `dx_priority: "important"`
- 3 → `dx_priority: "not_a_factor"`

**Default:** 2 → `dx_priority: "important"`

**Design and report impact:** Q12c reads this answer when it recommends a compute
target for a large estate, and the report's `developer-workflow` section states the
answer, lists each Heroku workflow primitive with its AWS status, and — for `critical`
— presents the build-vs-buy choice for the remaining layer. The answer never changes
what the generated Terraform contains; it changes what the report says must still be
built.

---

#### Q12c — Compute Target Recommendation

> _Fires always. This question recommends a compute target per dyno formation, then asks whether to accept or override that recommendation._

**Before asking, compute the recommendation from `heroku-resource-inventory.json`:**

1. Build one recommendation row for each `resource_type == "formation"` using `{heroku_app}:{process_type}` as the formation key.
2. Ignore `release` process types for persistent compute; they are deploy-time hooks.
3. If `process_type != "web"` AND `quantity > 1`, recommend `ecs-fargate` for that
   formation with `chosen_by: "system_forced"`. Neither Beanstalk Standard shape preserves
   the dyno count: a Standard non-web environment is single-instance, and its Worker tier
   is not a drop-in replacement for a Heroku persistent worker. Beanstalk Cluster would
   hold it as replicas, but Cluster is a user choice in this skill, not yet a computed
   recommendation (see the Beanstalk Cluster facts below), so a scaled non-web formation is
   not routed there automatically. A user who wants it picks option 2.
4. For all other formations, recommend `elastic_beanstalk` by default because it preserves the Heroku-like managed platform model. Add reason text from available signals:
   - web dynos → "managed LoadBalanced EB environment preserves PaaS-style web delivery"
   - non-web `quantity == 1` → "SingleInstance WebServer environment preserves the persistent worker process model"
   - lower dyno tiers (`eco`, `basic`, `standard-*`) → "lower operational burden than direct container orchestration"
4b. **Container signal.** The **4b trigger** is: `operational.containerization_status`
   has been resolved to `"containerized"` before Q12c is asked — by the Step 2 extraction
   rule (every inventory app runs the `container` stack; applied directly on the fast
   path, shown as a Detected row on the full flow) or by the user confirming or correcting
   it on the Assumption Sheet. The trigger is the resolved value, not where it came from:
   the fast path has no sheet and takes 4b exactly like the full flow does. Every other
   reference to 4b in this question (Interpret option 1, the Default paragraph, the
   Defaults Table row) means this trigger. When it holds, replace the EB default from
   step 4 with `ecs-fargate` for every row that is not already `system_forced`, with
   `chosen_by: "system_recommended"` and the reason: "every app already ships from a
   Dockerfile on Heroku's container stack, so the team already builds and owns its images;
   a managed container service is the closer match." Set `recommendation.value:
   "ecs-fargate"`, `confidence: "high"`. The reason names no ECS shape: whether a web dyno
   gets ECS Express Mode or a standard ECS service is decided later (see **Row wording for
   Fargate web formations**), and `recommendation.reasons` is persisted and quoted by the
   report, so it must not promise either. This follows AWS's rule for choosing between
   Beanstalk and ECS: decide by the management model the team already has, not by workload
   compatibility, since an ordinary web app runs on either.

   **Name Beanstalk Cluster when this fires.** It is the other managed container service
   that fits a team owning its images — it takes a prebuilt image directly and keeps the
   same Beanstalk applications, versions and environments. Add one sentence after the
   recommendation: "Elastic Beanstalk Cluster would also take that image and keep you on
   Beanstalk; it is option 2." Do not change the recommendation because of it. The user can still
   pick option 3 to force Beanstalk Standard. Do **not** fire this when the status is
   `"buildpack_only"`, `"partial"`, or not yet resolved (Q12b itself is asked in Batch 3;
   only extraction or the sheet can resolve it before Q12c): a buildpack team has not
   chosen to own images, and Standard's source-deployment model is the closer match for
   them.
   When 4b fires, the computed plan is shaped exactly like 4a's (`compute_target.default`
   is `"ecs-fargate"`, `system_forced` rows need no `overrides[]` entry, option 3 writes
   them back as overrides); the only difference is that 4b writes no `scale_note`.
4a. **Scale check.** Count the non-release formation rows. If the count is **more than
   40**, replace the EB default from step 4 with `ecs-fargate` for every row that is not
   already `system_forced`, with `chosen_by: "system_recommended"` and the reason:
   "{N} process types: one Elastic Beanstalk environment per process type would mean
   {N} environments to deploy, patch and monitor separately; shared ECS clusters keep
   that to a handful of clusters with one service per process type." Set
   `recommendation.value: "ecs-fargate"`, `confidence: "high"`, and add
   `recommendation.scale_note: "{N} formations"`. The user can still pick option 3 to
   force Beanstalk Standard. At or below the threshold, step 4 stands: EB's managed-environment model is
   the better fit for a small estate. The boundary is exact: 40 non-release formations
   keep the EB default; 41 flip it to Fargate.

   The flipped plan is the **computed plan** that option 1 and the default path write
   (see **Interpret** below): `compute_target.default` becomes `"ecs-fargate"`, not
   `"elastic_beanstalk"` with a `recommendation.value` that Design never reads
   (`design-mapping.md` resolves each formation from `default` + `overrides[]` only).
   Rows that step 3 already marked `system_forced` (scaled non-web workers) need no
   `overrides[]` entry when the default is Fargate — they resolve to Fargate through the
   default; keep their reason text in `recommendation.reasons`. Only when the user picks
   option 3 (the Standard override) are they written back as `system_forced` Fargate overrides,
   because the default is EB again and they must not downgrade.

   The threshold is about operability, not cost: the Estimate prices either shape, but a
   large EB-per-formation estate is a worse day-to-day experience than Heroku, which is
   exactly the objection a DX-sensitive customer raises. When `global.dx_priority` is
   `critical`, append one sentence to the presentation regardless of the compute
   target: "Keeping the Heroku workflow depends on the deploy pipeline layer (the
   report's Developer workflow section), not on Beanstalk versus ECS."
5. Derive the recommendation summary, taking the first line that matches:
   - If step 4a or 4b set the Fargate default → `recommendation.value: "ecs-fargate"`, `confidence: "high"` (reasons include the scale reason or the container-signal reason, or both when both fired; `system_forced` rows do not make this `"mixed"` — every row is Fargate). This rule wins over the three below.
   - If all non-release rows recommend EB → `recommendation.value: "elastic_beanstalk"`, `confidence: "high"`
   - If any row is system-forced to Fargate while others remain EB → `recommendation.value: "mixed"`, `confidence: "high"`
   - If the user explicitly chooses all-Fargate, Cluster or EKS below → record that user choice as the default with no system recommendation override, except scaled non-web EB downgrades remain forbidden.

**Present the targets in Heroku terms, then the computed recommendation, then the choices.** A Heroku
user cannot choose between service names; the targets differ in the management model, and
that is what the explanation must make visible. Keep the comparison to the five rows below, keep
each cell to one line, and do not add a cost column: the Estimate phase prices whichever plan is
chosen, and a number here would be a guess. Example wording:

> Ways to run your dynos on AWS. They differ in how much of the platform you take on:
>
> | | Beanstalk Cluster | Beanstalk Standard | ECS Fargate | Amazon EKS |
> | --- | --- | --- | --- | --- |
> | Closest to | Heroku today: push source, the platform runs it, with your environments sharing one cluster | The same, but each environment gets its own EC2 instances | A Heroku app you already ship as an image | Kubernetes you run yourself |
> | You deploy | Source for Beanstalk to build, or an image you have | Source, a Dockerfile, or an image; pipeline generated (Q12d) | An image you build (we generate the build if you have none) | Images plus Kubernetes manifests |
> | You operate | Nothing below the app, and no cluster: Beanstalk runs the Kubernetes cluster, its version and add-ons; Auto Mode sizes the nodes. You never pick a cluster, a version or a machine | Nothing below the app: AWS patches the OS and platform and provisions the load balancer, Auto Scaling, health and logs. You still pick the instance type and scaling bounds | Nothing below the container: no instances, no cluster to size; web dynos get a generated load balancer, HTTPS, auto scaling and logs; a web dyno can use ECS Express Mode, which provisions them, when you keep your current DNS provider (Q10) and the app qualifies (dyno within 4 vCPU / 8 GiB, own Dockerfile, no Private Space) | The cluster: upgrades, nodes, add-ons |
> | A worker at 2+ dynos | Stays here, as replicas | Moves to Fargate: a Standard worker environment holds one instance, and the Worker tier needs an HTTP endpoint fed by SQS | Stays here, as tasks | Stays here, as replicas |
> | Scaling and billing | Replicas bin-packed onto shared nodes, so environments need no instances of their own; the EKS control plane fee and Auto Mode compute are billed, and it is not Free Tier eligible | EC2 instances, billed while they run, idle included — but you can pause an environment to stop its instance charges, which suits a dev or staging copy | Per task vCPU and memory, billed while tasks run | Node groups or Auto Mode, plus the cluster fee |
>
> Beanstalk Cluster is usually the closer match to how Heroku ran your app:
> environments share bin-packed compute instead of each getting its own instances, you
> never choose a machine, and a worker runs at your dyno count as replicas.
>
> Based on your Heroku formations, I recommend:
>
> - `web` → Beanstalk Standard: one load-balanced environment
> - `worker x3` → ECS Fargate: a Standard worker environment holds one instance
> - `clock` → Beanstalk Standard: one instance, no load balancer
>
> Beanstalk remains the default. A formation moves to Fargate only where Standard cannot run it the way it runs on Heroku today; choose option 2 to run all of them on Beanstalk Cluster.
>
> Which compute target plan should we use?
>
> 1. Use this recommendation (default)
> 2. Beanstalk Cluster — a PaaS that runs your application as containers on an Amazon EKS cluster it creates and operates for you. Faster deployments and autoscaling, better utilisation across several environments, and managed OpenTelemetry.
> 3. Beanstalk Standard — a PaaS that runs your application on Amazon EC2 instances it manages for you. Most cost effective for smaller or fewer applications, and the mode to use when a process needs durable local disk
> 4. Use ECS Fargate for all dyno formations (web dynos get a standard ECS service behind a generated ALB with HTTPS, auto scaling and logs; they move to ECS Express Mode, with AWS provisioning those, if you keep your current DNS provider (Q10, default is Route 53), the dyno fits 4 vCPU / 8 GiB, the app ships its own Dockerfile, the app is not in a Private Space and releases are canary (Q12e); workers get standard ECS services)
> 5. Use EKS — team has Kubernetes expertise and wants full K8s control
> 6. EKS acceptable — team can operate K8s, prefers managed node groups to reduce burden
> 7. Set per-formation targets manually

**Row wording for Fargate web formations.** Whenever a `web` row resolves to `ecs-fargate` in the
computed plan (step 4a, or a user choice of option 4), write it as "`web` → ECS Fargate: a standard ECS service behind
a generated load balancer with HTTPS, auto scaling and logs" and append the reason from the step
that set it. Design decides the final `ecs_mode` per formation (`design-mapping.md` 2A), and it
uses ECS Express Mode only when **all** of these hold: `dns_strategy` is `"external"` (a Route 53
cutover needs a Terraform-owned ALB), the dyno fits 4 vCPU / 8 GiB on Fargate, the app is not in a
Private Space, the app ships its own Dockerfile (a CNB-built app never gets Express), and the
release strategy (Q12e) is canary. Q10 (DNS, Batch 2) and Q12e (Batch 3) are both asked **after**
this question, and Q10 defaults to `"route53"`, so the common path is a standard ECS service. Never
write "ECS Express Mode" into a row as the outcome; promise it only as a condition, and only when no
eliminator is already known when Q12c is asked:

- **Fast path:** never mention Express Mode. The fast path applies `dns_strategy: "route53"` after
  Q12c, which rules it out for every web dyno.
- **Full flow:** append "; this becomes ECS Express Mode, with AWS provisioning the load balancer,
  HTTPS, auto scaling and logs, if you keep your current DNS provider (Q10)" **only** when, for that
  formation, (a) `config.dyno_type` maps to `fargate_cpu <= 4096` and `fargate_memory <= 8192` in
  `dyno-fargate-sizing.json` (`eco`, `basic`, `standard-*`, `performance-m`, `private-s`/`-m`,
  `shield-s`/`-m`; `performance-l` and larger map to 16 GiB or more and are out), (b) the app is
  not in a Private Space, and (c) the app runs the `container` stack or is already listed in
  `operational.dockerfile_apps[]` — on an all-container estate every app qualifies; under step 4a with the
  default buildpack path (`containerization_method: "cnb_heroku_builder"`) every buildpack app
  resolves to CNB and does **not** qualify. When any of (a)–(c) fails, write the standard-service
  row as-is and name the condition in one clause ("`performance-l` is above the Express Mode task
  size", "Private Space apps stay behind a Terraform-owned ALB", "buildpack apps are built with
  Cloud Native Buildpacks, which Express Mode does not take").

Worker rows never mention Express Mode. The option 4 text carries the same conditions in short form.

**Comparison facts, for follow-up questions.** Elastic Beanstalk accepts the same inputs Heroku
does (source with a supported runtime, a Dockerfile, or a prebuilt image) and is the entry path
AWS documents for teams leaving Heroku, Render or Railway
([AWS docs](https://docs.aws.amazon.com/solutions/latest/deploy-to-done/migrating-from-comparative-platforms.html)).
ECS Express Mode needs only a container image and two IAM roles and provisions the Fargate
service, ALB with TLS, auto scaling, logs and a default URL; AWS scopes it to stateless HTTP
services, and its canary deployment strategy and load balancer configuration cannot be changed
on the service, which is why a rolling or blue/green release strategy (Q12e) moves a web dyno to
a standard ECS service
([AWS docs](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/express-service-work.html)).
AWS's rule for choosing between them is the management model the team wants, not whether the
workload could run on either: almost every web app could. Do not recommend AWS App Runner.

**Interpret:**

- 1 → write the **computed plan** from steps 3–5, whichever shape it took:
  - neither step 4a nor step 4b fired (40 or fewer non-release formations, and the 4b trigger does not hold: `containerization_status` was not resolved to `"containerized"` before Q12c) → `design_constraints.compute_target: { "default": "elastic_beanstalk", "overrides": [<system_forced Fargate overrides>], "chosen_by": "system_recommended", "recommendation": { "value": "elastic_beanstalk|mixed", "confidence": "high|medium|low", "reasons": [<summary reasons>] } }`
  - step 4b fired and step 4a did not → `design_constraints.compute_target: { "default": "ecs-fargate", "overrides": [], "chosen_by": "system_recommended", "recommendation": { "value": "ecs-fargate", "confidence": "high", "reasons": [<container-signal reason from step 4b>, <system_forced worker reasons, if any>] } }` — no `scale_note`.
  - step 4a **fired** (41 or more, whether or not 4b also fired) → `design_constraints.compute_target: { "default": "ecs-fargate", "overrides": [], "chosen_by": "system_recommended", "recommendation": { "value": "ecs-fargate", "confidence": "high", "reasons": [<scale reason from step 4a>, <container-signal reason from step 4b when 4b also fired>, <system_forced worker reasons, if any>], "scale_note": "{N} formations" } }`. Never write `"default": "elastic_beanstalk"` for an accepted Fargate recommendation — Design resolves the target from `default`/`overrides[]`, so that would silently rebuild the per-formation EB estate the recommendation exists to avoid.
- 2 → `design_constraints.compute_target: { "default": "elastic_beanstalk_cluster", "overrides": [], "chosen_by": "user", "recommendation": { "value": "elastic_beanstalk_cluster", "confidence": "high", "reasons": ["user selected Beanstalk Cluster for every formation"] } }`. Write **no** `system_forced` Fargate overrides for scaled non-web formations on this path: Cluster has no tier distinction and scales a non-web process by replica count, so the step 3 guard does not apply. Carry the computed recommendation's `scale_note` unchanged when step 4a fired. Then, for each `web` formation whose app runs in a Private Space whose `trusted_ip_ranges` are **restricted** (the normalization in `generate-terraform.md` § Trusted IP Ranges: drop `/0` entries; the list is unrestricted only when it contained `0.0.0.0/0`), add an `overrides[]` entry `{ "formation": "<app>:web", "value": "elastic_beanstalk", "reason": "Trusted IP ranges are enforced by the web ACL, which this plan does not attach to a Cluster ALB", "chosen_by": "system_forced" }` and say so in one sentence naming the app. Non-web formations stay on Cluster: they have no load balancer to restrict. Then, for each non-web formation that resolves to Cluster, whose `config.command` is null and whose app ships its own Dockerfile (container stack or `operational.dockerfile_apps`), ask once: "`<app>` `<process>` has no start command on record. A Cluster environment runs the image's default process, so what command starts it? Say _image default_ if the image picks the process itself (for example from `PROCESS_TYPE`)." Write the answer to `design_constraints.cluster_process_commands["<app>:<process>"]` (`image_default` for that reply); leave the key out when the user does not answer. A buildpack app needs no answer: its process is selected by name. When confirming this choice, say once, in one sentence: "This plan attaches no web ACL to Beanstalk Cluster web environments, and there is no generated command cheatsheet or promote workflow." Do not repeat it elsewhere in the question.
- 3 → `design_constraints.compute_target: { "default": "elastic_beanstalk", "overrides": [<system_forced Fargate overrides for every non-web quantity > 1 formation>], "chosen_by": "user", "recommendation": <the computed recommendation from steps 3–5, unchanged — including its value and scale_note when step 4a fired> }`, and `recommendation.reasons` MUST include "user selected Beanstalk Standard for every formation it fits". This is the explicit Standard override and the **only** path that writes the step 3 overrides: a Standard default cannot hold a scaled non-web formation, so each one moves to Fargate here. It is also the only path that keeps a Standard default above the 40-formation threshold, and the preserved recommendation lets the report say which computed plan was declined.
- 4 → `design_constraints.compute_target: { "default": "ecs-fargate", "overrides": [], "chosen_by": "user", "recommendation": { "value": "ecs-fargate", "confidence": "high", "reasons": ["user selected direct managed containers for all dyno formations"] } }`
- 5 → `design_constraints.compute_target: { "default": "eks-managed", "overrides": [], "chosen_by": "user", "recommendation": { "value": "eks-managed", "confidence": "high", "reasons": ["user selected Kubernetes control"] } }`
- 6 → `design_constraints.compute_target: { "default": "eks-or-ecs", "overrides": [], "chosen_by": "user", "recommendation": { "value": "eks-or-ecs", "confidence": "medium", "reasons": ["user can operate Kubernetes but prefers managed node groups"] } }`
- 7 → ask a short follow-up listing each formation and write `overrides[]` for user-selected deviations from the default. Do not allow `elastic_beanstalk` (Standard) for scaled non-web formations unless the user first changes the Heroku quantity to 1 or accepts a manual non-generated exception; generated artifacts must keep those formations on Fargate or `elastic_beanstalk_cluster`, either of which preserves horizontal non-web capacity.

**Default:** 1 — use the computed recommendation. "I don't know", a skipped question, "use defaults for the rest" and the fast path all map to 1 — the computed plan, including the Fargate default when step 4a or 4b fired (the 4b trigger holds on the fast path whenever extraction resolved `containerization_status` to `"containerized"`) — never to a blind EB-only default.

**Design impact:** Design resolves each formation from `compute_target.default` plus matching `overrides[]`. `"elastic_beanstalk"` (Standard): EB-compatible web dynos map to LoadBalanced EB environments; persistent non-web dynos with `quantity == 1` map to SingleInstance WebServer environments; persistent non-web dynos with `quantity > 1` map to Fargate to preserve horizontal worker count. `"elastic_beanstalk_cluster"`: every non-release formation maps to one Cluster environment (`tier Name=Cluster,Type=EKS`) with `load-balancer-type` `ALB` for `web` and `None` for non-web, and `quantity` becomes the replica count it runs at, so no formation is forced off this target. `"ecs-fargate"` maps formations to Fargate services. `"eks-managed"` or `"eks-or-ecs"` maps formations to EKS Deployments. Non-formation resources (Postgres, Redis, Kafka, add-ons) are unaffected.

**Fir intent precedence:** If Q11 (Fir intent = "self_managed_eks_ecs") and Q12c conflict, the compute target plan takes precedence for non-Fir formations. Fir workloads remain deferred in v1 regardless of this setting.

**Beanstalk Cluster facts:** Cluster is `compute_target` value
`elastic_beanstalk_cluster` (`tier Name=Cluster,Type=EKS`, generally available), offered as
option 2 and designed and priced like any other target. Generate emits the deploy workflow or CLI steps, the data-store access rules and the custom-domain DNS and TLS steps. What it does not emit: a web ACL for a Cluster web environment, a command cheatsheet, and a promote workflow. Nothing recommends Cluster automatically yet; it stays a user choice until more Cluster deployments are observed. It is the Cluster column
of the comparison table above, and this note is the detail behind that column — keep the two
consistent when either changes. One environment per process type still applies: Cluster
shares the cluster, not the environments, so the environment count is the same as Standard
and only the instance footprint changes. Never say or imply that choosing Cluster reduces
the number of environments.

Use these points when the user asks about Cluster, when the plan resolves any formation to
it, or when they are weighing it against Standard. They come from AWS's public
documentation, the service's own configuration options, and the launch blog post; say which
of the three a figure comes from:

- Fit: stateless container replicas only. Local disk is lost on restart, so persistent
  non-web dynos need external storage first. Windows/.NET Framework on IIS and apps that
  cannot be containerized stay on Standard. A single application also cannot offset the
  flat EKS control plane fee and the EKS Auto Mode premium through bin packing, because
  there is nothing to pack it with, so a small single-app estate is a better fit for
  Standard. The launch blog post — not the documentation — puts that crossover at about
  $500/month of spend; attribute the figure to the blog post if you cite it, because no
  AWS documentation states it.
- Cost: no Beanstalk charge, but the EKS control plane, EKS Auto Mode compute, ECR and
  CloudWatch are billed, and it is not Free Tier eligible. Environments in the same
  account with the same subnet set share one cluster; a different subnet set creates and
  bills a separate cluster. AWS describes separating production from development as a
  common reason to use different subnet sets, so a prod plus staging setup can mean two
  clusters unless the user accepts one shared cluster. Private subnets need a NAT
  gateway or equivalent outbound route.
- Isolation: Beanstalk blocks network traffic between environments on a shared cluster by
  default, with no option that turns it off, and three `ingress-*` options permit specific
  environments or groups when they do need to talk. What a shared cluster does not
  separate: the control plane, the nodes unless `node-pool` is set, and outbound traffic,
  which no option restricts. That makes it soft multi-tenancy, so environments for
  different end customers, or under a compliance regime that needs infrastructure
  separation, belong on separate subnet sets.
- Setup: one environment per Heroku process type, with `load-balancer-type=None` for
  workers and internal services. The subnets and the cluster, node and observability
  roles cannot be changed after creation — Beanstalk rejects such an update rather than
  moving the environment, so changing either means a new environment and a CNAME swap.
  The first environment takes 15 to 20 minutes because the cluster is created, and the
  cluster is deleted up to 3 hours after the last environment is terminated.
- Cluster lifecycle, all service-managed: Beanstalk picks the Kubernetes version when it
  creates the cluster and that version is fixed for the cluster's life, so an environment
  joining an existing cluster runs the version that cluster already has. Beanstalk
  installs and pins the add-ons the environment relies on and applies a new pinned
  version during a later environment create or update — the customer does not plan or
  apply it. Changing the cluster outside Beanstalk operations causes drift: Beanstalk
  pauses maintenance, stops placing new environments on it, and updates to the
  environments already on it fail until the change is reverted. Tell a customer who plans
  to manage the cluster with `kubectl` or Terraform that this is the cost.
- Images: an application version carries either source for Beanstalk to build or an image
  that already exists — exactly one, never both. For a source build, supply a source
  bundle in S3 and a build type of `docker` (a Dockerfile in the source) or `buildpack`
  (Cloud Native Buildpacks, with the builder named explicitly, because Beanstalk does not
  detect one). Source builds run on CodeBuild, so they work only in Regions where
  CodeBuild is available; elsewhere supply a prebuilt image. A prebuilt image can live in
  ECR or any registry that allows an unauthenticated pull; private images need ECR, which
  the environment's node role authenticates to. The image architecture (default `amd64`)
  must match the environment's `arch` option.
- Not covered here: Terraform generation, because the AWS provider cannot express a
  Cluster environment. `aws_elastic_beanstalk_environment` validates `tier` to
  `WebServer` or `Worker` only and rejects the Cluster tier, and
  `aws_elastic_beanstalk_application_version` has no way to name a container image or ask
  Beanstalk to build one (checked against provider 6.74.0). Cluster environments are
  created through the console, the AWS CLI, the API, or the official
  `aws-actions/aws-elasticbeanstalk-deploy` GitHub Action, which creates the application
  and environment when they do not exist (`create-environment-if-not-exists`, default
  true), sets the Cluster tier, and takes either `image-uri` for a prebuilt image or
  `build-configuration` carrying the `ImageConfiguration.Build` settings for a source
  build; the Cluster path also needs `cluster-role`, `node-role` and
  `observability-role`, and is mutually exclusive with `solution-stack-name` and
  `platform-arn`. The Elastic Beanstalk team is working on Terraform support for Cluster
  environments; until it ships in a released provider version, do not generate Terraform
  for them.

#### Q12d — Elastic Beanstalk Deployment Mechanism

> _**Generate-time question.** Fires when the resolved compute target plan includes either Beanstalk mode: `design_constraints.compute_target.default` is `"elastic_beanstalk"` or `"elastic_beanstalk_cluster"`, the field is absent, or any per-formation override resolves to either. **Offer option 2 only for Standard formations.** CodePipeline cannot deploy a Cluster environment: its deploy stage hands a source tree to a Beanstalk platform, which a Cluster environment does not have. A Cluster-only plan is therefore offered options 1 and 3 alone, and an answer of 2 is invalid — re-ask with that sentence. For a mixed plan the answer applies to the Standard formations. The Cluster formations take option 1 or 3 as answered, and **when the answer is 2 they take option 1**: one `eb_deploy_method` value cannot carry two answers, so CodePipeline for the Standard formations means the GitHub Actions workflow for the Cluster ones. Say so when asking. When it fires it is **not asked in Clarify** — the default below is written with `chosen_by: "default"` and `Q12d` is listed in `metadata.questions_deferred_to_generate`; it is asked for real at the Decision gate's **[C] Generate** (`estimate-assemble.md` § Confirm execution choices). Only Generate reads `eb_deploy_method`._
>
> How do you want to deploy code changes to Elastic Beanstalk?
>
> 1. GitHub Actions — deploy from a workflow in your own GitHub repository using OIDC role assumption, no AWS-managed pipeline (default). Needs your application code in a GitHub repository: a Heroku app pushed only to `git.heroku.com` has none, and that code has to live somewhere before this path works
> 2. AWS CodePipeline — AWS-managed pipeline triggered on GitHub push; requires one-time GitHub connection authorization in the AWS console
> 3. Manual CLI — no automated pipeline, and no GitHub repository needed; deploy via the EB/AWS CLI as documented in `MIGRATION_GUIDE.md`

**Interpret:**

- 1 → `design_constraints.eb_deploy_method: { "value": "github_actions", "chosen_by": "user" }`
- 2 → `design_constraints.eb_deploy_method: { "value": "codepipeline", "chosen_by": "user" }`
- 3 → `design_constraints.eb_deploy_method: { "value": "manual", "chosen_by": "user" }`

**Default:** 1 → `design_constraints.eb_deploy_method: { "value": "github_actions", "chosen_by": "default" }`

**Validate (CNB):** when `operational.containerization_method` is `"cnb_heroku_builder"` and any app with an EB formation in the resolved compute plan resolves to CNB per app (inventory `stack` other than `"container"` **and** not listed in `operational.dockerfile_apps[]` — the same per-app rule as `generate-terraform.md` Step 5.5 § "Containerization method per app"), option 2 is **not offered**. An estate whose only CNB apps run on Fargate while every EB app has a Dockerfile keeps option 2: CodePipeline deploys those Dockerfile apps and `pipeline.tf` is emitted for them. Present only options 1 and 3 and add: "CodePipeline is unavailable for buildpack apps: its deploy stage hands the source tree straight to Elastic Beanstalk with no build step, so there is no image and no `Dockerrun.aws.json` to deploy. GitHub Actions builds the image with `pack`; the manual path documents the same steps." An answer of 2 in that case is invalid — re-ask with that sentence; never store `codepipeline` alongside CNB. Generate halts on the combination if a stale preferences file carries it.
**Generate impact:** `"github_actions"` emits `.github/workflows/deploy-eb.yml` (the `pack`/Dockerrun variant for CNB apps; one `deploy-eb-<eb_app_slug>.yml` per app when two or more apps run on Elastic Beanstalk) and the approval-gated `promote.yml` (the `pipelines:promote` equivalent); `"codepipeline"` emits `terraform/pipeline.tf` (Dockerfile apps only); `"manual"` emits neither automation artifact and keeps the CLI path in `MIGRATION_GUIDE.md` (with a `pack build` + Dockerrun bundle variant for CNB apps).

---

### Batch 2: Data / Network

#### Q6 — Database HA Preference

> _Fires only when Heroku Postgres add-on is present in inventory._
>
> For your PostgreSQL database(s), what high-availability configuration do you want on AWS?
>
> 1. Single-AZ — matches typical Heroku standard plans, lowest cost
> 2. Multi-AZ — automatic failover to standby replica (RDS Multi-AZ)
> 3. Multi-AZ HA — Aurora with read replicas and fast failover
> 4. Match global availability posture — use same tier as Q3 answer

**Interpret:**

- 1 → `database_ha: "single-az"`
- 2 → `database_ha: "multi-az"`
- 3 → `database_ha: "multi-az-ha"`
- 4 → `database_ha: <value from Q3 availability>`

**Default:** 4 → matches Q3 availability answer

**Design impact:**

- `single-az` or `multi-az` → RDS PostgreSQL
- `multi-az-ha` → Aurora PostgreSQL

---

#### Q6d — Database Sizing Basis

> _Fires only when at least one Heroku Postgres database is a right-sizing candidate under
> the rule below. Show the list first:_
>
> These databases are on plans far larger than the data they hold:
>
> | Database | Plan | Plan storage | Data | Used | Fitting plan |
> | --- | --- | --- | --- | --- | --- |
> | `<heroku_app>` | `<plan>` | `<storage>` | `<data_size_gb> GB` | `<pct>%` | `<fitting_plan>` |
>
> The fitting plan is chosen by storage only; a plan sized for memory, connections or
> query load may be correct as it is. How should we size their AWS targets?
>
> 1. From measured data, with 2× headroom — the AWS instance and storage match what the database actually holds. Pick this if the plan was chosen for storage, or you intend to right-size before moving.
> 2. From the current Heroku plan (default) — match plan RAM and storage one-for-one. Pick this if the plan was chosen for query load or cache size, not data volume, or if you are not sure.

**Right-sizing rule** (the one rule set shared by this question, Design 2B step 2a and the
Estimate's right-sizing candidates — change it here and nowhere else):

- `plan_storage_gb` is the plan's **Storage** column in
  `references/shared/heroku-pricing-cache.md` (never `storage_gb` from
  `knowledge/design/postgres-rds-sizing.json`, which exists for AWS row lookup and may
  differ for some plans). A Storage cell in TB is converted at **1 TB = 1024 GB**
  (so `1 TB` = 1024, `1.5 TB` = 1536, `2 TB` = 2048), which matches the cache's `768 GB`
  rows as 0.75 TB; a cell in GB is used as written.
- Assess only `heroku-postgresql` add-ons with `data_size_gb > 0` and `pg_role` other than
  `"follower"` (a missing `pg_role` is treated as a leader). Skip Advanced-tier add-ons
  (`tier: "advanced"`, usage-billed) and treat `data_size_gb` absent or `≤ 0` as "no
  measurement" — such a database is never a candidate.
- `utilization_pct = data_size_gb / plan_storage_gb × 100`, compared against 25 **before**
  rounding; record it rounded to 2 decimal places.
- `fitting_plan` = within the same plan family (`essential-*`, `standard-*`, `premium-*`,
  `private-*`, `shield-*`; legacy `hobby-*` is assessed as its `essential-*` successor),
  the row with the smallest Storage that is `≥ data_size_gb × 2`. When two rows in the
  family have the same Storage, pick the one with the lower `$/month` (the pricing cache has
  such ties, for example `premium-l-6` and `premium-7`, both 2 TB; the lower price wins). Never pick
  a row with more Storage than the current plan: if no smaller or equal row fits,
  `fitting_plan` is the current plan.
- A database is a **candidate** when `utilization_pct ≤ 25` AND `fitting_plan != plan`.
  A database whose fitting plan is its own plan (for example a `*-0` plan, or a `*-2`
  plan holding 32–64 GB) is not a candidate and is not listed.
- No RDS storage minimum applies here; the 20 GB floor applies only to the allocated AWS
  storage in Design 2B step 6.

**Interpret:**

- 1 → `preferences.data.database_sizing_basis: "measured"`, `sources.Q6d: "user"`
- 2 → `preferences.data.database_sizing_basis: "plan"`, `sources.Q6d: "user"`
- Either way write `preferences.data.rightsizing_candidates_shown[]` = the `resource_id` of
  every database in the table above. Design applies the measured basis to these add-ons
  only, so the user never has a database re-sized that they did not see.

**Default:** 2 → `database_sizing_basis: "plan"`. The measured basis re-selects the sizing
row, which changes the instance class as well as the storage, and one point-in-time
`data_size_gb` is no evidence about CPU, memory, connections or query load (the shared
cost-appetite rule: right-size only where utilization data supports it). So `measured` is
written only when `sources.Q6d` is `"user"`: a skipped question, "use defaults for the
rest", or the fast path all write `plan` (fast path: record `Q6d` in
`metadata.questions_defaulted` when it would have fired). The candidates are still listed
by the Estimate either way.

**Design impact:** `measured` makes Design step 2B look the sizing row up by required storage
instead of by plan name (2B step 2a), for the add-ons in `rightsizing_candidates_shown`
only. `plan` keeps the plan-name lookup. Either way the Estimate lists the candidates as
Heroku-side right-sizing candidates.

---

#### Q6b — Migration Approach

> _Fires only when Heroku Postgres add-on is present in inventory._
>
> How do you want to phase the migration?
>
> 1. Full cutover — migrate database and application together in one maintenance window
> 2. Data-first (interim cutover) — migrate database to AWS first, keep application on Heroku temporarily while you containerize and prepare compute migration
>
> ⚠️ Note: Option 2 requires interim network access from Heroku to your RDS instance, granted to a bounded allowlist of addresses (never the open internet) with TLS enforced first — via Private Space VPC peering or stable outbound IPs, or a static-egress proxy add-on on the Common Runtime. Heroku is in sustaining engineering — hybrid operation should be bounded to weeks, not quarters.

**Interpret:**

- 1 → `migration_approach: "full_cutover"`
- 2 → `migration_approach: "interim_cutover_data_first"` — also triggers follow-up for target exit date

**If 2 selected, immediately ask:**

> When do you plan to complete the full migration (move compute off Heroku)?
> Please provide a target date (YYYY-MM-DD format).

Validate: must be valid ISO 8601 date, must be in the future.

**On valid date:** Set `target_exit_date: "<date>"`, `interim_cutover: true`, `ktlo_warning: "Heroku is in sustaining engineering. Hybrid operation should be bounded to weeks, not quarters."`

**Default:** 1 → `migration_approach: "full_cutover"`

**Design impact:** Option 2 triggers the interim database exposure section in MIGRATION_GUIDE.md (TLS prerequisite gate, then a scoped CIDR allowlist applied via Terraform), a Platform Risk callout, and post-migration lockdown emphasis.

---

#### Q6c — Database Migration Method

> _**Generate-time question.** Fires only when a Heroku Postgres add-on is present in inventory. When it fires it is **not asked in Clarify** — the size-derived default below is written and `Q6c` is listed in `metadata.questions_deferred_to_generate`; it is asked for real at the Decision gate's **[C] Generate** (`estimate-assemble.md` § Confirm execution choices), with the size estimate on the prompt. Only `generate-docs.md` reads `migration_method`._
>
> How would you like to migrate your PostgreSQL data to AWS?
>
> Estimated database size: ~[`data_size_gb` from live `pg:info` when captured; otherwise the postgres plan table's max storage, labelled "plan maximum — your actual data may be much smaller"]
> (If you know your actual database size, tell me and I'll adjust the recommendation.)
>
> 1. pg_dump / pg_restore — simplest method, requires application downtime during migration (recommended for databases under ~10GB)
> 2. AWS DMS (Database Migration Service) — bulk migration with shorter downtime window for large databases (recommended for databases over ~10GB)
>    ⚠️ Note: DMS cannot do continuous replication with Heroku Postgres (Heroku does not grant the REPLICATION role). This is a one-time bulk copy with a final cutover window.
> 3. Bucardo — trigger-based replication for near-zero downtime (requires additional EC2 infrastructure)
> 4. WAL-G — WAL-based replication for minimal downtime on large databases (requires additional EC2 infrastructure)

**Interpret:**

- 1 → `migration_method: "pg_dump_restore"`
- 2 → `migration_method: "dms"`
- 3 → `migration_method: "bucardo"`
- 4 → `migration_method: "wal_g"`

**Default:** 1 → `migration_method: "pg_dump_restore"`

**Size-based recommendation logic:**

- If estimated DB size < 10GB → recommend 1 (pg_dump_restore)
- If estimated DB size ≥ 10GB and user accepts brief downtime → recommend 2 (dms)
- If user requires near-zero downtime regardless of size → recommend 3 or 4

**Estimating size:** Prefer the live-captured `data_size_gb` from `heroku pg:info` when the inventory carries it (`db_size_source: "live_capture"`). Otherwise use the postgres plan table's maximum storage capacity for the detected plan tier (`db_size_source: "plan_derived"`). **Note: the plan-derived figure is an upper-bound estimate — your actual database may be much smaller than the plan allows.** If your actual data is well below the plan maximum (e.g., 2 GB actual on a 64 GB plan), override downward to get a more appropriate method recommendation. If user provides actual size, use that instead and record `source: "user_override"` for the size estimate.

**Design impact:** Determines which data migration procedure section appears in MIGRATION_GUIDE.md. DMS selection triggers the CDC limitation warning.

---

#### Q7 — Redis HA

> _Fires only when Heroku Redis (Key-Value Store) add-on is present in inventory._
>
> Should your Redis cluster on AWS include Multi-AZ with automatic failover?
>
> 1. Yes — Multi-AZ with automatic failover (higher availability, ~2x cost)
> 2. No — single-node, no replication (matches Heroku mini/premium-0 without HA)

**Interpret:**

- 1 → `redis_ha: true`
- 2 → `redis_ha: false`

**Default:** 1 → `redis_ha: true` (if source plan has HA enabled), otherwise 2 → `redis_ha: false`

---

#### Q8 — Kafka Retention

> _Fires only when Heroku Kafka (Apache Kafka on Heroku) add-on is present in inventory._
>
> How long should Kafka messages be retained on AWS MSK?
>
> 1. 1 day — minimal retention, lowest storage cost
> 2. 3 days — short-term replay
> 3. 7 days — standard retention (matches Heroku default)
> 4. 14 days — extended replay window
> 5. 30 days — long retention for analytics/audit
> 6. Custom — specify number of days

**Interpret:**

- 1 → `kafka_retention_days: 1`
- 2 → `kafka_retention_days: 3`
- 3 → `kafka_retention_days: 7`
- 4 → `kafka_retention_days: 14`
- 5 → `kafka_retention_days: 30`
- 6 → `kafka_retention_days: <user value>` (validate: integer 1–365)

**Default:** 3 → `kafka_retention_days: 7`

---

#### Q9 — VPC Subnet IDs

> _Fires only when Private Space with VPC peering is detected AND subnet IDs are not available from the API._
>
> Your Heroku Private Space has VPC peering configured. I need your AWS subnet IDs to reference the existing VPC instead of creating a new one.
>
> Please provide 1–6 subnet IDs (comma-separated) in the format: `subnet-xxxxxxxxxxxxxxxxx`
>
> Example: `subnet-0a1b2c3d4e5f67890, subnet-1a2b3c4d5e6f78901`

**Interpret:** Parse comma-separated values, trim whitespace, validate each matches `^subnet-[0-9a-f]{17}$`.

**Validation:** If any ID does not match the format, reject and re-prompt:

> "Invalid subnet ID format. Expected format: `subnet-xxxxxxxxxxxxxxxxx` (subnet- followed by 17 hexadecimal characters). Please provide 1–6 valid subnet IDs."

**Accept:** 1–6 valid subnet IDs → `subnet_ids: [<validated array>]`

---

#### Q9b — VPC ID

> _Fires only when VPC peering is detected but the VPC ID could not be found in Terraform._
>
> I detected VPC peering for your Private Space but couldn't find the AWS VPC ID in your Terraform files. Please provide your existing AWS VPC ID.
>
> Format: `vpc-xxxxxxxxxxxxxxxxx`

**Interpret:** Validate matches `^vpc-[0-9a-f]{17}$`.

**Validation:** If format doesn't match, reject and re-prompt:

> "Invalid VPC ID format. Expected format: `vpc-xxxxxxxxxxxxxxxxx` (vpc- followed by 17 hexadecimal characters). Please provide your existing AWS VPC ID."

**Accept:** Valid VPC ID → `existing_vpc_id: "<validated value>"`

---

#### Q10 — DNS Strategy

> How do you want to manage DNS for your migrated services?
>
> 1. Route 53 — migrate DNS to AWS for full integration (health checks, failover routing)
> 2. External DNS — keep current DNS provider, update records manually during cutover

**Interpret:**

- 1 → `dns_strategy: "route53"`
- 2 → `dns_strategy: "external"`

**Default:** 1 → `dns_strategy: "route53"`

---

### Batch 3: Operational / Conditional

#### Q11 — Fir Intent

> _Fires ONLY when at least one app has `heroku_generation == "fir"` in the inventory._
>
> I detected Fir-generation app(s) in your Heroku account. Fir runs on Kubernetes with ARM/Graviton and Cloud Native Buildpacks — these workloads may already run on AWS infrastructure, which can reduce your compute migration lift.
>
> What's your compute migration intent for these Fir workloads?
>
> 1. Exit Heroku entirely — re-platform all Fir workloads to AWS (ECS/Fargate, standard containers)
> 2. Self-managed EKS/ECS — move to Kubernetes or ECS on AWS with your own orchestration

**Interpret:**

- 1 → `fir_intent: "exit_heroku"`
- 2 → `fir_intent: "self_managed_eks_ecs"`

**Default:** 1 → `fir_intent: "exit_heroku"`

**Note:** Cutover timing (full vs data-first) is handled by the migration_approach question (Q6b), not this question. This question only determines the compute destination for Fir workloads.

**Design impact:** Both options result in full Fir workload migration to AWS. Option 2 indicates the user wants to manage their own Kubernetes/ECS orchestration rather than using the skill's standard Fargate mapping.

---

#### Q12e — Release Strategy for Fargate Web Formations

> _Fires when the resolved Q12c plan routes at least one `web` formation to `ecs-fargate` AND `dns_strategy` is `"external"`. Skipped (defaulted to `canary`) when no web formation lands on Fargate; skipped as N/A when `dns_strategy` is `"route53"`, because the generated Route 53 cutover needs a Terraform-owned ALB and that already forces standard ECS services, and when a Private Space is detected, because its restricted inbound rules keep tasks in private subnets behind a Terraform-owned ALB (`design-mapping.md` 2A `private_space`)._

Ask:

> How do you release new versions of your web dynos?
>
> 1. Progressive / canary rollouts are fine (default — web dynos use ECS Express Mode)
> 2. Rolling updates — replace tasks in place, no traffic shifting
> 3. Blue/green — separate environment and an explicit cutover (Heroku pipelines + preview apps map here)

**Interpret:**

- 1 → `design_constraints.release_strategy: "canary"` — Fargate web formations get `aws_config.ecs_mode: "express"`
- 2 → `design_constraints.release_strategy: "rolling"` — standard ECS service, rolling deployment controller
- 3 → `design_constraints.release_strategy: "blue_green"` — standard ECS service with CodeDeploy blue/green

**Default:** 1 (`canary`). Heroku's `web` process type is the shape signal (`http_service`); non-web process types are `worker` and never use Express Mode, so no shape question is asked.

#### Q12b — Containerization Status

> Is your application already containerized (has a Dockerfile)?
>
> 1. Yes — Dockerfile exists, ready for AWS compute deployment
> 2. No — uses Heroku buildpacks only, no Dockerfile yet
> 3. Partial — some services have Dockerfiles, others use buildpacks

**Interpret:**

- 1 → `containerization_status: "containerized"`
- 2 → `containerization_status: "buildpack_only"`
- 3 → `containerization_status: "partial"`

**Default:** 2 → `containerization_status: "buildpack_only"`

**Follow-up when the answer is 3 (`partial`) — which apps have a Dockerfile:** list the
inventory `apps[].app_name` values and ask which of them already have a Dockerfile in their
repository. Pre-select every app whose inventory `stack` is `"container"` (Heroku only
runs those from a Dockerfile) and let the user add any app that still runs a buildpack
stack (`heroku-22`/`-24`/`-26`) but has a Dockerfile prepared for the migration:

> Which apps already have a Dockerfile? (Container-stack apps are included automatically;
> add any app whose repository has a Dockerfile even though it still runs a Heroku
> buildpack stack today.)
>
> `<app-a>`, `<app-b>`, …

Store the confirmed names as `operational.dockerfile_apps: ["<app>", …]`. Validate: every
name is an inventory `apps[].app_name`, every `container`-stack app is included, and the list is
neither empty nor every app (otherwise the answer is really 1 or 2 — re-ask Q12b with that
hint). Write the array only when `containerization_status` is `"partial"`. The inventory
`stack` is a source fact about what Heroku runs today; this array is the user's confirmed
per-app Dockerfile status, and Generate resolves the method per app from
`stack == "container"` **or** membership here (`generate-terraform.md` Step 5.5
§ "Containerization method per app"). It is not asked on the fast path (which defaults
Q12b to `buildpack_only`).

**Design impact:** Options 2 and 3 trigger the containerization-method question (Q12f) and a "Containerization Prerequisites" section in the MIGRATION_GUIDE.md — Procfile→Dockerfile guidance for common buildpacks (Ruby, Node.js, Python, Go, Java) when Q12f is `dockerfile`, `pack`/Heroku-builder guidance when it is `cnb_heroku_builder`. Does not change design mappings. EB and Fargate Docker paths both require a Dockerfile/source bundle; EKS also requires containerization.

---

#### Q12f — Containerization Method

> _Fires only when Q12b is `buildpack_only` or `partial`._
>
> Your apps are built by Heroku buildpacks today. AWS compute runs container images, so
> each app needs one. Two ways to get there:
>
> 1. Cloud Native Buildpacks with the Heroku builder (recommended) — `pack build` with
>    the Heroku builder image that matches the app's stack (`heroku/builder:22`, `:24` or `:26`) produces a container image using the same buildpacks Heroku
>    uses, from the same source, with no Dockerfile. The Procfile process types become
>    the image's processes. The generated deploy workflow does this for every app.
> 2. Write a Dockerfile per app — full control over the base image and build; one file
>    to author and maintain for each app.

**Interpret:**

- 1 → `containerization_method: "cnb_heroku_builder"`
- 2 → `containerization_method: "dockerfile"`

**Default:** 1 → `containerization_method: "cnb_heroku_builder"`. When Q12b is
`containerized`, write `containerization_method: "dockerfile"` without asking.

**Scope in a `partial` estate:** the answer covers the **apps without a Dockerfile only**.
The apps the Q12b follow-up stored in `operational.dockerfile_apps[]` (every
`container`-stack app plus any buildpack-stack app whose repository already has a
Dockerfile) keep their Dockerfile; Generate resolves them to `"dockerfile"` per app
regardless of this value (`generate-terraform.md` Step 5.5 § "Containerization method per
app": `stack == "container"` or listed in `dockerfile_apps`) and never runs `pack build`
for them. Say so when Q12b is `partial`, naming them: "`<dockerfile_apps>` keep their
Dockerfiles; this choice is for the remaining buildpack apps."

**Registry constraint:** the CNB deploy path publishes to and pulls from Amazon ECR
(`pack build --publish`, EB instance role with ECR read access). Option 1 therefore
requires Q12 → `ecr`; Q12 enforces this.

**Design impact:** `cnb_heroku_builder` makes Generate emit `pack build` instead of
`docker build` in each buildpack app's deploy workflow and Fargate build steps, an
`ecr.tf` with one repository per buildpack app, and Elastic Beanstalk `Dockerrun.aws.json`
bundles that reference the image in ECR with `Entrypoint: /cnb/process/<process_type>`
selecting the process. The Containerization Prerequisites section of `MIGRATION_GUIDE.md`
then explains `pack` instead of Procfile-to-Dockerfile patterns. Q12d loses its
CodePipeline option for CNB apps (the pipeline has no build stage). This is unrelated to
Fir-generation detection: Fir apps stay detect-only; this option concerns how Cedar apps
are containerized for AWS.

---

#### Q12 — Container Registry

> Where should container images be stored for your containerized workloads?
>
> 1. Amazon ECR — fully integrated with ECS/Fargate override paths, no cross-account config needed
> 2. Existing registry — you already have a container registry (Docker Hub, GitHub Container Registry, etc.)

**Interpret:**

- 1 → `container_registry: "ecr"`
- 2 → `container_registry: "external"`

**Default:** 1 → `container_registry: "ecr"`

**Validate (CNB):** when Q12f (containerization method) stored `containerization_method: "cnb_heroku_builder"`, option 2 is **not offered**. Present option 1 with: "Your buildpack apps are built by `pack` and published to ECR; Elastic Beanstalk and Fargate pull them with their ECR permissions. An existing registry is not supported for that path — choose a Dockerfile in Q12e if you need one." An answer of 2 in that case is invalid — re-ask with that sentence and never store `external` alongside `cnb_heroku_builder`. Generate halts on the combination if a stale preferences file carries it (`generate-terraform.md` Step 5.5), so the contradiction is resolved here, before it is written.

**Validate (Cluster):** when `design_constraints.compute_target` resolves any formation to `elastic_beanstalk_cluster`, option 2 is **not offered** either: the Cluster workflow and guide push one image per process type to ECR only. Present option 1 with: "Beanstalk Cluster images are built in CI and pushed to ECR; an existing registry is not supported for that path." Never store `external` alongside a Cluster formation.

---

#### Q13 — Log Retention

> How long should application logs be retained in CloudWatch Logs?
>
> 1. 7 days — short retention, lowest cost
> 2. 14 days — standard short-term
> 3. 30 days — typical production retention
> 4. 90 days — extended for debugging and compliance
> 5. 365 days — long-term compliance/audit
> 6. Custom — specify number of days

**Interpret:**

- 1 → `log_retention_days: 7`
- 2 → `log_retention_days: 14`
- 3 → `log_retention_days: 30`
- 4 → `log_retention_days: 90`
- 5 → `log_retention_days: 365`
- 6 → `log_retention_days: <user value>` (validate: integer 1–3653)

**Default:** 3 → `log_retention_days: 30`

Any value 1–3653 is stored as given. Elastic Beanstalk's `aws:elasticbeanstalk:cloudwatch:logs`
`RetentionInDays` accepts only 1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365, 400, 545, 731,
1827, 3653, so for a custom value Generate writes the smallest accepted value that is >= the
preference (2 → 3, 45 → 60); choices 1–5 are accepted as-is. Tell the user when their custom
value will be rounded up this way.

---

#### Q14 — Alerting Preference

> How do you want to handle alerting and on-call notifications?
>
> 1. CloudWatch Alarms + SNS — native AWS alerting (email, SMS, Lambda triggers)
> 2. PagerDuty — integrate with existing PagerDuty setup
> 3. OpsGenie — integrate with existing OpsGenie setup
> 4. None for now — I'll configure alerting later

**Interpret:**

- 1 → `alerting: "cloudwatch"`
- 2 → `alerting: "pagerduty"`
- 3 → `alerting: "opsgenie"`
- 4 → `alerting: "none"`

**Default:** 1 → `alerting: "cloudwatch"`

---

#### Q15 — Cost Optimization Aggressiveness

> How aggressively should we optimize for cost vs. operational safety?
>
> 1. Conservative — match current capacity closely, prioritize stability over savings
> 2. Balanced — reasonable right-sizing with safety margins (recommended)
> 3. Aggressive — minimize cost, accept tighter margins and potential scaling events

**Interpret:**

- 1 → `cost_optimization: "conservative"`
- 2 → `cost_optimization: "balanced"`
- 3 → `cost_optimization: "aggressive"`

**Default:** 2 → `cost_optimization: "balanced"`

---

#### Q16 — Heroku Contract (Enterprise order form)

> _Fires when the inventory has no invoice: `billing_profile` absent or `null`, or `billing_profile.available` is anything but `true`._
>
> Do you have a Heroku Enterprise contract or order form? If so, share the committed
> lines (totals only — no unit prices needed): term start and end, and the total for
> each of: dyno units, add-on credits, support plan, Private Spaces, Connect rows,
> anything else. Say "none" if you pay list price month to month.

**Why:** discovery prices what the CLI can see at list rates. An Enterprise contract
commits spend that discovery cannot see (support, credits, headroom, apps outside the
CLI's view). Without the contract the Heroku baseline looks too low and the AWS
saving looks too high; with it the Estimate can reconcile the two and say which
part of the gap is scope and which is price.

**Interpret:** write `preferences.commercial.heroku_contract`:

```json
{
  "term_start": "YYYY-MM-DD",
  "term_end": "YYYY-MM-DD",
  "lines": [
    {
      "category": "dynos|addon_credits|support|private_spaces|connect|other",
      "label": "<as written on the order form>",
      "total_usd": 0,
      "months": 12
    }
  ],
  "prior_term_annual_usd": null
}
```

- A line that spans the whole term (e.g. support, Private Spaces) gets `months` equal
  to the term length; a per-year line gets `12`. Monthly run-rate is
  `total_usd / months`, computed in the Estimate, not here.
- Record totals exactly as given. Do NOT ask for or record unit prices, quantities,
  discounts, or the counterparty's name.
- "none" / no contract → omit `preferences.commercial` entirely.

**Default:** omitted (no contract) — the Estimate then shows the discovered baseline
only.

---

#### Q17 — AWS Activate credits

**Presentation:** Ask Q17 as its own short follow-up **after** the technical questions
are answered — on the full flow after the Batch 3 answers, on the fast path after the
last fast-path question — never mixed into a numbered technical batch. It is a funding
question, not a technical one; separating it keeps the technical batch focused and
makes clear that skipping it never affects the architecture (only the credits
guidance). One-line lead-in: "Last one, and it's about money rather than tech:".

**Rationale:** AWS Activate credits apply to the AWS infrastructure this migration
stands up (compute, RDS, ElastiCache, data transfer — everything except the upfront
cost of a Reserved Instance or Savings Plan). Surfacing eligibility at the migration
decision moment helps startups reduce the cost of the migration itself. Thirty
seconds to answer; can unlock $5K–$200K in credits.

**Activate eligibility:** Pre-Series B, founded in the last 10 years, AWS Account on
Paid Tier Plan, and either new to Activate Credits or requesting more credits than
previously received.

> AWS Activate credits offset AWS infrastructure costs during and after migration —
> they apply to the compute, database and cache this plan stands up. Eligible
> startups can get $5K–$200K depending on funding stage. Have you applied?
>
> 1. Yes — already have AWS Activate credits
> 2. No — haven't applied yet (self-funded or pre-VC)
> 3. No — VC/accelerator-backed but haven't applied
> 4. I don't know

| Answer                     | Recommendation impact                                                                                                                                                              |
| -------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Already have credits       | Report notes existing credits; no "apply for" language                                                                                                                             |
| No — self-funded           | Report flags **AWS Activate Founders** (up to $5,000, self-service): aws.amazon.com/startups/credits — apply before `terraform apply`; credits do not apply retroactively           |
| No — VC/accelerator-backed | Report flags **AWS Activate Portfolio** (up to $200,000): requires an Activate Provider Org ID from your VC/accelerator — get the Org ID before applying                           |
| Don't know                 | Report uses neutral wording only (both tiers, no confirmed tier, no tier-specific dollar amount) and recommends checking with investors/accelerator for an Org ID                  |

**Do not infer the tier from spend.** Heroku monthly spend, the AWS estimate, and the
contract (Q16) say nothing about funding stage; the tier comes from this answer only.

**Interpret** → `global.startup_program_status`:

- 1 → `"has_credits"`
- 2 → `"eligible_founders"`
- 3 → `"eligible_portfolio"`
- 4 → `"unknown"`

**Default:** 4 → `startup_program_status: "unknown"`. A skipped Q17 (or "use defaults for
the rest") writes `"unknown"` with `sources.Q17: "default"` and records `Q17` in
`metadata.questions_defaulted`; the report then renders the neutral Activate wording
(`references/shared/report-decision-core.md` § Startup credits callout). Never write
`eligible_*` or `has_credits` without an explicit answer.

**Not a cost assumption.** Nothing in Design or Estimate reads this field, so a
defaulted Q17 is **not** a row in the Decision gate's "Assumptions behind this number"
block; the gate offers it as a separate one-line prompt, and a late answer there
writes the field and `sources.Q17` without a reprice or scenario rebase
(`estimate-assemble.md` § Handling a correction, Q17 bullet).

---

## Defaults Table

| Question                  | Default                                 | Constraint                                                                                                  |
| ------------------------- | --------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| Q1 — Region               | 1 (us-east-1)                           | `target_region: "us-east-1"`                                                                                |
| CQ0 — Vertical / industry | `general`                               | `design_constraints.vertical: {value: "general", chosen_by: "default"}`, `sources.CQ0: "default"` (a no-op; never inferred from discovery) |
| Q2 — Compliance           | 1 (none)                                | `compliance: "none"`                                                                                        |
| CQ1 — Data classification | compliance-core Part 2 regime default (strongest with the Part 2b vertical bias when `vertical ≠ general`) | `data_classification: <regime default>` (e.g. `["cardholder"]` for `pci`); `edtech` adds `"pii"` — fires only when CQ1–CQ4 apply |
| CQ2 — Key management      | compliance-core Part 2 regime default (strongest with the Part 2b vertical bias when `vertical ≠ general`) | `key_management: "cmk"`, or `"hsm"` for `fedramp`; `healthcare` biases a skip to `"cmk"`                    |
| CQ3 — Audit log retention | compliance-core Part 2 regime default (strongest with the Part 2b vertical bias when `vertical ≠ general`) | `audit_log_retention_years: <1, 3, or 6 by regime>`; `fintech` biases a skip to `6`                        |
| CQ4 — Network isolation   | compliance-core Part 2 regime default (strongest with the Part 2b vertical bias when `vertical ≠ general`) | `network_isolation: "private_preferred"`, or `"no_public"` for `pci`/`hipaa`/`fedramp`; `govtech` biases a skip to `"no_public"` |
| Q3 — Availability         | 2 (multi-az)                            | `availability: "multi-az"`                                                                                  |
| Q4 — Maintenance          | 4 (flexible)                            | `maintenance_window: "flexible"`                                                                            |
| Q5 — Env naming           | 1 (production)                          | `environment_naming: "production"`                                                                          |
| Q5c — DX priority         | 2 (important)                           | `dx_priority: "important"`                                                                                  |
| Q6 — Database HA          | 4 (match Q3)                            | `database_ha: <Q3 value>`                                                                                   |
| Q6b — Migration approach  | 1 (full cutover)                        | `migration_approach: "full_cutover"`                                                                        |
| Q6c — DB migration method | 1 (pg_dump)                             | `migration_method: "pg_dump_restore"`                                                                       |
| Q6d — DB sizing basis     | 2 (plan)                                | `database_sizing_basis: "plan"` + `rightsizing_candidates_shown[]` (only when the question fired; `measured` needs `sources.Q6d: "user"`) |
| Q7 — Redis HA             | 1 (yes) if source plan has HA, else 2 (no) | `redis_ha: true` for a `premium-*` source tier; `false` for `mini`/hobby (Q7 § Default)                     |
| Q8 — Kafka retention      | 3 (7 days)                              | `kafka_retention_days: 7`                                                                                   |
| Q9 — Subnet IDs           | _(no default — must ask if applicable)_ | —                                                                                                           |
| Q9b — VPC ID              | _(no default — must ask if applicable)_ | —                                                                                                           |
| Q10 — DNS                 | 1 (Route 53)                            | `dns_strategy: "route53"`                                                                                   |
| Q11 — Fir intent          | 1 (exit Heroku)                         | `fir_intent: "exit_heroku"`                                                                                 |
| Q12b — Containerization   | 2 (buildpack_only)                      | `containerization_status: "buildpack_only"` (no `dockerfile_apps`; the follow-up fires only on an explicit `partial` answer) |
| Q12f — Containerization method | 1 (CNB, Heroku builder)            | `containerization_method: "cnb_heroku_builder"` (`"dockerfile"` without asking when Q12b is `containerized`) |

| Q12c — Compute target     | 1 (use computed recommendation)         | `design_constraints.compute_target` follows the computed plan: `default: "elastic_beanstalk"` plus any `system_forced` Fargate overrides at 40 or fewer non-release formations when `containerization_status` was not resolved to `"containerized"` before Q12c (the step 4b trigger, by extraction on either path or on the sheet); `default: "ecs-fargate"` with `recommendation.scale_note` at 41 or more, or without the note when the 4b trigger holds. `elastic_beanstalk_cluster` is never a computed default — only a user choice at option 2 |
| Q12d — EB deploy method   | 1 (GitHub Actions)                      | `eb_deploy_method: "github_actions"` when resolved compute plan includes EB                                 |
| Q12e — Release strategy   | 1 (canary)                              | `release_strategy: "canary"` when a web formation lands on Fargate with `dns_strategy: "external"`; N/A otherwise |
| Q12 — Registry            | 1 (ECR)                                 | `container_registry: "ecr"`                                                                                 |
| Q13 — Log retention       | 3 (30 days)                             | `log_retention_days: 30`                                                                                    |
| Q14 — Alerting            | 1 (CloudWatch)                          | `alerting: "cloudwatch"`                                                                                    |
| Q15 — Cost optimization   | 2 (balanced)                            | `cost_optimization: "balanced"`                                                                             |
| Q16 — Heroku contract     | none                                    | `preferences.commercial` omitted                                                                            |
| Q17 — Activate credits    | 4 (don't know)                          | `startup_program_status: "unknown"` — neutral Activate wording in the report; never a defaulted `eligible_*` |

**Important:** Q9 and Q9b have no default — they are only asked when Private Space peering exists and required data is missing. If they fire, they must be answered (the system cannot proceed without subnet/VPC information for existing VPC references).

When all active batches are answered (or defaults applied for the rest), control passes to
the assembler (`clarify-assemble.md`) to write and validate `preferences.json`.
