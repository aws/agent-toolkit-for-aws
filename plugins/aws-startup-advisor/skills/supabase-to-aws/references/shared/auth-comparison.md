# Auth Reference — Supabase vs Aurora PostgreSQL

Use this file when evaluating: (1) which Supabase auth patterns are safe to keep vs must be replaced, (2) Aurora database connection auth methods, (3) security risks of Supabase key patterns on Aurora.

For feature-by-feature migration steps (GoTrue → Cognito, Storage → S3, Realtime → AppSync, RLS policy rewriting), see `references/shared/feature-mapping-platform.md` (not while Q16 is open).

---

## Auth Architecture Difference

**Supabase**: Auth is a platform service (GoTrue). It issues JWTs, sets PostgreSQL session roles, and enables `auth.uid()` in RLS policies via PostgREST middleware.

**Aurora PostgreSQL**: No built-in auth service. App authenticates to PostgreSQL directly via password (Secrets Manager) or IAM token. User identity for RLS must be set explicitly as a session variable by the application.

### RLS: Supabase → Aurora Pattern Mapping

| Supabase pattern | Aurora equivalent |
| ---------------- | ----------------- |
| `auth.uid()` in policy | `current_setting('app.current_user_id', true)::uuid` |
| `auth.jwt()->>'role'` | `current_setting('app.current_role', true)` |
| Role `authenticated` | App sets session var after verifying Cognito/custom JWT |
| Role `anon` | N/A — Aurora is not publicly accessible; no PostgREST layer |
| `service_role` bypass | N/A — use least-privilege DB user |

**MANDATORY**: `auth.uid()` does not exist on Aurora. A policy that calls it does not fail silently. PostgreSQL checks the function when the policy is created, so creating the policy, or restoring a schema that contains it, stops with `function auth.uid() does not exist` (tested on a local PostgreSQL 14.17 on 2026-12-11, not on Aurora; both run the PostgreSQL parser). Expect that error during the schema restore and rewrite the policy first. Only a replacement `auth.uid()` that returns NULL lets the policy be created, and then it matches no rows, so every query returns an empty result with no error. Do not create such a stub function to get past the error. Audit and rewrite before cutover:

```sql
SELECT schemaname, tablename, policyname, qual, with_check
FROM pg_policies
WHERE qual::text LIKE '%auth.uid()%'
   OR qual::text LIKE '%auth.jwt()%'
   OR with_check::text LIKE '%auth.uid()%';
```

Set session variable before each request (application server, after verifying JWT):

```sql
SET LOCAL app.current_user_id = '<verified-user-id>';
```

---

## When Supabase-Style Auth Should NOT Be Used on Aurora

### `service_role` key — never use equivalent

Bypasses ALL RLS. The Aurora equivalent would be using the `postgres` admin user in application code — equally dangerous. The application connects as its own least-privilege role (`NOSUPERUSER`, `NOBYPASSRLS`, not the table owner) with its own Secrets Manager secret. Mobilize Decision 12 asks whether the user provides that role, and `phases/mobilize/mobilize-target.md` § Application database role has the creation and verification steps. The RDS-managed administrator secret is never the application's secret.

### `anon` key — not applicable

The `anon` key exists to identify callers to PostgREST (Supabase's public HTTP API). Aurora lives in a private VPC with no public API layer. Server-side apps connect via PostgreSQL wire protocol — no key needed.

### Static AWS credentials in Vercel

**NEVER** set `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` in Vercel env vars. Use Vercel OIDC federation — auto-rotating, scoped credentials per function invocation. See `references/shared/feature-mapping-vercel-dms-cost.md` → "Vercel + Aurora Connectivity".

---

## Aurora Database Authentication Methods

| Method | When | How |
| ------ | ---- | --- |
| Password (Secrets Manager) | Default | Retrieve at runtime: `aws secretsmanager get-secret-value` |
| IAM database auth | EC2/Lambda with IAM roles | `aws rds generate-db-auth-token`; grant `rds_iam` to DB user |
| Vercel OIDC + Data API | Vercel deployments | OIDC federation; no static credentials |

**Before creating any DMS endpoint**, resolve the correct secret from the cluster — do NOT scan Secrets Manager:

```bash
aws rds describe-db-clusters \
  --db-cluster-identifier <cluster-id> \
  --query 'DBClusters[0].{User:MasterUsername,SecretArn:MasterUserSecret.SecretArn}'
```

Confirm username matches before building the endpoint.

---

## Agent Decision Rules

1. App uses GoTrue sign-in → replace with Cognito. See `references/shared/feature-mapping-platform.md` → "Supabase Auth → Amazon Cognito" (not while Q16 is open; rule 8 says when).
2. App has RLS policies → audit for `auth.uid()`. Rewrite to `current_setting('app.current_user_id')`. Application sets session var per request.
3. App is server-rendered (Next.js SSR, Express) → no `anon` key needed. Server connects to Aurora directly.
4. App is Vercel-hosted → Vercel OIDC + Aurora Data API. Never static keys.
5. App is database-only (no user accounts) → no auth service replacement needed. Update connection string only.
6. DMS target endpoint → always resolve secret from `describe-db-clusters`, not from a Secrets Manager list scan.
7. App is a web app that meets every condition in `references/shared/aws-amplify-when-it-fits.md` (it uses Supabase Auth or the Supabase SDK for table access) → show that file's pointer once. Rule 1 still applies: the plan stays on Cognito, Auth0, or custom JWT unless the user chooses otherwise.
8. `auth.users` has rows but the app code has no sign-in calls (no `.auth.` use; `application.uses_supabase_auth_calls` in `source-inventory.json` is false, and when it is null, read the app source or ask the user) → say "users exist, no sign-in code in the app" and offer, in Q16: Cognito, Auth0, custom JWT, keep on Supabase, or "no replacement needed (no sign-in in the app)". Rules 1 and 5 do not decide this case. When the user does not answer the Auth part of Q16, leave `features.auth.intent` null: the plan shows Auth as `Decision needed` with the open item "Auth: decision needed, no sign-in in the app" and lists no Cognito work, and the Q16 row of the Assumption Sheet carries the same words. Record "no replacement needed" as `features.auth.intent` `keep_on_supabase`, the value the plan renderer and validators already treat as nothing to replace. Write exactly `keep_on_supabase`; a value such as `no_replacement_needed` renders as a pending Cognito replacement. In `decision-summary.md` say which meaning applies: the user keeps using Supabase Auth, or nobody needs the users. For "no replacement needed", tell the user that `auth.users` is not copied to Aurora, so those rows go when the Supabase project is decommissioned. Do not start a Cognito replacement for it. Choosing Cognito, Auth0, or custom JWT here moves the users into that service. It does not add sign-in screens or session handling to the app. The AWS pages, read 2026-12-11, describe Cognito managed login and the Amplify managed sign-in page as pages that the app invokes or redirects to (check the current pages), so the app still needs a link or redirect to them (https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-user-pools-managed-login.html, https://docs.aws.amazon.com/amplify/latest/userguide/backend-auth.html). Adding them is outside this skill. If the user chooses Cognito, record the choice and do not export or create anything. The user-migration plan and its confirmation come when the user asks to move the users, after Assess is completed (`references/shared/feature-mapping-platform.md` → "Supabase Auth → Amazon Cognito").
