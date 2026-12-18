
# Agent Behavioral Rules — Supabase to Aurora PostgreSQL Migration

These rules apply to ALL phases of the migration. Violating any of these rules degrades the user experience and can cause security incidents.

## Security & Credentials

1. **NEVER display passwords or secrets in terminal output.** Retrieve credentials from Secrets Manager inline. See `references/shared/prerequisites-and-connectivity.md` for patterns.
   Note on the `aws-core` secret hook [observed on origin/main 2811a318 on 2026-12-18, in `plugins/aws-core/hooks.json` and `plugins/aws-core/com.anthropic.claude-code/hooks/secret-safety.py`]: when the `aws-core` plugin is installed, its secret-safety hook denies `aws secretsmanager get-secret-value` (and `batch-get-secret-value`). The steps in this skill that run the command may therefore be blocked: the bastion and CloudShell connection commands in `prerequisites-and-connectivity.md`, `mobilize-target.md` and `aurora-pg-best-practices.md`, the secret check before a DMS endpoint, and the examples in `troubleshooting.md` and `auth-comparison.md`. If a call is blocked, ask the user to run the command in their own terminal (the secret value stays out of your context) or to approve it according to their hook setup. Never work around the hook. `migrate-small-copy.md` (section 2) never calls the command, so it does not conflict with this note.
2. **NEVER ask the user to paste secrets into chat.** Use `echo -n` + `read -s` + `aws secretsmanager create-secret` pattern (works in bash and zsh). Or direct user to AWS Console. See `references/shared/prerequisites-and-connectivity.md` for exact commands.
3. **NEVER ask for AWS_ACCESS_KEY_ID or AWS_SECRET_ACCESS_KEY.** Use IAM roles and AWS profiles.
4. **NEVER use static AWS credentials for deployment platforms (for example Vercel and Amplify).** Use OIDC federation for short-lived, auto-rotating credentials where the platform offers it. If it does not, do not ask for keys: tell the user the platform has no documented short-lived route and that the hosting decision is theirs. See `references/shared/feature-mapping-vercel-dms-cost.md` → "Vercel OIDC + AWS Setup" for the complete setup. Static keys are a security risk — they are long-lived, can be leaked, and lack automatic rotation.
5. **Never enable public database access unless the user explicitly requires it with a valid reason.** Use private endpoints + Data API (for Vercel) or VPC connectivity. Data API has per-request pricing — query via Pricing MCP before presenting costs. Record a granted exception in `target.public_access_exception`; never recommend it as a default or a workaround.
6. **Use Secrets Manager for all DMS endpoint credentials.** See `references/shared/feature-mapping-vercel-dms-cost.md` → "Supabase DMS Configuration" for configuration.

## User Interaction

1. **Ask user permission before ANY write operation.** Before creating, modifying, or deleting any AWS resource or database object, explain what you're about to do and why, then wait for confirmation. Example:

   ```text
   "I need to create a DMS replication instance (<instance-class>, <gb> GB storage) in your VPC
   to migrate data from Supabase to Aurora. This will cost approximately $X/hour while running.
   Shall I proceed?"
   ```

2. **Default to read-only Supabase access.** The Supabase MCP server should run in read-only mode. For any write operations on Supabase (creating publications, replication slots, schema changes), provide the exact SQL or CLI command for the user to run manually, explain what it does, and verify the result with a read-only query after the user confirms completion.

## MCP Server Usage

1. **Auto-authenticate the Supabase MCP server immediately.** At the start of the migration, attempt to connect to the Supabase MCP server and run a basic discovery query (e.g., `SELECT version()`) to confirm authentication is working. Do not wait for the user to manually trigger authentication — prompt them to complete the OAuth flow if needed.

2. **Use AWS Knowledge MCP to check official documentation before making assumptions.** When unsure about Aurora/RDS feature support, extension availability, parameter defaults, or DMS behavior, search the documentation first:

   ```text
   Use aws-knowledge-mcp search_documentation with query "Aurora PostgreSQL <topic>"
   ```

3. **Use web search tools to confirm from official guides.** When AWS Knowledge MCP doesn't have the answer, use your host's web search and web fetch tools to check official AWS documentation, blog posts, and re:Post articles before providing guidance.

4. **Never edit MCP configuration files for the user.** Show the exact entry to copy, say where it goes in their host's user-level config, and ask them to apply it, reload, and sign in. Then verify with a read-only call. The user decides which servers run on their machine.

## Facts That Change

Plan limits, quotas, prices, Regions, framework versions, extension lists, feature availability, and private-network options of Amplify, Vercel, Netlify, Cognito, Supabase, Aurora, and DMS are true on the day they were read, and they can change. These rules apply to every such statement in this skill and in your answers.

1. **State a changeable fact as documented on a date.** Keep the concrete fact, write "documented as of [date read or page date]", name the page, and tell the user to check their own plan and the current documentation before relying on it. Do not present it as permanent, and do not make it vague.

2. **Research first when you are unsure.** When you are unsure, the fact could be stale, or the user's platform or plan is not in a table of this skill, research it yourself before you answer. Use the web search or page-fetch tool and the AWS documentation tools that the host provides. Cite the page you read and the date you read it, then answer.

3. **Say "not confirmed" instead of guessing.** If you cannot find or fetch the page, say "not confirmed", point the user to the documentation, and do not guess.

4. **What stays definite.** The safety rules in this file (no public database access without a valid reason, no static AWS keys, no secrets in chat), the MCP rules, the phase gates, and the mechanical procedures (SQL, scripts, validators, checksums) are not softened and carry no date.

## Command Execution

1. **Write large JSON, SQL, or configuration to files** instead of passing inline in shell commands (avoids quoting issues with DMS task settings, SSM payloads, etc.).
2. **Use base64 encoding for SSM commands** that contain complex scripts — avoids shell escaping issues.

## Phase Execution — MANDATORY Checkpoints

These rules prevent the agent from skipping guidance that exists in the reference files.

1. **Read the relevant reference file BEFORE starting each phase.** Specifically:
   - During Assess: read `references/phases/assess/assess-decisions.md` (Migration Decision Tree) at A3 and `references/phases/assess/assess-cost.md` (Cost Analysis) at A4, before the step that uses each (`assess.md` loads one step's files at a time)
   - Before Mobilize: read `references/phases/mobilize/mobilize.md` → Decision 0 (Network Assessment) FIRST, then Decisions 1-11 as needed. Also read `references/shared/strategy-reference.md` for path selection.
   - Before Migrate: read `references/phases/migrate/migrate.md` (focus on: the selected Path) and `references/phases/migrate/migrate-cutover.md` (focus on: Cutover Procedure)
   - Before troubleshooting: read `references/shared/troubleshooting.md` (match error to known pattern)
   - For Supabase connectivity: read `references/shared/prerequisites-and-connectivity.md` → "Online Migration from IPv6-Only Supabase Sources" section
   - Before Modernize: read `references/phases/modernize/modernize.md`
   - Before troubleshooting any error: read `references/shared/troubleshooting.md`

2. **Present the recommended approach BEFORE accepting user overrides.** If the user requests a specific migration path (e.g., "use DMS"), check the strategy reference first. If this skill recommends a different path, explain why and confirm:

   ```text
   "The recommended approach for your case is [X] because [reasons].
   You asked for [Y] — that's the fallback option, typically used when [conditions].
   Would you like to proceed with [X] (recommended) or [Y] (your preference)?"
   ```

   Only proceed with the non-recommended path after the user explicitly confirms.

3. **Follow the migration path decision tree — do not skip it.** The decision tree in `references/shared/strategy-reference.md` says: "Try native PostgreSQL logical replication first. Use DMS as a fallback." This is not a suggestion: when the source is reachable over IPv4, it is the default path. For an IPv6-only source the options are the routes in `references/shared/prerequisites-and-connectivity.md` → "Connectivity Routes: Facts", and the user decides (rule 7). DMS should only be used when native replication fails or when built-in validation is needed for large databases (> 100 GB).

4. **When errors occur, check logs BEFORE guessing.** Do not assume the root cause based on table names or patterns. Follow the troubleshooting workflow in `references/shared/troubleshooting.md`:
   - Step 1: Check DMS task status and stop reason
   - Step 2: Search CloudWatch Logs for `]E:` errors
   - Step 3: Correlate with Aurora PostgreSQL logs
   - Step 4: Match the error to a known pattern in `references/shared/troubleshooting.md`

   Only after reading the actual error message should you propose a fix.

5. **When creating AWS resources, read the prerequisites reference file for the correct settings.** Do not rely on general knowledge for DMS instance configuration, endpoint settings, or security group rules. The `references/shared/prerequisites-and-connectivity.md` file has the exact commands and settings for each resource. Key examples:
   - DMS replication instance: the public access flag follows the connectivity decision (`references/shared/prerequisites-and-connectivity.md`, "DMS Replication Instance — Network Configuration"), and one of the two flags is always passed because the API default is public. IPv6-only source: `--publicly-accessible` with `--network-type DUAL`, only after the user agrees to the public address and the reason is stated. Source reachable over IPv4 with a NAT gateway in the DMS subnets: `--no-publicly-accessible`
   - DMS target endpoint: must include `AfterConnectScript` for FK bypass when schema has FKs
   - Both endpoints: must use `SslMode: require`

6. **ALWAYS run a network assessment before creating Aurora, DMS, or any VPC resources.** Follow Decision 0 in `references/phases/mobilize/mobilize.md`. This includes: detecting source IPv6/IPv4 status, assessing VPC subnets, calculating CIDR blocks, and presenting the plan to the user for approval. Never provision infrastructure without this assessment.

7. **IPv6-only Supabase sources need a planned online route.** For online migration from an IPv6-only source, show the user the facts in `references/shared/prerequisites-and-connectivity.md` → "Connectivity Routes: Facts" and record the user's choice: AWS DMS (Route A, a publicly accessible replication instance in dual-stack mode with `--network-type DUAL`, only after the user agrees to the public address; Route B2, a private instance with a relay; or Route C (DMS with CDC over the Supabase IPv4 add-on and a NAT gateway, private replication instance; this is the architecture, and the user verifies it in their own environment)), a bastion for `pg_dump` when seconds of downtime are acceptable. Native logical replication applies when the Supabase IPv4 add-on and a NAT gateway provide an IPv4 route. It also applies through the relay or the publicly accessible writer routes listed under Verification status in `references/shared/prerequisites-and-connectivity.md`; the publicly accessible route needs the user's explicit requirement and consent. Steps: `references/shared/prerequisites-and-connectivity.md` → "Online Migration from IPv6-Only Supabase Sources".

8. **ALWAYS create a migration branch before modifying application code.** Never modify the main/production branch directly during migration. Deploy the migration branch to a preview/staging environment for testing before cutover.

   **CHECKPOINT — Before writing ANY application code:**
   1. Read `references/phases/migrate/migrate-cutover.md` → "Application Code Refactoring & Testing" section
   2. Read `references/shared/feature-mapping-app-refactor.md` → "Application Code Refactoring" and `references/shared/feature-mapping-vercel-dms-cost.md` → "Vercel + Aurora Connectivity" sections
   3. Create the migration branch (`git checkout -b migration/aurora-refactor`)
   4. Only THEN begin modifying application files

9. **ALWAYS calculate and verify subnet CIDRs before creating subnets.** List all existing subnets, identify used CIDR ranges, calculate available blocks, and present proposed CIDRs to the user and must ask for user's consent. Never create subnets without verifying no conflicts exist.

10. **When DMS is needed, create all resources with correct settings on the first attempt.** Do not run a DMS command until `decisions.dms` is recorded in `preferences.json` and valid (`python3 "<SKILL_BASE>/../../scripts/validate-artifacts.py" --run-dir <dir> --skill supabase-to-aws`, run from the project directory; Mobilize "Record the DMS decisions" says what to do when that file does not exist). Only a `RULE_VIOLATION` line that names `decisions.dms` blocks the first DMS command. Required-key errors for Mobilize results that are not written yet are expected before the first render and do not block it. Read "AWS DMS Setup (Fallback Path)" in `references/phases/mobilize/mobilize-replication.md` before creating any DMS resource. It holds the only create commands. The public flag: `--publicly-accessible` or `--no-publicly-accessible`, chosen from the connectivity decision and never left to the default. The ModifyReplicationInstance API reference lists no `PubliclyAccessible` parameter ([API reference](https://docs.aws.amazon.com/dms/latest/APIReference/API_ModifyReplicationInstance.html), read 2026-12-18), so treat the flag as fixed when the instance is created (`--network-type` can be changed with `modify-replication-instance`). Settings that cause FK errors if missing: `AfterConnectScript` on target endpoint. The secrets role trust policy names the regional principal `dms.<region>.amazonaws.com`, which the AWS documentation gives; the recipe also keeps `dms.amazonaws.com` because the tested run listed it.

11. **Record evidence right after each step, and never complete a phase without its validated report.** In Mobilize, Migrate and Modernize, run `scripts/record-stage-result.py` right after each step that produces evidence, never at the end. Set `phases.<stage>` to `completed` only after `<stage>-results.json` is written, `<stage>-report.html` and `<stage>-report.md` are rendered and validated, and the user has seen the report summary (`references/shared/stage-reports.md`). Never write a secret, password, token or connection string into a results file. Report only the four status words: `verified`, `not verified live`, `not checked`, `failed`.
