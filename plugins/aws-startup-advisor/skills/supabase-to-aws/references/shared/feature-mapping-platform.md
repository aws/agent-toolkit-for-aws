> Part 1 of 3 of this playbook (the file is split to keep each phase load under budget). File map: [shared/README.md](README.md).

# Supabase to Aurora / RDS PostgreSQL — Feature Mapping and Replacement Guide

## Overview

This file maps Supabase platform features to their AWS replacements when migrating from Supabase to Aurora PostgreSQL or RDS PostgreSQL. It covers schema exclusions, Auth → Cognito, Storage → S3, Realtime → AppSync, Edge Functions → Lambda, PostgREST API replacement, Supabase CLI replication configuration, Supabase MCP tool usage (read-only), DMS plugin configuration, and cost comparison. Use this alongside the general-purpose phase files (01–04) which handle the database migration itself.

## Supabase Schema Exclusions

Supabase creates several internal schemas that should NOT be migrated to Aurora. Exclude these during schema export and data migration:

| Schema | Purpose | Migrate? |
| ------ | ------- | -------- |
| `public` | Application tables | Yes — primary migration target |
| `auth` | Supabase Auth (users, sessions, tokens) | No — replace with Amazon Cognito or custom auth |
| `storage` | Supabase Storage (file/bucket metadata) | No — replace with Amazon S3 |
| `realtime` | Supabase Realtime (subscriptions) | No — replace with AWS AppSync or WebSocket API |
| `extensions` | PostgreSQL extension installations | No — recreate extensions on Aurora |
| `supabase_functions` | Edge Functions metadata | No — replace with AWS Lambda |
| `supabase_migrations` | Supabase CLI migration history | No — keep the migration files in version control |
| `graphql`, `graphql_public` | `pg_graphql` objects | No — replace with AWS AppSync or API Gateway + Lambda |
| `vault` | Supabase Vault secrets | No — recreate the secrets in AWS Secrets Manager |
| `pgsodium`, `pgsodium_masks` | `pgsodium` encryption helpers | No — see the extension table below |
| `net` | `pg_net` request queue | No — replace with AWS Lambda |
| `cron` | `pg_cron` job tables | No — list the jobs, then recreate them on Aurora with `pg_cron` or use Amazon EventBridge Scheduler |
| `pgbouncer` | Connection pooler helpers | No — Supabase platform internals |
| `_realtime`, `_analytics`, `_supavisor` | Realtime, Logflare, and pooler internals | No — Supabase platform internals |
| `pgtle` | Trusted language extensions registry | No — recreate extensions on Aurora |

This table is the one maintained list. The exact-count query in `discovery-queries.md` § D3 and the copy of it in `phases/assess/assess-analysis.md` exclude every schema named here, plus `pg_catalog` and `information_schema`; a contract test checks that both queries stay in step with this table. When Supabase adds an internal schema, add it here and to both queries.

When using `pg_dump`, exclude these schemas:

```bash
pg_dump -h db.<project-ref>.supabase.co -U postgres -d postgres \
  --no-owner --no-acl \
  -N auth -N storage -N realtime -N extensions -N supabase_functions \
  -N supabase_migrations -N graphql -N graphql_public -N vault \
  -N pgsodium -N pgsodium_masks -N net -N cron -N pgbouncer \
  -N _realtime -N _analytics -N _supavisor -N pgtle \
  -F c -f supabase_dump.backup
```

When configuring DMS table mappings, include only the `public` schema (or other application schemas):

```json
{
  "rules": [{
    "rule-type": "selection",
    "rule-id": "1",
    "rule-name": "select-public-tables",
    "object-locator": { "schema-name": "public", "table-name": "%" },
    "rule-action": "include"
  }]
}
```

## Supabase Extension Compatibility with Aurora PostgreSQL

This is a fixed fallback list, a snapshot from when the skill was written, and Aurora's extension support changes by version. Use it only when no AWS documentation tool is available at Assess (`aurora_source` is `fixed_list`); the documentation check is in `phases/assess/assess-analysis.md` § Extensions Audit. The cluster check at Mobilize (`phases/mobilize/mobilize-target.md` § Check extensions on the cluster) overrides this table and the documentation. A name that is not in the table is `needs_review`, never `compatible`.

| Extension | Available on Aurora? | Action |
| --------- | -------------------- | ------ |
| `pgcrypto` | Yes | Recreate on Aurora (`CREATE EXTENSION IF NOT EXISTS pgcrypto;`) |
| `uuid-ossp` | Yes | Recreate on Aurora |
| `pg_stat_statements` | Yes | Recreate on Aurora (add to `shared_preload_libraries` via parameter group) |
| `postgis` | Yes | Recreate on Aurora |
| `pg_trgm` | Yes | Recreate on Aurora |
| `btree_gist` | Yes | Recreate on Aurora |
| `btree_gin` | Yes | Recreate on Aurora |
| `hstore` | Yes | Recreate on Aurora |
| `citext` | Yes | Recreate on Aurora |
| `intarray` | Yes | Recreate on Aurora |
| `ltree` | Yes | Recreate on Aurora |
| `tablefunc` | Yes | Recreate on Aurora |
| `unaccent` | Yes | Recreate on Aurora |
| `fuzzystrmatch` | Yes | Recreate on Aurora |
| `pg_buffercache` | Yes | Recreate on Aurora |
| `vector` | Yes (listed as `pgvector`) | Recreate on Aurora (`CREATE EXTENSION IF NOT EXISTS vector;`) |
| `pgaudit` | Yes (listed as `pgAudit`) | Recreate on Aurora (add to `shared_preload_libraries` via parameter group) |
| `supabase_vault` | No — Supabase-specific | Replace with AWS Secrets Manager or AWS KMS for stored secrets; move the secrets out of the database |
| `pgsodium` | No — Supabase-specific | Replace with AWS KMS (envelope encryption in the application layer) or `pgcrypto` for simple hashing |
| `pg_graphql` | No — Supabase-specific | Replace with AWS AppSync or API Gateway + Lambda |
| `pg_net` | No — Supabase-specific | Replace with AWS Lambda (HTTP calls from application layer) |
| `pg_jsonschema` | No — Supabase-specific | Validate JSON in the application layer, or use a `CHECK` constraint with plain SQL JSON functions |
| `pgjwt` | No — Supabase-specific | Replace with Amazon Cognito JWT validation or application-layer JWT handling |
| `supautils` | No — Supabase-specific | Internal Supabase utility — no replacement needed (not used by application code) |

Use `list_extensions` via Supabase MCP to discover all installed extensions, then cross-reference with this table only when the documentation check is not possible.

## Supabase Feature Audit Queries

Run these queries on Supabase (via Supabase MCP `execute_sql` or psql) to understand which platform features are in use:

```sql
-- Auth users count
SELECT COUNT(*) AS auth_user_count FROM auth.users;

-- Auth providers in use
SELECT DISTINCT provider FROM auth.identities;

-- Storage objects count and total size
SELECT COUNT(*) AS object_count,
  pg_size_pretty(SUM((metadata->>'size')::bigint)) AS total_size
FROM storage.objects;

-- Storage buckets
SELECT id, name, public, created_at FROM storage.buckets ORDER BY name;

-- Realtime subscriptions (if table exists)
SELECT COUNT(*) AS subscription_count FROM realtime.subscription;

-- Edge Functions metadata: the table is absent on some projects, so check for it first
SELECT to_regclass('supabase_functions.functions')::text AS edge_functions_table;

-- Run only when the line above returned a name
SELECT id, name, created_at FROM supabase_functions.functions ORDER BY name;
```

On the Supabase project used to check these queries (PostgreSQL 17.6, observed on 2026-12-17) `supabase_functions.functions` did not exist, so a missing table does not show that Edge Functions are unused. Ask the user, or call the Supabase MCP `list_edge_functions` tool when it is available.

### RLS Policies Referencing Supabase Functions

Identify RLS policies that use Supabase-specific functions (these need updating after migration):

```sql
-- Policies referencing auth.uid() or auth.jwt()
SELECT schemaname, tablename, policyname, qual, with_check
FROM pg_policies
WHERE qual::text LIKE '%auth.uid()%'
   OR qual::text LIKE '%auth.jwt()%'
   OR with_check::text LIKE '%auth.uid()%'
   OR with_check::text LIKE '%auth.jwt()%'
ORDER BY schemaname, tablename;
```

These policies will fail on Aurora because `auth.uid()` and `auth.jwt()` are Supabase-specific functions. Options:

1. Replace with application-layer authorization (remove RLS, enforce in app code)
2. Create equivalent functions on Aurora that extract user identity from a session variable (e.g., `current_setting('app.user_id')`)
3. Use Amazon Cognito tokens passed via application and set as session variables

## Supabase Auth → Amazon Cognito (or Alternative)

Supabase Auth (`auth.*` schema) provides user management, JWT tokens, OAuth providers, and magic links.

### Replacement Options

1. **Amazon Cognito** — managed user pools, OAuth/OIDC, MFA, hosted UI
2. **Auth0** — third-party, feature-rich, easy migration
3. **Custom JWT auth** — application-level auth with Aurora as the user store

This skill records Cognito, Auth0, custom JWT, or keep on Supabase as the replacement choices (Q16). AWS Amplify also offers sign-in as part of its backend, with an optional managed sign-in page, and it can use an existing Amazon Cognito user pool as a sign-in provider. It is mentioned for information only. It is not a Q16 option and changes no step below. See `references/shared/aws-amplify-when-it-fits.md`.

### Migration Steps (Cognito)

When this runs: Assess records only the choice. This section runs when the user asks to move the users, and not before `phases.assess` is `completed`. A no, or a request to change the plan, means nothing is exported or created: revise the plan and ask again, or stop and leave `features.auth.intent` as it is. The yes is not stored. It covers the plan as shown in this conversation. If the session is resumed, show the plan again. Before you quote a Cognito limit or quota to the user (the bcrypt cost limit, the daily email quota, import limits), read the current Cognito import page and quotas page again (the URLs are in step 3), cite the page and the date you read it, and tell the user to check the quotas of their own account. If you cannot read a page, say "not confirmed" and point the user to it.

Confirm the user migration first. Before any user export, hash export, user pool or app client creation, import job, or Lambda deployment, show the user the user-migration plan and wait for explicit confirmation. Without it, export and create nothing. The plan states:

- how many users are in scope and which (use the Assess counts or a read-only count query, not an export)
- the password route (hash import, reset on first sign-in, migrate-user Lambda, or reset emails) and why
- which users are skipped or handled differently (banned, no usable hash such as an empty or malformed hash or a bcrypt cost of 14 or above (the import tool page documents a maximum of 12, and a test accepted cost 13), OAuth-only, unconfirmed email). The import limit is documented as of 2026-12-11 and can change.
- the user pool and app client settings that matter (username attribute, verified attribute, public client without secret, password policy)
- that the agent's own queries on the Supabase side stay read-only (the migrate-user Lambda route is the exception: each password check is a real Supabase sign-in that creates a session and updates `last_sign_in_at`), and that password hashes are never shown in chat or written to the repo

1. Export user data from Supabase:

   ```sql
   SELECT id, email, email_confirmed_at, phone, phone_confirmed_at, raw_app_meta_data->>'provider' AS provider,
          (encrypted_password IS NOT NULL AND encrypted_password <> '') AS has_password,
          raw_user_meta_data, created_at, banned_until, deleted_at, is_anonymous
   FROM auth.users
   ORDER BY created_at;
   ```

   Tell the user about rows that are deleted (`deleted_at`), banned (`banned_until` in the future), or anonymous (`is_anonymous`), and move them only if the user says so. The Cognito CSV has no ban field, so a banned user who is moved is imported as an enabled user: run `admin-disable-user` for each one after the import. Decide from `has_password`, not from `provider`: `provider` is only the first provider the user signed up with (the Supabase user object page, https://supabase.com/docs/guides/auth/users), so a user whose `provider` is not `email` can still have a password. Users with `has_password` false have no password and go through step 4, Option A, or Option C in step 3. Option B checks the password against Supabase, so it cannot work for them.

2. Import users to Cognito using `AdminCreateUser` API or CSV import. Map `email` to `email`, `email_confirmed_at` (not null) to `email_verified`, and `raw_user_meta_data.full_name` to `name`. The CSV import rejects a row whose email is not verified (`email_verified` false or blank), so a hash cannot be imported for an unconfirmed user. Users whose `email_confirmed_at` is null are skipped by default and listed in the plan. Supabase documents that, by default, a user with an unverified email cannot sign in, and the CSV import rejects a row with no verified attribute. Import them as verified only if the user says so, and say what it means: an address nobody confirmed is marked verified in Cognito. The other route, `AdminCreateUser` with `email_verified` false, needs a password for each user that you do not have from a hash. A user whose `phone_confirmed_at` is not null can be imported with `phone_number_verified` true if the pool auto-verifies phone. A password reset email needs a verified email. Cognito sets `sub` and the user creation date itself, so the Supabase `id` and `created_at` cannot be kept in those fields. To keep them, define custom attributes (for example `custom:supabase_user_id` and `custom:supabase_created_at`) before the import, and remap any table or policy keyed by the Supabase user id. A custom attribute can be added to an existing pool but cannot be removed afterwards, so fetch the CSV header again after adding one.

3. Handle passwords. Supabase stores bcrypt hashes in `auth.users.encrypted_password` (for example `$2a$`). Cognito can import bcrypt hashes through a CSV import job (`create-user-import-job` with `--password-hashing-algorithm BCRYPT`), so these users keep their password and sign in with the `USER_PASSWORD_AUTH` flow the first time. AWS documents a maximum bcrypt cost factor of 12 (documented as of 2026-12-11, https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-user-pools-using-import-tool.html; check the current page). A test import on 2026-12-10 accepted cost 13 and rejected cost 14 and above, so read the job log for the rows that fail. SRP is not available before a user's first password sign-in (the call fails with `InvalidParameterException`, "Missing required parameter PASSWORD"), so the app must use `USER_PASSWORD_AUTH` first. A job with a `password_hash` column fails at once without the algorithm flag. A row with a malformed hash or a bcrypt cost of 14 or above fails for that user and the user is not created, while the other rows import. A row with an empty `password_hash` creates the user as `RESET_REQUIRED`, and that user must reset the password. A CSV where every `password_hash` is empty fails, so leave the column out of that CSV and set no algorithm flag. Check `ImportedUsers`, `SkippedUsers`, `FailedUsers`, and the job's CloudWatch log, not only the job status: a job can end `Failed` while most rows imported, and a re-run skips users that already exist. The step 1 export leaves out `encrypted_password` and carries `has_password` instead. Read the hash only for this import, and treat it as sensitive data. Users with no usable hash need one of these options:
   - Option A: Force password reset for all users on first login
   - Option B: Use Cognito "migrate user" Lambda trigger — authenticates against old system on first login, then stores in Cognito. Cognito runs the trigger only for a user that does not exist in the pool yet, so leave these users out of the import in step 2. Import the users who have not signed in by a date you set with the hash import or Option A.
   - Option C: Send password reset emails to all users before cutover. Only users with a verified email can receive one. The Cognito default email sender allows 50 emails per day per AWS account (a documented quota as of 2026-12-11, https://docs.aws.amazon.com/cognito/latest/developerguide/quotas.html; check the current quotas page and the user's own account), so a larger user base needs an Amazon SES email configuration. The email carries a code, so the app or the Cognito managed login must let the user enter it.

4. Configure OAuth providers (Google, GitHub, Apple, etc.) in Cognito to match Supabase Auth providers. On a federated user's first sign-in, Cognito uses a local profile only if you linked one, and otherwise creates a new profile. AWS documents (page read 2026-12-11) linking an imported user with `AdminLinkProviderForUser` before that sign-in, in a planned task or a pre sign-up Lambda trigger, and warns to link only identities and attributes the application owner trusts (https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-user-pools-identity-federation-consolidate-users.html)

5. Update application to use Cognito SDK instead of Supabase Auth SDK

### RLS Policy Updates

If the application uses RLS policies that reference `auth.uid()`:

```sql
-- Create a replacement function on Aurora
CREATE OR REPLACE FUNCTION app_user_id() RETURNS uuid AS $$
  SELECT current_setting('app.user_id', true)::uuid;
$$ LANGUAGE sql STABLE;

-- Update RLS policies to use the new function
-- Example: replace auth.uid() with app_user_id()
ALTER POLICY "Users can view own data" ON public.profiles
  USING (user_id = app_user_id());
```

The application must set the session variable before each request:

```sql
SET LOCAL app.user_id = '<cognito-user-sub>';
```

## Supabase Storage → Amazon S3

Supabase Storage (`storage.*` schema) provides file storage with bucket management.

### Replacement

- **Amazon S3** for file storage
- **CloudFront** for CDN delivery
- Application-level metadata management (or DynamoDB for file metadata)

### Migration Steps

1. Export file metadata from Supabase:

   ```sql
   SELECT id, bucket_id, name, metadata, created_at
   FROM storage.objects
   ORDER BY bucket_id, name;
   ```

2. Download files from Supabase Storage API. The agent shows these commands and the user runs them in their own shell. The agent never asks for the service role key, never reads or prints it, and never puts it in a command line. The user sets it as an environment variable first, and removes it when the downloads are done:

   ```bash
   # The user sets the key in their own shell. The input is hidden and never goes into chat or shell history
   echo -n "Enter service role key: " && read -s SUPABASE_SERVICE_ROLE_KEY && echo && export SUPABASE_SERVICE_ROLE_KEY

   # For each file, download via Supabase Storage API. The key reaches curl on stdin
   printf 'header = "Authorization: Bearer %s"\n' "$SUPABASE_SERVICE_ROLE_KEY" | \
     curl --config - "https://<project-ref>.supabase.co/storage/v1/object/<bucket>/<path>" \
     -o "<local-path>"

   # When the downloads are done
   unset SUPABASE_SERVICE_ROLE_KEY
   ```

   `-H "Authorization: Bearer $SUPABASE_SERVICE_ROLE_KEY"` also keeps the key out of shell history, but the shell expands it into the `curl` arguments, where other local users can see it in a process listing while `curl` runs. `printf` is a shell builtin, so the form above keeps the key out of the arguments too (checked locally with a dummy value in bash and zsh on 2026-12-11).

3. Create matching S3 buckets and upload files:

   ```bash
   aws s3 cp <local-path> s3://<bucket-name>/<path>
   ```

4. Update application to use AWS SDK for S3 operations instead of Supabase Storage SDK

5. Configure CloudFront distribution for public file delivery (if applicable)

## Supabase Realtime → AWS AppSync or WebSocket API

Supabase Realtime provides real-time subscriptions to database changes via WebSocket.

### Replacement Options

1. **AWS AppSync** — managed GraphQL with real-time subscriptions
2. **API Gateway WebSocket API** — custom WebSocket connections
3. **Amazon SNS/SQS** — event-driven notifications (not real-time to client)
4. **Aurora PostgreSQL triggers + Lambda** — trigger Lambda on data changes, push to clients via AppSync or WebSocket

### Migration Approach

1. Identify which tables/events have Realtime subscriptions in the application
2. Choose the replacement based on the subscription pattern:
   - Simple data change notifications → AppSync subscriptions
   - Complex filtering or custom logic → API Gateway WebSocket + Lambda
   - Server-to-server events → SNS/SQS
3. Implement the replacement in the application layer
4. Test real-time behavior matches the original Supabase Realtime experience

## Supabase Edge Functions → AWS Lambda

Supabase Edge Functions run Deno-based serverless functions at the edge.

### Replacement Options

1. **AWS Lambda** — serverless compute, any runtime (Node.js, Python, Go, etc.)
2. **Lambda@Edge** — for CloudFront edge processing
3. **CloudFront Functions** — lightweight edge logic (viewer request/response only)

### Migration Steps

1. List all Edge Functions. Use the Supabase MCP `list_edge_functions` tool when it is available, or this query when `supabase_functions.functions` exists:

   ```sql
   SELECT id, name, created_at FROM supabase_functions.functions ORDER BY name;
   ```

2. For each function:
   - Review the Deno/TypeScript source code and dependencies
   - Rewrite in the target Lambda runtime (Node.js recommended for Deno→JS migration)
   - Configure API Gateway or direct Lambda invocation
   - Update application to call Lambda endpoints instead of Supabase Edge Function URLs

3. Test each migrated function against the same inputs/outputs as the original

## Supabase PostgREST API Replacement

Supabase auto-generates a REST API from the database schema via PostgREST.

### Replacement Options

1. **Direct database connection** — most applications already have this; simplest option
2. **API Gateway + Lambda** — for a REST API layer over Aurora
3. **AWS AppSync** — for a GraphQL API over Aurora
4. **PostgREST on ECS/Fargate** — if you want to keep the exact same API pattern (self-hosted)

### Decision Guidance

- If the application primarily uses the Supabase client SDK for data access → switch to direct database connection via an ORM or query builder
- If external clients depend on the REST API → build an API Gateway + Lambda layer
- If the team prefers GraphQL → use AppSync with Aurora as the data source

AWS Amplify has a PostgREST-compatible data API. It serves the tables of the backend database that Amplify creates and runs for the app. The Aurora route in this skill keeps the database in your own Aurora cluster, where the Aurora Data API takes SQL, not PostgREST queries. Amplify is mentioned for information only and is not a replacement option here. See `references/shared/aws-amplify-when-it-fits.md`.

## Supabase CLI Replication Configuration

Supabase requires CLI commands to configure replication parameters. These cannot be done via SQL or the Supabase MCP server.

### Configuration

Read the current values first and change only what the migration needs, with the user's agreement. The steps, the restart rule and the command form are in `references/shared/prerequisites-and-connectivity.md` → "Replication Parameters (Supabase CLI)". Never restart a live project without the user's agreement.

### Prerequisites

- Supabase CLI installed (`npm install -g supabase`)
- Logged in (`supabase login`)
- Instance size XL or greater recommended for replication performance (logical replication is available on all Supabase plans including Free, but XL provides better throughput for production migrations)
- The routes for an IPv6-only source (DMS in dual-stack mode, DMS over the Supabase IPv4 add-on and a NAT gateway (Route C), a relay, the Supabase IPv4 add-on with a NAT gateway, or a publicly accessible writer), with their cost, speed, security and feature facts, are in `references/shared/prerequisites-and-connectivity.md` → "Connectivity Routes: Facts". The user chooses. A direct subscription from a private dual-stack writer to an IPv6-only publisher timed out in the tests listed under Verification status in `prerequisites-and-connectivity.md`. Native replication also runs through the relay or the publicly accessible writer routes listed there.

### Verification

After the user runs the CLI commands, verify the configuration via Supabase MCP (compare with the values the user agreed to):

```sql
SHOW max_replication_slots;
SHOW max_wal_senders;
SHOW wal_sender_timeout;
```

## Supabase MCP Tool Usage

For available MCP tools and read-only mode behavior, see `references/shared/prerequisites-and-connectivity.md` → "Supabase MCP Server".
