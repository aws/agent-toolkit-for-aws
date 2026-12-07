# BTEQ → RSQL Conversion Guide

## Command mapping

| BTEQ | RSQL / Redshift | Notes |
|------|-----------------|-------|
| .LOGON host/user,pass | DSN via odbc.ini | Use IAM temp credentials |
| .LOGOFF / .QUIT | \q | Disconnect / exit |
| .QUIT N | \exit N | Exit with return code |
| .RUN FILE=path | \i path | Include/run file |
| .IMPORT VARTEXT 'delim' FILE=path | COPY table FROM 's3://…' IAM_ROLE 'arn' DELIMITER 'delim' | Load via S3 |
| .EXPORT [REPORT] FILE=path | `\export report file='path'` … `\export reset` for a client-side report file; `UNLOAD ('SELECT …') TO 's3://…'` for bulk data | RSQL's `\export` writes the next `SELECT`'s rows to a file on the client host (RSQL docs). Use it where the BTEQ script produced a report file that something downstream reads; use `UNLOAD` for data volumes |
| .IF ERRORCODE <> 0 THEN .GOTO label | \if :'ERRORCODE' <> '00000' / \goto label / \endif | Error handling. RSQL's `ERRORCODE` is the 5-character SQLSTATE (`'00000'` = success), so compare it as a quoted string; `:ERROR` is only a true/false flag and must not be compared with `0`. If the label only exits, `\exit N` inside the `\if` is equivalent |
| .IF ACTIVITYCOUNT = 0 THEN .GOTO label | \if :ACTIVITYCOUNT = 0 / \goto label / \endif | Row-count check |
| .IF ERRORLEVEL > 0 THEN … | `\if :'ERRORCODE' <> '00000' AND :'ERRORCODE' <> '<each severity-0 sqlstate>'` / … / `\endif` (see *Error severity* below) | The RSQL docs describe `ERRORLEVEL` only as a setting (`\rset errorlevel`), not as a value a script can test, so test the statement's SQLSTATE instead — and exclude every state the script made non-fatal. BTEQ's `ERRORLEVEL` is the severity it assigned to the last error, and `.SET ERRORLEVEL … SEVERITY 0` sets that to 0 for the listed code, so `.IF ERRORLEVEL > 0` does not branch on it; nothing in the RSQL docs says severity 0 clears `ERRORCODE`, and the explicit exclusion is correct either way. **Never comment it out**: the branch is the script's error exit, and dropping it lets the job run on past a failure and return success |
| .IF ERRORLEVEL > n THEN … with **n > 0** | No mechanical port — **flag it** | This is a severity *threshold*: BTEQ branches only when the last error's severity exceeds `n`, and tolerates the milder ones. RSQL exposes no severity to test, so the `ERRORCODE` port above would branch on every error it does not exclude and turn a tolerated error into the error exit. List the SQLSTATEs whose BTEQ severity exceeds `n` (from the script's `.SET ERRORLEVEL` lines and BTEQ's defaults) and test those explicitly. If the branch only exits, `\rset maxerror n` is the closer match, but only with every relevant state's severity set by `\rset errorlevel`: the RSQL docs do not list its default severities. Have the owner confirm the list |
| .SET ERRORLEVEL code SEVERITY n | `\rset errorlevel <sqlstate> severity n` | RSQL takes a **SQLSTATE**, not a Teradata error number — map the code first (e.g. TD 3807 *object does not exist* → `42P01`, verified as the SQLSTATE Redshift raises for a missing table). `severity 0` makes that error non-fatal, the usual reason a BTEQ script sets it |
| .SET MAXERROR n | `\rset maxerror n` | RSQL exits as soon as an error's severity exceeds `n`, as BTEQ does |
| .GOTO label / .LABEL name | \goto label / \label name | RSQL jumps forward only: the `\label` must come after the `\goto`. A backward jump (a loop) has no equivalent; restructure it and flag |
| .SET WIDTH n | `\rset width n` | Sets the wrapped output's target width (RSQL docs). For a report export, pair it with `\rset rformat on` and `\export report file='…'` |
| DATABASE dbname; | SET search_path TO schema; | Schema context |
| BT; / ET; | BEGIN; / COMMIT; | Transaction control |
| LOGON … (bare, no dot) | -- commented out | Remove bare LOGON |

## Key patterns

### Error handling

```
-- BTEQ
.IF ERRORCODE <> 0 THEN .GOTO ERROR_HANDLER
...
.QUIT 0
.LABEL ERROR_HANDLER
.QUIT 12

-- RSQL: \goto / \label map directly (forward jumps only)
\if :'ERRORCODE' <> '00000'
  \goto ERROR_HANDLER
\endif
...
\exit 0
\label ERROR_HANDLER
\echo 'Error — exiting with 12'
\exit 12
```

End the success path (`\exit 0`, as BTEQ's `.QUIT 0`) before the label, or execution runs on
into the handler. The test follows the RSQL meta-commands page's own example, `\if :'ERRORCODE' = '00000'`;
`\remark :LAST_ERROR_MESSAGE` prints the error text.

### Error severity (`.SET ERRORLEVEL` / `.IF ERRORLEVEL` / `.SET MAXERROR`)

```
-- BTEQ: a missing table on the DELETE is expected on first run, so it must not fail the job
.SET ERRORLEVEL 3807 SEVERITY 0
DELETE FROM stg.daily_load ALL;
.IF ERRORLEVEL > 0 THEN .GOTO ERR

-- RSQL: map the Teradata code to its SQLSTATE, keep the error exit, and exclude the
-- non-fatal state from the test (BTEQ skipped the branch for it)
\rset errorlevel 42P01 severity 0
DELETE FROM stg.daily_load;
\if :'ERRORCODE' <> '00000' AND :'ERRORCODE' <> '42P01'
  \goto ERR
\endif
```

**The RSQL side was run** on RSQL 1.1.2 against Redshift Serverless (through the wrapper in *Shell
wrapper pattern*), with the block above:

- `\rset errorlevel 42P01 severity 0` is accepted. After the tolerated error `ERRORCODE` is still
  `'42P01'`, so the exclusion in the `\if` is required, not optional; with it the script continues.
- A different error later (`22012`, division by zero) fails the same test and takes `\goto ERR`.
- A script whose only error is the tolerated one exits 0 even with no `\exit`; an untolerated
  error with no `\if` after it still lets the script run on, and rsql exits 8.

Two things remain to confirm. First, the SQLSTATE mapping is per error, not mechanical: check each
`.SET ERRORLEVEL` code. Second, the BTEQ side comes from BTEQ's documented `ERRORLEVEL`/`ERRORCODE`
semantics; BTEQ does not run on macOS (see *Validation caveat* below), so it was not run. Run each
converted script once against a missing table and check that it continues and that its exit code is
still non-zero on a real failure; where you cannot, record that in the report.
`.IF ERRORCODE` is different: `ERRORCODE` is the error number whatever its severity, so
`.IF ERRORCODE <> 0` still branches after a tolerated error, and its `\if :'ERRORCODE' <> '00000'`
port needs no exclusion.

### Data loading

```
-- BTEQ
.IMPORT VARTEXT '|' FILE=data.txt
USING (col1 VARCHAR(50), col2 INTEGER)
INSERT INTO schema.table VALUES (:col1, :col2);

-- Redshift
COPY schema.table FROM 's3://bucket/data.txt'
IAM_ROLE 'arn:aws:iam::acct:role/role' DELIMITER '|';
-- least privilege, the documented COPY minimum: s3:GetObject on <bucket>/<prefix>/* and
-- s3:ListBucket on the bucket ARN with an s3:prefix condition (ListBucket is bucket-level, so a
-- prefix ARN grants nothing; no s3:*) — plus kms:Decrypt on the CMK if the prefix is SSE-KMS
-- encrypted (it should be), and add aws:SourceAccount/aws:SourceArn (or sts:ExternalId) condition
-- keys to its trust policy. Policy shape and bucket side: "S3 security" in data-migration-patterns.md.
```

### Data export

```
-- BTEQ
.EXPORT REPORT FILE=output.txt
SELECT * FROM schema.table;

-- Redshift, small report file on the client host (RSQL docs):
\export report file='output.txt'
SELECT * FROM schema.table;
\export reset
-- The file holds warehouse rows in plaintext on the client host: write it to an encrypted,
-- access-restricted location (an encrypted volume, owner-only permissions), and delete it once
-- it has been consumed. Data that has to leave the host goes through UNLOAD below instead.

-- Redshift, bulk data:
UNLOAD ('SELECT * FROM schema.table')
TO 's3://bucket/output/' IAM_ROLE 'arn:aws:iam::acct:role/role';
-- UNLOAD writes, so its documented minimum is LIST + GET + PUT: s3:GetObject + s3:PutObject on
-- <bucket>/<export-prefix>/* and s3:ListBucket on the bucket ARN with an s3:prefix condition. It is
-- a separate role from the read-only COPY one above, scoped to the export prefix only; its PUT makes
-- it broader, so don't reuse it for loads and never grant s3:* on the bucket. Take the minimum from
-- "IAM permissions for COPY, UNLOAD, and CREATE LIBRARY" in the Redshift docs, which lists GET for
-- UNLOAD too. Same aws:SourceAccount/aws:SourceArn (or sts:ExternalId) conditions on the trust policy.
-- On an SSE-KMS prefix add kms:GenerateDataKey AND kms:Decrypt: UNLOAD uploads multipart, and a
-- multipart PUT to a KMS-encrypted object needs both (a plain PUT needs only GenerateDataKey).
-- The export prefix holds warehouse data leaving the cluster, so it needs the same bucket rules as
-- a staging prefix: SSE-KMS at rest, a policy denying non-TLS access, access logging, and a
-- lifecycle expiry. See "S3 security" in data-migration-patterns.md.
```

### Transaction control

```
-- BTEQ
BT;
DELETE FROM staging_table ALL;
INSERT INTO staging_table SELECT * FROM source;
ET;

-- RSQL
BEGIN;
DELETE FROM staging_table;
\if :'ERRORCODE' <> '00000'
  \exit 1          -- leaving the session rolls the open transaction back
\endif
INSERT INTO staging_table SELECT * FROM source;
\if :'ERRORCODE' <> '00000'
  \exit 1
\endif
COMMIT;
\if :'ERRORCODE' <> '00000'
  \exit 1
\endif
```

**Test `ERRORCODE` inside the transaction, after each statement, not only after `COMMIT`.**
Verified on RSQL 1.1.2: when an `INSERT` inside `BEGIN … COMMIT` fails, the `COMMIT` that follows
reports success (**`ERRORCODE` is `'00000'`**), so a check placed only after `COMMIT` misses the
failure and the script exits 0. Checked after the `INSERT`, the same failure took the branch,
rsql exited 1, and a row inserted earlier in that transaction was not committed (0 rows in the
target afterwards). So put a check after every statement in the block, and keep the one after
`COMMIT` for a failure of the commit itself.

## Shell wrapper pattern

RSQL connects through the Amazon Redshift ODBC driver, not libpq, and ignores the `PG*`
environment variables (verified, below). Give it an ODBC DSN with IAM authentication: the driver
fetches temporary credentials itself, and no password exists on the host.

```ini
# ~/.odbc.ini (chmod 0600). It holds no secret, but keep it owner-only.
[rs_etl]
Driver=/opt/amazon/redshiftodbcx64/librsodbc64.so
Host=<workgroup>.<account>.<region>.redshift-serverless.amazonaws.com
Port=5439
Database=mydb
IAM=1
SSLMode=verify-full
```

```bash
#!/bin/bash
# Runs one converted script; rsql's exit code is the job's result.
export ODBCINI=~/.odbc.ini
export ODBCSYSINI=/opt/amazon/redshiftodbcx64/
export AMAZONREDSHIFTODBCINI=/opt/amazon/redshiftodbcx64/amazon.redshiftodbc.ini
script=${1:?usage: run_rsql.sh <converted_script.sql>}

rsql -D rs_etl -f "$script" < /dev/null   # stdin closed: fail rather than wait on a prompt
rc=$?
[ "$rc" -eq 0 ] || { echo "$script failed (rsql exit $rc)" >&2; exit "$rc"; }
```

**Tested** on Amazon Linux 2023 with RSQL 1.1.2 and ODBC driver 2.3.0.0 against Redshift
Serverless (both files above, as written):

- The DSN connects as the host's IAM identity, `IAMR:<role>`, taken from the default AWS
  credential chain (an EC2 instance role in the test). That role had only
  `redshift-serverless:GetCredentials` and `redshift-serverless:GetWorkgroup` on the workgroup ARN,
  which was enough. Grant the `IAMR:<role>` database user what the scripts need, and no more.
- The `PG*` wrapper this section used to show fails before connecting:
  `rsql: error: For DSN-less connection, host is required` (exit 2).
- **Don't pass a temporary password instead.** A password from
  `aws redshift-serverless get-credentials`, given in `RSPASSWORD`, failed with
  `IAM authentication failed` with a DSN and without one. The cause was not found.
- DSN-less mode (`rsql -h … -U … -d …`) looks for an ODBC driver named `Amazon Redshift (x64)`,
  but the 2.3.0.0 installer registers `Amazon Redshift ODBC Driver (x64)`, so it fails with
  `Can't open lib` until that name is added to `odbcinst.ini`. The DSN's `Driver=` path avoids it.
- **Exit codes.** A script's own `\exit N` sets the code. A failed statement with no `\if` after it
  does **not** stop the script: rsql runs the rest and exits 8 at the end. With
  `-v ON_ERROR_STOP=1` it stops at the failed statement and exits 3. Test `$?`, never the log text.
- **Not tested: provisioned clusters** (the test clusters were paused). Take the DSN's IAM options
  for a provisioned cluster from the ODBC driver's IAM configuration docs, and run one script through
  the wrapper before relying on it.

## Data migration utilities

- **Teradata Parallel Transporter (TPT)** — parallel unload from Teradata.
- **AWS SCT extractor agents** — automate extraction, scale horizontally.
- **Teradata Vantage** — unload directly to S3, then COPY into Redshift.
- For large volumes consider AWS Direct Connect or Snowball.

## Rules

- `.LOGON` → an ODBC DSN with `IAM=1` (*Shell wrapper pattern*), never `PG*` variables or a password; `.IMPORT` → COPY from S3; `.EXPORT` → `\export` for a client-side report file, `UNLOAD` to S3 for bulk data.
- `.IF ERRORCODE` after each statement → `\if :'ERRORCODE' <> '00000'` after the same statement, including inside `BEGIN … COMMIT` (a check after `COMMIT` alone misses a failed statement).
- `.GOTO` / `.LABEL` → `\goto` / `\label` (forward jumps only; flag a backward jump).
- `.SET ERRORLEVEL` → `\rset errorlevel <sqlstate> severity n`; `.SET MAXERROR` → `\rset maxerror n`;
  `.IF ERRORLEVEL > 0` → an `\if :'ERRORCODE'` test that excludes the tolerated states; flag
  `.IF ERRORLEVEL > n` for any `n > 0` (a severity threshold RSQL cannot test). Never comment out
  an error branch.
- `DATABASE` → `SET search_path`; `BT`/`ET` → `BEGIN`/`COMMIT`.
- Apply SQL-level conversions to embedded SQL within the script.

## Validation caveat (no TTU host)

BTEQ/TTU is **Linux/Windows only — not macOS**, so on many operator hosts you **cannot execute
the source BTEQ** to capture a Teradata baseline. In that case, validate the converted RSQL **on
the Redshift side**: run it against the target and reconcile results to the migrated base tables
(row counts / aggregates) rather than diffing against Teradata BTEQ output. Record in the report
that no source-side BTEQ baseline was available.
