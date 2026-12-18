# Assess A2: Intake interview

Covers intake Step 2 (application details) and Step 3 (target database details), plus the migration drivers, downtime, compliance, cost, and feature-replacement inputs that the Assess decisions need. The catalog, defaults, and `preferences.json` shape are in `references/shared/intake-catalog.md`. Load it now.

Ground rules:

- **Infer first from context, then ask only what you cannot determine.**
- **Do NOT present a long questionnaire.** State what you inferred and ask for confirmation.
- Ask at most 4 questions per turn. Group related questions. When a batch holds more questions than fit, the order in Step 4 says which go first and which wait for the next turn. If your host offers a structured question tool, you may use it. Otherwise ask in plain text, one numbered list per turn.
- "Use defaults for the rest" is always accepted. Apply the documented default and record it.
- Never ask for secrets. Never ask for AWS access keys.

## Step 1: Prior-run check

If `.migration/*/preferences.json` exists, show its date and key choices (region, path, hosting) and ask: reuse it, or start fresh. Skip this question when the user already chose a new run at the Cold start question in `SKILL.md`, unless the user asks to reuse earlier answers. Reusing skips A2 for answers that are still valid, but A3 to A5 still run, and the user still confirms the plan.

## Step 2: Fast Path gate

The Fast Path applies when the database is **under 1 GB AND brief downtime is acceptable**.

- If D2 shows the database is 1 GB or more, skip this gate. It is the Full Path.
- If it is under 1 GB, ask Q5 first (downtime tolerance). If brief downtime is acceptable, offer: "Your database is small enough for the Fast Path. Want to use smart defaults and answer just a few questions?"
- If the user accepts, set `metadata.clarify_mode` to `fast_path`. The Fast Path asks only: Q2 (only when D10 cannot supply the plan and current cost, because it is the cost baseline; a Free plan read from the MCP needs no question; "unknown" is accepted), Q3 (environment, because it drives the rollback decision), Q5 (confirmation), Q8, Q9, Q10 (with PF7, the read-only check for existing AWS resources, run after Q8 and its findings shown before Q10), the Q11 approval, and Q16 if a Supabase feature was detected. Everything else uses its documented default and is recorded in `questions_defaulted`.
- Otherwise continue with the full intake. Never offer the Fast Path for zero-downtime requirements.

What changes after confirmation is in `phases/assess/assess-confirm.md` § Fast Path.

## Step 3: Extraction and the Assumption Sheet (hard gate)

Apply the extraction rules in the catalog to the A1 results. Then show one Assumption Sheet with two tables:

- **Detected**: facts from discovery (PostgreSQL version, size, plan if known, features in use, IPv4 or IPv6, hosting, framework).
- **Assumed**: proposed defaults the user can change (path and reasoning, cost scope, validation method, rollback default, monitoring duration, capacity model proposal).

Offer these replies: confirm; change a row; "ask me about X"; or "ask me everything". Do not continue until the user answers. A confirmation of the sheet records the matching Q items as `questions_skipped_extracted` (Detected) or `questions_defaulted` (Assumed).

For an app on Vercel, this example shows the shape of the inference summary:

```text
"Based on your Supabase project and Vercel URL, here's what I can see:
- Next.js app hosted on Vercel
- Uses @supabase/supabase-js for database access
- Database is on Supabase Free plan, <X> MB, <Y> tables
Is that correct? Anything else I should know about the app?"
```

## Step 4: Progressive batches

Ask the remaining questions from the catalog in batches. Skip any question whose "Asked when" condition is not met or that extraction already answered.

**Batch 1: Source and business context** (Q1 to Q7)

- Q1 project URL (only if absent), Q2 plan and cost (only if not obtainable; exact wording in `phases/assess/assess-cost.md` Step 1). Q2 also asks the Supabase project region as the user knows it from the dashboard. It is free text, optional, and `unknown` is accepted; record it in `project.region` of `source-inventory.json` only when the user gives it. It is not the target region (Q8).
- Q3 environment and criticality, Q4 migration drivers (one multi-select, see `references/shared/migration-drivers.md`), Q5 downtime tolerance, Q6 compliance, Q7 availability and DR.
- **Fast Path:** ask Q3 in the same turn as the Q5 confirmation. If the project or repository name suggests an environment (`dev`, `test`, `staging`, `prod`), offer it as the suggested answer. If the user does not answer, record Production as a visible, flagged assumption on the sheet. Never apply it silently. On the Fast Path, ask Q2 in the same turn when D10 returned no plan or cost, and include the project region in that question; "unknown" is accepted and recorded.
- **Order when Batch 1 has more than 4 open questions:** on the Fast Path, Q5 is asked first at the gate (Step 2). Ask Q2, Q3, Q4 and Q6 in the first turn after it, and Q7 in the next turn. On the Full Path, ask Q1 to Q4 in the first turn and Q5 to Q7 in the next. This keeps the limit of 4 questions per turn.
- Q6 is never silently "none". If the user does not answer, record the default "none stated" and keep it visible on the sheet.

**Batch 2: Target** (Q8 to Q12, with PF7)

Order: Q8, then PF7, then Q9, Q10, and Q11 with the PF7 findings shown, then Q12.

1. **Q8: region.** Ask "Which AWS region would you like to use for Aurora?" and confirm their choice. Ask nothing else in that turn, because PF7 needs the region.
2. **PF7: existing AWS resources in that region (read-only).** Run these three commands with the profile PF5 succeeded with. Each `--query` keeps identifiers, engine, version, status, and VPC only. Never fetch secrets, endpoints, or full descriptions.

   ```bash
   env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_SESSION_TOKEN aws rds describe-db-clusters --profile <profile> --region <region> --query 'DBClusters[?Engine==`aurora-postgresql`].{id:DBClusterIdentifier,engine:Engine,version:EngineVersion,status:Status,subnet_group:DBSubnetGroup,instances:length(DBClusterMembers)}'
   env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_SESSION_TOKEN aws rds describe-db-subnet-groups --profile <profile> --region <region> --query 'DBSubnetGroups[].{id:DBSubnetGroupName,vpc:VpcId,status:SubnetGroupStatus}'
   env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_SESSION_TOKEN aws dms describe-replication-instances --profile <profile> --region <region> --query 'ReplicationInstances[].{id:ReplicationInstanceIdentifier,class:ReplicationInstanceClass,version:EngineVersion,status:ReplicationInstanceStatus,vpc:ReplicationSubnetGroup.VpcId}'
   ```

   - **Flag** a resource whose name contains the application, repository, or project name (ignore case, treat hyphen and underscore alike). Flag a cluster whose `instances` is 0 only when its name also matches the application, repository, or project name. A zero-instance cluster with an unrelated name is not flagged.
   - **Prior migration evidence.** Tables named `awsdms_*` in the source (`objects.dms_artifacts`) and a DMS instance named after the application both point to an earlier migration of this database. Set `target.prior_migration_evidence` to true when either exists.
   - **Record** only the flagged resources, plus any resource the user picks for Q10, in `target.existing_resources` as `{type, id, note}` with `type` `cluster`, `subnet_group`, or `dms_instance` and a short plain-sentence `note`. Unrelated clusters in the account are shown in chat only and never recorded. An empty list is a valid result.
   - If the AWS CLI is unavailable or the profile fails, skip PF7: leave `target.existing_resources` out, say so. The helper renders the row `Existing resources found` as `Not checked` (`references/shared/report-template.md` Section 5).
3. **Q9, Q10, Q11 together, with the findings shown first.**
   - **Q9, always asked:** the AWS CLI profile to use for authentication, which must have Secrets Manager and RDS access. Offer the profile PF3 and PF5 succeeded with, or the active `AWS_PROFILE`, as the default so the user can simply accept it. If the user names a different profile, run PF7 again with it.
   - **Q10, always asked, on the Fast Path too:** list the PF7 findings, then offer to use the named existing cluster or to create a new one. The default stays create new. If the user picks an existing cluster, record its identifier in `target.cluster.id` with `target.cluster.mode` `existing`, and add it to `target.existing_resources`.
   - **Propose with reasoning** (Q11), derived from discovery: cluster identifier (from the application or project name; if it equals a cluster identifier that PF7 listed, propose a different one), database name (from the app's logical database name, defaulting to `postgres` if unclear; do NOT ask open-endedly), Aurora PostgreSQL engine version (the source's major version, newest available minor unless the user pins one; the plan shows the major and says the minor is confirmed at Mobilize with `aws rds describe-db-engine-versions --engine aurora-postgresql`), and capacity model (Serverless v2 or provisioned; thresholds in `phases/assess/assess-decisions.md` Decision 6).
4. For all other target decisions (Multi-AZ, ACU range, encryption, backup retention), apply AWS best-practice defaults and explain the reasoning. Only ask if the user wants to deviate.
5. Present the proposed configuration as a clear summary with reasoning for each choice. State that Aurora stays private unless the user requires public access and gives a reason. Ask the user to approve or adjust before proceeding.
6. Q12 cost scope and commitment tolerance (default database only).

**Batch 3: Application** (Q14 to Q18)

- Infer first: a Vercel URL means Vercel hosting and likely Next.js. Vercel plus Supabase almost certainly means `@supabase/supabase-js`. If the workspace has `package.json`, read it to confirm framework and dependencies.
- Ask only for what cannot be inferred: confirm the framework if uncertain ("This looks like a Next.js app on Vercel, is that correct?"), the EC2 instance ID only if the app is on EC2 (not relevant for Vercel or serverless), and connection pooling details only if not detectable from code.
- If D8 detected Auth, Storage, or Realtime (Auth users, Storage buckets or objects, or Realtime subscriptions above 0), read `references/shared/auth-comparison.md` to determine what needs replacement and what security patterns must NOT carry over to Aurora. Then ask Q16 once, grouped, for the detected features only. At this step, check `references/shared/aws-amplify-when-it-fits.md`, also when the app uses only the Supabase SDK for table access and no Q16 is asked. If every condition there holds, show its pointer once per conversation, before Q16 when Q16 is asked. It is not a question and adds nothing to record. Then ask Q16 as planned, if it applies.
- Q14 hosting and plan, Q15 framework and driver, Q17 workload shape, Q18 serverless-platform specifics (OIDC, Data API, preview deployments, public git email) only when they apply.

**Never ask in intake:** Q13 and Q19 to Q26. They are decided at the phase that uses them (Q19 at the A5 gate).

## Step 5: Interpret answers

After each batch, update the working state of `preferences.json` and keep the user informed in one line. Specific rules:

- **Vercel or another serverless platform outside the VPC**: Aurora stays private. Connectivity is Aurora Data API with OIDC (no static keys). Do not ask for `AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY` under any circumstance.
- **IPv6-only source**: online replication has these routes, listed side by side: DMS with a public dual-stack instance (Route A), DMS with a private instance and a relay (Route B2), DMS with the IPv4 add-on and a NAT gateway (Route C), native logical replication through a relay, and native logical replication from a publicly accessible writer when the user requires one. A direct subscription from a private dual-stack writer to an IPv6-only publisher timed out in the tests listed under Verification status. The facts for each route are in `references/shared/prerequisites-and-connectivity.md` § Connectivity Routes: Facts, and the user chooses. See also § Online Migration from IPv6-Only Supabase Sources in that file.
- **Zero downtime with tables lacking primary keys**: hybrid, per `references/shared/strategy-reference.md`.
- **A Supabase feature the user wants to keep on Supabase**: record it. It stays out of scope. Say so on the sheet.

## Step 6: Write `preferences.json` and hand off

Write `$MIGRATION_DIR/preferences.json` using the shape in the catalog, with `sources.<QID>` for every item and the four `metadata` lists filled in. Do not store secrets: record environment variable names only.

Also write `assumptions[]` from the Assumption Sheet and the deferred Q rows. One entry per assumed or deferred item, each with `id`, `label`, `value`, `consequence` (what the answer decides, from the catalog Default column and the decision it feeds), `status` (`defaulted` for an Assumed row or a skipped question, `deferred` for a question asked later), and `asked_at` (`now` for a defaulted item, otherwise the phase that asks it). Every ID in `questions_defaulted` and `questions_deferred` has exactly one entry.

Run the Validation Checklist in the catalog (except the last seven items, which belong to A5). Then load `phases/assess/assess-decisions.md` (A3).
