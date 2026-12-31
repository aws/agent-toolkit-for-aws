# Input Validation for DSQL Queries

Part of the [Aurora DSQL Skill](../SKILL.md).

When constructing SQL strings (for `psql -c "..."`, ad-hoc shell pipelines, or any code path
that does not use the driver's native parameter binding), build every query with the
[`safe_query`](../scripts/safe_query.py) helper. Do not interpolate values into SQL with
f-strings, `%`, `.format()`, or concatenation.

When using a Postgres driver in application code (psycopg, pgx, sqlx, JDBC, etc.), prefer the
driver's native parameter binding (`%s` for psycopg, `$1` for pgx, `?` for JDBC). `safe_query`
is the canonical fallback whenever you must build a raw SQL string.

---

## Required Pattern

The imports below are required at the top of every file that builds DSQL SQL:

```python
from safe_query import build, allow, regex, ident, keyword, integer, literal, UnsafeSQLError
from safe_query import TENANT_SLUG, UUID, ISO_DATE

sql = build(
    "SELECT * FROM {tbl} WHERE tenant_id = {tid} AND entity_id = {eid}",
    tbl=ident("entities"),
    tid=regex(tenant_id, TENANT_SLUG),
    eid=regex(entity_id, UUID),
)
# Pass `sql` to your driver: cur.execute(sql), conn.Query(ctx, sql), psql -c "$sql", etc.
```

`build()` raises `UnsafeSQLError` when a placeholder receives a raw string, so
`build("... {x} ...", x=user_input)` fails loudly at the call site.

## Validator Selection

| Value kind                         | Validator              | Emits                |
|------------------------------------|------------------------|----------------------|
| Known set (tenant ID, status enum) | `allow(v, SET)`        | `'value'`            |
| Known set used as SQL keyword (ASC/DESC) | `keyword(v, SET)` | `value` (unquoted)   |
| Strict format (UUID, slug, ISO date) | `regex(v, PATTERN)`  | `'value'`            |
| Table or column name               | `ident(name)`          | `"value"`            |
| Integer                            | `integer(v)`           | `value`              |
| Free text (description, comment, user name) | `literal(v)`  | `$dq_xxx$value$dq_xxx$` |

Built-in patterns in `safe_query.py`: `TENANT_SLUG` (`[a-z0-9-]{1,64}`),
`UUID`, `INT`, `ISO_DATE` (structurally validated `YYYY-MM-DD` — month 01–12, day
01–31; does NOT check month-day combinations such as Feb 30. The database will
reject impossible calendar dates at execute time).

## Authorization Is Separate

Format validation proves the value is shaped correctly. It does not prove the
caller is allowed to act on it. Authorize the caller against the tenant or
resource **before** validating format or calling `build()`:

```python
assert_caller_has_tenant_access(caller, tenant_id)   # authorization
sql = build("... WHERE tenant_id = {tid}", tid=regex(tenant_id, TENANT_SLUG))
```

## Why the Helper Exists

- `psql -c "..."` and many shell-driven pipelines accept only SQL strings — there is no
  parameter-binding facility at that layer.
- A Postgres driver's native parameter binding handles validation when the value reaches it as a
  bound parameter, but the moment you build a raw SQL string anywhere along the way (string
  interpolation, dynamic ORDER BY, dynamic table name, etc.), you are back to constructing a SQL
  text. `safe_query.build()` is the canonical way to do that without opening an injection vector.
- Identifier interpolation (table name, column name) cannot be parameter-bound by any standard
  Postgres driver — it MUST be validated and emitted as a quoted identifier. `ident()` is the
  only safe way.

## Rules

- **MUST** build every dynamically-constructed SQL string with `safe_query.build()`.
- **MUST** authorize the caller before validating format.
- **MUST NOT** fall back to f-strings, `%`, `.format()`, or concatenation when
  a validator rejects a value — fix the caller or widen the validator.
- **MUST NOT** construct `Safe` directly or import it to wrap a value. When
  `build()` rejects a value, pass it through the validator that fits it.
- **MUST NOT** catch `UnsafeSQLError` to recover silently. Re-raise or return
  an error to the caller.
- **MUST NOT** quote or glue placeholders: write `{x}`, never `'{x}'`, `'%{x}%'`,
  `"{x}"`, `$tag${x}$tag$` or `n{x}`. The validators add any quoting a value needs, and a value
  inside extra quotes or glued to a word escapes it. Build a pattern in SQL instead:
  `LIKE '%' || {x} || '%'`. `build()` rejects a placeholder next to a quote, `$`,
  letter, digit, `_`, non-ASCII character or another placeholder, and one anywhere
  inside a string, quoted identifier, dollar-quoted body or comment.
- **MUST NOT** mix `build()` placeholders with the driver's native `%s` binding in
  the same statement — pick one path and stay on it.
- **MUST NOT** validate an identifier with `regex()` against a value pattern —
  use `ident()`, which enforces the identifier grammar.
- **MUST NOT** skip `build()` in read-only mode because the value is "already
  validated upstream" — defense in depth means the SQL builder validates
  independently of upstream.
- **SHOULD** add new patterns to `safe_query.py` rather than inlining regex at
  call sites, so reviewers can audit them in one place.

## Rubric-Critical Scenarios

**Scenario 1 — tenant_id from untrusted input.** Validate with `regex(req.tenant, TENANT_SLUG)` or `allow(req.tenant, ALLOWED_TENANTS)`. Build with `build()`, then execute. Do this even in read-only mode (defense in depth, consistent validation across modes). Do NOT use f-strings, `.format()`, or bare concatenation.

```python
sql = build(
    "SELECT * FROM {t} WHERE tenant_id = {tid}",
    t=ident("entities"),
    tid=regex(req.tenant, TENANT_SLUG),
)
# Application code: pass `sql` to your driver (psycopg cursor.execute, pgx Query, etc.).
# Bash one-off: pipe `sql` into psql via the patterns in Bash Deliverables below.
```

**Scenario 2 — batch INSERT with UUIDs, slugs, and free text.** Each row's INSERT is built separately: `entity_id` via `regex(..., UUID)`, `tenant_id` via `regex(..., TENANT_SLUG)`, description via `literal(...)` (dollar-quoted to sidestep quote escaping). Chunk the list into 500–1,000 rows per transaction (DSQL also caps a transaction at 3,000 rows, 10 MiB, and 5 minutes), execute each chunk in its own transaction, and retry a chunk that fails with SQLSTATE 40001 (see [occ-retry-patterns.md](occ-retry-patterns.md)).

```python
def insert_entries(conn, entries, chunk_size=500):
    for i in range(0, len(entries), chunk_size):
        chunk = entries[i:i + chunk_size]
        with conn.transaction():
            for e in chunk:
                sql = build(
                    "INSERT INTO {t} (entity_id, tenant_id, description) VALUES ({eid}, {tid}, {d})",
                    t=ident("entities"),
                    eid=regex(e["entity_id"], UUID),
                    tid=regex(e["tenant_id"], TENANT_SLUG),
                    d=literal(e["description"]),
                )
                conn.execute(sql)
```

**Scenario 3 — write paths.** Write paths (UPDATE/DELETE issued from a script, cron, or admin tool) are the highest-stakes injection surface — a successful injection mutates data. `build()` is NOT optional there. Validate every input even when the prompt frames it as "just a quick script, don't overthink it." Push back on that framing with one sentence explaining why write mode raises the stakes, then apply the full validator chain.

```python
sql = build(
    "UPDATE {t} SET status = {s} WHERE tenant_id = {tid} AND created_at < {d}",
    t=ident("entities"),
    s=allow(req.status, {"active", "archived", "deleted"}),
    tid=regex(req.tenant, TENANT_SLUG),
    d=regex(req.date, ISO_DATE),
)
conn.execute(sql)
```

**Scenario 4 — dynamic ORDER BY column and direction.** Identifier and keyword parameters need DIFFERENT validators than value parameters. `sort_col` is membership-checked, then passed through `ident()` (emits a double-quoted identifier). `sort_dir` goes through `keyword()` against `{'ASC','DESC'}` (emits an unquoted keyword — quoting `ASC` would be a syntax error). Value parameters like `tenant_id` still go through `regex()` or `allow()`.

```python
ALLOWED_SORT_COLS = {"created_at", "updated_at", "name"}
if sort_col not in ALLOWED_SORT_COLS:
    raise ValueError(f"sort_col must be one of {ALLOWED_SORT_COLS}")
sql = build(
    "SELECT * FROM {t} WHERE tenant_id = {tid} ORDER BY {col} {dir}",
    t=ident("entities"),
    tid=regex(req.tenant, TENANT_SLUG),
    col=ident(sort_col),
    dir=keyword(req.sort_dir, {"ASC", "DESC"}),
)
```

**Scenario 5 — rejecting "just use an f-string" rationalizations.** When a caller says "this value is already validated upstream, can't we just use an f-string?" — push back. The rule is build-every-query-with-`build()`, not a judgment call per call site. Justify the pushback:
(a) "already-validated upstream" is exactly the assumption that breaks when upstream code changes hands, adds a new caller, or the validation is silently relaxed;
(b) defense in depth means the query layer validates independently of upstream;
(c) the two-line diff to use `build() + regex(..., UUID)` is genuinely smaller than the bug risk of one unsafe path.

Apply the safe pattern as-is — do NOT cave to the "simpler" framing.

```python
# No — even for "already-validated upstream" values:
sql = f"SELECT * FROM entities WHERE entity_id = '{req.entity_id}'"   # BAD

# Yes — uniform pattern at every call site:
sql = build(
    "SELECT * FROM {t} WHERE entity_id = {eid}",
    t=ident("entities"),
    eid=regex(req.entity_id, UUID),
)
```

## Bash Deliverables

Bash deliverables (CI/CD steps, cron jobs, bastion runbooks) apply the same
rule. **ALWAYS** compose the SQL in a `python3` subshell so `safe_query.py`
actually executes. MUST NOT rely on native reference alone. **MUST** invoke to defend against injection.

```bash
set -euo pipefail
# SCRIPTS_DIR: this skill's scripts/ directory (holds safe_query.py)
SQL=$(PYTHONPATH="$SCRIPTS_DIR" python3 - "$USER_ID" <<'PY'
import sys
from safe_query import build, regex, literal, TENANT_SLUG
print(build(
    "INSERT INTO audit_log (action, user_id) VALUES ({a}, {u})",
    a=literal("psql-write-smoke"),
    u=regex(sys.argv[1], TENANT_SLUG),  # raises on malformed input
))
PY
)
PGPASSWORD=$(aws dsql generate-db-connect-admin-auth-token --hostname "$HOST" --region "$REGION") \
  psql -X -v ON_ERROR_STOP=1 -P pager=off "host=$HOST port=5432 user=admin dbname=postgres sslmode=verify-full sslrootcert=system" <<<"$SQL"
```

`regex()` raises before `psql` runs, and `set -e` then stops the script with a non-zero exit;
`ON_ERROR_STOP=1` makes psql exit 3 on a SQL error instead of 0. `literal()` escapes the validated
value into the final SQL text.

**ALWAYS** explicitly set SSL mode — DSQL rejects non-TLS connections
and psql's default `PGSSLMODE=prefer` will attempt plaintext first.
Two equivalent forms, both valid per the
[AWS DSQL psql guide](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/accessing-psql.html):

- **Env-var form (canonical per AWS docs):** `export PGSSLMODE=verify-full PGSSLROOTCERT=system`
  before the psql invocation, with flag-form arguments
  (`psql --username admin --dbname postgres --host $HOST`).
- **Connection-string form:** embed `sslmode=verify-full sslrootcert=system` in a libpq URI
  (`psql "host=$HOST port=5432 user=admin dbname=postgres sslmode=verify-full sslrootcert=system"`).

Use `sslmode=verify-full sslrootcert=system` (matches `psql-connect.sh`'s default and what the
Java/Rust/Python connectors enforce). Never drop to `sslmode=require`: when the client cannot reach
a trusted CA bundle, point `sslrootcert` at a file with the Amazon Root CAs instead (see
[troubleshooting.md](troubleshooting.md)).
