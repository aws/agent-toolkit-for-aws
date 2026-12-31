# First-Party AWS Integrations

Per-service setup and code for the three first-party integrations: **Amazon Aurora DSQL** (`dsql`), **Amazon S3** (`s3`), and **Amazon Bedrock** (`bedrock`). How integrations work — bringing an existing resource, typed vs bare `connect`, `--prefix`, automatic least-privilege IAM, and why these variables are server-side only — is in [integration-overview.md](integration-overview.md). For any other AWS resource (SQS, SNS, EventBridge, …) or a third-party service, use the `custom` type — see [integration-custom.md](integration-custom.md).

Keep every first-party integration variable in a Server Component, API route, route handler, or server action; read from a client component, it is `undefined`.

The example routes on this page answer anyone who has the URL. Before they read or write real data, check the signed-in user in the route ([backend-sdk-auth.md](backend-sdk-auth.md#server-side-session-createserverauth)) or gate the environment ([access-control.md](access-control.md)), and validate what the request sends.

## Contents

- [Amazon Aurora DSQL](#amazon-aurora-dsql)
  - [Schema constraints: apply them, don't list them](#schema-constraints-apply-them-dont-list-them)
  - [Configuration](#configuration)
  - [Connecting](#connecting)
  - [Parameterized Queries](#parameterized-queries)
  - [Using Drizzle's query builder and schema](#using-drizzles-query-builder-and-schema)
  - [Database Migrations](#database-migrations)
  - [Multiple Databases](#multiple-databases)
  - [Connection Details](#connection-details)
  - [Troubleshooting](#troubleshooting)
  - [Cleaning Up](#cleaning-up)
- [Amazon S3](#amazon-s3)
  - [Configuration](#configuration-1)
  - [Basic Usage](#basic-usage)
  - [Multiple Buckets](#multiple-buckets)
  - [Troubleshooting](#troubleshooting-1)
  - [Cleaning Up](#cleaning-up-1)
- [Amazon Bedrock](#amazon-bedrock)
  - [Configuration](#configuration-2)
  - [Basic Usage](#basic-usage-1)
  - [Conversational AI](#conversational-ai)
  - [Streaming Responses](#streaming-responses)
  - [Troubleshooting](#troubleshooting-2)

---

## Amazon Aurora DSQL

### Schema constraints: apply them, don't list them

**These notes are for the SQL and code you write, not for your answer.** Apply them silently in the schema, migrations and queries. Do not give the user a section that lists them ("Gotchas", "Things to know", "Schema tips", "DSQL constraints"), before or after the answer. A setup answer (connect the integration, the variables, the client) needs none of them. Mention a constraint only in a clause beside the one design choice it forces ("a join table for tags, since DSQL has no array columns"), or when the user asks for something it rules out. Do not open with one either: how to run the statements (each DDL in its own transaction) goes in one line after the SQL, not before it.

Aurora DSQL speaks the PostgreSQL wire protocol and most SQL "just works," but it is a distributed engine with real differences from community PostgreSQL.

**If a skill named `aurora-dsql` is available, load it and follow it for all schema design, data types, and query patterns. It is the source of truth and supersedes the notes below.** Use the guidance here only as a fallback when that skill is not installed.

These differences change as the service evolves, so do not treat any list as complete. Check the official compatibility page before designing a schema:
https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility.html

Patterns to apply in the code (not to list in the answer) when building an Amplify Gen 3 app on DSQL:

- **Prefer `uuid` primary keys** with `gen_random_uuid()`. Sequences and identity columns are supported, but avoid monotonically increasing keys on high-write tables - they direct all inserts to a single partition and hot-spot it.
- **No array column types** (e.g. `text[]`). Use `jsonb` instead.
- **`CREATE INDEX` must be asynchronous** - use `CREATE INDEX ASYNC`, never plain `CREATE INDEX`.
- **`jsonb` may return from the `postgres` driver as a string**, not a parsed object. Guard reads: `const tags = typeof row.tags === "string" ? JSON.parse(row.tags) : row.tags`.
- **DDL and DML must run in separate transactions** (one DDL statement each; a transaction modifies at most 3,000 rows).

When in doubt, the docs page above or the `aurora-dsql` skill wins over anything in this file.

### Configuration

#### Quick start

Register an existing cluster by ARN:

```bash
aws amplifygen3 integration connect dsql --name my_database --arn arn:aws:dsql:us-east-1:123456789012:cluster/abcdefghij0123456789klmnop --env preview
```

A different cluster per environment (a test one for `preview`, the real one for `production`) takes one integration per cluster, each connected only to its own environment. An integration binds one resource: a typed `connect` that names an existing integration with another `--arn` fails with `Integration '<name>' already exists, and it references a different resource` ([Per-Environment Configuration](integration-overview.md#per-environment-configuration)).

With no cluster yet, create one with the AWS CLI and wait until it is `ACTIVE` before connecting: `integration connect dsql` refuses a cluster that is still being created (`The DSQL cluster is not in a usable state. It must be ACTIVE, IDLE, or INACTIVE`). `create-cluster` prints the `identifier` and `arn`:

```bash
aws dsql create-cluster --deletion-protection-enabled --region <region>
aws dsql wait cluster-active --identifier <identifier> --region <region>
```

DSQL takes `--arn` only (no `--id`), and it is required. Variables: `PGHOST`, `PGPORT`, `PGSSLMODE`, `DSQL_REGION`, `PGDATABASE`, `PGUSER`, `DSQL_ADMIN_USER` — confirm with `aws amplifygen3 integration get --name my_database`. The app connects as the cluster's `admin` role unless the integration names another. For an app with real data, give it a role with only the grants it needs: pass `--database-user <role>` to `integration connect dsql`, and keep `admin` for a prototype. The role must already exist, you grant it to each connected environment's role yourself (`AWS IAM GRANT <role> TO '<EnvironmentRoleArn>'`, with the ARN from `aws amplifygen3 env get -e <env> --output json`), and it can't be changed after the integration is created.

DSQL uses **IAM token authentication**: there is no static password. The variables carry host, port, database, user, and region; the password is a short-lived IAM auth token generated per connection and refreshed as it expires. Use the **`@aws/aurora-dsql-node-postgres-connector`** package: pass its `AuroraDSQLPool` the host and user from those variables (it does not read `PGHOST` itself, and throws `Host is required` without it), and it mints a token for each new connection. It retries optimistic-concurrency (OCC) conflicts only inside its own `transaction()` method, not on queries such as `getDb().execute(...)` or in Drizzle's `getDb().transaction(...)`; retry those yourself on an OCC error (`OC000`, `OC001`, `40001`). It is the connection pattern the Amplify Gen 3 docs recommend, and every DSQL example below uses it.

### Connecting

Install the connector, Drizzle, and the node-postgres types:

```bash
npm add @aws/aurora-dsql-node-postgres-connector drizzle-orm pg
npm add --save-dev @types/pg
```

Define the connection once in a shared module and import it everywhere:

```typescript
// db.ts — the single source of truth for the DSQL connection
import { AuroraDSQLPool } from "@aws/aurora-dsql-node-postgres-connector"
import { drizzle } from "drizzle-orm/node-postgres"

// AuroraDSQLPool takes host and user from the DSQL env vars passed below and mints
// an IAM auth token for each new connection.
// It retries OCC conflicts only in AuroraDSQLPool.transaction(), not on queries or getDb().transaction().
// Build it on first use, not at import: see the note below.
let _db: ReturnType<typeof drizzle> | undefined

export function getDb() {
  _db ??= drizzle({
    client: new AuroraDSQLPool({ host: process.env.PGHOST, user: process.env.PGUSER }),
  })
  return _db
}
```

The `AuroraDSQLPool` constructor throws `Host is required` when `PGHOST` is unset. `next build` imports route modules to collect page data, so a pool built at module scope fails the build (`Failed to collect page data for /api/...`) wherever the integration's variables are missing, such as a local build. Building it inside `getDb()` defers that to the first request.

Every other snippet in this file imports `getDb` from that module:

```typescript
import { getDb } from "./db"
import { sql } from "drizzle-orm"

export async function getActiveUsers() {
  const { rows } = await getDb().execute(sql`select * from users where active = true`)
  return rows
}

export async function createUser(name: string, email: string) {
  const { rows } = await getDb().execute(
    sql`insert into users (name, email, active)
        values (${name}, ${email}, true)
        returning *`,
  )
  return rows[0]
}
```

#### API Route Example

```typescript
import { getDb } from "./db"
import { sql } from "drizzle-orm"
import type { NextRequest } from "next/server"

export async function GET(request: NextRequest) {
  const { rows } = await getDb().execute(
    sql`select * from users where active = true order by created_at desc`,
  )
  return Response.json({ users: rows })
}

export async function POST(request: NextRequest) {
  const { name, email } = await request.json()
  const { rows } = await getDb().execute(
    sql`insert into users (name, email) values (${name}, ${email}) returning *`,
  )
  return Response.json({ user: rows[0] }, { status: 201 })
}
```

### Parameterized Queries

Drizzle's `sql` template tag binds parameters safely — never interpolate user input into a query string:

```typescript
import { getDb } from "./db"
import { sql } from "drizzle-orm"

// Safe parameter binding
export async function findUser(userId: string) {
  const { rows } = await getDb().execute(sql`select * from users where id = ${userId}`)
  return rows[0]
}

// Multiple parameters
export async function addUser(name: string, email: string) {
  await getDb().execute(sql`insert into users (name, email) values (${name}, ${email})`)
}

// Arrays: an interpolated array becomes a list ($1, $2, ...), so use IN; an empty list is a syntax error
export async function findUsers(ids: string[]) {
  if (ids.length === 0) return []
  const { rows } = await getDb().execute(sql`select * from users where id in ${ids}`)
  return rows
}
```

### Using Drizzle's query builder and schema

`getDb()` returns a full Drizzle client, so alongside raw `sql` you can define a typed schema and query it. Install `drizzle-kit` (`npm add --save-dev drizzle-kit`) for the schema tooling and migrations below.

```typescript
// schema.ts
import { pgTable, uuid, text, boolean, timestamp } from "drizzle-orm/pg-core"

export const users = pgTable("users", {
  id: uuid("id").primaryKey().defaultRandom(),
  name: text("name").notNull(),
  email: text("email").notNull().unique(),
  active: boolean("active").default(true),
  createdAt: timestamp("created_at").defaultNow(),
})

// Elsewhere, with the same getDb() client:
import { eq } from "drizzle-orm"
import { getDb } from "./db"
import { users } from "./schema"

export async function listActiveUsers() {
  return getDb().select().from(users).where(eq(users.active, true))
}
```

### Database Migrations

#### Manual Migrations

A migration reuses the same `getDb()` client — `AuroraDSQLPool` handles auth. Apply the schema constraints above (one DDL per transaction, `CREATE INDEX ASYNC`):

```typescript
import { getDb } from "./db"
import { sql } from "drizzle-orm"

export async function up() {
  await getDb().execute(sql`
    create table users (
      id uuid primary key default gen_random_uuid(),
      name text not null,
      email text not null unique,
      active boolean default true,
      created_at timestamp default current_timestamp
    )
  `)
}
```

#### Drizzle Kit Migrations

Drizzle's built-in `migrate()` does not work on DSQL (it sends every statement in one transaction, and its migration-tracking table uses `SERIAL`). Use `drizzle-kit generate`, then run each migration with a custom runner that splits on `--> statement-breakpoint` and executes each statement in autocommit (one DDL per transaction). Hand-edit generated migrations to change `CREATE INDEX` to `CREATE INDEX ASYNC`.

```bash
npx drizzle-kit generate
```

### Multiple Databases

```bash
aws amplifygen3 integration connect dsql --name primary_db --arn <your-primary-cluster-arn>
aws amplifygen3 integration connect dsql --name analytics_db --arn <your-analytics-cluster-arn> --prefix ANALYTICS
```

Each cluster has its own host, so give each its own `AuroraDSQLPool`, built on first use like the `db.ts` client above; the analytics pool reads the prefixed variables:

```typescript
// Analytics (custom prefix - uses ANALYTICS_PGHOST, ANALYTICS_PGUSER)
let _analyticsDb: ReturnType<typeof drizzle> | undefined

export function getAnalyticsDb() {
  _analyticsDb ??= drizzle({
    client: new AuroraDSQLPool({
      host: process.env.ANALYTICS_PGHOST,
      user: process.env.ANALYTICS_PGUSER,
    }),
  })
  return _analyticsDb
}
```

### Connection Details

Inspect the integration's resolved variables:

```bash
aws amplifygen3 integration get --name my_database
```

The CLI does not print a connection string (`integration get` has no `--connection-string` flag). In deployed environments you do not need one — `AuroraDSQLPool` mints IAM auth tokens at runtime from the injected variables. For local development, connect with the same `AuroraDSQLPool` using the cluster endpoint and your own AWS credentials, or mint a short-lived token yourself:

```bash
export PGPASSWORD="$(aws dsql generate-db-connect-admin-auth-token --hostname <cluster-endpoint> --region <region>)"
```

The token is a password for the `admin` role until it expires: it goes straight into `PGPASSWORD` for the client, so don't print it, or paste it into a chat, a file or the repository.

The token expires quickly, so regenerate it rather than storing it in `.env`.

### Troubleshooting

- **`connect` errors** (no cluster ARN, `not found`, `already exists`): [troubleshooting-errors.md](troubleshooting-errors.md#integration-connect-errors)
- **Connection Issues**: verify integration with `aws amplifygen3 integration get --name my_database`, check cluster status with `aws dsql get-cluster --identifier <id>`, ensure app has been deployed
- **Authentication failures / password errors** (e.g. `password authentication failed`, `no password supplied`): a plain node-postgres `Pool` or a bare `postgres()` with no password fails — connect through `AuroraDSQLPool`, or for local development mint a fresh token (see "Connection Details")

### Cleaning Up

Disconnect the integration from each environment first (`aws amplifygen3 integration disconnect --name my_database -e <env>`): delete is refused while it is connected. Deleting it (`aws amplifygen3 integration delete --name my_database --yes`) leaves the cluster and its data in place. Delete the cluster only on the user's explicit request, after confirming with them: it permanently deletes the cluster and all its data. Deletion protection is on by default, and `delete-cluster` fails until it is turned off:

```bash
aws dsql update-cluster --identifier <your-cluster-id> --no-deletion-protection-enabled
aws dsql delete-cluster --identifier <your-cluster-id>
```

---

## Amazon S3

### Configuration

#### Quick start

Register an existing bucket by name **or** by ARN (one command, not both):

```bash
# By bucket name (commercial partition)
aws amplifygen3 integration connect s3 --name my_storage --id my-existing-bucket --env preview

# OR by full ARN (needed outside the commercial partition)
aws amplifygen3 integration connect s3 --name my_storage --arn arn:aws:s3:::my-existing-bucket --env preview
```

Before connecting, check that the bucket encrypts at rest (`aws s3api get-bucket-encryption --bucket <name>`; SSE-S3 is the default for every bucket, and an SSE-KMS key must let the environment's role use it) and refuses plain HTTP (a bucket policy that denies `aws:SecureTransport` `false`); tell the user if either is missing. Pass exactly one: `--id` (bucket name; the CLI builds `arn:aws:s3:::<name>`) or `--arn` (`arn:<partition>:s3:::<bucket-name>`, needed outside the commercial partition). With neither, the command fails. Variables: `BUCKET_NAME`, `BUCKET_REGION` — confirm with `aws amplifygen3 integration get --name my_storage`.

For local development, download the environment's variables — integration-contributed keys such as `BUCKET_NAME` and `BUCKET_REGION` included — into a dotenv file (the file is overwritten, and secrets come down with empty values). Check first that `.gitignore` covers it: the other values do come down.

```bash
aws amplifygen3 var download .env.local -e preview
```

### Basic Usage

```bash
npm add @aws-sdk/client-s3
```

The file goes through the app's compute, which caps a request body at 6 MB ([firewall.md](firewall.md#request-bodies)), so this works only for files under that size; for larger files, upload from the browser straight to S3 with a presigned URL. A route handler that uploads a file from a form and lists the uploads (server-side only):

```typescript
// app/api/files/route.ts
import { S3Client, PutObjectCommand, ListObjectsV2Command } from "@aws-sdk/client-s3"

const s3 = new S3Client({ region: process.env.BUCKET_REGION })
const Bucket = process.env.BUCKET_NAME

export async function POST(request: Request) {
  const file = (await request.formData()).get("file")
  if (!(file instanceof File)) {
    return Response.json({ error: "No file provided" }, { status: 400 })
  }
  if (file.size > 5 * 1024 * 1024) { // under the 6 MB request-body cap, with room for the form's own bytes
    return Response.json({ error: "File too large" }, { status: 413 })
  }
  const key = `uploads/${crypto.randomUUID()}` // not the client's file name
  await s3.send(
    new PutObjectCommand({
      Bucket,
      Key: key,
      Body: Buffer.from(await file.arrayBuffer()),
      ContentType: file.type,
    }),
  )
  return Response.json({ key })
}

export async function GET() {
  const { Contents } = await s3.send(new ListObjectsV2Command({ Bucket, Prefix: "uploads/" }))
  return Response.json({ keys: Contents?.map((obj) => obj.Key) ?? [] })
}
```

`GetObjectCommand` and `DeleteObjectCommand` take the same `{ Bucket, Key }`.

### Multiple Buckets

```bash
aws amplifygen3 integration connect s3 --name user_uploads --arn arn:aws:s3:::your-uploads-bucket
aws amplifygen3 integration connect s3 --name site_assets --arn arn:aws:s3:::your-assets-bucket --prefix ASSETS
```

Access by prefix:

```typescript
// User uploads (default: BUCKET_NAME, BUCKET_REGION)
const userS3 = new S3Client({ region: process.env.BUCKET_REGION })

// Site assets (prefix: ASSETS_BUCKET_NAME, ASSETS_BUCKET_REGION)
const assetsS3 = new S3Client({ region: process.env.ASSETS_BUCKET_REGION })
```

### Troubleshooting

- **`connect` errors** (no bucket, `not found`, `already exists`): [troubleshooting-errors.md](troubleshooting-errors.md#integration-connect-errors)
- **Upload Failures**: check bucket exists (`aws s3 ls s3://<bucket>`), verify integration (`aws amplifygen3 integration get --name my_storage`)
- **Access Denied**: read the deployment's `SessionPolicy` (`aws amplifygen3 deployment get --id <deployment-id> --output json`). If it lists the bucket, the integration is in effect: check the bucket policy and its KMS key instead of reconnecting or redeploying. In `full` mode it is an allow-all document: check the environment role's own permissions too. If it is a scoped policy without the bucket, connect the integration to this environment and deploy again
- **Large File Uploads**: through the app's own routes the compute caps a request body at 6 MB ([firewall.md](firewall.md#request-bodies)); upload files straight to S3 with a presigned URL (multipart for large files). A browser upload with a presigned URL also needs a CORS rule on the bucket that allows `PUT` from the site's origin (`aws s3api put-bucket-cors`); the integration sets none.

### Cleaning Up

Delete is refused while the integration is connected, so disconnect it from each environment first (`aws amplifygen3 integration get --name my_storage` lists them), then delete it (after the user confirms), then redeploy those environments:

```bash
aws amplifygen3 integration disconnect --name my_storage -e <env>   # once per connected environment
aws amplifygen3 integration delete --name my_storage --yes   # --yes skips the confirmation prompt; required in non-interactive shells
```

Deleting the integration leaves the bucket and its objects in place. Empty and delete the bucket only on the user's explicit request, after confirming with them: it permanently deletes every object in it.

```bash
# Remove all objects (irreversible)
aws s3 rm s3://my-existing-bucket --recursive

# Delete the now-empty bucket
aws s3api delete-bucket --bucket my-existing-bucket
```

On a bucket with versioning on, `rm` leaves the old object versions and delete markers, and `delete-bucket` fails until they are deleted too.

---

## Amazon Bedrock

### Configuration

#### Prerequisite: model access

Bedrock enables most models on their first call, so there is no access request to submit. Two things can still block a model. Some Anthropic models (the older Claude models) need a one-time use-case form: choose the model in the Bedrock console's **Model catalog**. A model sold through AWS Marketplace subscribes the account on its first call, and that call needs `aws-marketplace:Subscribe`, which the app's `scoped` role does not get. So call each new model once yourself (the Bedrock console playground) before the app does. The CLI does not request, grant, or check model access.

#### Quick start

Create the integration and connect it to environments in one command:

```bash
aws amplifygen3 integration connect bedrock --name my_ai --app my-app --env preview --env production
```

Without `--arn` the integration lets the app call any foundation model or inference profile, in any Region. `--arn` instead pins one model and scopes access to it (prefer it when the app calls one model), in either of two shapes:

- a foundation model, `arn:aws:bedrock:<region>::foundation-model/<model-id>`, for a model with on-demand access in that Region;
- a system-defined inference profile, `arn:aws:bedrock:<region>:<account>:inference-profile/<profile-id>`, for a model Bedrock serves only through a profile, such as the Anthropic Claude models behind `us.anthropic.…` profiles. Access covers the profile and every model it routes to. List the profile ARNs with `aws bedrock list-inference-profiles --type-equals SYSTEM_DEFINED --region <region> --query "inferenceProfileSummaries[].inferenceProfileArn"`. `<account>` is the account the app is in: the fifth field of the app's ARN, which `aws amplifygen3 app get` shows on its `ARN:` line (`App.AppArn` with `--output json`).

An application inference profile is refused (`Application inference profiles are not supported`). The ARN cannot be changed later: to pin another model, delete the integration and connect a new one. In the console you find the model by searching for it by name, or by pasting its ARN, when creating the integration, and pick it from the results.

Set `AI_MODEL_ID` to the model's inference profile id (`us.amazon.nova-micro-v1:0` in US Regions), not its bare model id (`amazon.nova-micro-v1:0`): a model the Region serves only through a profile fails on the first call (see "Troubleshooting" below). A bare id works only for a model whose `inferenceTypesSupported` includes `ON_DEMAND` in `aws bedrock list-foundation-models --region <region>`; `aws bedrock list-inference-profiles --region <region> --query "inferenceProfileSummaries[].inferenceProfileId"` lists the profile ids.

Amplify Gen 3 creates these environment variables:

- `BEDROCK_REGION` — the Region in `--arn`; without `--arn`, the Region `connect` ran in. `connect bedrock` has no `--region` flag of its own. Always set. `integration get --output json` shows it as `ResourceConfiguration.Bedrock.RegionName`: with no `ModelId` there, it does not limit the grant to that Region or to one model.
- `BEDROCK_MODEL_ID` — the pinned model id, or the profile id (`us.anthropic.…`) for an inference profile. **Only when the integration was created with `--arn`**; an integration that covers every model has none.

Confirm the exact keys with `aws amplifygen3 integration get --name my_ai`. The examples below read `BEDROCK_MODEL_ID`, and fall back to `AI_MODEL_ID` (a variable you set) when the integration pins no model, so your code never hardcodes one.

Every deployment URL, `preview` included, is public until access control gates its environment ([access-control.md](access-control.md)), so anyone with a link can call the routes that invoke the model, billed to the account. Say so when you connect Bedrock, and offer to gate the environment or require sign-in on those routes.

### Basic Usage

The examples use the **Vercel AI SDK** (`ai`, major version 7) with the Amazon Bedrock provider (`@ai-sdk/amazon-bedrock`), the connection pattern the Amplify Gen 3 docs recommend. It exposes a uniform, model-agnostic interface (`generateText`, `streamText`), so switching the model behind those variables needs no code changes. Install it:

```bash
npm add ai @ai-sdk/amazon-bedrock @aws-sdk/credential-providers
```

Create the provider once, with the integration's region: the default `bedrock` export reads `AWS_REGION` instead of `BEDROCK_REGION`. Pass `credentialProvider: fromNodeProviderChain()`: without it the provider reads only `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY` and fails on your machine with a profile or SSO login ("AWS SigV4 authentication requires AWS credentials").

```typescript
// ai.ts — server-side only
import { createAmazonBedrock } from "@ai-sdk/amazon-bedrock"
import { fromNodeProviderChain } from "@aws-sdk/credential-providers"

const bedrock = createAmazonBedrock({ region: process.env.BEDROCK_REGION, credentialProvider: fromNodeProviderChain() })

// BEDROCK_MODEL_ID when the integration pins a model (--arn); otherwise AI_MODEL_ID, which you set
export const model = bedrock((process.env.BEDROCK_MODEL_ID ?? process.env.AI_MODEL_ID)!)
```

```typescript
import { generateText } from "ai"
import { model } from "./ai"

export async function generate(prompt: string) {
  const { text } = await generateText({ model, prompt, temperature: 0.7, maxOutputTokens: 1000 })
  return text
}
```

AI SDK 7 names: `maxOutputTokens` (not `maxTokens`), `ModelMessage` (not `CoreMessage`), `instructions` (`system` is a deprecated alias).

### Conversational AI

Pass a `messages` array and optional `instructions`:

```typescript
import { generateText, type ModelMessage } from "ai"
import { model } from "./ai"

export async function chat(messages: ModelMessage[], instructions?: string) {
  const { text, usage } = await generateText({ model, instructions, messages })
  return { message: text, usage }
}
```

For retrieval-augmented answers, query your DSQL tables first and put the rows in the prompt. The provider takes any model ID the account can invoke, so an integration without `--arn` can serve several models: keep each ID in its own variable (a profile id, or a bare model id only where the Region has on-demand access: see above), never inline.

### Streaming Responses

```typescript
import { createTextStreamResponse, streamText, toTextStream } from "ai"
import { model } from "./ai"

export async function POST(request: Request) {
  const { prompt } = await request.json()
  const result = streamText({ model, prompt, maxOutputTokens: 2000 })

  // Plain text chunks; read them in the browser with response.body.getReader()
  return createTextStreamResponse({ stream: toTextStream({ stream: result.stream }) })
}
```

For the `useChat` hook (`@ai-sdk/react`), the request carries UI messages: pass `messages: await convertToModelMessages(messages)` to `streamText` and return `createUIMessageStreamResponse({ stream: toUIMessageStream({ stream: result.stream }) })`. In AI SDK 7, `result.toTextStreamResponse()` and `result.toUIMessageStreamResponse()` work but are deprecated, and there is no `toDataStreamResponse()`.

### Troubleshooting

- **`connect` errors** (`not found`, `already exists`): [troubleshooting-errors.md](troubleshooting-errors.md#integration-connect-errors)
- **Model access denied**: see "Prerequisite: model access" above
- **`Model '<id>' has reached the end of its life in region '<region>' and can no longer be invoked`** (or `Model '<id>' is not available in region '<region>'`) from `connect bedrock --arn`: Bedrock has retired that model in that Region, or doesn't offer it there; a system-defined profile can outlive its model. Pin an active model or profile (`aws bedrock list-foundation-models --region <region>` or `aws bedrock list-inference-profiles --region <region>`)
- **`Invocation of model ID <id> with on-demand throughput isn’t supported. Retry your request with the ID or ARN of an inference profile that contains this model.`**: the Region serves that model only through an inference profile. Set `AI_MODEL_ID` to its profile id (`us.<model id>` in US Regions; see "Quick start" above) and deploy again. When the integration pins that model (`BEDROCK_MODEL_ID` is set, and the code reads it first), delete the integration and connect a new one with the profile's ARN instead
- **`AWS SigV4 authentication requires AWS credentials`** locally: the provider was created without `credentialProvider: fromNodeProviderChain()`
- **`BEDROCK_MODEL_ID` is undefined**: the integration was created without `--arn`, so no model id is injected. Set your own in each environment (`aws amplifygen3 var set AI_MODEL_ID <model or inference-profile id> -e preview -e production`), or delete the integration and connect a new one with `--arn`, a foundation-model or inference-profile ARN (the ARN is not editable)
