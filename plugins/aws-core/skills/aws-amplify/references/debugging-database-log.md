# Database Log

The database log's lines, field by field, and schema changes made outside migrations. The debugging workflow, sampling and correlation are in [debugging.md](debugging.md).

## Database log

**Holds** lines from every database session: the backend's Data API calls, deployments' migrations, the `db` commands and any client that connects with `db token`. It records errors, statements that ran 1 second or longer, schema changes (DDL) and lock waits. To check a fast write's effect, query the table. On by default at a rate of 100 for every environment of an app with a backend, unless `logs-config edit` changed it (`logs-config get` shows `Database logs  CloudWatch  Enabled`), so it keeps every SQL error whatever the access-log rate. `-d <id>` reads one deployment's migration lines; `--branch-arn` one branch's ([logs.md](logs.md#one-backend-branch)).

```bash
aws amplifygen3 logs get --log-type database -e production --since 30m --filter '{ $.error_severity = "ERROR" }'
# The STATEMENT, DETAIL, HINT and CONTEXT lines of one ERROR share its session_id
aws amplifygen3 logs get --log-type database -e production --since 30m --filter '{ $.session_id = "<session_id>" }'
# Schema changes made outside migrations (db query and the other db commands)
aws amplifygen3 logs get --log-type database -e production --since 7d --filter '{ $.user_name = "amplify_admin" }'
aws amplifygen3 logs get --log-type database -e production --since 1h \
  --filter '{ $.application_name = "<name>" && $.error_severity = "ERROR" }'
```

Filter on a field, not on a bare term: a migration is logged whole, comments included, as a `LOG` line, so a bare term such as an error code or a table name also matches a migration that mentions it.

To read the live schema or check a write's effect, query the database: `aws amplifygen3 db query --env production "<sql>"`. The SQL is positional (or `--file <path>`); there is no `--sql` flag. It logs in as `amplify_admin`, which bypasses RLS, and a write is real, so get the user's go-ahead before one on production ([backend-database-cloud.md](backend-database-cloud.md)).

| Field | Meaning |
|---|---|
| `error_severity` | `ERROR`, `LOG` (a statement, a slow statement, DDL); `STATEMENT`, `DETAIL`, `HINT` and `CONTEXT` lines follow an `ERROR` with the same `session_id` |
| `sql_state_code` | The SQLSTATE (`42703`; `00000` on a non-error line): the backend line's `error_reason` for a Postgres error |
| `event_message` | The error text (`column "total" does not exist`) or the statement |
| `user_name` | `api` for the app's Data API calls, `migration` for a deployment's migrations, `amplify_admin` for the `db` commands and clients that log in with `db token` |
| `application_name` | The client's own `application_name`; `api` and `migration` for those sessions. A script that sets it can be found by it |
| `branch` | The backend branch, by name ([Correlate](debugging.md#correlate-lines-across-logs)) |
| `deployment_id` | The deployment whose migration ran it |
| also | `event_timestamp`, `session_id`, `transaction_id` |

A connection refused because the database is at its connection limit is a `FATAL` line with `sql_state_code` `53300` (`too many connections for database ...`) and the connecting `user_name`; its `application_name` is `[unknown]`. Many of these point at a client that opens connections and doesn't close them.

Match a database line to a backend line by `branch`, time and `sql_state_code`. A schema change made outside migrations (`db query`) is a `LOG` line `statement: alter table ...` with `user_name` `amplify_admin`; `--filter ERROR` hides it ([logs.md](logs.md#reading-access-and-database-lines)).

**Fix a change made outside migrations with a new migration**, never by editing an applied one. The change exists only in the environment where it ran. Either restore what `migrations/` declares, or adopt the change into `migrations/` (and the code), and tell the user which you chose and why. Write the migration so it also runs where the change never happened, such as `preview`: check the catalog before a rename or a drop (a `DO` block on `information_schema.columns`), and use `create or replace function`, `drop policy if exists` before `create policy`, and `create index if not exists`. A `preview` deploy then proves only that path. To test the other, make the same change and run the migration's SQL on `preview` in one `db query` between `begin;` and `rollback;`.
