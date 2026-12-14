---
name: migrating-to-amazon-redshift
description: "Guides an end-to-end data-warehouse migration to Amazon Redshift — discovery, schema/SQL/stored-procedure/macro/script conversion, data migration, validation, performance comparison, and reporting. Source-routed via references/<source>/; Teradata (Vantage) is the supported source; additional sources are added as their own references/<source>/ sets. Text-only knowledge (no executable code) — the AI generates all execution at runtime. Applies when a user wants to migrate Teradata to Amazon Redshift, convert Teradata DDL/SQL/stored procedures/macros/BTEQ to Redshift/RSQL, or assess Teradata-to-Redshift migration complexity. Applies only when the migration target is Amazon Redshift — a migration to any other target warehouse is out of scope regardless of source. Does not cover general Redshift administration, performance tuning, or troubleshooting of existing Redshift clusters (no migration involved), or sources not listed under references/."
version: 2
---

# Migrating to Amazon Redshift

## What this skill is

This skill is **AI guidance, not an execution framework**. It is **entirely Markdown
knowledge** (rules, mappings, patterns, best practices) — **no executable code**. All
execution — conversion, the discovery/migration/validation runners, dependencies, and
infrastructure — **you (the AI) generate at runtime** from this knowledge, tailored to the
customer's environment.

Principle: **knowledge over shipped code → less drift, nothing for the customer to run or
depend on, reliable first-time results.** Do not look for a pyproject, a tools package, an
orchestrator engine, or shipped scripts — there are none by design; you generate execution.

> **Runtime:** this skill works **with or without the AWS MCP server** — step guidance uses AWS
> CLI syntax. Running it **with the AWS MCP server is recommended** for sandboxed execution and
> audit logging; without it, the AI runs the generated scripts on the host shell (assumes Bash,
> Python 3, and AWS CLI + credentials). Do not assume MCP-only tools are available.

## Guardrail — where this skill's own files live (MCP vs local install)

This skill can be loaded two ways, and they resolve the skill's own bundled
files from different places. Determine how the skill was loaded before reading
a reference or running a script:

- **Loaded through the AWS MCP `retrieve_skill` tool:** The skill is not
  installed on the local filesystem. You MUST fetch each reference or script
  via `retrieve_skill` with the `file` parameter (e.g.
  `file="references/teradata/discovery-queries.md"`), and run the script from
  the returned content. Do NOT `file_read` these paths locally — they do not
  exist on disk.
- **Installed locally** (e.g. `.kiro/skills/migrating-to-amazon-redshift/` or
  `~/.claude/skills/migrating-to-amazon-redshift/`): Read and run files from
  the local skill directory using relative paths.

This distinction applies only to the skill's own packaged files. User data and
session artifacts are always read from and written to the user's working
directory. Never fetch or write customer data through `retrieve_skill`.

## Source routing

This skill migrates a supported **source data warehouse to Amazon Redshift**. First identify the
**source system**, then load that source's knowledge under `references/<source>/`:

- **Teradata (Vantage)** → `references/teradata/` — supported (all references below).
- *Other sources (e.g. Snowflake, Oracle) — unsupported; each is added as its own `references/<source>/` set when ready.*

The **workflow is source-agnostic** (discovery → convert → migrate → validate → performance →
report); only the **conversion knowledge** is source-specific. Everything below is the Teradata set.

## When to use

- Migrating a Teradata system (Vantage) to Amazon Redshift.
- Converting Teradata DDL, SQL, stored procedures, macros, or BTEQ to Redshift/RSQL.
- Assessing Teradata→Redshift migration complexity/effort.

## Operating principles

- **Discovery is strictly read-only (SELECT-only) on the source.** Never change production
  state: no DDL/DML, and never enable logging (`BEGIN/REPLACE QUERY LOGGING`). If DBQL is
  empty, mark it `unavailable` and fall back to always-on `DBC.AMPUsageV` — see
  `references/teradata/discovery-queries.md`.
- **Skill provides knowledge; you generate execution.** Read the `references/` to reason and
  convert — apply the rules in `references/teradata/conversion-rules.md` directly for conversion, and
  generate the discovery/migration/validation runners (and the read-only discovery collector
  from `references/teradata/discovery-queries.md`) tailored to the environment.
- **Generate, don't assume a framework.** Assume the environment has Bash, Python 3, and AWS
  CLI + credentials. Any Python lib a generated script needs (`teradatasql`, `boto3`, …) is
  `pip install`-ed on demand by that script / its run-instructions — pin exact versions.
  Teradata **TTU** (BTEQ/TPT) is **Linux/Windows-only — not macOS**; prefer **WRITE_NOS** +
  **`teradatasql`** (cross-platform, no client) for discovery/extract unless a TTU/Linux host exists.
- **Credentials:** use a **read-only** Teradata user; prefer IAM roles over IAM users. For
  **production**, reference credentials from **AWS Secrets Manager or Systems Manager
  Parameter Store**. For **local development only**, a git-ignored `.env` file or profile may
  be used — never commit it. Never hard-code or echo secrets. In a portable
  bundle, reference a **co-located credentials file** and ship a `credentials.env.example` template — the
  real file is git-ignored.
- **Persist state in files.** All generated output goes under a git-ignored `output/` in the
  user's working dir; keep `output/state.md` current so work is resumable.

## Workflow (phases)

Run in order; each phase's `result/` feeds the next (see `references/teradata/orchestration.md`).

1. **Discovery** — inventory the source. → `references/teradata/discovery-queries.md` (read-only collection SQL + BTEQ driver template the AI generates) → `output/discovery/result/inventory.json`
2. **Conversion** — schema + code. Apply the conversion rules directly, flag the
   manual-rewrite long tail, and fix Redshift errors from the references. →
   `references/teradata/conversion-rules.md`, `references/teradata/data-type-mapping.md`,
   `references/teradata/architecture-mapping.md`, `references/teradata/stored-procedure-migration.md`,
   `references/teradata/bteq-to-rsql.md`, `references/teradata/common-errors.md`,
   `references/teradata/temporal-tables.md`
3. **Data migration** — extract → S3 → COPY, restartable. → `references/teradata/data-migration-patterns.md`
4. **Validation** — counts/aggregates/sampling. → `references/teradata/validation-patterns.md`
5. **Performance** — baseline vs Redshift; size the target, deciding provisioned vs Serverless first. → `references/teradata/performance.md`, `references/teradata/sizing.md`
6. **Reporting** — aggregate all phases. → `references/teradata/reporting.md`

## Conversion (how the AI applies it)

There is no converter to run — convert by **applying the rules in
`references/teradata/conversion-rules.md` directly** (with the type / architecture / stored-procedure /
BTEQ references): apply the deterministic rules to the well-understood bulk, **flag the
manual-rewrite constructs** with their suggested rewrites, assign a **confidence** per object,
and fix any Redshift errors using `references/teradata/common-errors.md`. The reference docs are the
single source of truth; `conversion-rules.md` includes golden input→output examples to match.

A confidence score is an estimate, not a test. Once the target DDL is deployed, run `EXPLAIN` on
Redshift for every converted SELECT and view, and `CALL` each converted procedure with test inputs
(`CREATE OR REPLACE PROCEDURE` only parses the body: a missing table fails at `CALL`), fix what is mechanical by error class, retry a bounded number of times, and flag the
rest. A `relation`/`column … does not exist` error is a **schema gap** — missing DDL, not a
conversion defect: route it to the DDL backlog and keep it out of the conversion rate. `EXPLAIN` proves a statement plans, not that it returns the same rows; that
is validation's job. Full loop in `references/teradata/conversion-rules.md`.

### Rules that must hold even before a reference is opened

These are the conversions the base model gets wrong on its own. Apply them from here; the
references carry the reasoning and the full lists.

- **Keyword identifiers (measured on both engines).** Always write `AS` before a column alias:
  Redshift rejects bare keyword aliases that Teradata accepts (`x offset`, `x pivot`, `x action`).
  Double-quote `delta`, `system`, `tag`, `raw`, `parallel`, `credentials`, `encryption`,
  `permissions`, `queryid`, `maxerror` and `unload` in every position, even after `AS` (62 such
  words in all): `… AS delta` → `… AS "delta"`. Also quote
  keyword column names such as `offset` and `partition`. **Silent:** an unquoted, unqualified
  column named `sysdate`, `localtime`, `localtimestamp`, `session_user`, `current_user_id`,
  `current_namespace`, `current_aws_account`, `true` or `false` returns the Redshift function or constant instead of the column, with no error. Quote or
  qualify it. Words Teradata reserves (`user`, `year`, `value`, …) are already quoted in valid
  source, so keep the quotes. Full lists are in `conversion-rules.md`.
- **Date arithmetic:** `ADD_MONTHS(d, n)` → `DATEADD(month, n, d)`; `d + INTERVAL 'n' DAY` →
  `DATEADD(day, n, d)`. Do **not** keep `ADD_MONTHS` because Redshift also has one: Redshift's
  version moves a month-end date to month-end (`2023-02-28` + 1 → `2023-03-31`), while Teradata
  keeps the day (`2023-03-28`), so it breaks month-over-month joins. Evidence in
  `conversion-rules.md`.
- **Bare `NUMBER` (no precision/scale) always gets an explicit `DECIMAL(p,s)`.** Never default it to
  `DECIMAL(38,0)`, and never write a bare `NUMERIC` or `DECIMAL` either: Redshift reads those as
  `NUMERIC(18,0)`, which truncates fractions the same way. Probe discovery stats for the real scale:
  integer-only observed → `DECIMAL(38,0)`; fractional observed → `DECIMAL(38,18)` or `DOUBLE
  PRECISION`; stats unavailable → `DECIMAL(38,18)` provisionally. **Flag every bare `NUMBER`
  column** in `manual_review.json`, whichever branch applies: stats show today's rows, and a later
  load's fractions truncate in `DECIMAL(38,0)` with no error.
- **`SET TABLE` and `UNIQUE PRIMARY INDEX` always flag**, even when the DDL converts cleanly and even
  when the table also has a unique index — Redshift enforces neither uniqueness nor duplicate
  rejection, so the guarantee is lost on every future load regardless of today's source data.
  `MULTISET` is a genuine no-op: do not flag it.
- **One open cursor per session.** A macro returning N result sets becomes **N stored procedures**,
  each returning one refcursor; the caller changes from `EXEC` to `CALL` + `FETCH`. Flag it.
- **Teradata handlers need Redshift's `NONATOMIC` mode to keep their meaning.** In a default
  (atomic) procedure Redshift re-throws an error after the `EXCEPTION` block runs, so a handler
  never recovers. `DECLARE CONTINUE HANDLER FOR SQLEXCEPTION` → `NONATOMIC` + `EXCEPTION
  CONTINUE_HANDLER WHEN OTHERS` (a plain `WHEN OTHERS` block exits its block and skips every
  statement after the first error). A handler for one `SQLSTATE` → `WHEN OTHERS` + `IF <state or
  message matches> … ELSE RAISE;` so other errors still propagate. Keep `CONTINUE` (→
  `CONTINUE_HANDLER`) apart from `EXIT` (→ plain `WHEN OTHERS`), and match `SQLERRM` as well: an
  error over table rows reaches the handler as `XX000`, not `22012`. `CONTINUE HANDLER FOR NOT FOUND` (the
  cursor-fetch idiom) becomes `FOR rec IN <cursor> LOOP`, with no handler. `NONATOMIC` commits
  each statement, so flag every procedure it applies to.
- **`ORDER BY` on a nullable column needs an explicit NULL placement.** The engines put NULLs at
  opposite ends: Teradata sorts them first on `ASC` and last on `DESC`, Redshift last on `ASC` and
  first on `DESC` (verified on both). Write `NULLS FIRST` on each nullable `ASC` key and `NULLS LAST`
  on each nullable `DESC` key, window `ORDER BY`s included, or a `TOP`/`LIMIT`/`ROW_NUMBER()` cutoff
  silently returns different rows. A `NOT NULL` key needs no clause.
- **A bare `RANK(col)` ranks descending.** Teradata's shorthand (no `OVER`) gives the highest value
  rank 1 and ranks the NULL row last, so it becomes `RANK() OVER (ORDER BY col DESC NULLS LAST)`
  (verified on both engines). Only an explicit `RANK(col ASC)` is ascending (`ASC NULLS FIRST` on a
  nullable column). Do not apply `ORDER BY`'s default `ASC` to the bare form.
- **`TOP n PERCENT` / `TOP n WITH TIES` are not `LIMIT n`** — `TOP n PERCENT` needs a count-based
  rewrite: a CTE that computes `ROW_NUMBER() OVER (…) AS rn` and `COUNT(*) OVER () AS total`, then
  `WHERE rn <= CEIL(n / 100.0 * total)` on the outer query (a window function written inline in
  `WHERE` fails: `window functions not allowed in WHERE clause`, verified live). Carry the source
  `ORDER BY` (and its `NULLS FIRST`/`NULLS LAST`) into the `ROW_NUMBER()` window, or use
  `ROW_NUMBER() OVER ()` when the source has none, since `OVER (ORDER BY )` is a syntax error and
  inventing an order fakes determinism. Add an `ORDER BY rn` on the outer `SELECT`, because the
  window decides which rows survive and not the order they come back in, and an **explicit source
  column list**: `SELECT *` off the CTE
  leaks `rn`/`total` and breaks anything reading by position. TD rounds **up**; `PERCENT_RANK`/`NTILE`
  drift from its row count. `TOP n WITH TIES` → `FROM <rel> x QUALIFY RANK() OVER (ORDER BY …) <= n`
  followed by the same `ORDER BY` on the outer statement (`QUALIFY` filters, it does not order) —
  carry the alias; without it Redshift rejects the statement (`syntax error at or near "RANK"`,
  verified live). Only the bare `TOP n` maps to `LIMIT`.
- **`QUALIFY` stays as-is, `GROUP BY` included — unless its window uses a non-grouped column.**
  Both engines apply `QUALIFY` after grouping, so a window over grouping columns or aggregates
  converts unchanged; do not reshape it into a dedupe CTE. A stored view or macro whose `QUALIFY`
  window uses a column outside the `GROUP BY` (e.g. `PARTITION BY account_key` in a query grouped
  by account type) is **broken on the source**: Teradata stores it but fails every execution with
  3504 (verified). Say so, flag it in `manual_review.json` as a source defect, rewrite it as
  dedupe-then-aggregate (the `QUALIFY` inside a derived table, `GROUP BY` outside), and have the
  owner confirm the intent.

## Execution modes (connectivity)

- **Connected** — your host can reach Teradata/Redshift → run the generated scripts in place.
- **Disconnected** — it can't → generate a self-contained bundle under `output/<phase>/`
  (script + co-located credentials template + relative `result/` + `run-instructions.md`); the
  operator runs it on a reachable host and copies `result/` back. The copied-back `result/` is
  the durable state — read it (+ `state.md`) and continue.

## Project-workspace layout (per migration run)

```
<project-workspace>/
  migration-config.yaml          # operator-authored: endpoints, scope, strategy
  .gitignore                     # ignores output/
  output/                        # everything generated (git-ignored)
    state.md                     # progress cursor
    discovery/   …  result/inventory.json
    conversion/  …  result/{ddl,sql,procedures,rsql}/  manual_review.json
    data_migration/ … result/{extract,load,templates}/  migration_manifest.json
    validation/  …  result/validation_report.json
    performance/ …  result/{perf_baseline,perf_compare,sizing_recommendation}.json
    reporting/      result/migration_report.md
```

## Security considerations

- **No shipped code or dependencies.** This skill is text-only — the customer runs nothing from
  it. Any runner the AI generates MUST pin exact dependency versions, validate/sanitize inputs
  (file paths, SQL, shell args), and never print or log credentials, secrets, or PII.
- **Least privilege + ephemeral credentials.** Use a **read-only** Teradata user for discovery. On AWS
  prefer **IAM roles over IAM users** and **IAM auth over username/password**. Keep secrets in
  **AWS Secrets Manager / Parameter Store** — never hard-code, echo, or commit them (credentials files
  are git-ignored; ship only `*.example` templates).
- **Data in transit / at rest.** Use TLS to both engines; stage extracts in an **encrypted S3
  bucket** (SSE) with a least-privilege bucket policy that **denies non-TLS requests**
  (`"aws:SecureTransport": "false"` → `Deny`); load via `COPY … IAM_ROLE` (not access keys).
  Enable encryption on the target Redshift cluster. **Every `UNLOAD` export prefix gets the same
  bucket rules as staging** — it moves the same rows out of the warehouse; the full list (and the
  KMS grants SSE-KMS needs) is in `references/teradata/data-migration-patterns.md` §3. When you write
  an `UNLOAD`, deliver the export bucket's policy with it, not only the role policy, even if the
  request asks only for the role: a `Deny` on `"aws:SecureTransport": "false"` for the export prefix
  and default SSE-KMS encryption.
- **Blast radius.** Discovery is **read-only** by design. Migration writes to the target —
  validate against a **throwaway / non-production Redshift** first, and never point a generated
  write-path at production without explicit operator confirmation.
- **No secret leakage in artifacts.** Generated `output/…` (manifests, reports, `state.md`) MUST
  NOT embed credentials or endpoints beyond what the operator supplies in `migration-config.yaml`.
- **COPY `IAM_ROLE` hardening.** Grant object actions on the staging prefix only (the export
  prefix for an `UNLOAD` role). Grant `s3:ListBucket` on the bucket ARN with an `s3:prefix`
  condition, because `ListBucket` on a prefix ARN grants nothing. Never grant bucket-wide `s3:*`.
  Policy shape: `references/teradata/data-migration-patterns.md` §3. Include condition keys in its
  trust policy (`aws:SourceAccount` / `aws:SourceArn`, or `sts:ExternalId` for cross-account) to
  prevent confused-deputy assumption — per Redshift IAM-role authorization best practices.
- **Logging & monitoring.** Enable CloudTrail (S3 data events on the staging and export
  prefixes + Redshift management events), Redshift audit logging (connection/user-activity logs to
  S3 or CloudWatch), and CloudWatch alarms on COPY failures or unusual staging-bucket access during
  the migration. Audit logs carry user names and query text, so encrypt their destination: a
  CloudWatch Logs log group with a KMS key associated (its key policy must allow the
  `logs.<region>.amazonaws.com` principal), or an S3 audit-log bucket with default encryption.
  Before setting that bucket's encryption, check the Redshift *Database audit logging* page for
  the S3 encryption types and Object Lock settings audit logging accepts. They can differ from the
  SSE-KMS preference for staging buckets, so check rather than copy the staging configuration.

The AWS MCP server (recommended runtime) additionally provides sandboxed execution and audit
logging for the generated scripts.

## References (specialized knowledge)

| File | Topic |
|------|-------|
| `references/teradata/orchestration.md` | phase workflow + state model |
| `references/teradata/conversion-rules.md` | the 77 conversion rules (source of truth) |
| `references/teradata/data-type-mapping.md` | TD→RS type mapping |
| `references/teradata/architecture-mapping.md` | PI→DISTKEY, PPI→SORTKEY, Join Index→MV |
| `references/teradata/stored-procedure-migration.md` | SP → PL/pgSQL |
| `references/teradata/bteq-to-rsql.md` | BTEQ → RSQL |
| `references/teradata/common-errors.md` | common Redshift errors + fixes |
| `references/teradata/discovery-queries.md` | DBC system-view inventory queries |
| `references/teradata/temporal-tables.md` | VALIDTIME/TRANSACTIONTIME → SCD Type 2 (manual rewrite) |
| `references/teradata/data-migration-patterns.md` | COPY/TPT/micro-batch/checkpoint |
| `references/teradata/validation-patterns.md` | row-count/aggregate/sample compare |
| `references/teradata/performance.md` | representative-query extraction + compare |
| `references/teradata/sizing.md` | Provisioned or Serverless, then RG node type + count (or Serverless RPUs) from the source profile |
| `references/teradata/reporting.md` | migration status-report generation |
