> Part of the migrate phase, Path 1 (offline). Linked from `migrate.md` § Execution Method Decision. File map: [shared/README.md](../../shared/README.md).

# Small-Database Copy Through the Data API

An offline copy for a very small Supabase database when `pg_dump` and `pg_restore` cannot run from this machine: the source is reachable only over IPv6 and this machine has no IPv6 route (see `references/shared/prerequisites-and-connectivity.md` § IPv6 and Dual-Stack Connectivity), or no shell with `psql` is available, and no bastion is provisioned. The agent reads the source catalog and rows with read-only queries, rebuilds the schema on Aurora, and writes the rows through the RDS Data API.

This is the exception path. A bastion with SSM, or DMS, is the default for anything larger and for any online migration.

## 1. Eligibility

All of these hold, otherwise use a bastion (`references/shared/prerequisites-and-connectivity.md` § EC2 Bastion Setup) or DMS. A table without a primary key goes to the bastion path only (section 8):

| Check | Limit | Where the number comes from |
| ----- | ----- | --------------------------- |
| Application data size | at most 50 MB (52,428,800 bytes) | `d3.total_table_bytes` of the consolidated discovery query (`references/shared/discovery-queries.md`) |
| Rows in total | at most 20,000 across application tables | `d3.total_exact_rows`, from exact `count(*)`; `awsdms_*` tables are not counted |
| Primary keys | every application table has one | `d4` is empty. A table without a primary key cannot be copied idempotently (section 8) |
| Object kinds | ordinary tables only; no partitioned tables, materialized views, inherited tables, or foreign tables | the eligibility query below returns 0 in every column |
| Writes | stopped on the source for the whole copy (offline) | maintenance mode, `migrate.md` Step 1 |
| Target | Aurora cluster with the Data API enabled, no application tables yet | `aws rds describe-db-clusters --db-cluster-identifier <cluster> --query 'DBClusters[0].HttpEndpointEnabled'` returns `true`; enabling it is in `phases/mobilize/mobilize-target.md` § Provision with the AWS CLI (`--enable-http-endpoint` at creation, `aws rds enable-http-endpoint` for an existing cluster) |

Run this read-only query on the source, with `ARRAY['public']` set to the application schemas. Every column must be 0:

```sql
-- small-copy: eligibility
SELECT count(*) FILTER (WHERE c.relkind = 'p' OR c.relispartition) AS partitioned,
       count(*) FILTER (WHERE c.relkind = 'm') AS materialized_views,
       count(*) FILTER (WHERE c.relkind = 'f') AS foreign_tables,
       count(*) FILTER (WHERE c.relkind = 'r' AND NOT c.relispartition
                          AND EXISTS (SELECT 1 FROM pg_inherits i WHERE i.inhrelid = c.oid)) AS inherited_tables,
       count(*) FILTER (WHERE c.relkind = 'r' AND NOT c.relispartition AND c.relname NOT LIKE 'awsdms\_%'
                          AND NOT EXISTS (SELECT 1 FROM pg_index x WHERE x.indrelid = c.oid AND x.indisprimary)) AS tables_without_primary_key
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = ANY (ARRAY['public']::text[]) AND c.relkind IN ('r', 'p', 'm', 'f');
```

The Data API runs only on the writer instance and is not supported on T instance classes ([Limitations for the Amazon RDS Data API](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.limitations.html)). If you read through the Supabase MCP, every page of rows passes through the conversation, so prefer `psql` with a connection string from an environment variable when a shell exists. Stop and offer the bastion path if a page does not fit.

## 2. Secrets rules

- Never call `aws secretsmanager get-secret-value`, never print a secret, a password, or a connection string, and never paste one into chat.
- Pass the secret by reference: `--secret-arn` takes the ARN. Read the ARN, not the secret: `aws rds describe-db-clusters --db-cluster-identifier <cluster> --query 'DBClusters[0].MasterUserSecret.SecretArn' --output text`.
- Keep `CLUSTER_ARN`, `SECRET_ARN`, and `DB_NAME` in shell variables for the session. The ARN of a secret is an identifier, not the secret.
- The Supabase side uses the read-only MCP, or `psql "$SOURCE_DATABASE_URL"` with the URL held in an environment variable and never echoed.
- If a secret ARN contains `!` (for example `rds!cluster-...`), single-quote it in the shell.

## 3. Rebuild the schema from the source catalog

**Step 0. Confirm the extension labels on the cluster.** Assess labels each extension from the AWS documentation, and Mobilize compares those labels with the target (`phases/mobilize/mobilize-target.md` § Check extensions on the cluster). The target result overrides the documentation. Before building the allowlist, check that every entry in `extensions[]` of `source-inventory.json` has `aurora_source` set to `cluster`. If the check has not run, run it now. If it cannot run, stop and ask. Never build the allowlist from labels the cluster has not confirmed. With the `data_api` helper from section 10, the check is one call (compare the `name` column with `extensions[]`; the full rules are in the Mobilize section):

```bash
data_api execute-statement --resource-arn "$CLUSTER_ARN" --secret-arn "$SECRET_ARN" --database "$DB_NAME" --sql "SELECT name, default_version, installed_version FROM pg_available_extensions ORDER BY name" --format-records-as JSON
```

Run the query below on the source (read-only; it writes nothing). Its first line takes two lists:

- `schemas`: set `ARRAY['public']` to the application schemas from `d3.table_rows`.
- `extensions`: the names of the extensions to create on Aurora. Take them from `extensions[]` in `source-inventory.json`, only the entries whose `aurora` value is `compatible` and whose `aurora_source` is `cluster`, and replace the example `pgcrypto`. Use `ARRAY[]::text[]` when there are none.

The query creates only the extensions in that list. Every other installed extension is skipped, so `supabase_vault`, `pg_graphql`, `pgsodium`, and `pg_net`, which are Supabase-provided extensions, are never created. Name each skipped extension in the report as not copied. A view that belongs to an installed extension is skipped as well, the same way an extension function is: when `pg_stat_statements` was created in `public`, its two views are not copied, and creating the extension on Aurora brings its own views.

It returns one row per DDL statement, ordered. Statements carry no trailing semicolon: the CLI reference for `batch-execute-statement` says not to include one ([CLI reference](https://docs.aws.amazon.com/cli/latest/reference/rds-data/batch-execute-statement.html), read 2026-12-17), and one call with a trailing semicolon was accepted in a test (observed through `aws rds-data` on Aurora PostgreSQL 17.11 on 2026-12-17), so keep following the documentation.

```sql
-- small-copy: schema-ddl
WITH cfg AS (SELECT ARRAY['public']::text[] AS schemas, ARRAY['pgcrypto']::text[] AS extensions),
t AS (
  SELECT c.oid, n.nspname, c.relname
  FROM pg_class c
  JOIN pg_namespace n ON n.oid = c.relnamespace
  JOIN cfg ON n.nspname = ANY (cfg.schemas)
  WHERE c.relkind = 'r' AND NOT c.relispartition AND c.relname NOT LIKE 'awsdms\_%'
),
ext_prefix AS (
  SELECT '(^|[^A-Za-z0-9_"''.])(' || string_agg(regexp_replace(quote_ident(n.nspname), '([^A-Za-z0-9_])', '\\\1', 'g'), '|')
         || ')\.([A-Za-z_][A-Za-z0-9_]*\()' AS pat
  FROM pg_extension e
  JOIN pg_namespace n ON n.oid = e.extnamespace
  JOIN cfg ON e.extname = ANY (cfg.extensions)
  WHERE e.extname <> 'plpgsql' AND n.nspname NOT IN ('public', 'pg_catalog')
),
stmts(step, sort_key, phase, ddl) AS (
  SELECT 10, e.extname, 'before_load', format('CREATE EXTENSION IF NOT EXISTS %I', e.extname)
  FROM pg_extension e JOIN cfg ON e.extname = ANY (cfg.extensions)
  WHERE e.extname <> 'plpgsql'
  UNION ALL
  SELECT 20, u.schema_name, 'before_load', format('CREATE SCHEMA IF NOT EXISTS %I', u.schema_name)
  FROM cfg, unnest(cfg.schemas) AS u(schema_name) WHERE u.schema_name <> 'public'
  UNION ALL
  SELECT 30, n.nspname || '.' || ty.typname, 'before_load',
         format('CREATE TYPE %I.%I AS ENUM (%s)', n.nspname, ty.typname,
                (SELECT string_agg(quote_literal(en.enumlabel), ', ' ORDER BY en.enumsortorder)
                 FROM pg_enum en WHERE en.enumtypid = ty.oid))
  FROM pg_type ty JOIN pg_namespace n ON n.oid = ty.typnamespace JOIN cfg ON n.nspname = ANY (cfg.schemas)
  WHERE ty.typtype = 'e'
  UNION ALL
  SELECT 40, n.nspname || '.' || ty.typname, 'before_load',
         format('CREATE DOMAIN %I.%I AS %s%s%s', n.nspname, ty.typname, format_type(ty.typbasetype, ty.typtypmod),
                CASE WHEN ty.typnotnull THEN ' NOT NULL' ELSE '' END, COALESCE(' DEFAULT ' || ty.typdefault, ''))
  FROM pg_type ty JOIN pg_namespace n ON n.oid = ty.typnamespace JOIN cfg ON n.nspname = ANY (cfg.schemas)
  WHERE ty.typtype = 'd'
  UNION ALL
  SELECT 41, n.nspname || '.' || ty.typname || '.' || k.conname, 'before_load',
         format('ALTER DOMAIN %I.%I ADD CONSTRAINT %I %s', n.nspname, ty.typname, k.conname, pg_get_constraintdef(k.oid))
  FROM pg_constraint k
  JOIN pg_type ty ON ty.oid = k.contypid
  JOIN pg_namespace n ON n.oid = ty.typnamespace JOIN cfg ON n.nspname = ANY (cfg.schemas)
  WHERE ty.typtype = 'd' AND k.contype = 'c'
  UNION ALL
  SELECT 50, sn.nspname || '.' || s.relname, 'before_load',
         format('CREATE SEQUENCE %I.%I AS %s START WITH %s INCREMENT BY %s MINVALUE %s MAXVALUE %s CACHE %s %s',
                sn.nspname, s.relname, format_type(q.seqtypid, NULL), q.seqstart, q.seqincrement, q.seqmin,
                q.seqmax, q.seqcache, CASE WHEN q.seqcycle THEN 'CYCLE' ELSE 'NO CYCLE' END)
  FROM pg_class s
  JOIN pg_sequence q ON q.seqrelid = s.oid
  JOIN pg_namespace sn ON sn.oid = s.relnamespace JOIN cfg ON sn.nspname = ANY (cfg.schemas)
  WHERE s.relkind = 'S' AND s.relname NOT LIKE 'awsdms\_%'
    AND NOT EXISTS (SELECT 1 FROM pg_depend d
                    WHERE d.classid = 'pg_class'::regclass AND d.objid = s.oid AND d.deptype = 'i')
  UNION ALL
  SELECT 55, n.nspname || '.' || p.proname || '.' || p.oid, 'before_load', pg_get_functiondef(p.oid)
  FROM pg_proc p
  JOIN pg_namespace n ON n.oid = p.pronamespace JOIN cfg ON n.nspname = ANY (cfg.schemas)
  JOIN pg_language l ON l.oid = p.prolang
  WHERE p.prokind IN ('f', 'p') AND l.lanname = 'plpgsql' AND p.proname NOT LIKE 'awsdms\_%'
    AND NOT EXISTS (SELECT 1 FROM pg_depend d
                    WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e')
  UNION ALL
  SELECT 60, t.nspname || '.' || t.relname, 'before_load',
         format('CREATE TABLE %I.%I (%s)', t.nspname, t.relname,
                (SELECT string_agg(format('%I %s%s%s%s', a.attname, format_type(a.atttypid, a.atttypmod),
                          CASE a.attidentity WHEN 'a' THEN ' GENERATED ALWAYS AS IDENTITY'
                                             WHEN 'd' THEN ' GENERATED BY DEFAULT AS IDENTITY' ELSE '' END,
                          CASE WHEN a.attgenerated = 's'
                                 THEN ' GENERATED ALWAYS AS (' || pg_get_expr(d.adbin, d.adrelid) || ') STORED'
                               WHEN d.adbin IS NOT NULL AND a.attidentity = ''
                                 THEN ' DEFAULT ' || COALESCE(regexp_replace(pg_get_expr(d.adbin, d.adrelid),
                                                                             (SELECT pat FROM ext_prefix), '\1\3', 'g'),
                                                              pg_get_expr(d.adbin, d.adrelid))
                               ELSE '' END,
                          CASE WHEN a.attnotnull AND a.attidentity = '' THEN ' NOT NULL' ELSE '' END),
                        ', ' ORDER BY a.attnum)
                 FROM pg_attribute a
                 LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
                 WHERE a.attrelid = t.oid AND a.attnum > 0 AND NOT a.attisdropped))
  FROM t
  UNION ALL
  SELECT 65, sn.nspname || '.' || s.relname, 'before_load',
         format('ALTER SEQUENCE %I.%I OWNED BY %I.%I.%I', sn.nspname, s.relname, t.nspname, t.relname, a.attname)
  FROM pg_depend d
  JOIN pg_class s ON s.oid = d.objid AND s.relkind = 'S'
  JOIN pg_namespace sn ON sn.oid = s.relnamespace
  JOIN t ON t.oid = d.refobjid
  JOIN pg_attribute a ON a.attrelid = d.refobjid AND a.attnum = d.refobjsubid
  WHERE d.classid = 'pg_class'::regclass AND d.refclassid = 'pg_class'::regclass AND d.deptype = 'a'
  UNION ALL
  SELECT 70, CASE k.contype WHEN 'p' THEN '1' WHEN 'u' THEN '2' WHEN 'c' THEN '3' ELSE '4' END || t.nspname || '.' || t.relname || '.' || k.conname,
         'before_load',
         format('ALTER TABLE %I.%I ADD CONSTRAINT %I %s', t.nspname, t.relname, k.conname, pg_get_constraintdef(k.oid))
  FROM pg_constraint k JOIN t ON t.oid = k.conrelid
  WHERE k.contype IN ('p', 'u', 'c', 'x')
  UNION ALL
  SELECT 80, t.nspname || '.' || t.relname || '.' || ic.relname, 'before_load', pg_get_indexdef(x.indexrelid)
  FROM pg_index x
  JOIN pg_class ic ON ic.oid = x.indexrelid
  JOIN t ON t.oid = x.indrelid
  WHERE NOT EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conindid = x.indexrelid)
  UNION ALL
  SELECT 90, n.nspname || '.' || p.proname || '.' || p.oid, 'before_load', pg_get_functiondef(p.oid)
  FROM pg_proc p
  JOIN pg_namespace n ON n.oid = p.pronamespace JOIN cfg ON n.nspname = ANY (cfg.schemas)
  JOIN pg_language l ON l.oid = p.prolang
  WHERE p.prokind IN ('f', 'p') AND l.lanname <> 'plpgsql' AND p.proname NOT LIKE 'awsdms\_%'
    AND NOT EXISTS (SELECT 1 FROM pg_depend d
                    WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e')
  UNION ALL
  SELECT 95, n.nspname || '.' || lpad(c.oid::text, 12, '0'), 'before_load',
         format('CREATE VIEW %I.%I AS %s', n.nspname, c.relname, rtrim(pg_get_viewdef(c.oid, true), E';\n '))
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace JOIN cfg ON n.nspname = ANY (cfg.schemas)
  WHERE c.relkind = 'v'
    AND NOT EXISTS (SELECT 1 FROM pg_depend d
                    WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid AND d.deptype = 'e')
  UNION ALL
  SELECT 100, t.nspname || '.' || t.relname || '.' || g.tgname, 'after_load', pg_get_triggerdef(g.oid)
  FROM pg_trigger g JOIN t ON t.oid = g.tgrelid
  WHERE NOT g.tgisinternal
)
SELECT phase, step, ddl
FROM stmts
ORDER BY CASE phase WHEN 'before_load' THEN 0 ELSE 1 END, step, sort_key;
```

How to apply it:

1. Run every `before_load` row in the order returned, one statement per call. The Data API takes one statement per call and rejects several in one request ([troubleshooting](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.troubleshooting.html)). Each call is `data_api execute-statement --resource-arn "$CLUSTER_ARN" --secret-arn "$SECRET_ARN" --database "$DB_NAME" --sql "<ddl>"` (the `data_api` helper is in section 10).
2. If a statement fails, stop and show the error. On a re-run, an `already exists` error for a statement this same output produced earlier is skipped. Any other error stops the run.
3. Triggers are `after_load` on purpose. A trigger that rewrites rows would change the copied data if it existed during the load. Create them after the load validated.
4. Not covered, so say so in the report: grants and ownership, comments, row-level security policies, publications, event triggers, and storage parameters. Policies that call `auth.uid()` follow `references/shared/feature-mapping-platform.md` instead.
5. A SQL-language function that a table default or check constraint uses must exist first. If table creation fails for that reason, stop and use the bastion path. PL/pgSQL functions are created before the tables and SQL-language functions after them.
6. Extension schema. On the source, an extension such as `uuid-ossp` may live in a schema named `extensions`, and a column default may then print as `extensions.uuid_generate_v4()`. Aurora has no such schema, and `CREATE EXTENSION` without a schema installs into `public`. The query handles this for column defaults: it removes the schema prefix from a function call of any non-`public` extension schema, so the default becomes `uuid_generate_v4()` and finds the function in `public`. It does not create the schema, and a string literal that happens to start with the schema name is left alone. The same prefix can appear in a column type, a check constraint, an index, a view, or a function body, which the query does not rewrite: if one of those statements fails with a message that a schema does not exist, step 2 applies, so stop and use the bastion path. Say in the report that the prefix was removed from defaults.

Foreign keys come from the query in section 4 and are applied after the tables.

## 4. Copy order from foreign keys

The next query returns the table load order and the foreign keys with the phase in which to create them. Tables get a `step` (0 loads first: no parent). Foreign keys that are self-references or lie on a cycle are `after_load`, because no row order can satisfy them. A foreign key that points at a table outside the copied schemas (for example `auth.users`) is `skipped`: report it, because the column keeps its values but the constraint is not recreated.

```sql
-- small-copy: load-order-and-foreign-keys
WITH RECURSIVE cfg AS (SELECT ARRAY['public']::text[] AS schemas),
t AS (
  SELECT c.oid, n.nspname, c.relname
  FROM pg_class c
  JOIN pg_namespace n ON n.oid = c.relnamespace
  JOIN cfg ON n.nspname = ANY (cfg.schemas)
  WHERE c.relkind = 'r' AND NOT c.relispartition AND c.relname NOT LIKE 'awsdms\_%'
),
e AS (
  SELECT DISTINCT k.confrelid AS parent, k.conrelid AS child
  FROM pg_constraint k
  WHERE k.contype = 'f' AND k.conrelid <> k.confrelid
    AND k.conrelid IN (SELECT oid FROM t) AND k.confrelid IN (SELECT oid FROM t)
),
reach(src, dst) AS (
  SELECT parent, child FROM e
  UNION
  SELECT r.src, e.child FROM reach r JOIN e ON e.parent = r.dst
),
dag AS (
  SELECT e.parent, e.child FROM e
  WHERE NOT EXISTS (SELECT 1 FROM reach r WHERE r.src = e.child AND r.dst = e.parent)
),
lvl(oid, depth) AS (
  SELECT t.oid, 0 FROM t WHERE NOT EXISTS (SELECT 1 FROM dag WHERE dag.child = t.oid)
  UNION ALL
  SELECT dag.child, lvl.depth + 1 FROM lvl JOIN dag ON dag.parent = lvl.oid
),
ordered AS (
  SELECT t.oid, t.nspname, t.relname, COALESCE(max(lvl.depth), 0) AS load_step,
         EXISTS (SELECT 1 FROM reach r WHERE r.src = t.oid AND r.dst = t.oid) AS in_cycle
  FROM t LEFT JOIN lvl ON lvl.oid = t.oid
  GROUP BY t.oid, t.nspname, t.relname
)
SELECT 'load' AS kind, o.load_step AS step, o.nspname || '.' || o.relname AS name,
       NULL::text AS phase,
       CASE WHEN o.in_cycle THEN 'in a foreign key cycle' ELSE '' END AS note,
       NULL::text AS ddl
FROM ordered o
UNION ALL
SELECT 'foreign_key', 0, tn.nspname || '.' || tn.relname || '.' || k.conname,
       CASE WHEN k.confrelid NOT IN (SELECT oid FROM t) THEN 'skipped'
            WHEN k.conrelid = k.confrelid
              OR EXISTS (SELECT 1 FROM reach r WHERE r.src = k.conrelid AND r.dst = k.confrelid) THEN 'after_load'
            ELSE 'before_load' END,
       CASE WHEN k.confrelid NOT IN (SELECT oid FROM t) THEN 'references ' || k.confrelid::regclass::text || ', which is not copied'
            WHEN k.conrelid = k.confrelid THEN 'self-reference'
            WHEN EXISTS (SELECT 1 FROM reach r WHERE r.src = k.conrelid AND r.dst = k.confrelid) THEN 'foreign key cycle'
            ELSE '' END,
       format('ALTER TABLE %I.%I ADD CONSTRAINT %I %s', tn.nspname, tn.relname, k.conname, pg_get_constraintdef(k.oid))
FROM pg_constraint k JOIN t tn ON tn.oid = k.conrelid
WHERE k.contype = 'f'
ORDER BY kind, step, name;
```

Create the `before_load` foreign keys after step 3's `before_load` DDL and before the first insert. Create the `after_load` ones after the last table is loaded, before validation. The tables load in `step` order, so a parent is always loaded before its children.

## 5. Read rows as Data API parameter sets

For each table this query returns the exact `INSERT` statement and a read query whose result is already a `--parameter-sets` array. Run it on the source. It never returns row data itself.

```sql
-- small-copy: insert-and-read
WITH cfg AS (SELECT ARRAY['public']::text[] AS schemas, 500 AS page_rows),
t AS (
  SELECT c.oid, n.nspname, c.relname
  FROM pg_class c
  JOIN pg_namespace n ON n.oid = c.relnamespace
  JOIN cfg ON n.nspname = ANY (cfg.schemas)
  WHERE c.relkind = 'r' AND NOT c.relispartition AND c.relname NOT LIKE 'awsdms\_%'
),
cols AS (
  SELECT t.oid AS relid, t.nspname, t.relname, a.attname, a.attidentity, ty.typname,
         format_type(a.atttypid, a.atttypmod) AS full_type,
         row_number() OVER (PARTITION BY t.oid ORDER BY a.attnum) AS pos
  FROM t
  JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum > 0 AND NOT a.attisdropped AND a.attgenerated = ''
  JOIN pg_type ty ON ty.oid = a.atttypid
),
typed AS (
  SELECT cols.*,
         CASE WHEN typname IN ('int2', 'int4') THEN 'longValue'
              WHEN typname IN ('float4', 'float8') THEN 'doubleValue'
              WHEN typname = 'bool' THEN 'booleanValue'
              WHEN typname = 'bytea' THEN 'blobValue'
              ELSE 'stringValue' END AS kind,
         CASE typname WHEN 'uuid' THEN 'UUID' WHEN 'date' THEN 'DATE' WHEN 'time' THEN 'TIME'
                      WHEN 'json' THEN 'JSON' WHEN 'jsonb' THEN 'JSON' WHEN 'numeric' THEN 'DECIMAL' END AS hint,
         typname NOT IN ('int2', 'int4', 'float4', 'float8', 'bool', 'bytea', 'text', 'varchar', 'name') AS needs_cast
  FROM cols
),
parts AS (
  SELECT typed.*,
         format('json_build_object(''name'', %L%s, ''value'', CASE WHEN %I IS NULL THEN json_build_object(''isNull'', true) ELSE json_build_object(%L, %s) END)',
                'c' || pos,
                CASE WHEN hint IS NOT NULL THEN format(', ''typeHint'', %L', hint) ELSE '' END,
                attname, kind,
                CASE kind WHEN 'blobValue' THEN format('replace(encode(%I, ''base64''), E''\n'', '''')', attname)
                          WHEN 'stringValue' THEN format('%I::text', attname)
                          ELSE format('%I', attname) END) AS param_sql,
         CASE WHEN needs_cast THEN format('CAST(:%s AS %s)', 'c' || pos, full_type) ELSE ':c' || pos END AS placeholder
  FROM typed
),
pk AS (
  SELECT x.indrelid AS relid, string_agg(quote_ident(a.attname), ', ' ORDER BY k.ord) AS pk_cols
  FROM pg_index x
  CROSS JOIN LATERAL unnest(x.indkey) WITH ORDINALITY AS k(attnum, ord)
  JOIN pg_attribute a ON a.attrelid = x.indrelid AND a.attnum = k.attnum
  WHERE x.indisprimary
  GROUP BY x.indrelid
)
SELECT p.nspname AS "schema", p.relname AS "table", pk.pk_cols IS NOT NULL AS has_primary_key,
       CASE WHEN pk.pk_cols IS NULL THEN NULL
            ELSE format('INSERT INTO %I.%I (%s)%s VALUES (%s) ON CONFLICT (%s) DO NOTHING', p.nspname, p.relname,
                        string_agg(quote_ident(p.attname), ', ' ORDER BY p.pos),
                        CASE WHEN bool_or(p.attidentity = 'a') THEN ' OVERRIDING SYSTEM VALUE' ELSE '' END,
                        string_agg(p.placeholder, ', ' ORDER BY p.pos), pk.pk_cols) END AS insert_sql,
       CASE WHEN pk.pk_cols IS NULL THEN NULL
            ELSE format('SELECT json_agg(ps) FROM (SELECT json_build_array(%s) AS ps FROM %I.%I ORDER BY %s LIMIT %s OFFSET {offset}) pages',
                        string_agg(p.param_sql, ', ' ORDER BY p.pos), p.nspname, p.relname, pk.pk_cols,
                        (SELECT page_rows FROM cfg)) END AS read_sql
FROM parts p LEFT JOIN pk ON pk.relid = p.relid
GROUP BY p.relid, p.nspname, p.relname, pk.pk_cols
ORDER BY p.nspname, p.relname;
```

What the generated statements do, and why:

- Placeholders are `:c1`, `:c2`, and so on, in column order. Types that need one use `CAST(:cN AS <type>)` instead of `::`, so the Data API never sees a second colon. Generated columns are left out. An identity column defined `GENERATED ALWAYS` adds `OVERRIDING SYSTEM VALUE`.
- To read a page, replace `{offset}` with `0`, `500`, `1000`, and so on. Run the result on the source (`psql "$SOURCE_DATABASE_URL" -t -A -c "<read_sql>" > page.json`, or the MCP). A result of `NULL` means there is no more data for that table. The source is not written to during the copy, so the primary-key order is stable and no data value is ever pasted back into SQL.
- `page.json` is the array of parameter sets that `batch-execute-statement` takes. A value that is NULL is `{"isNull": true}`. A table with `has_primary_key` false has `insert_sql` NULL: stop and use the bastion path.

### Value and typeHint mapping

The Data API field types and `typeHint` values are from [Amazon RDS Data API operations reference](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api-operations.html) and the [SqlParameter reference](https://docs.aws.amazon.com/rdsdataservice/latest/APIReference/API_SqlParameter.html). The hint list is `DATE`, `DECIMAL`, `JSON`, `TIME`, `TIMESTAMP`, `UUID`.

| PostgreSQL type | Field sent | typeHint | Cast in the `INSERT` |
| --------------- | ---------- | -------- | -------------------- |
| `smallint`, `integer` | `longValue` | none | none |
| `bigint` | `stringValue` (avoids precision loss above 2^53 in JSON tooling) | none | `CAST(... AS bigint)` |
| `real`, `double precision` | `doubleValue` | none | none |
| `boolean` | `booleanValue` | none | none |
| `bytea` | `blobValue` (base64) | none | none |
| `text`, `varchar`, `name` | `stringValue` | none | none |
| `uuid` | `stringValue` | `UUID` | `CAST(... AS uuid)` |
| `date` | `stringValue` (`YYYY-MM-DD`) | `DATE` | `CAST(... AS date)` |
| `time` | `stringValue` | `TIME` | `CAST(... AS time)` |
| `numeric` | `stringValue` | `DECIMAL` | `CAST(... AS numeric(p,s))` |
| `json`, `jsonb` | `stringValue` | `JSON` | `CAST(... AS jsonb)`, or `json` for a `json` column |
| `timestamp`, `timestamptz` | `stringValue` with offset and microseconds, as the source prints it | none | `CAST(... AS timestamptz)` |
| enum, domain, `char(n)`, `inet`, `cidr`, arrays, and every other type | `stringValue` (text form) | none | `CAST(... AS <type>)` |

The documented `TIMESTAMP` hint accepts `YYYY-MM-DD HH:MM:SS[.FFF]`, which is milliseconds and has no offset. PostgreSQL keeps microseconds and an offset, so timestamps go as text and the cast restores the exact value. Array parameters are not supported by `batch-execute-statement`, so arrays go as their text form (`{a,b}`) and are cast. Currently the Data API does not support arrays of UUIDs ([operations reference](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api-operations.html)). Text parameters with `CAST` worked live once on a small database; the array, numeric, and bytea rows are tested locally and not yet verified against the live Data API (section 12).

## 6. Write in batches within the Data API limits

The Data API documents these limits for `BatchExecuteStatement` ([API reference](https://docs.aws.amazon.com/rdsdataservice/latest/APIReference/API_BatchExecuteStatement.html), [timeouts](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api-timeouts.html), [CLI reference](https://docs.aws.amazon.com/cli/latest/reference/rds-data/batch-execute-statement.html)):

- No fixed limit on the number of parameter sets, but the HTTP request is at most 4 MiB, headers and JSON included. An oversized request is rejected and not processed.
- The response is at most 1 MiB.
- A call is cancelled after 45 seconds by default. Set any client timeout to at least one minute so a timeout error does not hide a call that still completed.
- The SQL text is at most 65,536 characters.

Rule used here: at most 500 rows and at most 1 MiB of request body per call, which stays far under 4 MiB. If a page file is larger than 1 MiB, halve the page size for that table (change `page_rows` in the query, or read fewer rows per `OFFSET` step) and read the page again. Then, per page:

```bash
data_api batch-execute-statement --resource-arn "$CLUSTER_ARN" --secret-arn "$SECRET_ARN" --database "$DB_NAME" --sql "$INSERT_SQL" --parameter-sets "file://page.json"
```

Load the tables in the `step` order from section 4. Move to the next page only after the call succeeded.

## 7. The insert is idempotent

Each statement is `INSERT ... ON CONFLICT (<primary key columns>) DO NOTHING`. Repeating a page, a table, or the whole load leaves the same rows, so a timeout, a resume retry, or a failed run is repeated safely. A conflict on a different unique constraint is an error and stops the run, because skipping it would hide data loss. Run the load a second time after validation passes if there is any doubt: counts and checksums must not change.

## 8. Exclusions

- Tables, sequences, and functions named `awsdms_*` are never copied (the `schema-ddl` statement filters them). They are leftovers from earlier DMS tasks (`objects.dms_artifacts`) and belong to the plan's open items.
- Tables in the Supabase-managed schemas (`auth`, `storage`, `realtime`, and the rest of the list in `references/shared/feature-mapping-platform.md` § Supabase Schema Exclusions) are not copied.
- A table without a primary key is out of scope: refuse and use the bastion path, where `pg_dump` and `pg_restore` copy every table while writes are stopped. The refusal comes from the idempotent insert in section 7, which needs a primary key. This path is a one-time copy with writes stopped and no CDC, so it has no UPDATE or DELETE stream to lose. Do not send the table to a DMS CDC task as it is: for a PostgreSQL source table with no primary key, AWS DMS ignores UPDATE and DELETE operations during CDC ([PostgreSQL source](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Source.PostgreSQL.html), read 2026-12-18). For an online migration the rule in `references/shared/strategy-reference.md` applies: add a primary key or set `REPLICA IDENTITY FULL` first, or move that table offline at cutover.

## 9. Reset sequences, then validate

Run this on the source. It returns one `setval` statement per owned sequence (serial and identity columns) and per stand-alone sequence. Run each on Aurora after the load and after the `after_load` foreign keys.

```sql
-- small-copy: sequence-reset
WITH cfg AS (SELECT ARRAY['public']::text[] AS schemas),
t AS (
  SELECT c.oid, n.nspname, c.relname
  FROM pg_class c
  JOIN pg_namespace n ON n.oid = c.relnamespace
  JOIN cfg ON n.nspname = ANY (cfg.schemas)
  WHERE c.relkind = 'r' AND NOT c.relispartition AND c.relname NOT LIKE 'awsdms\_%'
),
owned AS MATERIALIZED (
  SELECT t.nspname, t.relname, a.attname,
         pg_get_serial_sequence(format('%I.%I', t.nspname, t.relname), a.attname) AS seq
  FROM t JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum > 0 AND NOT a.attisdropped
)
SELECT format('SELECT setval(%L, COALESCE((SELECT max(%I) FROM %I.%I), 1), (SELECT max(%I) IS NOT NULL FROM %I.%I))',
              o.seq, o.attname, o.nspname, o.relname, o.attname, o.nspname, o.relname) AS ddl
FROM owned o
WHERE o.seq IS NOT NULL
UNION ALL
SELECT format('SELECT setval(%L, %s)', quote_ident(q.schemaname) || '.' || quote_ident(q.sequencename), q.last_value)
FROM pg_sequences q JOIN cfg ON q.schemaname = ANY (cfg.schemas)
WHERE q.last_value IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM pg_depend d
                  WHERE d.classid = 'pg_class'::regclass
                    AND d.objid = format('%I.%I', q.schemaname, q.sequencename)::regclass
                    AND d.deptype IN ('a', 'i'));
```

An empty table gives `setval(seq, 1, false)`, so the next value is 1. Validation compares an exact `count(*)` and an order-stable checksum on both sides, never the row estimate in `pg_stat_user_tables` (an estimate is not valid for validation). The generated checksum is `md5(string_agg(md5(t::text), '' ORDER BY md5(t::text)))`: it does not depend on row order and needs no primary key list. The live run used `md5(string_agg(x::text, ',' ORDER BY pk))` instead. Both compare each row's text form, and both matched on every table. This query returns one statement; run that statement on the source and on Aurora:

```sql
-- small-copy: validation
WITH cfg AS (SELECT ARRAY['public']::text[] AS schemas)
SELECT string_agg(
         format('SELECT %L AS tbl, count(*) AS exact_rows, md5(COALESCE(string_agg(md5(t::text), '''' ORDER BY md5(t::text)), '''')) AS checksum FROM %I.%I t',
                n.nspname || '.' || c.relname, n.nspname, c.relname),
         E'\nUNION ALL\n' ORDER BY n.nspname, c.relname) AS validation_sql
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN cfg ON n.nspname = ANY (cfg.schemas)
WHERE c.relkind = 'r' AND NOT c.relispartition AND c.relname NOT LIKE 'awsdms\_%';
```

### Post-copy checklist

Do these seven steps in this order, after the last page has loaded and the deferred foreign keys exist. Any difference in step 1, 2 or 4 stops the run. Do not continue to cutover on a mismatch.

1. **Exact row counts.** Run the `validation` statement on the source and on Aurora and compare `exact_rows` (an exact `count(*)`) for every table.
2. **Checksums.** Compare the `checksum` column (an md5 per table) from the same statement. Run `SHOW timezone` on both sides first. The two values must match (Aurora and Supabase default to UTC, and both were UTC in the live run), because the checksum uses each row's text form.
3. **ANALYZE.** A new target has no planner statistics until it is analyzed. The live run skipped this step and left 0 analyzed tables. Run it on Aurora (a write on the target, allowed once the plan is confirmed). For a larger database, analyze one table per call with `ANALYZE <schema>.<table>`:

   ```bash
   data_api execute-statement --resource-arn "$CLUSTER_ARN" --secret-arn "$SECRET_ARN" --database "$DB_NAME" --sql "ANALYZE"
   ```

   Then check the result. `analyzed_tables` must equal `tables`. If it is lower right after the run, read it again after a few seconds:

   ```bash
   data_api execute-statement --resource-arn "$CLUSTER_ARN" --secret-arn "$SECRET_ARN" --database "$DB_NAME" --sql "SELECT count(*) FILTER (WHERE last_analyze IS NOT NULL OR last_autoanalyze IS NOT NULL) AS analyzed_tables, count(*) AS tables FROM pg_stat_user_tables" --format-records-as JSON
   ```

4. **Schema parity.** Run the read-only `schema-parity` statement (below the list) on the source and on Aurora and compare the seven counts. Tables named `awsdms_*` are excluded from every count. A foreign key reported as `skipped` in section 4 explains a lower foreign key count on Aurora; no other difference is acceptable. The live run matched 16 indexes, 7 primary keys, 1 unique constraint, 3 check constraints, 7 foreign keys, 42 columns, and 7 tables.
5. **Extensions.** List what is installed on Aurora with `SELECT extname, extversion FROM pg_extension ORDER BY extname`. The allowlist from section 3 was created before the load. Add `pg_stat_statements` for later tuning (`CREATE EXTENSION IF NOT EXISTS pg_stat_statements`). Add `uuid-ossp` or `pgcrypto` only if the schema or the application uses them: `gen_random_uuid()` is built in on PostgreSQL 13 and later, so a schema that only uses it needs neither. `pg_stat_statements` is allowed when the cluster check listed it in `pg_available_extensions`, even if the source did not use it. `uuid-ossp` and `pgcrypto` need a passed Mobilize check (`aurora_source` is `cluster`).
6. **Sequences.** Run the `sequence-reset` statements from the start of this section on Aurora.
7. **Triggers last.** Create the `after_load` triggers only now, after the comparison matched. If a trigger can change rows, repeat steps 1 and 2.

The statement for step 4. It counts tables and columns, and the indexes, primary keys, unique constraints, check constraints, and foreign keys of the copied tables. `pg_constraint` is joined to `pg_class` through the table list, so the `awsdms_*` exclusion holds for constraints too:

```sql
-- small-copy: schema-parity
WITH cfg AS (SELECT ARRAY['public']::text[] AS schemas),
t AS (
  SELECT c.oid, n.nspname, c.relname
  FROM pg_class c
  JOIN pg_namespace n ON n.oid = c.relnamespace
  JOIN cfg ON n.nspname = ANY (cfg.schemas)
  WHERE c.relkind = 'r' AND NOT c.relispartition AND c.relname NOT LIKE 'awsdms\_%'
)
SELECT (SELECT count(*) FROM t) AS tables,
       (SELECT count(*) FROM information_schema.columns ic
        JOIN t ON t.nspname = ic.table_schema AND t.relname = ic.table_name) AS columns,
       (SELECT count(*) FROM pg_indexes i
        JOIN t ON t.nspname = i.schemaname AND t.relname = i.tablename) AS indexes,
       (SELECT count(*) FROM pg_constraint k JOIN t ON t.oid = k.conrelid WHERE k.contype = 'p') AS primary_keys,
       (SELECT count(*) FROM pg_constraint k JOIN t ON t.oid = k.conrelid WHERE k.contype = 'u') AS unique_constraints,
       (SELECT count(*) FROM pg_constraint k JOIN t ON t.oid = k.conrelid WHERE k.contype = 'c') AS check_constraints,
       (SELECT count(*) FROM pg_constraint k JOIN t ON t.oid = k.conrelid WHERE k.contype = 'f') AS foreign_keys;
```

## 10. Auto-pause: retry while the cluster resumes

A cluster with a 0 ACU minimum may be paused (`references/shared/feature-mapping-vercel-dms-cost.md` § Automatic Pause and the Data API). A Data API request resumes it, and the first calls can fail with `DatabaseResumingException` ([ExecuteStatement errors](https://docs.aws.amazon.com/rdsdataservice/latest/APIReference/API_ExecuteStatement.html), [resume time](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)). Resuming takes about 15 seconds, and 30 seconds or more after a long pause. The resume documentation gives no upper bound and recommends retry logic. In one live run, the first call failed with the resume error and the retry succeeded about 10 seconds later, and the first request through the application took 14.8 seconds. In another run (observed on 2026-12-15, after a pause of several hours) a helper with a 62 second budget (2, 4, 8, 16 and 32 seconds) still ended with the resume error. Use one helper for every call, which retries only on that error with a bounded backoff (2, 4, 8, 16, then 32 seconds four times, 158 seconds in total):

```bash
data_api() {  # usage: data_api <rds-data subcommand and options>; add --profile and --region as chosen in intake
  local out wait
  for wait in 2 4 8 16 32 32 32 32; do
    if out=$(aws rds-data "$@" 2>&1); then printf '%s\n' "$out"; return 0; fi
    case "$out" in
      *DatabaseResumingException*) sleep "$wait" ;;
      *) printf '%s\n' "$out" >&2; return 1 ;;
    esac
  done
  printf '%s\n' "$out" >&2; return 1
}
```

Start the copy with `data_api execute-statement ... --sql "SELECT 1"` so the cluster is awake before the first DDL. When the helper ends with `DatabaseResumingException` after the whole budget, run the helper again. Repeating a batch after a retry is safe because the inserts are idempotent. Other errors, including a 45-second timeout, are not retried automatically: check the table's count first, then repeat the page.

## 11. Order of the whole procedure

1. Check eligibility (section 1) and the preconditions. Tell the user what will be written and wait for confirmation.
2. Wake the cluster, then run the `before_load` DDL (section 3) and the `before_load` foreign keys (section 4).
3. Load each table in `step` order, page by page (sections 5 to 7).
4. Create the `after_load` foreign keys, then work through the post-copy checklist in section 9, steps 1 to 7: counts, checksums, `ANALYZE`, schema parity, extensions, sequences, then triggers.
5. Report the result table with counts and checksums for both sides, the schema parity counts, each extension's label with the source that decided it (`docs`, `fixed_list`, or `cluster`), the skipped foreign keys, and the items not covered.

## 12. What is verified and what is not

Verified live once, on a small database (7 tables): the Data API `execute-statement` and `batch-execute-statement` calls with text parameters and `CAST`, and the resume retry in section 10. The live run built its statements by hand from three catalog queries with hard-coded column lists, so this covers how the Data API behaves, not the generated SQL below.

| Verified locally (Docker, PostgreSQL 17, source and target stand-ins) | Not yet verified live |
| --------------------------------------------------------------------- | --------------------- |
| The catalog queries produce DDL that PostgreSQL 17 accepts, applied one statement at a time in the returned order | The generated `schema-ddl` and `insert-and-read` queries against a live Aurora cluster |
| The load order and the deferred foreign keys for a self-reference and a two-table cycle | More than one page per table, and the 4 MiB, 1 MiB, and 45-second limits (from the AWS documentation cited above, not exercised) |
| The read queries return parameter sets whose values replay into parameterised, idempotent inserts, twice, with identical results. The AWS CLI accepts the parameter sets and statements in its client-side validation (no request was sent) | Array, numeric, and bytea columns through the Data API, and the `typeHint` behavior for each type |
| Counts and checksums are identical on both sides, and sequences continue after the largest loaded value | The extension check against a live cluster (`pg_available_extensions`, Mobilize) |
| Row-level triggers created after the load do not alter the copied rows | The Supabase MCP read path (response size of `execute_sql` for page-sized results) and the `psql` read from a real Supabase source |

State this table's "not yet verified live" column in the migration report, and treat the first table of the real copy as the live test: load it, validate it, then continue.
