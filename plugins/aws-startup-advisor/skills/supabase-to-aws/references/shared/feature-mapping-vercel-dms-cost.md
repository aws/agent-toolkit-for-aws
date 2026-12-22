> Part 3 of 3 of this playbook (the file is split to keep each phase load under budget). File map: [shared/README.md](README.md).

## Vercel + Aurora Connectivity

Vercel serverless functions run outside your AWS VPC and cannot directly connect to a private Aurora instance. Choose a connectivity strategy based on your Vercel plan and security requirements. The plan column below is documented as of 2026-12-11 on the Vercel pages named in `references/phases/assess/assess-analysis.md` § Deployment Platform Assessment, and plans change. Check the user's own plan and Vercel's current page, and if the platform or plan is not listed, follow the research rule in that section before you answer. Say "not confirmed" when you cannot read the page.

### Connectivity Options

| Option | Vercel Plan | Security | Complexity | Best For |
| ------ | ----------- | -------- | ---------- | -------- |
| Aurora Data API | Any | High (HTTPS only, IAM auth) | Low | Simple CRUD apps, < 45s queries |
| Moving hosting to AWS (outside this skill) | N/A | See "Alternative: Moving Hosting to AWS" below | Medium | A user who has already decided to change hosting |
| Aurora public access | Any | Lower (IP-restricted) | Low | Dev/test only |
| Vercel Advanced Networking + PrivateLink | Pro (paid Advanced Networking), Enterprise | Private path through a dedicated endpoint in a VPC shared with other Vercel users (Vercel page) | High | Pro teams that need a private path |
| Vercel Secure Compute + PrivateLink | Enterprise | Highest (VPC peering) | High | Production with strict security |

### Recommended: Aurora Data API + Vercel OIDC

Aurora Data API provides HTTPS access to Aurora without VPC connectivity. Authentication uses **Vercel OIDC federation** with AWS IAM — no static credentials.

**NEVER use static AWS access keys (`AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`) for Vercel deployments.** Use Vercel OIDC federation which provides short-lived, auto-rotating credentials.

**Enable Data API on the Aurora cluster:**

```bash
aws rds enable-http-endpoint --resource-arn arn:aws:rds:<region>:<account>:cluster:<cluster-id> --region <region>
```

#### Vercel OIDC + AWS Setup

**Step 1: Enable OIDC in the Vercel project and read its issuer mode:**

- Vercel Dashboard → Project → Settings → Security → Enable "Secure backend access with OIDC federation".
- The same page shows the issuer mode, Team or Global. Ask the user which one is shown. The provider URL depends on it.
- Ask for the team slug (the path segment of the Vercel team URL) and the project name (Project → Settings → General). Do NOT infer them from AWS resources.

Source: [Vercel: Connect to Amazon Web Services](https://vercel.com/docs/oidc/aws), read 2026-10 and again 2026-12-11 (page last updated 2026-08-28; it says OIDC federation is available on all plans). The steps below follow that page, and Vercel can change them, so check the current page and the user's own plan.

**Step 2: Read the existing providers first (read-only):**

```bash
aws iam list-open-id-connect-providers
aws iam get-open-id-connect-provider --open-id-connect-provider-arn <provider-arn>
```

Look for a provider whose URL matches the issuer mode below and whose audiences include `https://vercel.com/<TEAM_SLUG>`. If one exists, show it to the user and reuse it. Do not create a duplicate. Read existing roles the same way (read-only) to spot a setup that can be reused, and show what you found for confirmation.

**Step 3: Create the AWS OIDC identity provider only if it is missing:**

| Issuer mode | Provider URL | Audience |
| ----------- | ------------ | -------- |
| Team | `https://oidc.vercel.com/<TEAM_SLUG>` | `https://vercel.com/<TEAM_SLUG>` |
| Global | `https://oidc.vercel.com` | `https://vercel.com/<TEAM_SLUG>` |

```bash
aws iam create-open-id-connect-provider \
  --url <provider-url> \
  --client-id-list "https://vercel.com/<TEAM_SLUG>"
```

If the command asks for a thumbprint, compute it as shown in `references/shared/troubleshooting.md` → "Vercel OIDC / IAM Authentication Failures".

By default the token `aud` claim is `https://vercel.com/<TEAM_SLUG>`. A custom audience such as `sts.amazonaws.com` can be requested with the `audience` option of `awsCredentialsProvider`. It must then be added to the provider's audiences and used in the `aud` condition of the trust policy.

Older runs of this skill wrote the provider with the client ID `urn:vercel:project:<project-id>` on the Global URL. That form may still work where the Global provider has that client ID registered. The documented form is the Team or Global issuer form above.

**Step 4: Create the roles with trust policies:**

Create a role dedicated to this cluster (for example `vercel-<cluster-id>-data-api`) instead of editing an older role. A role trusts one Vercel environment: the role that production traffic assumes trusts `environment:production` only, and previews get their own role (below). The condition keys use the provider host without `https://` as the prefix: `oidc.vercel.com/<TEAM_SLUG>` for Team mode, `oidc.vercel.com` for Global mode. The `sub` claim has the form `owner:<TEAM_SLUG>:project:<VERCEL_PROJECT_NAME>:environment:<ENVIRONMENT>`, where the environment is `development`, `preview`, `production` or a Custom Environment slug ([Vercel: OIDC reference](https://vercel.com/docs/oidc/reference), read 2026-12-17). Save the production trust policy as `trust-policy.json`. The example is for Team mode:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {
      "Federated": "arn:aws:iam::<AWS_ACCOUNT_ID>:oidc-provider/oidc.vercel.com/<TEAM_SLUG>"
    },
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": {
      "StringEquals": {
        "oidc.vercel.com/<TEAM_SLUG>:aud": "https://vercel.com/<TEAM_SLUG>",
        "oidc.vercel.com/<TEAM_SLUG>:sub": "owner:<TEAM_SLUG>:project:<VERCEL_PROJECT_NAME>:environment:production"
      }
    }
  }]
}
```

For Global mode, use `oidc-provider/oidc.vercel.com` in the principal and `oidc.vercel.com:aud` and `oidc.vercel.com:sub` as the condition keys.

**Preview role.** Preview deployments do not assume the production role. Create a second role with its own name (for example `vercel-<test-cluster-id>-data-api-preview`), point its permissions policy (Step 5) at a test cluster and the secret of that cluster's application role, and trust `environment:preview`. Add `environment:development` as a second value of the `sub` condition only when the user runs the app locally against that test cluster. The Team mode example:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {
      "Federated": "arn:aws:iam::<AWS_ACCOUNT_ID>:oidc-provider/oidc.vercel.com/<TEAM_SLUG>"
    },
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": {
      "StringEquals": {
        "oidc.vercel.com/<TEAM_SLUG>:aud": "https://vercel.com/<TEAM_SLUG>",
        "oidc.vercel.com/<TEAM_SLUG>:sub": "owner:<TEAM_SLUG>:project:<VERCEL_PROJECT_NAME>:environment:preview"
      }
    }
  }]
}
```

When no test cluster exists, do not give preview deployments a role on your own. Ask the user. One option the user can choose: a preview role for the rehearsal against the migrated cluster before cutover (that cluster is not serving production yet), repointed at a test cluster or removed at cutover. Whatever the user chooses, `environment:preview` is never added to the production role, so a preview build does not assume the role that production uses.

**Important**: A role whose trust covers more than one environment lets a preview deployment, including a v0 sandbox, assume the role that production uses. Keep one role per environment. A preview deployment that has no preview role, or that has variables from another environment, fails with an OIDC auth error, so set the variables per environment in Step 6.

```bash
aws iam create-role \
  --role-name vercel-<cluster-id>-data-api \
  --assume-role-policy-document file://trust-policy.json
```

For the preview role, save its trust policy as `trust-policy-preview.json` and run the same command with `--role-name vercel-<test-cluster-id>-data-api-preview` and `file://trust-policy-preview.json`.

**Step 5: Attach permissions policy:**

The secret in the policy is the secret of the application database role (`phases/mobilize/mobilize-target.md` § Application database role), never the RDS-managed administrator secret. Each role lists only the cluster and the secret of its own environment. Save as `permissions-policy.json`:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": [
      "rds-data:ExecuteStatement",
      "rds-data:BatchExecuteStatement",
      "rds-data:BeginTransaction",
      "rds-data:CommitTransaction",
      "rds-data:RollbackTransaction",
      "secretsmanager:GetSecretValue"
    ],
    "Resource": [
      "arn:aws:rds:<REGION>:<ACCOUNT_ID>:cluster:<CLUSTER_NAME>",
      "arn:aws:secretsmanager:<REGION>:<ACCOUNT_ID>:secret:<APP_ROLE_SECRET_NAME>*"
    ]
  }]
}
```

```bash
aws iam put-role-policy \
  --role-name vercel-<cluster-id>-data-api \
  --policy-name AuroraDataAPIAccess \
  --policy-document file://permissions-policy.json
```

For the preview role, use `permissions-policy-preview.json` (the test cluster ARN and the test cluster's application role secret) and the preview role name.

**Step 6: Set Vercel environment variables (no secrets):**

Production and Preview use different role ARNs and different `AURORA_*` values, so set every variable per Vercel environment. Set these for the **Preview** environment first, scoped to the migration branch (see "Preview Deployment with the Vercel CLI" below): `vercel env add <NAME> --environment preview --git-branch <branch>`. Their values are the preview role and the cluster and application role secret that the preview reads (Step 4). Production keeps running on the old database until cutover, so add the Production variables (the production role, the production cluster and its application role secret) and Development, if the user runs the app locally against Aurora, only at cutover or when the user asks. In the Vercel Dashboard this is Project → Settings → Environment Variables.

| Variable | Value |
| -------- | ----- |
| `AWS_REGION` | Aurora cluster region (e.g., `us-east-1`) — pin this explicitly, Vercel auto-sets it to function region otherwise |
| `AWS_ROLE_ARN` | Production: `arn:aws:iam::<ACCOUNT_ID>:role/vercel-<cluster-id>-data-api`. Preview: the preview role ARN |
| `AURORA_CLUSTER_ARN` | `arn:aws:rds:<region>:<account>:cluster:<cluster-id>` |
| `AURORA_SECRET_ARN` | ARN of the application role secret of the cluster that environment reads, never the RDS-managed administrator secret |
| `AURORA_DATABASE` | Database name on the Aurora cluster |

**Verify the Preview variables for the branch are set** before deploying to a preview branch. Preview deployments use the Preview environment, not Production.

No `AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY` is needed in any environment.

#### Preview Deployment with the Vercel CLI (observed on one run, CLI 65.0.0)

These points come from one preview rehearsal. They are observations, not guarantees, and the order matters:

1. **Push the migration branch first.** `vercel env add <NAME> --environment preview --git-branch <branch>` fails with `Branch "<branch>" not found in the connected Git repository` until the branch exists on the remote. Then add the branch-scoped variables, then trigger a new build (a new commit or `vercel redeploy`). Environment variable changes do not reach a deployment that is already built, and the first push built with the old values.
2. **CLI syntax.** In 65.x the flags are `--environment` and `--git-branch`. The positional environment arguments print a deprecation notice.
3. **Check the existing scopes before you add.** A project can already carry Production, Preview and Development variables for an older Aurora target. A branch-scoped Preview variable overrides them for that branch only, so production and other previews are unchanged. Run `vercel env ls` (names and scopes only, values are masked) and tell the user which scopes exist.
4. **`vercel link` writes local files.** It downloads a short-lived `VERCEL_OIDC_TOKEN` into `.env.local` and adds `.vercel` and `.env*` to `.gitignore`. Commit the `.gitignore` change and never commit `.env.local`.
5. **Protected previews.** `vercel curl <path> --deployment <url>` creates a deployment protection bypass token for the project when the preview is protected. Tell the user, who can remove it under Project Settings → Deployment Protection.
6. **Verify OIDC from AWS and the data path.** CloudTrail `AssumeRoleWithWebIdentity` events show the role name and the subject `owner:<team>:project:<project>:environment:preview`. Events lag a few minutes, and `lookup-events` did not return the `rds-data` `ExecuteStatement` calls in that run. Verify the data path from the page content and a write test through the preview. Server action ids are in the client chunks and change per build, so extract them from the deployed build and do not reuse local ones.
7. **Limit the trust for previews.** The preview role trusts `environment:preview` only, and the production role trusts `environment:production` only (Step 4). Production traffic does not assume a role created for a test cluster, and a preview build does not assume the production role.

#### Application Code — Aurora Data API Client with OIDC

Install dependencies (detect package manager from lockfile — use `pnpm add` if `pnpm-lock.yaml` exists, `yarn add` if `yarn.lock` exists, otherwise `npm install`):

```bash
# npm
npm install @aws-sdk/client-rds-data @vercel/oidc-aws-credentials-provider
# pnpm
pnpm add @aws-sdk/client-rds-data @vercel/oidc-aws-credentials-provider
# yarn
yarn add @aws-sdk/client-rds-data @vercel/oidc-aws-credentials-provider
```

Client implementation:

```typescript
import { RDSDataClient, ExecuteStatementCommand } from "@aws-sdk/client-rds-data"
import { awsCredentialsProvider } from "@vercel/oidc-aws-credentials-provider"

const client = new RDSDataClient({
  region: process.env.AWS_REGION!,
  credentials: awsCredentialsProvider({
    roleArn: process.env.AWS_ROLE_ARN!,
  }),
})

const RESOURCE_ARN = process.env.AURORA_CLUSTER_ARN!
const SECRET_ARN = process.env.AURORA_SECRET_ARN!
const DATABASE = process.env.AURORA_DATABASE || "postgres"

export async function query(sql: string, parameters?: any[]) {
  const command = new ExecuteStatementCommand({
    resourceArn: RESOURCE_ARN,
    secretArn: SECRET_ARN,
    database: DATABASE,
    sql,
    includeResultMetadata: true,
    parameters,
  })
  return client.send(command)
}
```

Reference: [Vercel OIDC + AWS](https://examples.vercel.com/docs/oidc/aws) | [Vercel OIDC AWS Credentials Provider](https://www.npmjs.com/package/@vercel/oidc-aws-credentials-provider)

**Authentication**: Vercel OIDC provides short-lived credentials (minutes) that auto-rotate on every function invocation. No static keys, no manual rotation, full CloudTrail audit trail.

**Limitations**: By default the Data API has a 45-second execution timeout per statement and a 1 MiB response size limit (documented as of 2026-12-11; see `references/shared/troubleshooting.md` § Data API Timeout and `references/shared/aurora-pg-best-practices.md` § Aurora Data API). For long-running queries or large result sets, use a direct connection via bastion/SSM instead.

**Pricing**: Data API is NOT free. It charges per API request:

- Pricing is tiered by volume (lower rate above 1 billion requests/month)
- Payloads metered in **32 KB increments** — a 64 KB payload counts as 2 requests
- **Free tier**: 1 million API requests/month, aggregated across regions, for the first year (documented as of 2026-12-11 in the [Aurora FAQ on connectivity](https://docs.aws.amazon.com/rds/latest/auroraextendedcontent/aurora-faq-connectivity.html); check the current pricing page)
- **Secrets Manager** is required (per-secret monthly fee + per-API-call fee)
- **MANDATORY**: Always query current Data API and Secrets Manager rates via the AWS Pricing MCP before presenting cost estimates:
  - Data API: `get_pricing` with `service_code="AmazonRDS"`, `region=<region>`, `filters=[{"Field": "usagetype", "Type": "CONTAINS", "Value": "Data-API-Usage"}]`
  - Secrets Manager: `get_pricing` with `service_code="AWSSecretsManager"`, `region=<region>`
- Do NOT hardcode prices or assume rates from memory — always query the Pricing MCP for current rates

**IMPORTANT**: Always include Data API request costs and Secrets Manager costs in the cost analysis when Data API is the connectivity method. Do NOT assume Data API is free.

### Aurora Data API — UUID Type Handling

When using the RDS Data API, UUID parameters require special handling. The Data API treats all string parameters as `text` type by default, which causes `operator does not exist: uuid = text` errors when comparing against UUID columns.

**Solution — Add `typeHint: "UUID"` to SqlParameter:**

```json
{
  "name": "id",
  "value": { "stringValue": "550e8400-e29b-41d4-a716-446655440000" },
  "typeHint": "UUID"
}
```

**Alternative — Cast in SQL:**

```sql
-- Cast column to text (the planner does not use the index on id)
SELECT * FROM users WHERE id::text = :id;

-- Cast parameter to uuid (the index on id stays usable)
SELECT * FROM users WHERE id = :id::uuid;
```

The `typeHint` approach is preferred because it leaves the UUID column untouched, so index usage is preserved. Apply this to all queries that filter or join on UUID columns.

See `references/shared/troubleshooting.md` → "UUID Type Mismatch" for additional details and resolution options.

### Automatic Pause and the Data API

When the plan prices automatic pause (`target.auto_pause` true in `cost-estimate.json`, a 0 ACU minimum for a development or staging database), an idle Aurora Serverless v2 instance is paused. Sources: [Scaling to Zero ACUs with automatic pause and resume](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html) and [ExecuteStatement, Errors](https://docs.aws.amazon.com/rdsdataservice/latest/APIReference/API_ExecuteStatement.html).

- A Data API request resumes a paused writer instance by itself, then Aurora processes it. No separate start call is needed.
- The request that finds the instance paused is cancelled with `DatabaseResumingException` (HTTP status 400). AWS says to wait a few seconds and try again, so **the application must retry**. Without a retry the first request after idle fails.
- Resume typically takes about 15 seconds. After more than 24 hours paused it can take 30 seconds or more. The total retry wait must be longer than that, and the function timeout of the host must be longer than the retry wait.
- Retry only `DatabaseResumingException`. Let every other error through, so a real failure still surfaces.
- Frequent Data API calls (for example a health check every minute) keep the instance awake, and the awake hours in the plan are then too low.

Retry recipe with bounded exponential backoff (1, 2, 4, 8, 16 and 32 seconds, 63 seconds in total, which covers the 30 seconds or more of a long pause):

```ts
import { RDSDataClient, ExecuteStatementCommand, type ExecuteStatementCommandInput } from "@aws-sdk/client-rds-data";

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
const DELAYS_MS = [1000, 2000, 4000, 8000, 16000, 32000];

export async function executeWithResumeRetry(client: RDSDataClient, input: ExecuteStatementCommandInput) {
  for (let attempt = 0; ; attempt++) {
    try {
      return await client.send(new ExecuteStatementCommand(input));
    } catch (error) {
      const resuming = (error as { name?: string }).name === "DatabaseResumingException";
      if (!resuming || attempt >= DELAYS_MS.length) throw error;
      await sleep(DELAYS_MS[attempt]);
    }
  }
}
```

The tested complete helper, with its own retry loop inside the `query` function, is in `data-api-app-guide.md`. Both retry shapes cover the measured resume of about 10 to 15 seconds.

An application whose users cannot wait for a resume should set `auto_pause` to false in the plan and keep the 0.5 ACU minimum. A cluster behind an RDS Proxy never pauses, because the proxy keeps connections open.

### Alternative: Moving Hosting to AWS (Outside This Skill)

This skill does not move or configure hosting. The Aurora Data API with Vercel OIDC, described above, stays the connectivity method for a Vercel app. The rest of this section is background for a user who has already decided to change hosting.

AWS names two products with Amplify in the name and lists them separately in [AWS Amplify and Amplify Hosting compared](https://docs.aws.amazon.com/amplify/latest/userguide/amplify-gen3-vs-amplify-hosting.html):

- **AWS Amplify** lists private VPC resources as available, and its plans page lists VPC connectivity on Pro and Pro Plus, not on Basic (documented as of 2026-12-11; check the current plans page and the user's own plan). A network connector sends the outbound traffic of an environment through subnets and security groups that the user chooses. Traffic to the public internet leaves through a NAT gateway in the user's VPC. The AWS page says that when the app has an AWS Amplify backend, each subnet needs a route for `0.0.0.0/0` to an available NAT gateway (a route to an internet gateway does not work) and a security group must allow outbound traffic on port 443, or the server code cannot reach its backend. The user creates the IAM operator role that Amplify assumes. Its trust policy must not contain an `aws:SourceAccount` condition, or Amplify cannot assume the role. See [Connect your app to private resources](https://docs.aws.amazon.com/amplify/latest/userguide/customize-your-app-vpc.html).
- **Amplify Hosting**, the older product, lists private VPC resources as not available. Its server-side rendered apps can use an IAM SSR compute role, which gives server-side code temporary credentials for AWS services. See [Adding an SSR Compute role](https://docs.aws.amazon.com/amplify/hosting/userguide/amplify-SSR-compute-role.html).

For Aurora specifically, the Aurora Data API needs no VPC connection, which is why it stays the preferred answer. Direct PostgreSQL access to a private Aurora instance from an app on AWS Amplify goes through the network connector.

Reference: [AWS Amplify and Amplify Hosting compared](https://docs.aws.amazon.com/amplify/latest/userguide/amplify-gen3-vs-amplify-hosting.html) | [Connect your app to private resources](https://docs.aws.amazon.com/amplify/latest/userguide/customize-your-app-vpc.html) | [Amplify Hosting SSR compute role](https://docs.aws.amazon.com/amplify/hosting/userguide/amplify-SSR-compute-role.html)

## Supabase DMS Configuration

When using AWS DMS with a Supabase source, the commands live in one place: `references/phases/mobilize/mobilize-replication.md` → "AWS DMS Setup (Fallback Path)". This section keeps the Supabase-specific reasons and points to the steps.

### Source Endpoint Plugin

Use `pluginName=test_decoding` in the source endpoint's extra connection attributes (Step 4 of the DMS setup).

Do NOT use `pglogical` — Supabase does not make the `pglogical` extension available. The `test_decoding` plugin is built into PostgreSQL and available on all Supabase instances. See the [AWS blog comparing test_decoding and pglogical](https://aws.amazon.com/blogs/database/comparison-of-test_decoding-and-pglogical-plugins-in-amazon-aurora-postgresql-for-data-migration-using-aws-dms/) for details on plugin differences.

### DMS Endpoint Credentials via Secrets Manager

Store DMS endpoint credentials in AWS Secrets Manager instead of passing plaintext username/password. This is the recommended approach for production migrations. The steps are in the DMS setup section:

- **Step 1** creates the source and target secrets with the secure input pattern. Each secret holds `username`, `password`, `host` and `port`. For the Supabase source the host is `db.<project-ref>.supabase.co`. Never paste a password in chat or in a command.
- **Step 1b** creates the IAM role that DMS uses to read the secrets (`SecretsManagerAccessRoleArn`): the trust policy for the DMS service principals and a permission policy limited to the two secrets.
- **Steps 4 and 5** create the endpoints. The secret and the role go inside `--postgre-sql-settings` as `SecretsManagerSecretId` and `SecretsManagerAccessRoleArn`, in a JSON file. `--secrets-manager-secret-id` and `--secrets-manager-access-role-arn` are not valid top-level flags, and the host and port stay in the secret, so the endpoint commands carry no `--server-name` or `--port`.

For the Aurora target endpoint, ALWAYS include:

- `--ssl-mode require` to enforce SSL for data in transit
- `"AfterConnectScript": "SET session_replication_role = 'replica';"` in the target settings file, to bypass FK checks during DMS load (see Decision 6 in `references/phases/mobilize/mobilize.md`, and Step 5 of the DMS setup)

### Heartbeat and Boolean Mapping

These are extra connection attributes on the endpoints (Steps 4 and 5 of the DMS setup), not task settings:

- `heartbeatEnable=true` prevents the replication slot from holding WAL during idle periods. DMS creates helper tables on the source for it (Step 4b)
- `mapBooleanAsBoolean=true` ensures PostgreSQL `boolean` maps correctly (DMS defaults to `varchar(5)`). It must be on both endpoints to take effect. As an extra connection attribute it is accepted on the source endpoint, rejected on the aurora-postgresql target endpoint as an extra connection attribute (observed on DMS 3.5.4 on 2026-12-15 and 2026-12-16), so the target endpoint gets `"MapBooleanAsBoolean": true` in `target-settings.json` (Step 5 of the DMS setup)

## Supabase Cost Comparison

Build a comparison table for the migration business case:

| Cost Component | Supabase (`<plan>`) | Aurora PostgreSQL |
|---------------|-------------------|-------------------|
| Compute | $`<supabase-monthly>` | $`<aurora-instance-monthly>` |
| Storage | Included / $`<extra>` | $`<per-gb-month>` × `<size-gb>` |
| I/O | Included | $`<per-million-io>` × `<estimated-io>` |
| Backup | Included | $`<backup-storage>` |
| Data Transfer | Included | $`<egress-estimate>` |
| Data API (if used) | N/A (PostgREST included) | Query via Pricing MCP: service_code="AmazonRDS", filter usagetype CONTAINS "Data-API-Usage" × `<estimated-requests>` (free tier: 1M/month year 1, documented as of 2026-12-11; check the current page) |
| Secrets Manager (if used) | N/A | Query via Pricing MCP: service_code="AWSSecretsManager" (per-secret/month + per-API-call) |
| Auth (users) | Included | Cognito: $`<per-mau>` × `<mau>` |
| Storage (files) | Included | S3: $`<per-gb>` × `<size-gb>` |
| Realtime | Included | AppSync: $`<per-connection-minute>` |
| Edge Functions | Included | Lambda: $`<per-invocation>` × `<invocations>` |
| Total Monthly | $`<total>` | $`<total>` |

Use AWS Pricing MCP to fill in Aurora, Cognito, S3, AppSync, and Lambda costs for the specific region. Obtain Supabase costs from the user's billing dashboard or the [Supabase pricing page](https://supabase.com/pricing).

### Key Cost Considerations

- Supabase bundles compute, storage, auth, and realtime into a single plan — Aurora pricing is per-service
- Aurora may be cheaper for compute-heavy workloads but more expensive when factoring in all replacement services
- Graviton instances (db.r7g) and Reserved Instances can significantly reduce Aurora compute costs
- Consider Serverless v2 for variable workloads to avoid paying for idle capacity
- **Data API is NOT free** — when using Data API (e.g., for Vercel connectivity), query current rates via Pricing MCP (`service_code="AmazonRDS"`, filter `usagetype CONTAINS "Data-API-Usage"` for Data API; `service_code="AWSSecretsManager"` for Secrets Manager) and include both in the comparison. For low-traffic apps the cost is minimal, but for high-traffic apps it can be significant
- Factor in operational overhead — Supabase is fully managed; Aurora requires more operational investment
