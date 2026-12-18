# Mobilize Results Schema

Schema for `mobilize-results.json`, written to `$MIGRATION_DIR` during the Mobilize phase with `scripts/record-stage-result.py` and read when the Mobilize stage report is built. It records what was decided, created, checked and left open, with the evidence for each item.

The file holds decisions, resource names, counts and evidence status only. It never contains credentials, passwords, tokens, connection strings, row data or query text.

**Convention**: Values shown as `X|Y` in the example indicate allowed alternatives. Use exactly one value per field, not the literal pipe character. Evidence fields (`status`, `source`, `recorded_at`, `reason`, `detail`) sit flat on every evidence-bearing row.

---

## `mobilize-results.json`

```jsonc
{
  "schema_version": 1,                                   // REQUIRED
  "stage": "mobilize",                                   // REQUIRED
  "run_id": "0512-1030",                                 // REQUIRED. Equals migration_id in .phase-status.json
  "project": "example-project",                          // REQUIRED. The project label the plan report shows, never a URL
  "generated_at": "2026-05-12T11:00:00Z",                // REQUIRED, ISO 8601. Refreshed by the record helper on every write
  "decisions": {                                         // REQUIRED
    "network_consent": {                                 // Evidence row plus summary
      "summary": "Allow the migration to reach the source over IPv6 and the target over private networking",
      "status": "verified",
      "source": "user confirmation in chat",
      "recorded_at": "2026-05-12T10:40:00Z",
      "detail": ""                                       // Optional context for the reader (every evidence row may carry it)
    },
    "target": {                                          // REQUIRED
      "engine": "aurora-postgresql",
      "engine_version": "17.7",
      "region": "us-east-1",
      "capacity_model": "serverless_v2|provisioned",
      "min_acu": 0.5,
      "max_acu": 4,
      "auto_pause": true,
      "auto_pause_seconds": 300,
      "instance_class": "db.serverless",
      "data_api": true,                                  // Optional cluster settings (each is shown only when recorded)
      "encrypted": true,
      "backup_retention_days": 7,
      "admin_credentials_managed": true,                     // The administrator credentials are kept in Secrets Manager by Aurora
      "subnet_group": "example-private-subnets",
      "vpc_id": "vpc-example",
      "network_type": "IPV4 or DUAL",
      "parameter_group": "example-parameter-group"
    },
    "extension_check": {                                 // Optional evidence row for the check of the extension list on the cluster
      "rows_checked": 97,
      "installed": ["plpgsql"],
      "status": "verified",
      "source": "pg_available_extensions query on the cluster",
      "recorded_at": "2026-05-12T10:56:00Z",
      "reason": "",
      "detail": ""
    },
    "extensions": [                                      // May be empty
      {
        "name": "pgcrypto",
        "label": "compatible|unsupported|needs_review",
        "label_source": "docs|fixed_list|cluster",
        "decision": "keep",
        "note": "Checked on the target cluster"
      }
    ],
    "replication": {                                     // REQUIRED
      "method": "offline",                               // offline, online-native-replication, online-dms or hybrid
      "reason": "Small database, short write stop accepted",
      "dms": null                                        // null, or the decisions.dms object from preferences.json, including its reasons
    }
  },
  "resources": [                                         // May be empty. Everything Mobilize created or reused
    {
      "type": "aurora-cluster",
      "name": "example-cluster",
      "arn": "arn:aws:rds:us-east-1:111122223333:cluster:example-cluster",
      "purpose": "Migration target",
      "monthly_cost_usd": 43.2,                          // number or null
      "cost_basis": "0.5 ACU minimum, always on",
      "delete_command": "aws rds delete-db-cluster --db-cluster-identifier example-cluster --skip-final-snapshot",
      "state": "created|deleted|kept|reused",
      "status": "verified",
      "source": "aws rds describe-db-clusters",
      "recorded_at": "2026-05-12T10:55:00Z",
      "detail": ""
    }
  ],
  "connectivity_checks": [                               // May be empty
    {
      "name": "Source reachable over IPv6",
      "kind": "ipv6|dms_connection|control|network|other",
      "required": true,                                  // Optional, default true. false marks an exploratory check on a route the plan does not use
      "status": "verified",
      "source": "psql SELECT 1 from the check host",
      "recorded_at": "2026-05-12T10:50:00Z",
      "reason": "",                                      // Given instead of source and recorded_at when status is not checked or not verified live
      "detail": ""
    }
  ],
  "schema": {                                            // REQUIRED
    "method": "pg_dump schema-only restore",
    "applied": {
      "status": "verified",
      "source": "psql -f schema.sql",
      "recorded_at": "2026-05-12T10:58:00Z",
      "reason": "",                                      // Given instead of source and recorded_at when status is not checked or not verified live
      "detail": ""
    },
    "parity": [                                          // Source and target object counts
      { "object": "tables|columns|indexes|primary_keys|unique|check|foreign_keys", "source": 7, "target": 7 }
    ],
    "parity_difference_note": "",                        // Non-empty only when a count differs for a documented reason
    "skipped": [
      { "item": "supabase_vault extension", "reason": "Not available on Aurora" }
    ]
  },
  "pilot": {                                             // REQUIRED
    "ran": true,
    "scope": "One table, full load",
    "tables": ["app_table_1"],
    "duration_seconds": 42,
    "status": "verified",
    "source": "DMS task statistics",
    "recorded_at": "2026-05-12T11:00:00Z",
    "reason": "",                                        // Given instead of source and recorded_at when ran is false
    "deferred_to": null,                                 // Optional. "migrate" when ran is false because the pilot is the first Migrate load on a table subset (DMS paths)
    "detail": ""
  },
  "incidents": [                                         // May be empty
    {
      "at": "2026-05-12T10:45:00Z",
      "what": "The first connection attempt timed out",
      "recovery": "Opened the security group rule for the check host",
      "status": "verified"
    }
  ],
  "open_items": [                                        // REQUIRED, may be empty. Plain strings
    "Confirm the maintenance window with the application owner"
  ],
  "verdict": {                                           // REQUIRED
    "outcome": "ready_for_migrate|blocked",
    "reason": "Target, schema and connectivity verified"
  }
}
```

### Field notes

- Status words, exactly four: `verified`, `not verified live`, `not checked` and `failed`. They contain spaces, so the shape check cannot enforce them. Every evidence-bearing row carries `status`. A `verified` or `failed` row also carries `source` (the command or API that produced the result, with no secret in it) and `recorded_at` (ISO 8601, UTC). A `not checked` or `not verified live` row carries `reason`.
- An application database role (Mobilize Decision 12) is recorded as a `resources` entry of type `db-role` and a second entry of type `secret` for its Secrets Manager secret, each with its own `delete_command`. Neither type counts as the target database. The three checks of the role (identity, row-level security, reads and writes) are `connectivity_checks` rows of kind `other`. A check that could not run carries the status `not checked` and a `reason`.
- `state` on a resource says what happened to it: `created` (this run made it), `reused` (it existed and this run only refers to it), `kept` (it stays on purpose) or `deleted`. `status` says how well that is evidenced. They are different questions.
- `decisions.replication.method` is one of `offline`, `online-native-replication`, `online-dms` or `hybrid`, and equals `decisions.path` in `preferences.json`. `decisions.replication.dms` repeats `decisions.dms` from `preferences.json` for the DMS paths and is `null` otherwise.
- `decisions.target.capacity_model` is `serverless_v2` or `provisioned`. For `provisioned`, leave `min_acu` and `max_acu` as `null`. The cluster settings after `instance_class` (`data_api`, `encrypted`, `backup_retention_days`, `admin_credentials_managed`, `subnet_group`, `vpc_id`, `network_type`, `parameter_group`) are optional; the report shows a row only for a setting that was recorded.
- `decisions.extension_check` records that the extension list was read from the cluster (`rows_checked`, `installed`) as an evidence row. `decisions.extensions[]` holds the per-extension labels.
- `schema.applied` carries `reason` instead of `source` and `recorded_at` when its status is `not checked` or `not verified live`. A `ready_for_migrate` verdict needs it `verified`.
- `schema.method` is free text. `schema.parity[].source` and `target` are counts. A row whose counts differ needs a `skipped[]` entry or a non-empty `parity_difference_note`.
- `pilot.ran` is `false` when no pilot was run. Then `status` is `not checked` and `reason` says why. On a DMS path the pilot is the first Migrate load on a table subset (`migrate.md` Path 3). Until that load has run, record `pilot.ran` false, `status` `not checked`, a `reason` and `deferred_to` `migrate`. A skip that Decision 9 allows carries a `reason` and no `deferred_to`, and the source must be under 10 GB in `source-inventory.json` (`database.size_gb`). The validator rejects a skip whose `reason` is the deferral sentence, and a skip when the size is 10 GB or more or not recorded. When the pilot load has run, record `pilot` again with `ran` true and `status` `verified`, and render the Mobilize report again. The pilot is enforced at Migrate: the Migrate validator refuses a `complete` verdict on a DMS path while `pilot` is still deferred, and when `mobilize-results.json` is missing or not valid JSON.
- `connectivity_checks[].required` is `false` for a check on a route that was tried and is not used (for example a native replication test next to a DMS path). Such a check keeps its `failed` status and its evidence, and it does not block `ready_for_migrate`. The report labels it exploratory.
- `verdict.outcome` is `ready_for_migrate` only when network consent is `verified`, `decisions.target` is recorded and a target database resource (type `aurora-cluster`, `aurora-instance`, `rds-cluster` or `rds-instance`; state `created`, `reused` or `kept`) is `verified`, `schema.applied` is `verified`, on a DMS path (`online-dms` or `hybrid`) two required `dms_connection` checks are `verified` (one row whose `name` or `detail` names the source endpoint and one that names the target endpoint, never one row for both) and `pilot` is `verified`, a Decision 9 skip or deferred to Migrate, no resource has status `failed`, no connectivity check with `required` other than `false` has status `failed`, and every parity row is equal or covered by `skipped[]`. Otherwise it is `blocked`. `verdict.reason` is always present.
- Computed values are never stored: the counts by status, the parity match flags and the monthly cost total are derived from the rows when the report is built.
- Never record a secret, password, token or connection string. ARNs and resource names are allowed. A key named like a secret is rejected by `record-stage-result.py`.
- Write the file only through `record-stage-result.py`, which writes atomically, stamps `recorded_at` on `verified` and `failed` rows (not on `not checked` or `not verified live` rows, which carry a `reason`, and not on incident rows, which carry `at`), and refreshes `generated_at`.
