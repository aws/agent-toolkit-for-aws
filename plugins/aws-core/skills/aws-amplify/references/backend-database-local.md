# Backend Database Access

`local db query|token|connect|dump|lint|inspect|report` against the local stack log in as `amplify_admin`, which bypasses RLS: rows it shows can still be `[]` through the Data API. Writes commit at once; schema changes go in migrations.

SQL shell, one-off queries, dumps and diagnostics: `local db ...` against the local stack, and `db ...` against a deployed backend ([Cloud database](backend-database-cloud.md)). Server code and ORMs connect with `@aws-amplifygen3/db-js` ([Direct Postgres and ORMs](backend-database-orm.md)). Schema changes still go through migrations and `deploy`.

All of these need Docker and the stack running (`local run`). All but `local db token` run the Postgres client inside the running stack's container, so no host `psql` is required and no container starts per command. Several local stacks running at once share one Docker or Finch engine, and a busy engine slows every command: stop the stacks not in use with `local stop` in their project.

**Every `local db` command logs in as `amplify_admin`, the admin role a deployed backend's `db` commands and db-js log in as. It bypasses row level security:** it owns the tables. The `db_url` that `local run` records is `amplify_admin` too, and all of them use the password in `.secrets/db_password`. As on a deployed backend, it can't:

- switch roles (`set role authenticated`): test policies through the Data API ([Testing policies](backend-auth-policies.md#testing-policies));
- read `auth` beyond `auth."user"`'s `id`, `name`, `email`, `"emailVerified"` and `"createdAt"`, which look a user up (anything else is `permission denied`): manage users with `local backend user`;
- see other roles' sessions and statistics in `inspect` and `report`.

A table created outside a migration under another login is refused to it (`permission denied`): recreate it in a migration (`local reset`, with the user's go-ahead). A query here sees every row; the app, going through the Data API as `anon` or `authenticated`, may see none. "The rows are there in `local db query` but the API returns `[]`" is an RLS policy problem, not a data problem.

## Commands

```bash
aws amplifygen3 local db query "select id, owner_id from public.notes limit 5"
aws amplifygen3 local db query --file checks.sql --output json   # rows as JSON; a terminal prints a table
aws amplifygen3 local db token --output text --query data.uri     # the connection URL, for a GUI client
aws amplifygen3 local db connect                   # interactive psql (needs a terminal)
aws amplifygen3 local db dump --output-file /tmp/backup.sql     # outside the repository, so it is never committed
aws amplifygen3 local db lint --level warning
aws amplifygen3 local db inspect table-stats
aws amplifygen3 local db report --output-dir db-report
```

| Command | Flags | Notes |
|---|---|---|
| `local db query [sql]` | `--file <path>`, `--all-results` | The SQL runs in one session (`begin; ...; rollback` rolls back). On a terminal it prints a table of every result. With `--output` or `--query`, or when stdout is not a terminal (an agent's shell), it prints the rows of the one result set as JSON (`BEGIN` or `INSERT 0 1` are not rows; `insert ... returning` gives its rows) and fails with `multiple_result_sets` when there are several: `--all-results` prints one entry per result (`{"result", "columns", "rows", "rowCount"}`, or `{"result", "command"}` for a statement with no rows, plus `rowCount` when its tag has a count). `~/.psqlrc` is not read. Writes commit immediately and bypass RLS; to see what a user sees, call the Data API as that user ([Testing policies](backend-auth-policies.md#testing-policies)). Inline SQL wins over `--file`. JSON is a bare array of rows with every value as a string and NULL as `null` |
| `local db token` | none | On a terminal prints a `psql` command; with `--output` or `--query`, or piped, the connection record: host `localhost`, port, user `amplify_admin`, database `amplify`, the password (from `.secrets/db_password`) and `uri`, the login every `local db` command uses. `--output text --query data.uri` prints the URL alone. A static local password, not an IAM token |
| `local db connect` | — | Interactive only; from a script it fails with `interactive_only`: run the SQL with `local db query`, or give the user `local db token` for their own client |
| `local db dump` | `--data-only`, `--schema <s>` (repeatable), `--table <schema.table>` (repeatable; each must match a table or the dump fails; not with `--schema`), `--exclude <table>` (repeatable) | Dumps the app's schemas: the platform schemas (`amplify`, `auth`) are left out, as on a deployed backend. `--output-file <path>` writes plain SQL; without it, piped output is a JSON envelope (extract `.data.dump`). Rows are written as `COPY`, not `INSERT` |
| `local db lint` | `--schema` (default `public`), `--level error\|warning\|performance\|notice\|info`, `--fail-on <level>` | Uses `plpgsql_check` when installed, otherwise flags tables without a primary key and foreign keys whose columns don't lead an index. Always also runs row level security checks: `rls_disabled_in_public` (an error when `anon`/`authenticated` can reach the table), `policy_exists_rls_disabled` and `security_definer_view` (errors), `permissive_rls_policy`, `function_search_path_mutable` and `no_api_grant` (a table no API role is granted) (warnings), `rls_enabled_no_policy` (a warning when `anon`/`authenticated` can reach the table, else info), `auth_rls_initplan` and `multiple_permissive_policies` (performance). The default `--level warning` hides info and performance findings; `local run`, `local migration apply` and a waited `deploy` print the row level security checks' findings the default level shows (not the others) after a run that applied migrations, as warnings that never fail the command; `deploy` runs that check only with a local backend image this machine already verified (after `local run`) or the psql `AWS_AMPLIFY_PSQL_BIN` names, and otherwise warns and names `db lint --env <env>`. `--fail-on` exits 255 (`lint_failed`) and counts every finding, whatever `--level` shows |
| `local db inspect <name>` | none | `db-stats`, `bloat`, `blocking`, `calls`, `index-stats`, `locks`, `long-running-queries`, `outliers`, `replication-slots`, `role-stats`, `table-stats`, `vacuum-stats`, `traffic-profile`. `calls`/`outliers` need `pg_stat_statements`, which neither the local stack nor a deployed backend has, so they fail |
| `local db report` | `--output-dir <dir>` (default `.`) | Runs every diagnostic and writes one `<name>.csv` each. It skips `calls` and `outliers` with a warning (no backend has `pg_stat_statements`; listed under `skipped`); any other failure writes nothing |

The `local db` commands print a table on a terminal, and JSON with `--output` or `--query` or when stdout is not a terminal.

Keep the password out of chat and commits: it is in `.secrets/db_password`, which must stay gitignored.
