# Migrate Results Schema

Schema for `migrate-results.json`, written to `$MIGRATION_DIR` during the Migrate phase with `scripts/record-stage-result.py` and read when the Migrate stage report is built. It records the path taken, the timeline, per-table validation, the change data capture test, the application switch, the cutover steps, the rollback plan and the source cleanup, with the evidence for each item.

The file holds counts, hashes of aggregate results, names and evidence status only. It never contains credentials, passwords, tokens, connection strings, row data or query text with literal values.

**Convention**: Values shown as `X|Y` in the example indicate allowed alternatives. Use exactly one value per field, not the literal pipe character. Evidence fields (`status`, `source`, `recorded_at`, `reason`, `detail`) sit flat on every evidence-bearing row.

---

## `migrate-results.json`

```jsonc
{
  "schema_version": 1,                                   // REQUIRED
  "stage": "migrate",                                    // REQUIRED
  "run_id": "0512-1030",                                 // REQUIRED. Equals migration_id in .phase-status.json
  "project": "example-project",                          // REQUIRED. The project label the plan report shows, never a URL
  "generated_at": "2026-05-12T14:00:00Z",                // REQUIRED, ISO 8601. Refreshed by the record helper on every write
  "path": {                                              // REQUIRED
    "used": "offline|online-native-replication|online-dms|hybrid",
    "reason": "Online DMS selected to keep the write stop short",
    "target_database": "app_db",                         // Optional. The database the application will use
    "rehearsal": {                                       // Optional. A rehearsal that ran next to the path, for example a DMS task on a test database
      "method": "offline|online-native-replication|online-dms|hybrid",
      "database": "app_db_test",
      "note": "A full-load-and-cdc task ran on a test database"
    }
  },
  "timeline": {                                          // REQUIRED. Times are ISO 8601 UTC or null
    "started_at": "2026-05-12T12:00:00Z",
    "load_finished_at": "2026-05-12T12:20:00Z",
    "cdc_lag_seconds_at_cutover": 1,
    "cutover_at": null,
    "events": [
      { "label": "Full load", "at": "2026-05-12T12:20:00Z", "seconds": 1200, "note": "7 tables" }
    ]
  },
  "counts_method": "count(*) and md5 of the ordered primary key list per table, session time zone UTC, same query on source and target",
  "tables": [                                            // REQUIRED. One row per application table
    {
      "name": "app_table_1",
      "source_count": 3,
      "target_count": 3,
      "source_md5": "11111111111111111111111111111111",
      "target_md5": "11111111111111111111111111111111",
      "dms_validation": "Validated",                     // Validated, Mismatched records, Suspended, Pending, not applicable or not recorded
      "decoded": null,
      "status": "verified",
      "source": "count and md5 query on both databases",
      "recorded_at": "2026-05-12T13:00:00Z",
      "reason": "",                                      // Given instead of source and recorded_at when status is not checked or not verified live
      "detail": ""                                       // Optional context for the reader (every evidence row may carry it)
    },
    {
      "name": "app_table_2",
      "source_count": 7,
      "target_count": 7,
      "source_md5": "22222222222222222222222222222222",
      "target_md5": "22222222222222222222222222222222",
      "dms_validation": "Validated",
      "decoded": null,
      "status": "verified",
      "source": "count and md5 query on both databases",
      "recorded_at": "2026-05-12T13:00:00Z"
    },
    {
      "name": "app_table_3",
      "source_count": 10,
      "target_count": 10,
      "source_md5": "33333333333333333333333333333333",
      "target_md5": "33333333333333333333333333333333",
      "dms_validation": "Validated",
      "decoded": null,
      "status": "verified",
      "source": "count and md5 query on both databases",
      "recorded_at": "2026-05-12T13:00:00Z"
    },
    {
      "name": "app_table_4",
      "source_count": 9,
      "target_count": 9,
      "source_md5": "44444444444444444444444444444444",
      "target_md5": "44444444444444444444444444444444",
      "dms_validation": "Mismatched records",
      "decoded": {                                       // Required when dms_validation is Mismatched records or Suspended
        "control_query": "SELECT count(*) FROM app_table_4 WHERE flag IS TRUE",
        "source_lookup": "5 rows where flag is true",
        "target_lookup": "5 rows where flag is true",
        "failed_rows": 5,                                // Optional. Rows DMS reported as failed
        "columns": ["flag"],                             // Optional. Columns the failed rows differ in
        "conclusion": "representation_difference|data_difference|not_determined",
        "note": "A boolean column is stored as t/f on the source and true/false on the target. The values are equal."
      },
      "status": "verified",
      "source": "count and md5 query on both databases, plus the control query",
      "recorded_at": "2026-05-12T13:05:00Z"
    },
    {
      "name": "app_table_5",
      "source_count": 10,
      "target_count": 10,
      "source_md5": "55555555555555555555555555555555",
      "target_md5": "55555555555555555555555555555555",
      "dms_validation": "Validated",
      "decoded": null,
      "status": "verified",
      "source": "count and md5 query on both databases",
      "recorded_at": "2026-05-12T13:00:00Z"
    },
    {
      "name": "app_table_6",
      "source_count": 4,
      "target_count": 4,
      "source_md5": "66666666666666666666666666666666",
      "target_md5": "66666666666666666666666666666666",
      "dms_validation": "Validated",
      "decoded": null,
      "status": "verified",
      "source": "count and md5 query on both databases",
      "recorded_at": "2026-05-12T13:00:00Z"
    },
    {
      "name": "app_table_7",
      "source_count": 0,
      "target_count": 0,
      "source_md5": "77777777777777777777777777777777",
      "target_md5": "77777777777777777777777777777777",
      "dms_validation": "Validated",
      "decoded": null,
      "status": "verified",
      "source": "count and md5 query on both databases",
      "recorded_at": "2026-05-12T13:00:00Z"
    }
  ],
  "counts_difference_note": "",                          // Non-empty only when the table count differs from source-inventory.json for a documented reason
  "cdc_test": {                                          // Evidence row plus steps
    "status": "verified",
    "source": "insert, update and delete on the probe table (migrate-cutover.md, CDC Probe Table), then a read on the target",
    "recorded_at": "2026-05-12T13:30:00Z",
    "reason": "",                                        // Given instead of source and recorded_at when status is not checked or not verified live
    "detail": "",
    "steps": [
      { "op": "insert|update|delete", "status": "verified", "source": "row visible on the target", "recorded_at": "2026-05-12T13:30:00Z", "detail": "" }
    ]
  },
  "application": {                                       // REQUIRED
    "branch": "feat/aurora-data-layer",
    "refactor": { "status": "not verified live", "source": "", "recorded_at": "", "reason": "Preview deployment not run in this session", "detail": "" },
    "preview": {
      "url_name": "example-preview",                     // A name, never the full URL
      "read_pages": ["/items"],
      "write_actions": ["create item"],
      "constraint_error": { "status": "not checked", "source": "", "recorded_at": "", "reason": "No constraint violation was attempted", "detail": "" },
      "role_used": "app_readwrite",
      "status": "verified",                              // Optional evidence row for the preview deployment as a whole
      "source": "CloudTrail events for the preview role",
      "recorded_at": "2026-05-12T13:25:00Z",
      "reason": "",
      "detail": ""
    }
  },
  "cutover": {                                           // REQUIRED
    "steps": [
      { "step": "Stop writes on the source", "scope": "production|rehearsal", "state": "done|pending|not_applicable", "status": "not verified live", "source": "", "recorded_at": "", "reason": "Cutover not exercised", "detail": "" }
    ]
  },
  "rollback": {                                          // REQUIRED
    "plan": "Point the application back to the source, which stays writable until the stabilization window ends",
    "rehearsed": false,
    "rehearsal": { "status": "not checked", "source": "", "recorded_at": "", "reason": "No rehearsal run", "detail": "" }
  },
  "stabilization": {                                     // REQUIRED
    "status": "in_progress",                             // not_started, in_progress or complete
    "period_days": 7,
    "ends_on": "2026-05-19"
  },
  "source_cleanup": [                                    // May be empty
    {
      "item": "logical replication slot",
      "name": "example_slot",
      "state": "done|pending|not_applicable",
      "status": "not checked",
      "source": "",
      "recorded_at": "",
      "reason": "Cleanup waits for the end of the stabilization window",
      "detail": ""
    }
  ],
  "incidents": [                                         // May be empty
    {
      "at": "2026-05-12T12:10:00Z",
      "what": "The full load paused on a lock",
      "recovery": "Resumed the task after the lock cleared",
      "status": "verified"
    }
  ],
  "open_items": [                                        // REQUIRED, may be empty. Plain strings
    "Run the cutover steps in the agreed window"
  ],
  "verdict": {                                           // REQUIRED
    "outcome": "complete|not_complete|rolled_back",
    "reason": "Data verified; cutover steps remain"
  }
}
```

### Field notes

- Status words, exactly four: `verified`, `not verified live`, `not checked` and `failed`. They contain spaces, so the shape check cannot enforce them. Every evidence-bearing row carries `status`. A `verified` or `failed` row also carries `source` (the command or API that produced the result, with no secret in it) and `recorded_at` (ISO 8601, UTC). A `not checked` or `not verified live` row carries `reason`.
- A `not checked` or `not verified live` table row carries `reason` instead of `source` and `recorded_at`.
- `tables[].dms_validation` is one of `Validated`, `Mismatched records`, `Suspended`, `Pending`, `not applicable` or `not recorded`. Use `not recorded` when DMS ran but the state of this table was not read; never write `Validated` without a state read from DMS. It contains spaces in three values, so it is enforced by the stage rule and not by the shape check.
- The `match` column of the data validation table is computed (`source_count == target_count and source_md5 == target_md5`) and never stored. A table with equal counts and no md5 on one or both sides shows `counts match, md5 not recorded`, which is not a mismatch. Counts are never typed into the report by hand.
- `source_md5` and `target_md5` hold the full 32-character hash or a hexadecimal prefix of it (8 to 32 characters). Record what was captured and never pad a prefix; the report says when values are prefixes. Leave both out when no hash was taken.
- A table with `dms_validation` `Mismatched records` or `Suspended` needs `decoded` with a `conclusion`. `representation_difference` means the stored values are equal and only their text form differs. `data_difference` means the values differ. `not_determined` means the control query did not settle it. In the example, `app_table_4` is flagged by DMS, and the control query shows the boolean values are equal, so the counts and hashes agree.
- `counts_method` states the exact count and hash recipe and the session time zone, so a reader can repeat it.
- `path.used` is one of `offline`, `online-native-replication`, `online-dms` or `hybrid`. A report for a path without DMS shows the DMS validation section as not applicable.
- `path.target_database` and `path.rehearsal` are optional. Use them when a rehearsal ran next to the path, for example a DMS task on a test database while the application data moved by another route. The evidence of the rehearsal sits in the rows it produced (`tables`, `cdc_test`, `cutover.steps` with `scope` `rehearsal`).
- `cutover.steps[].scope` is `production` (the default) or `rehearsal`. A `complete` verdict looks only at the production steps; the report counts the two scopes apart so that a rehearsal is never read as a cutover.
- `application.preview` may carry the evidence fields (`status`, `source`, `recorded_at`, `reason`, `detail`) for the preview deployment as a whole; the row is then counted like any other evidence row.
- `tables[].decoded.failed_rows` and `columns` are optional numbers and names for the failed rows DMS reported.
- `stabilization.status` is `not_started`, `in_progress` or `complete`. `ends_on` is an ISO date or `null`.
- `cutover.steps[].state` and `source_cleanup[].state` say what happened (`done`, `pending`, `not_applicable`). `status` says how well it is evidenced.
- `verdict.outcome` is `complete` only when every table row is `verified` and matches (or is a documented `representation_difference` with equal counts and hashes), every production cutover step is `verified`, `application.refactor` is `verified` or `not verified live` with its `reason`, the preview deployment (`application.preview`, or its `constraint_error`) or a `verified` cutover step that tests the application connection is recorded as `verified` or `not verified live`, and the stabilization status is recorded. A table row, `application.refactor` or the preview evidence that is `not checked` or missing blocks `complete`; a table row that is `not verified live` blocks it too. No other evidence row is `failed` (`tables`, `cdc_test` and its steps, `application.refactor`, `application.preview.constraint_error`, `cutover.steps`, `rollback.rehearsal`); `source_cleanup` and `incidents` rows are exempt, because a failed cleanup item or a recovered incident can stand next to a complete cutover. `rolled_back` needs a `verified` rollback step or rehearsal. Otherwise use `not_complete`. `verdict.reason` is always present.
- Computed values are never stored: the match flag, the counts by status and the cutover progress are derived from the rows when the report is built.
- Never record a secret, password, token or connection string. ARNs and resource names are allowed. A key named like a secret is rejected by `record-stage-result.py`.
- Write the file only through `record-stage-result.py`, which writes atomically, stamps `recorded_at` on `verified` and `failed` rows (not on `not checked` or `not verified live` rows, which carry a `reason`, and not on incident rows, which carry `at`), and refreshes `generated_at`.
