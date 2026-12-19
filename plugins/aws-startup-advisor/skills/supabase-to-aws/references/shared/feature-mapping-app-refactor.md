> Part 2 of 3 of this playbook (the file is split to keep each phase load under budget). File map: [shared/README.md](README.md).

## Application Code Refactoring — Supabase SDK to Direct PostgreSQL Connection

When an application uses the Supabase client SDK (`@supabase/supabase-js`) for data access, the data layer must be refactored to use a direct PostgreSQL connection after migrating to Aurora. The Supabase SDK communicates with Supabase's PostgREST API, which is not available on Aurora.

### When This Applies

This section applies when the application:

- Imports `@supabase/supabase-js` or `@supabase/ssr`
- Uses `createClient(SUPABASE_URL, SUPABASE_ANON_KEY)` to create a database client
- Accesses data via `.from("table").select(...)`, `.insert()`, `.update()`, `.delete()` patterns
- Does NOT use a direct PostgreSQL connection string (e.g., `DATABASE_URL`, `pg`, Prisma, Drizzle)

If the application already uses a direct PostgreSQL connection (via `DATABASE_URL` or an ORM), only the connection string needs updating — no code refactoring is needed.

### Agent Workflow for Automated Refactoring

The agent should follow this workflow to refactor the application code:

1. **Discover the data layer files**: Scan the application source for files that import from `@supabase/supabase-js` or the local Supabase client helper. Common locations:
   - `lib/supabase/server.ts` or `lib/supabase/client.ts` — Supabase client factory
   - `lib/data.ts` or `lib/queries.ts` — read queries (SELECT)
   - `app/actions.ts` or `lib/actions.ts` — server actions / mutations (INSERT, UPDATE, DELETE)
   - `api/` route handlers that use the Supabase client

2. **Identify Supabase SDK patterns**: Read each file and catalog the SDK method calls. Map them to the equivalent SQL (see pattern mapping table below).

3. **Choose a replacement driver**: Recommend based on the application's complexity:
   - `pg` (node-postgres) — simplest, raw SQL, good for apps with straightforward queries
   - `drizzle-orm` — type-safe, modern, good for apps that want ORM-like DX without heavy abstraction
   - `prisma` — schema-first, rich ecosystem, good for apps that want full ORM features
   - For most Supabase SDK migrations, `pg` is the simplest drop-in since the SDK patterns map directly to SQL

4. **Generate the refactored code**: For each file, produce the equivalent code using the chosen driver. Present the changes to the user for review.

5. **Update environment variables**: Replace Supabase-specific env vars with PostgreSQL connection parameters.

6. **Install new dependencies** — detect the package manager from the lockfile, then run the install command **before writing any code that imports the new package**. Do not write imports first. See "Package.json Changes" below for the exact commands by package manager.

7. **Test the refactored app**: Guide the user to run the app locally against Aurora and verify all CRUD operations work.

### Supabase SDK → SQL Pattern Mapping

The `$1` placeholders in this table are for the `pg` driver only. When the connectivity method is the Aurora Data API, use the named parameters (`:name`) in [data-api-app-guide.md](data-api-app-guide.md) instead.

| Supabase SDK Pattern | Equivalent SQL (parameterized) |
| -------------------- | ------------------------------ |
| `.from("table").select("*")` | `SELECT * FROM table` |
| `.from("table").select("col1, col2")` | `SELECT col1, col2 FROM table` |
| `.from("table").select("*, other_table(*)")` | `SELECT t.*, to_jsonb(o.*) FROM table t LEFT JOIN other_table o ON ...` (or separate queries) |
| `.from("table").select("*, join_table(related(*))")` | Multi-level join — flatten with JOINs or use subqueries |
| `.eq("column", value)` | `WHERE column = $1` |
| `.neq("column", value)` | `WHERE column != $1` |
| `.gt("column", value)` | `WHERE column > $1` |
| `.gte("column", value)` | `WHERE column >= $1` |
| `.lt("column", value)` | `WHERE column < $1` |
| `.lte("column", value)` | `WHERE column <= $1` |
| `.like("column", pattern)` | `WHERE column LIKE $1` |
| `.ilike("column", pattern)` | `WHERE column ILIKE $1` |
| `.is("column", null)` | `WHERE column IS NULL` |
| `.in("column", [values])` | `WHERE column = ANY($1)` |
| `.order("column", { ascending: true })` | `ORDER BY column ASC` |
| `.order("column", { ascending: false })` | `ORDER BY column DESC` |
| `.limit(n)` | `LIMIT n` |
| `.range(start, end)` | `LIMIT (end - start + 1) OFFSET start` |
| `.single()` | Append `LIMIT 1` and return first row |
| `.insert({ col: val })` | `INSERT INTO table (col) VALUES ($1)` |
| `.insert([{...}, {...}])` | `INSERT INTO table (cols) VALUES ($1, $2), ($3, $4)` |
| `.update({ col: val }).eq("id", id)` | `UPDATE table SET col = $1 WHERE id = $2` |
| `.delete().eq("id", id)` | `DELETE FROM table WHERE id = $1` |
| `.upsert({ col: val })` | `INSERT INTO table (cols) VALUES ($1) ON CONFLICT (pk) DO UPDATE SET col = $1` |

### Handling Joins (Supabase Nested Selects)

Supabase SDK supports nested selects that auto-resolve foreign key relationships:

```typescript
// Supabase SDK — nested select via foreign key
const { data } = await supabase
  .from("tasks")
  .select(`*, subtasks (*), task_labels (labels (*))`)
```

This translates to multiple approaches in raw SQL:

**Option A: Separate queries (simplest):**

```typescript
const tasks = await pool.query('SELECT * FROM tasks WHERE project_id = $1 ORDER BY position', [projectId])
for (const task of tasks.rows) {
  const subtasks = await pool.query('SELECT * FROM subtasks WHERE task_id = $1 ORDER BY position', [task.id])
  const labels = await pool.query(
    `SELECT l.* FROM labels l
     JOIN task_labels tl ON tl.label_id = l.id
     WHERE tl.task_id = $1`, [task.id]
  )
  task.subtasks = subtasks.rows
  task.labels = labels.rows
}
```

**Option B: JOIN with post-processing (fewer queries):**

```typescript
const { rows } = await pool.query(`
  SELECT t.*, s.id AS subtask_id, s.title AS subtask_title, s.is_completed,
         l.id AS label_id, l.name AS label_name, l.color AS label_color
  FROM tasks t
  LEFT JOIN subtasks s ON s.task_id = t.id
  LEFT JOIN task_labels tl ON tl.task_id = t.id
  LEFT JOIN labels l ON l.id = tl.label_id
  WHERE t.project_id = $1
  ORDER BY t.position, s.position
`, [projectId])
// Post-process rows to nest subtasks and labels into task objects
```

**Option C: PostgreSQL JSON aggregation (single query, structured output):**

```typescript
const { rows } = await pool.query(`
  SELECT t.*,
    COALESCE((SELECT json_agg(s ORDER BY s.position)
              FROM subtasks s WHERE s.task_id = t.id), '[]') AS subtasks,
    COALESCE((SELECT json_agg(l)
              FROM labels l JOIN task_labels tl ON tl.label_id = l.id
              WHERE tl.task_id = t.id), '[]') AS labels
  FROM tasks t
  WHERE t.project_id = $1
  ORDER BY t.position
`, [projectId])
```

Recommend Option A for simplicity or Option C for performance with larger datasets.

### Connection Helper Replacement

Replace the Supabase client factory with a PostgreSQL connection pool:

**Before (Supabase SDK):**

```typescript
import { createClient as createSupabaseClient } from '@supabase/supabase-js'

export function createClient() {
  return createSupabaseClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!
  )
}
```

**After (pg — node-postgres):**

```typescript
import { readFileSync } from 'node:fs'
import { Pool } from 'pg'

const pool = new Pool({
  host: process.env.DATABASE_HOST,
  port: parseInt(process.env.DATABASE_PORT || '5432'),
  database: process.env.DATABASE_NAME,
  user: process.env.DATABASE_USER,
  password: process.env.DATABASE_PASSWORD,
  ssl: process.env.DATABASE_SSL === 'true'
    ? { rejectUnauthorized: true, ca: readFileSync(process.env.DATABASE_SSL_CA_PATH!) }  // RDS global-bundle.pem
    : false,
  max: 10,
})

export { pool }
```

The `ssl` option verifies the Aurora certificate chain and host name (`verify-full`) with the RDS CA bundle, which ships with the app or sits at `DATABASE_SSL_CA_PATH` on the host (download and fallback: `references/shared/prerequisites-and-connectivity.md` → "TLS to Aurora: `verify-full` is the default"). `rejectUnauthorized: false` turns verification off. Use it only as a short-term fallback, never as the default. An app on the Aurora Data API needs no `ssl` option.

**After (Drizzle ORM):**

```typescript
import { readFileSync } from 'node:fs'
import { drizzle } from 'drizzle-orm/node-postgres'
import { Pool } from 'pg'

const pool = new Pool({
  host: process.env.DATABASE_HOST,
  port: parseInt(process.env.DATABASE_PORT || '5432'),
  database: process.env.DATABASE_NAME,
  user: process.env.DATABASE_USER,
  password: process.env.DATABASE_PASSWORD,
  ssl: process.env.DATABASE_SSL === 'true'
    ? { rejectUnauthorized: true, ca: readFileSync(process.env.DATABASE_SSL_CA_PATH!) }  // RDS global-bundle.pem
    : false,
})

export const db = drizzle(pool)
```

### Aurora Data API client for Next.js server code

When the connectivity method is the Aurora Data API (for example a Vercel app without VPC access), do not use the `pg` pool above. The `$1` placeholders and `pool.query` examples in this file are for the `pg` driver only. For the Data API they are superseded by the mapping table in [data-api-app-guide.md](data-api-app-guide.md).

That guide holds the tested client and patterns:

- A `query` function with named parameters (`:name`), `uuid()` and `json()` wrappers, and rows returned as objects.
- The Supabase SDK call to Data API SQL mapping table, including the nested select rewritten with `json_agg`.
- Server action error handling and the retry on `DatabaseResumingException`.
- The dynamic-rendering check, the verification checklist and what is not covered.

Load it in place of the pool, Drizzle and `$1` examples when the Data API is the connectivity method.

### Environment Variable Changes

**For Vercel deployments using Aurora Data API + OIDC (recommended):**

| Before (Supabase) | After (Aurora Data API + OIDC) |
| ------------------ | ------------------------------ |
| `NEXT_PUBLIC_SUPABASE_URL` | (removed) |
| `NEXT_PUBLIC_SUPABASE_ANON_KEY` | (removed) |
| — | `AWS_REGION` (pin to Aurora's region, e.g., `us-east-1`) |
| — | `AWS_ROLE_ARN` (IAM role ARN for OIDC — no secret) |
| — | `AURORA_CLUSTER_ARN` (Aurora cluster ARN — no secret) |
| — | `AURORA_SECRET_ARN` (ARN of the application role secret, not the RDS-managed administrator secret — no secret) |
| — | `AURORA_DATABASE` (database name, e.g., `postgres`) |

**IMPORTANT**: No `AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY` needed. Vercel OIDC provides short-lived credentials automatically. See "Vercel + Aurora Connectivity" section for full OIDC setup.

**For direct PostgreSQL connection (EC2, ECS, Lambda in VPC):**

| Before (Supabase) | After (Aurora PostgreSQL) |
| ------------------ | ------------------------ |
| `NEXT_PUBLIC_SUPABASE_URL` | `DATABASE_HOST` |
| `NEXT_PUBLIC_SUPABASE_ANON_KEY` | (removed — use IAM auth or Secrets Manager) |
| — | `DATABASE_PORT` (default: 5432) |
| — | `DATABASE_NAME` |
| — | `DATABASE_USER` |
| — | `DATABASE_SSL` (true for Aurora) |

For direct connections, retrieve the password from Secrets Manager at runtime — never store it as a plaintext environment variable in production.

### Package.json Changes

**MANDATORY**: Never edit `package.json` directly to add or remove dependencies. Always use the package manager CLI — this updates both `package.json` AND the lockfile atomically. Editing `package.json` by hand leaves the lockfile out of sync, causing install failures or mismatched versions on CI/Vercel.

**Before running any install command, detect the package manager from the lockfile**: `pnpm-lock.yaml` → use `pnpm add`, `yarn.lock` → use `yarn add`, otherwise use `npm install`. Always install packages before writing code that imports them — do not write imports first and install later.

After installing, **commit `package.json` and the lockfile together** in the same commit.

```bash
# npm
npm install @aws-sdk/client-rds-data @vercel/oidc-aws-credentials-provider
# pnpm
pnpm add @aws-sdk/client-rds-data @vercel/oidc-aws-credentials-provider
# yarn
yarn add @aws-sdk/client-rds-data @vercel/oidc-aws-credentials-provider

# Optionally remove Supabase SDK (only if no other Supabase features are used)
npm uninstall @supabase/supabase-js @supabase/ssr   # or pnpm remove / yarn remove
```

If using Drizzle:

```bash
npm install drizzle-orm pg && npm install -D @types/pg drizzle-kit
# pnpm: pnpm add drizzle-orm pg && pnpm add -D @types/pg drizzle-kit
```

### Server Actions Refactoring Pattern

Supabase server actions follow a consistent pattern that maps directly to parameterized SQL:

**Before (Supabase SDK):**

```typescript
"use server"
import { createClient } from "@/lib/supabase/server"
import { revalidatePath } from "next/cache"

export async function createProject(formData: FormData) {
  const supabase = createClient()
  const name = formData.get("name") as string
  const description = formData.get("description") as string
  const color = formData.get("color") as string || "#3b82f6"

  const { error } = await supabase.from("projects").insert({
    name, description: description || null, color,
  })

  if (error) { return { error: error.message } }
  revalidatePath("/")
  return { success: true }
}
```

**After (pg — node-postgres):**

```typescript
"use server"
import { pool } from "@/lib/supabase/server"
import { revalidatePath } from "next/cache"

export async function createProject(formData: FormData) {
  const name = formData.get("name") as string
  const description = formData.get("description") as string
  const color = formData.get("color") as string || "#3b82f6"

  try {
    await pool.query(
      'INSERT INTO projects (name, description, color) VALUES ($1, $2, $3)',
      [name, description || null, color]
    )
  } catch (err: any) {
    console.error("Error creating project:", err)
    return { error: err.message }
  }

  revalidatePath("/")
  return { success: true }
}
```

Key differences:

- Replace `createClient()` with the shared `pool` import
- Replace `.from("table").insert({...})` with `pool.query('INSERT ...', [params])`
- Replace `.from("table").update({...}).eq("id", id)` with `pool.query('UPDATE ... WHERE id = $1', [id])`
- Replace `.from("table").delete().eq("id", id)` with `pool.query('DELETE ... WHERE id = $1', [id])`
- Error handling changes from `{ data, error }` destructuring to try/catch
- Always use parameterized queries (`$1`, `$2`, ...) — never string interpolation

### Verification Checklist

After refactoring, verify:

- [ ] App starts without errors (`npm run dev`)
- [ ] All read operations return data (list pages, detail pages)
- [ ] All write operations work (create, update, delete)
- [ ] Joins/nested data loads correctly (e.g., tasks with subtasks and labels)
- [ ] Error handling works (try invalid inputs)
- [ ] No Supabase SDK imports remain (unless other Supabase features are still in use)
- [ ] Environment variables are correctly set for Aurora
- [ ] Connection pooling is configured (max connections, idle timeout)
