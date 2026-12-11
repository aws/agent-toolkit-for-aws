# Assess A1: Preflight and auto-discovery

Covers intake Step 0 (verify MCP servers) and Step 1 (source database details). Check IDs (PF) and discovery IDs (D) are defined in `references/shared/intake-catalog.md`. SQL and commands are in `references/shared/discovery-queries.md`.

**Run auto-discovery immediately. Do NOT ask the user for details you can query yourself.** The only thing to ask is the Supabase project URL, and only if it is not already in the user's message (Q1).

## Step 1: Preflight (PF1 to PF6)

1. **PF1**: Load `references/shared/behavioral-rules.md` if A0 has not already.
2. **PF2: Supabase source.** Check whether Supabase MCP tools exist in this session. If they do, call `list_tables` (`list_projects` too when the server is not scoped to one project). **Never edit MCP configuration yourself.** For every setup problem below, show the user the guidance and ask them to apply it, then retry.
   - **Not registered (no Supabase MCP tools)**: show the user the entry to copy from `references/shared/prerequisites-and-connectivity.md` § Supabase MCP Server (scoped to their project and read-only), where it goes in their host's user-level MCP config, and the reload and sign-in steps. Ask them to add it and tell you when done, or to choose the fallback. Do not block on this.
   - **Registered but it fails** (auth or connection): ask the user to complete the OAuth flow for the Supabase MCP in their host's MCP settings, then retry. If it still cannot be used, switch to the fallback (see below).
   - **It succeeds but returns the wrong project**: tell the user which project came back and which one is expected. Show the corrected URL (`?project_ref=<correct-ref>&read_only=true`) and ask them to update the existing Supabase entry in their user-level MCP config (not add a second entry, and not a workspace-level one, which caused auth errors on at least one host, see the Host notes), reload, and sign in again if asked. Verify with `list_tables`. Details: `references/shared/prerequisites-and-connectivity.md` § Wrong Project Connected.
   - **It succeeds and returns the correct project**: continue.
   - **Fallback** (no Supabase MCP): use `psql` or the Supabase CLI with the connection string read from an environment variable (never pasted into chat, never printed), or give the user the read-only SQL from `references/shared/discovery-queries.md` to run and paste back without secrets.
3. **PF3: Aurora and AWS target.** Try the Aurora PostgreSQL MCP: call `get_database_connection_info`. If it fails with a profile error, the user may need to add `AWS_PROFILE` and `AWS_REGION` to that MCP server's env settings (only needed if their default AWS profile is not the correct one). Say this to the user:

   ```text
   "The Aurora PostgreSQL MCP server couldn't find your AWS credentials.
   By default it uses your default AWS CLI profile. If you need a different profile or region,
   add AWS_PROFILE and AWS_REGION to the MCP server env settings in your host's MCP settings.
   Reload or restart the MCP server in your host after you save, then tell me."
   ```

   If the Aurora MCP is not installed, continue with the AWS CLI and the RDS Data API. Target access is needed from Mobilize onward, so this check may pass as "deferred to Mobilize". Record which.
4. **PF4: Documentation and pricing.** Use the bundled `aws-mcp` tools for documentation (`aws___search_documentation`, `aws___read_documentation`). For pricing use the AWS Pricing MCP if the user has registered it. Otherwise query the AWS Price List API through `aws___call_aws`. If neither is available, price from published rates and label every figure "estimate". Never estimate Aurora pricing from memory when a tool is available.
5. **PF5: Identity.** Run `aws sts get-caller-identity` with the chosen profile. Report the account and role. If the role looks like production or admin, say so and use the least-privilege option available. If it fails, ask the user to authenticate (profile or SSO). Never ask for access keys.
   - **Account safety.** Ask two questions: is this a test or non-production account, and do other teams share it? Offer read-only evidence of what already runs in the account: the number of VPCs, Aurora and RDS clusters, and running DMS replication instances in the region. The region is known only after Q8, so ask the questions now and run the evidence commands together with PF7 if the user wants them:

     ```bash
     env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_SESSION_TOKEN aws ec2 describe-vpcs --profile <profile> --region <region> --query 'length(Vpcs)'
     env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_SESSION_TOKEN aws rds describe-db-clusters --profile <profile> --region <region> --query 'length(DBClusters)'
     env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_SESSION_TOKEN aws dms describe-replication-instances --profile <profile> --region <region> --query 'length(ReplicationInstances[?ReplicationInstanceStatus==`available`])'
     ```

     Record the answers as `target.account` (`id`, `environment`, `shared`, `acknowledged`; shape in `references/shared/intake-catalog.md`). `environment` is `test`, `non_production`, `production`, or `unknown`. If it is `production` or `unknown`, stop AWS-side work (Supabase-side Assess may continue), recommend a least-privilege role for this migration, and do not go on to Mobilize until the user explicitly acknowledges the risk. Record that as `target.account.acknowledged: true`.
   - **Environment credentials override the profile.** If `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, or `AWS_SESSION_TOKEN` is set in the shell, it wins over `--profile`. When `sts get-caller-identity` fails or reports the wrong account, check by name only (`env | cut -d= -f1 | grep -E '^(AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|AWS_SESSION_TOKEN|AWS_PROFILE)$'`), tell the user which variables are set and that they shadow the profile (`AWS_PROFILE` selects a different profile than the one chosen), and run every AWS CLI command with them unset: `env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_SESSION_TOKEN aws <command> --profile <name>`. Never print a value, never ask for keys, and never edit shell profiles.
6. **PF6: Source write mode.** Note whether the Supabase connection can write. A connection that lists a write tool (`apply_migration`, `create_branch`, `deploy_edge_function`, `merge_branch`) can write. Supabase documents `read_only=true` as running SQL as a read-only Postgres user, and does not say whether the write tools listed above are hidden (https://supabase.com/docs/guides/getting-started/mcp), so judge by the tools the connection lists. If a write tool is present, tell the user once that the connection can write, run SELECT statements only, and do not edit the MCP configuration. Any later write on Supabase (publications, replication slots, schema changes) is run manually by the user. You provide the exact command, wait for confirmation, then verify with a read-only query. Write access to the source is not needed during Assess.

**PF7: existing AWS resources.** PF7 does not run here. It needs the region from Q8, so it runs in A2 Batch 2 after Q8 and before Q10 (`phases/assess/assess-clarify.md` § Step 4). It uses the profile PF5 succeeded with.

A source-access path (the MCP, or one of its fallbacks) must return data from the correct project before discovery starts. Missing optional tools never block the skill. Record what was unavailable and which fallback was used.

## Step 2: Auto-discovery (D1 to D14)

Run the queries in `references/shared/discovery-queries.md` without waiting for user input. **Use the consolidated query first** (`## Consolidated query (D2 to D8, D11, D12)` in that file): one read-only statement, run in one `execute_sql` call or one `psql -t -A` run with the connection string read from an environment variable. It returns one JSON document for D2 to D8, D11, and D12, and its output keys table maps each key to `source-inventory.json`. It is still read-only and stays within discovery. If the statement fails or the role is not allowed to run it, tell the user in one line and fall back to the per-item queries (D2 to D8, D12), which return the same facts one block at a time. Items it does not cover (D1, D9, D10, D13, D14) are collected as listed below.

- PostgreSQL version, size, tables, row counts, indexes, extensions, RLS, foreign keys, tables without primary keys, data types (D2 to D7). The full discovery list is the `Source Database Discovery` section in `phases/assess/assess-analysis.md`.
- Security advisories: when the Supabase MCP offers an advisor tool, call it read-only for security findings. A critical finding (for example row-level security disabled on tables the public API key can reach) is told to the user during discovery and recorded as `rls.public_tables_without_rls`, a plan risk row, and two plan open items (the source stays exposed until it is secured, and authorization moves into the application after cutover). It does not stop the migration and does not by itself change the verdict.
  - **Remediation SQL for `rls_disabled_in_public`.** When the advisor reports the lint `rls_disabled_in_public` (Supabase linter 0013), show the user the remediation SQL for each affected table, for example `alter table public.<table> enable row level security;`, as SQL the user runs themselves on the source. Never run it and never auto-apply it. Say why in one line: enabling RLS without policies blocks all access through the public API key, so the application can stop working until policies exist. Source: [Supabase linter 0013, RLS Disabled in Public](https://supabase.github.io/splinter/0013_rls_disabled_in_public/).
- Supabase feature usage by schema presence: `auth.users`, `storage.objects`, `supabase_functions.functions`, `realtime` (D8).
- IPv4 and IPv6 status: `dig AAAA db.<project-ref>.supabase.co` (and `dig A`) (D9).
- Extension classification (D11), active connections (D12), performance baseline (D13).
- Plan and monthly cost (D10). Try to detect the plan first, read-only, in this order:
  1. Check which Supabase MCP tools this session exposes. Account tools (`list_projects`, `get_project`, `list_organizations`, `get_organization`) exist only on a connection that is not scoped to one project. If `get_organization` is exposed, call `get_project` for the organization and then `get_organization`, and read its `plan` field. Never call `get_cost`, `confirm_cost`, `create_project`, `pause_project`, `restore_project` or any other tool that creates or changes something.
  2. The entry this skill shows the user uses `project_ref` and `read_only=true`. The Supabase MCP documentation says `project_ref` disables account tools, so in that normal case the plan cannot be read through the MCP. Say so in one line, for example "The Supabase MCP in this session is scoped to one project, so it cannot read the plan.", and go to step 4. Do not edit the MCP configuration and do not suggest removing `project_ref` to read the plan.
  3. Plan `free` read from the MCP: record `source.plan` `Free`, `source.current_monthly` `0`, `current_monthly_status` `provided`, `current_monthly_source` `mcp` and `sources.Q2` `extracted` (Supabase documents a subscription fee only for paid plans, see below). Any other plan name from the MCP: record `source.plan` only. The amount is still the user's to state, so it is `user_stated`.
  4. No tool can read the plan: ask the one short question in `phases/assess/assess-cost.md` Step 1.
  What the MCP cannot return: the monthly amount of a paid plan, add-ons (compute upgrade, point-in-time recovery, IPv4, read replicas) and usage. `get_cost` returns the price of creating a new project or branch, not the bill. Do not state any plan price from memory. Facts were read from the [Supabase MCP documentation](https://supabase.com/docs/guides/getting-started/mcp), the [pricing page](https://supabase.com/pricing) and the [billing documentation](https://supabase.com/docs/guides/platform/org-based-billing) on 2026-10-21. A Free project has no automatic backups or point-in-time recovery and is paused after one week of inactivity. Paid plans are never paused. Fetch the pages again before quoting any figure from them, and state the date.
- Application stack from the workspace (D14).

Only ask if auto-discovery genuinely cannot determine the answer: instance size (online migration only) or the IPv4 add-on status (if the IPv6 check is ambiguous). Those are Q2.

Write the results to `$MIGRATION_DIR/source-inventory.json`, following the shape in `references/shared/schema-source-inventory.md`. The file holds facts and counts only. No credentials, no connection strings, no row data, no query text, no values of environment variables.

## Step 3: Hand off to A2

Present a single confirmation summary: what was discovered, what Supabase features are in use (or "database-only migration"), and the connectivity result. Do not repeat it in full at A2. The Assumption Sheet at A2 reuses it. Then load `phases/assess/assess-clarify.md`.
