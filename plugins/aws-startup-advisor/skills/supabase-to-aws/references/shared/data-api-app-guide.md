> Part of the app refactor (Migrate). Used when the connectivity method is the Aurora Data API. File map: [shared/README.md](README.md).

## Aurora Data API client for Next.js server code

### Scope

Load this file when the Supabase SDK is being replaced in a Next.js app and the confirmed connectivity method is the Aurora Data API (for example a Vercel app that cannot reach the cluster over the VPC). The code below comes from an app that was refactored and run against an Aurora Serverless v2 cluster. Every `typescript` block is a verbatim excerpt of the tested files `lib/db.ts`, `lib/data.ts` and `app/actions.ts`.

Where this guide and the `$1` examples in `feature-mapping-app-refactor.md` disagree, this guide wins for the Data API. The `$1` placeholders and `pool.query` examples there are for the `pg` driver only.

The client runs only in server code (server components, server actions, route handlers). Never import it in a client component.

### Packages

| Action | Package | Note |
| ------ | ------- | ---- |
| Add | `@aws-sdk/client-rds-data` | The Data API client |
| Add | `@vercel/oidc-aws-credentials-provider` | Only when the app runs on Vercel and `AWS_ROLE_ARN` is set |
| Remove | `@supabase/supabase-js`, `@supabase/ssr` | Only when no import of them remains (search the whole project first) |
| Delete | `lib/supabase/*` | Only once no import remains |

Package-manager rule:

- Install and remove packages through the package manager. Never edit `package.json` by hand.
- When both `package-lock.json` and `pnpm-lock.yaml` exist, prefer pnpm for Vercel, because Vercel picks the manager from the lockfile it finds. Tell the user that the other lockfile will go stale and can be deleted or regenerated if they want one manager only.
- Do not delete a lockfile without the user's consent.

### Environment Variables

Names only. Values go into the host's environment settings, never into the repository. Aurora's cluster and secret ARNs are not secrets, but keep them out of committed files anyway.

| Name | Meaning |
| ---- | ------- |
| `AWS_REGION` | Region of the Aurora cluster |
| `AURORA_CLUSTER_ARN` | ARN of the Aurora cluster that has the Data API enabled |
| `AURORA_SECRET_ARN` | ARN of the Secrets Manager secret of the application database role, not the RDS-managed administrator secret. The managed secret holds the `postgres` administrator user, which owns the restored tables, so row-level security policies do not apply to it |
| `AURORA_DATABASE` | Database name. Optional, the client falls back to `postgres` |
| `AWS_ROLE_ARN` | IAM role the app assumes through Vercel OIDC. Production and preview use different role ARNs. Leave it unset everywhere else, so the default AWS credential chain is used |

The OIDC provider, the role trust policy and the Vercel settings are in `feature-mapping-vercel-dms-cost.md` § Recommended: Aurora Data API + Vercel OIDC. Never use static AWS access keys. Set `AWS_ROLE_ARN` and every `AURORA_*` value per Vercel environment: production uses the production role and the production cluster, and preview uses the preview role and the test cluster, each with the secret of its own application role.

### Application Role and Secret

The app connects as its own database role, never as the `postgres` administrator user. The RDS-managed secret holds the administrator credentials. That user owns the restored tables, and table owners normally bypass row-level security ([PostgreSQL: Row Security Policies](https://www.postgresql.org/docs/current/ddl-rowsecurity.html), read 2026-12-17), so policies would not apply to an app that used it. `AURORA_SECRET_ARN` therefore holds the secret of the application role. Mobilize Decision 12 (`phases/mobilize/mobilize.md`) asks the user whether they provide the role. When they do not, the skill creates a least-privilege role with its own secret and verifies it (`phases/mobilize/mobilize-target.md` § Application database role).

The IAM role policy (`feature-mapping-vercel-dms-cost.md` Step 5) lists the cluster ARN and the ARN of the application role secret only. The administrator secret ARN is not in any policy of the app.

**Permission problems.** When the Data API or PostgreSQL returns a permission error (for example `permission denied for table <name>`, or AccessDenied from Secrets Manager or `rds-data`), name the action that failed and the permission that is missing, tell the user in one line, and add the smallest scoped grant for the object named in the error. Announce each `GRANT` or policy change before you run it. The user approved adding the permissions the work needs as the baseline. Never fall back to the `postgres` user or the administrator secret to get past the error. Ask first when the fix needs more than the object in the error, for example `BYPASSRLS`, a role membership, ownership of a table, or a wildcard policy.

### The Client: `lib/db.ts`

The whole file. It gives the app one function, `query`, with named parameters (`:name`), rows returned as objects (`formatRecordsAs: "JSON"`), `uuid()` and `json()` wrappers for typed values, credentials from Vercel OIDC when `AWS_ROLE_ARN` is set, and the retry on a resuming cluster.

```typescript
import {
  RDSDataClient,
  ExecuteStatementCommand,
  type SqlParameter,
  type Field,
} from "@aws-sdk/client-rds-data"

/**
 * Aurora Data API client.
 *
 * On Vercel the client signs requests with short-lived credentials from Vercel OIDC (set AWS_ROLE_ARN).
 * Everywhere else (local development, other AWS hosts) it uses the default AWS credential chain, so no
 * access keys are stored in the project.
 *
 * Required environment variables: AWS_REGION, AURORA_CLUSTER_ARN, AURORA_SECRET_ARN.
 * Optional: AURORA_DATABASE (default "postgres"), AWS_ROLE_ARN (Vercel OIDC).
 */

let client: RDSDataClient | null = null

async function getClient(): Promise<RDSDataClient> {
  if (client) return client
  const region = process.env.AWS_REGION
  if (!region) throw new Error("AWS_REGION is not set")
  if (process.env.AWS_ROLE_ARN) {
    const { awsCredentialsProvider } = await import("@vercel/oidc-aws-credentials-provider")
    client = new RDSDataClient({ region, credentials: awsCredentialsProvider({ roleArn: process.env.AWS_ROLE_ARN }) })
  } else {
    client = new RDSDataClient({ region })
  }
  return client
}

export type ParamValue = string | number | boolean | null | { uuid: string } | { json: unknown }

function toField(value: ParamValue): { field: Field; typeHint?: SqlParameter["typeHint"] } {
  if (value === null) return { field: { isNull: true } }
  if (typeof value === "string") return { field: { stringValue: value } }
  if (typeof value === "boolean") return { field: { booleanValue: value } }
  if (typeof value === "number") {
    return Number.isInteger(value) ? { field: { longValue: value } } : { field: { doubleValue: value } }
  }
  if ("uuid" in value) return { field: { stringValue: value.uuid }, typeHint: "UUID" }
  return { field: { stringValue: JSON.stringify(value.json) }, typeHint: "JSON" }
}

/** Wrap a UUID so the Data API sends it with the UUID type hint (keeps index use on uuid columns). */
export const uuid = (value: string): ParamValue => ({ uuid: value })
/** Wrap a value that should be stored as json or jsonb. */
export const json = (value: unknown): ParamValue => ({ json: value })

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

/**
 * Run one SQL statement with named parameters (:name). Returns the rows as objects.
 * Retries when the Aurora Serverless v2 cluster is paused and resuming (DatabaseResumingException).
 */
export async function query<T = Record<string, unknown>>(sql: string, params: Record<string, ParamValue> = {}): Promise<T[]> {
  const resourceArn = process.env.AURORA_CLUSTER_ARN
  const secretArn = process.env.AURORA_SECRET_ARN
  if (!resourceArn || !secretArn) throw new Error("AURORA_CLUSTER_ARN and AURORA_SECRET_ARN must be set")

  const parameters: SqlParameter[] = Object.entries(params).map(([name, value]) => {
    const { field, typeHint } = toField(value)
    return { name, value: field, ...(typeHint ? { typeHint } : {}) }
  })

  const rds = await getClient()
  const maxAttempts = 8
  for (let attempt = 1; ; attempt++) {
    try {
      const out = await rds.send(
        new ExecuteStatementCommand({
          resourceArn,
          secretArn,
          database: process.env.AURORA_DATABASE || "postgres",
          sql,
          parameters,
          formatRecordsAs: "JSON",
        }),
      )
      return out.formattedRecords ? (JSON.parse(out.formattedRecords) as T[]) : []
    } catch (err) {
      const name = (err as { name?: string }).name
      if (name === "DatabaseResumingException" && attempt < maxAttempts) {
        console.warn(`Aurora is resuming from a pause (attempt ${attempt} of ${maxAttempts}); retrying`)
        await sleep(Math.min(2000 * attempt, 10000))
        continue
      }
      throw err
    }
  }
}

/** Read a json_agg column (the first column of the first row) and return it as an array. */
export async function queryJsonArray<T>(sql: string, params: Record<string, ParamValue> = {}): Promise<T[]> {
  const rows = await query<{ data: unknown }>(sql, params)
  const value = rows[0]?.data
  if (value === null || value === undefined) return []
  return (typeof value === "string" ? JSON.parse(value) : value) as T[]
}
```

Notes on the client:

- Parameters are named (`:id`), not positional (`$1`). Each value is sent as a typed field. Strings, numbers, booleans and `null` need no wrapper.
- A uuid column needs `uuid(value)`. Without the type hint the Data API sends a string and PostgreSQL rejects the comparison or skips the index.
- A json or jsonb column needs `json(value)`. Pass the JavaScript value, the wrapper serializes it.
- A timestamp or date value is sent as a string and cast in SQL, for example `CAST(:due_date AS timestamptz)`.
- `formatRecordsAs: "JSON"` makes the Data API return one JSON string, which the client parses into row objects. Column names come back as in the query.

### Supabase SDK to Data API Mapping

| Supabase SDK call | Data API SQL and call |
| ----------------- | --------------------- |
| `.from("t").select("*").order("c", { ascending: false })` | `query("SELECT * FROM t ORDER BY c DESC")` |
| `.eq("id", id)` | `WHERE id = :id` with `{ id: uuid(id) }` for a uuid column |
| `.eq("status", status)` | `WHERE status = :status` with `{ status }` |
| `.single()` | Take `rows[0] ?? null`. The SDK returned an error for no row, so decide what a missing row means for the page |
| `.insert({ ... })` | `INSERT INTO t (a, b) VALUES (:a, :b)` with every value named. Use `description \|\| null` for empty form fields |
| `.update({ status, updated_at: new Date() }).eq("id", id)` | `UPDATE t SET status = :status, updated_at = now() WHERE id = :id`. Let the database set the time |
| `.delete().eq("id", id)` | `DELETE FROM t WHERE id = :id` with `{ id: uuid(id) }` |
| `.select("*, subtasks(*), task_labels(labels(*))")` | `json_agg` with correlated subqueries, one JSON array per relation, as in `getTasks` below |

Why `json_agg`: PostgREST returns the nested relations as JSON arrays inside each row and timestamps as ISO text. `json_agg` produces the same shape, and because the timestamps are rendered by PostgreSQL's JSON output they have the same text form as before. Selecting the rows in one `json_agg` column (`AS data`) and reading it with `queryJsonArray` also keeps one result per request.

Empty results: wrap every aggregate in `coalesce(..., '[]'::json)`. Without it a table with no rows returns `null` instead of an empty list.

Excerpts of `lib/data.ts`. `getProjects` is a select with an order:

```typescript
export async function getProjects(): Promise<Project[]> {
  try {
    return await queryJsonArray<Project>(
      `SELECT coalesce(json_agg(p ORDER BY p.created_at DESC), '[]'::json) AS data FROM projects p`,
    )
  } catch (error) {
    console.error("Error fetching projects:", error)
    return []
  }
}
```

`getProject` is the `eq` filter with `uuid()` and the `single` case:

```typescript
export async function getProject(id: string): Promise<Project | null> {
  try {
    const rows = await queryJsonArray<Project>(
      `SELECT coalesce(json_agg(p), '[]'::json) AS data FROM projects p WHERE p.id = :id`,
      { id: uuid(id) },
    )
    return rows[0] ?? null
  } catch (error) {
    console.error("Error fetching project:", error)
    return null
  }
}
```

`getTasks` builds optional filters and rewrites the nested select `*, subtasks(*), task_labels(labels(*))`:

```typescript
export async function getTasks(projectId?: string, status?: TaskStatus): Promise<Task[]> {
  const conditions: string[] = []
  const params: Record<string, ParamValue> = {}
  if (projectId) {
    conditions.push("t.project_id = :project_id")
    params.project_id = uuid(projectId)
  }
  if (status) {
    conditions.push("t.status = :status")
    params.status = status
  }
  const where = conditions.length ? `WHERE ${conditions.join(" AND ")}` : ""

  try {
    return await queryJsonArray<Task>(
      `SELECT coalesce(json_agg(x ORDER BY x.position ASC), '[]'::json) AS data FROM (
         SELECT t.*,
           coalesce((SELECT json_agg(s) FROM subtasks s WHERE s.task_id = t.id), '[]'::json) AS subtasks,
           coalesce((SELECT json_agg(l) FROM task_labels tl JOIN labels l ON l.id = tl.label_id WHERE tl.task_id = t.id), '[]'::json) AS labels
         FROM tasks t
         ${where}
       ) x`,
      params,
    )
  } catch (error) {
    console.error("Error fetching tasks:", error)
    return []
  }
}
```

The `where` text is built only from fixed strings. Values always travel as named parameters, never inside the SQL text.

### Server Actions

Excerpts of `app/actions.ts`. The helper that turns any thrown value into message text:

```typescript
function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}
```

An insert, with empty form fields stored as `null`:

```typescript
export async function createProject(formData: FormData) {
  const name = formData.get("name") as string
  const description = formData.get("description") as string
  const color = (formData.get("color") as string) || "#3b82f6"

  try {
    await query(`INSERT INTO projects (name, description, color) VALUES (:name, :description, :color)`, {
      name,
      description: description || null,
      color,
    })
  } catch (error) {
    console.error("Error creating project:", error)
    return { error: messageOf(error) }
  }

  revalidatePath("/")
  return { success: true }
}
```

A delete by id:

```typescript
export async function deleteProject(id: string) {
  try {
    await query(`DELETE FROM projects WHERE id = :id`, { id: uuid(id) })
  } catch (error) {
    console.error("Error deleting project:", error)
    return { error: messageOf(error) }
  }

  revalidatePath("/")
  return { success: true }
}
```

An update that sets the time in SQL:

```typescript
export async function updateTaskStatus(id: string, status: string) {
  try {
    await query(`UPDATE tasks SET status = :status, updated_at = now() WHERE id = :id`, { status, id: uuid(id) })
  } catch (error) {
    console.error("Error updating task status:", error)
    return { error: messageOf(error) }
  }

  revalidatePath("/")
  return { success: true }
}
```

### Error Handling

- Wrap each query in `try/catch`. Reads log the error and return an empty value. Writes log the error and return `{ error: message }`, then call `revalidatePath` only on success.
- Constraint violations (a check, unique, foreign key or not-null rule) reach the catch block as an `Error` whose message holds the database text. The action returns that text, so the page can show it. Example of a generic message: `ERROR: new row for relation "<table>" violates check constraint "<constraint>"`.
- Show the returned message in the interface. Do not swallow it, and do not replace it with a generic text that hides which rule failed.
- Do not retry errors other than the resume error. A retry of a rejected write repeats the rejection.

### Resume Retry on an Auto-Paused Cluster

When the cluster has a 0 ACU minimum and has paused, the first Data API call is cancelled with `DatabaseResumingException` while the writer resumes. The `query` function above handles it:

- It retries only that error, identified by `err.name`, and rethrows every other error at once.
- It logs one `console.warn` per retry, so the platform logs show the wait.
- The wait before the next try grows from 2 s by 2 s per attempt up to 10 s: 2, 4, 6, 8, 10, 10 and 10 seconds.
- It makes 8 attempts, which is about 50 s of waiting in total. That covers the resume of 30 seconds or more after a long pause.

Measured behavior in the tested app: after 10 idle minutes the next call returned the resuming error once and succeeded on the retry after about 10 seconds. The first page load took about 15 seconds. Later requests were fast.

The function timeout of the host must be longer than the retry wait. On Vercel, check the maximum duration of the route or function and raise it above 60 seconds if the plan allows it, or tell the user that the first request after a long idle period can time out. `feature-mapping-vercel-dms-cost.md` § Automatic Pause and the Data API has the same rule and a second retry shape with a longer backoff. Both cover the measured resume. For users who cannot wait, see `troubleshooting.md` § DatabaseResumingException.

### Dynamic Rendering Check

Supabase's server client called `cookies()`, which made every page that used it dynamic. After the refactor that call is gone, and Next.js can render a page statically at build time. A statically rendered page shows the data from build time and never queries Aurora again.

After `next build`, read the route table:

- Every page that shows database data must have the dynamic marker (`ƒ`). A page marked static (`○`) is prerendered.
- For each static page that must be live, add `export const dynamic = "force-dynamic"` to the page or layout file, then build again.
- Do not add it to pages that show no database data.

### Verification Checklist

Run these in order and report each result to the user.

1. Build: `pnpm build` (or the project's manager). Read the route table as above.
2. Type check: `pnpm exec tsc --noEmit`. Fix every error in the refactored files. No `@supabase` import may remain.
3. Read pages: open each page that reads data and compare it with the source app (lists, counts, nested items, timestamp text).
4. Write actions: run create, update and delete for each table the app writes. Include one write that the database must reject (for example a value that breaks a check constraint) and confirm the page shows the database message.
5. Data unchanged: after the tests, the row counts and checksums must equal the values before the tests. Use the queries in `phases/migrate/migrate-small-copy.md` § 9. If a test left rows behind, delete them and compare again.
6. Server actions over HTTP: a server action can be called as a form post to the page URL with a field named `$ACTION_ID_<id>`, where `<id>` is the action id found in `.next/server/server-reference-manifest.json` after a build. This exercises the real action code without a browser.
7. Application role: with the role secret in `AURORA_SECRET_ARN`, the identity check in `phases/mobilize/mobilize-target.md` § Application database role shows the application role with `rolsuper` and `rolbypassrls` both `false`. If the app was verified with any other secret, repeat steps 3 and 4 with the role secret.

### Not Covered

This guide does not cover:

- Multi-statement transactions. A transaction needs `BeginTransaction` and `CommitTransaction` calls with a shared transaction id. The `query` function sends each statement on its own.
- Result sets over the 1 MB response limit of the Data API. Page the query with `LIMIT` and `OFFSET`, or read through a driver connection.
- Realtime. Supabase Realtime subscriptions have no Data API equivalent; see `feature-mapping-platform.md`.
- Patterns that were not exercised in the tested app: `in` filters, `upsert` and `range`. Map them by analogy with the table above (`= ANY(...)`, `ON CONFLICT`, `LIMIT` and `OFFSET`) and mark them untested in the report to the user.
