# Modernize Results Schema

Schema for `modernize-results.json`, written to `$MIGRATION_DIR` during the Modernize phase with `scripts/record-stage-result.py` and read when the Modernize stage report is built. It records the optimization checklist, the cost review and the decommission of source and migration resources, with the evidence for each item.

The file holds names, counts, dollar figures and evidence status only. It never contains credentials, passwords, tokens, connection strings, row data or query text.

**Convention**: Values shown as `X|Y` in the example indicate allowed alternatives. Use exactly one value per field, not the literal pipe character. Evidence fields (`status`, `source`, `recorded_at`, `reason`, `detail`) sit flat on every evidence-bearing row.

---

## `modernize-results.json`

```jsonc
{
  "schema_version": 1,                                   // REQUIRED
  "stage": "modernize",                                  // REQUIRED
  "run_id": "0512-1030",                                 // REQUIRED. Equals migration_id in .phase-status.json
  "project": "example-project",                          // REQUIRED. The project label the plan report shows, never a URL
  "generated_at": "2026-05-19T10:00:00Z",                // REQUIRED, ISO 8601. Refreshed by the record helper on every write
  "checklist": [                                         // REQUIRED. One row per optimization item
    {
      "item": "backup_retention",
      "label": "Backup retention",
      "state": "done|deferred|pending|not_applicable",
      "changed": "Retention set to 7 days",
      "deferred_reason": "",                             // Required when state is deferred
      "status": "verified",
      "source": "aws rds describe-db-clusters",
      "recorded_at": "2026-05-19T09:30:00Z",
      "reason": "",                                      // Given instead of source and recorded_at when status is not checked or not verified live
      "detail": ""                                       // Optional context for the reader (every evidence row may carry it)
    }
  ],
  "cost": {                                              // REQUIRED
    "plan_estimate_monthly_usd": 86.4,                   // From cost-estimate.json recommended.monthly_total
    "observed_monthly_usd": null,                        // number, or null when not measured
    "observed_source": "",
    "observed_period": "",
    "status": "measured"                                // measured or not measured
  },
  "decommission": [                                      // May be empty
    {
      "resource": "example-dms-task",
      "kind": "source|migration",
      "state": "done|deferred|pending|kept|not_applicable",
      "delete_command": "aws dms delete-replication-task --replication-task-arn arn:aws:dms:us-east-1:111122223333:task:EXAMPLE",
      "deferred_reason": "",
      "status": "not checked",
      "source": "",
      "recorded_at": "",
      "reason": "Deletion waits for the end of the stabilization window",
      "detail": ""
    }
  ],
  "incidents": [                                         // May be empty
    {
      "at": "2026-05-19T09:00:00Z",
      "what": "Monitoring alarm created in the wrong region",
      "recovery": "Recreated the alarm in the target region",
      "status": "verified"
    }
  ],
  "open_items": [                                        // REQUIRED, may be empty. Plain strings
    "Review the first full month of cost against the plan estimate"
  ],
  "verdict": {                                           // REQUIRED
    "outcome": "complete|complete_with_deferred|not_complete|blocked",
    "reason": "Checklist done; one decommission item deferred"
  }
}
```

### Field notes

- Status words, exactly four: `verified`, `not verified live`, `not checked` and `failed`. They contain spaces, so the shape check cannot enforce them. Every evidence-bearing row carries `status`. A `verified` or `failed` row also carries `source` (the command or API that produced the result, with no secret in it) and `recorded_at` (ISO 8601, UTC). A `not checked` or `not verified live` row carries `reason`.
- `state` says what happened to an item. `status` says how well it is evidenced. A `deferred` row needs `deferred_reason`. Checklist rows use `done`, `deferred` or `not_applicable`. `pending` and `kept` (the resource stays on purpose, with the reason in `reason`) apply to decommission rows.
- Checklist items cover statistics, `pg_stat_statements`, backup retention, monitoring and alarms, connection pooling or the Data API, and the cost review. `label` is the text the report shows.
- `cost.status` is `measured` or `not measured`; it is a cost state, not an evidence status. `observed_monthly_usd` is `null` and `cost.status` is `not measured` until a bill period is read. The report then prints "not measured" and never fills the gap with a guess.
- `cost.plan_estimate_monthly_usd` equals `recommended.monthly_total` in `cost-estimate.json`. It is copied, not recalculated.
- `decommission[].kind` is `source` (a resource on the Supabase side) or `migration` (a resource created only for the move). `delete_command` is the exact command to run; the agent does not run it without the user's confirmation.
- `verdict.outcome` is `complete` only when no row is `failed` and no row is left `pending` without a reason. `complete_with_deferred` means every deferral has a `deferred_reason`. `not_complete` means the phase has not finished: items remain `pending` or were not run, and nothing failed. `blocked` means a required item failed. `verdict.reason` is always present.
- Computed values are never stored: the counts by status, the totals and the cost difference are derived from the rows when the report is built.
- Never record a secret, password, token or connection string. ARNs and resource names are allowed. A key named like a secret is rejected by `record-stage-result.py`.
- Write the file only through `record-stage-result.py`, which writes atomically, stamps `recorded_at` on `verified` and `failed` rows (not on `not checked` or `not verified live` rows, which carry a `reason`, and not on incident rows, which carry `at`), and refreshes `generated_at`.
