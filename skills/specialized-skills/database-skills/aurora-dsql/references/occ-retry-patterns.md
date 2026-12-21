# OCC Retry Patterns for DSQL

DSQL uses Optimistic Concurrency Control (OCC). Write transactions are validated at
COMMIT time — if another transaction modified the same rows, COMMIT fails with
`SQLSTATE 40001` (serialization failure). Every application MUST implement retry logic.

The limits quoted below — the 5-minute transaction timeout, the 3,000-row transaction limit, and
sequence `CACHE` of 1 or >= 65536 — are defaults; verify via the AWS MCP Server's
`aws___search_documentation` if available, or the
[DSQL documentation](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/):
`aurora dsql transaction limits`, `aurora dsql sequence cache`.

A **catalog change** raises the same `40001`, so the code is not on its own enough to tell which
happened. The trailing marker in the message is the discriminator — see
[Retry Strategy](#retry-strategy).

## Table of Contents

1. [Retry Strategy](#retry-strategy)
2. [DSQL Connectors (Preferred)](#dsql-connectors-preferred)
3. [Manual Retry Pattern](#manual-retry-pattern)
4. [Conflict Mitigation](#conflict-mitigation)
5. [Idempotent Transaction Design](#idempotent-transaction-design)

---

## Retry Strategy

```
Max retries: 5 (balances recovery vs infinite-loop risk)
Base delay: 50ms (allows concurrent transaction to commit)
Backoff: exponential with jitter
Formula: delay = min(base * 2^attempt + random(0, base), max_delay)
Max delay: 5000ms (stays under DSQL's 5-minute transaction timeout)
Retryable: SQLSTATE 40001 (both markers) and XX000 "server unavailable" — see below
Non-retryable: all other errors, including foreign key violation 23503 (raise immediately)
```

`40001` carries two causes, distinguished by the trailing marker in the message. `(OC000)` is a
write conflict and backoff clears it. `(OC001)` means the session's cached schema catalog is older
than a catalog change another session committed.

**The trigger is any catalog change, not only `CREATE`/`ALTER`/`DROP`, and not only a concurrent
one.** `GRANT` and `REVOKE` raise `OC001` just as `ALTER TABLE` and `CREATE INDEX ASYNC` do — DSQL
groups them with DDL itself, rejecting a pair with `multiple ddl statements not supported in a
transaction` — and it fires whether the change is still in flight or already finished. A migration
that only adjusts privileges will raise it, so do not go looking for a `CREATE` or `ALTER` that is
not there. Reads are hit as well as writes, so read paths need the retry loop too. It arrives on
the statement when the change committed before it, and at `COMMIT` when the change lands
mid-transaction.

The
[DDL and distributed transactions](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-ddl.html)
guide states the mechanism directly: "An OC001 response can also occur when the schema change has
already completed before the affected transaction starts. Aurora DSQL query processors discover
catalog changes reactively during query execution, so a session that has been idle might still be
operating with a stale catalog version. On retry, the session refreshes its catalog cache and the
transaction typically succeeds."

Because a retry refreshes the catalog cache, a one-shot catalog change clears on the first retry. It
keeps recurring only while another session keeps issuing changes — serialize those rather than
relying on retries. Both markers **MUST** stay in the retry loop: excluding `OC001` turns a
one-shot collision that the first retry would have cleared into a hard application error. Capture
the marker before each sleep so an exhausted loop records which cause it was retrying. See
[troubleshooting.md](troubleshooting.md#error-schema-has-been-updated-by-another-transaction-oc001).

An error that arrives as a dropped connection rather than a SQLSTATE — `SSL SYSCALL error: EOF
detected` — leaves the commit outcome **unknown**, because the connection closed without a reply.
Do not feed it to this loop; follow the confirm-or-stop rule in
[limits-and-error-codes.md](limits-and-error-codes.md#rejections-and-constraint-violations).

`XX000` with the message `server unavailable` is a temporary service condition. Match the message,
not the bare code, which is PostgreSQL's generic `internal_error`. Retry the entire transaction
with the backoff above. The DSQL Connectors'
OCC retry helpers do not retry it, so the application must. If it arrives at `COMMIT`, the outcome
is unknown: follow the same confirm-or-stop rule as an EOF. See
[Troubleshooting issues in Aurora DSQL](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/troubleshooting.html).

---

## DSQL Connectors (Preferred)

The DSQL Connectors handle IAM token generation and connection management automatically, and
provide OCC retry. Applications SHOULD use their retry instead of manual retry logic:

| Language | Driver                         | Connector package                          |
| -------- | ------------------------------ | ------------------------------------------ |
| Java     | JDBC                           | `aurora-dsql-jdbc-connector`               |
| Python   | `psycopg`/`psycopg2`/`asyncpg` | `aurora-dsql-python-connector`             |
| Node.js  | `pg`                           | `@aws/aurora-dsql-node-postgres-connector` |
| Node.js  | `Postgres.js`                  | `@aws/aurora-dsql-postgresjs-connector`    |

See [connectivity-tools.md](auth/connectivity-tools.md) for setup details.

Connector OCC retry is not automatic: each connector exposes it through a config option or a
transaction/retry helper (for example `retry=True` on a Python connector pool), and plain query
calls are not retried by default. Defaults differ per connector — see the package's README on
its registry (Maven Central, PyPI, npm).

---

## Manual Retry Pattern

Use when a DSQL Connector is not available or when custom retry behavior is required:

`conn_params` MUST include `sslmode="verify-full"` and a freshly generated IAM auth token as
`password` — see [authentication-guide.md](auth/authentication-guide.md).

```python
import logging, time, random, psycopg2
from psycopg2 import errors

log = logging.getLogger(__name__)

def execute_with_retry(conn_params, operation, max_retries=5):
    """Execute a database operation with OCC retry."""
    for attempt in range(max_retries):
        conn = psycopg2.connect(**conn_params)
        conn.autocommit = False
        committing = False
        try:
            with conn.cursor() as cur:
                operation(cur)
            committing = True
            conn.commit()
            return
        except errors.SerializationFailure as error:
            conn.rollback()
            # Both markers are 40001 and both belong in this loop, but they mean
            # different things operationally. Logging the marker is what lets an
            # exhausted loop be diagnosed: a one-shot catalog change clears on the
            # first retry, so an OC001 that survives the loop means something keeps
            # changing the catalog, and tuning row contention will never fix it.
            marker = "OC001" if "OC001" in str(error) else "OC000"
            if attempt < max_retries - 1:
                delay = min(0.05 * (2 ** attempt) + random.uniform(0, 0.05), 5.0)
                log.warning(
                    "40001 (%s) on attempt %d/%d, retrying in %.3fs",
                    marker, attempt + 1, max_retries, delay,
                )
                time.sleep(delay)
            else:
                log.error(
                    "40001 (%s) exhausted %d attempts%s",
                    marker, max_retries,
                    "; serialize the catalog changes" if marker == "OC001" else "",
                )
                raise
        except errors.InternalError as error:
            conn.rollback()
            # XX000 "server unavailable" is retryable, except at COMMIT,
            # where the outcome is unknown: confirm before retrying.
            if ("server unavailable" not in str(error) or committing
                    or attempt == max_retries - 1):
                raise
            delay = min(0.05 * (2 ** attempt) + random.uniform(0, 0.05), 5.0)
            time.sleep(delay)
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
```

The same pattern applies in any language — catch SQLSTATE 40001 and XX000 `server unavailable`,
apply exponential backoff with jitter, retry up to the max, and record the `(OC000)`/`(OC001)` marker so an exhausted loop
can be told apart from row contention.

---

## Conflict Mitigation

| Scenario                                 | Conflict Risk | Mitigation                                                                   |
| ---------------------------------------- | ------------- | ---------------------------------------------------------------------------- |
| Counter/balance updates                  | High          | Shard counters, use CACHE 65536 sequences (DSQL minimum for high-throughput) |
| Status field updates (same row)          | High          | Keep transactions short                                                      |
| Batch updates overlapping rows           | Medium        | Smaller batches, randomize order                                             |
| Long-running transactions                | Medium        | Break into smaller units — DSQL transaction timeout is 5 min                 |
| Cross-region writes to same rows         | High          | Geographic partitioning                                                      |
| Child writes with referenced-key changes | High          | Keep referenced keys stable; retry only `40001`                              |
| INSERT-only workloads                    | Low           | UUID PKs distribute writes                                                   |

**Key strategies:**

- Keep transactions short — fewer rows, less time = less conflict window
- Use UUID primary keys — random distribution avoids hot spots
- Design idempotent operations — safe to retry without side effects
- Batch writes in small groups (100–500 rows) — reduces conflict surface vs using the full 3,000-row limit.
  Uncontended bulk writes and migrations use 500–1,000-row batches for throughput — see
  [Batch Size Optimization](auth/scaling-guide.md#batch-size-optimization) and the
  [Transaction Rules](ddl-migrations/overview.md#transaction-rules).

---

## Idempotent Transaction Design

Retrying the whole transaction after `40001` is safe: the aborted attempt changed nothing. Replaying after an unknown `COMMIT` outcome (see [Retry Strategy](#retry-strategy)) can apply it twice, so first confirm the attempt did not commit, or make the transaction idempotent so a replay is harmless:

```sql
-- GOOD: Idempotent (safe to retry)
INSERT INTO orders (id, customer_id, total)
VALUES ($1, $2, $3)
ON CONFLICT (id) DO NOTHING;

-- GOOD: Idempotent update (conditional). Check the affected rows: 0 means the
-- order was not 'processing' (already shipped by an earlier attempt, or changed
-- by another transaction), so reread it in a new transaction before deciding
UPDATE orders SET status = 'shipped'
WHERE id = $1 AND status = 'processing';

-- NOT idempotent: safe to retry after 40001 (the aborted transaction changed
-- nothing), but replaying it after an unknown COMMIT outcome can apply it twice
UPDATE accounts SET balance = balance - 100 WHERE id = $1;

-- GOOD: Idempotent on replay. Generate op_id once per operation and reuse it;
-- op_id is the PRIMARY KEY of account_ops, so a replay fails with 23505 (already
-- applied). After an unknown outcome, SELECT 1 FROM account_ops WHERE op_id = $2
-- confirms whether the first attempt committed
INSERT INTO account_ops (op_id, account_id, amount) VALUES ($2, $1, -100);
UPDATE accounts SET balance = balance - 100 WHERE id = $1;
```
