# Source Inventory Schema

Schema for `source-inventory.json`, written to `$MIGRATION_DIR` by Assess A1 (`phases/assess/assess-discover.md`, Step 2). It records the results of auto-discovery D1 to D14 from `intake-catalog.md`. The Assess plan report reads it for the source inventory table, the feature audit, and the risk rows.

The file holds counts and facts only. It never contains credentials, connection strings, row data, query text, or environment variable values.

**Convention**: Values shown as `X|Y` in the example indicate allowed alternatives. Use exactly one value per field, not the literal pipe character.

---

## `source-inventory.json`

```jsonc
{
  "schema_version": 1,                                   // REQUIRED
  "generated_at": "2026-05-12T09:30:00Z",                // REQUIRED, ISO 8601
  "project": {                                           // REQUIRED. D1, D10
    "ref": "abcdefghijklmnopqrst",                       // project reference, not a URL with a key
    "plan": "Pro",                                       // "unknown" is allowed
    "compute_size": "Small",                             // "unknown" is allowed
    "region": "us-east-1"                                // OPTIONAL. Free text as the user knows it from the dashboard (Q2), "unknown" is allowed. Written only when the user gives it
  },
  "database": {                                          // REQUIRED. D2
    "pg_version": "15.6",
    "size_gb": 4.2,
    "name": "postgres"
  },
  "objects": {                                           // REQUIRED. D3
    "tables": 42,
    "views": 3,
    "functions": 11,
    "indexes": 87,
    "triggers": 5,
    "sequences": 9,
    "extensions_count": 9,
    "dms_artifacts": [                                   // OPTIONAL. Tables named awsdms_* left by earlier DMS tasks. Not counted in tables
      { "schema": "public", "table": "awsdms_heartbeat" }
    ],
    "dms_artifact_functions": [                          // OPTIONAL. Functions named awsdms_* left by earlier DMS tasks. Not counted in functions
      { "schema": "public", "function": "awsdms_intercept_ddl" }
    ],
    "dms_artifact_event_triggers": [                     // OPTIONAL. Event triggers named awsdms_* left by earlier DMS tasks
      { "name": "awsdms_intercept_ddl" }
    ]
  },
  "tables_without_pk": [                                 // REQUIRED, may be empty. D4
    { "schema": "public", "table": "audit_log" }
  ],
  "type_flags": [                                        // REQUIRED, may be empty. D5
    { "type": "ENUM|INET|MACADDR|TSVECTOR|TSQUERY|NUMERIC|ARRAY", "count": 3 }
  ],
  "foreign_keys": {                                      // REQUIRED. D6
    "count": 31
  },
  "rls": {                                               // REQUIRED. D7
    "tables_with_rls": 12,
    "policies": 18,
    "policies_using_supabase_functions": 8,              // policies that reference auth.uid() or auth.jwt()
    "public_tables_without_rls": 0                       // OPTIONAL. Count of public-schema tables with RLS disabled (D7). Above 0, the plan carries a risk row and two open items
  },
  "features": {                                          // REQUIRED. D8
    "auth": {
      "detected": true,
      "users": 1200,
      "providers": ["email", "google"]
    },
    "storage": {
      "detected": true,
      "buckets": 3,
      "objects": 5400
    },
    "realtime": {
      "detected": false,
      "subscriptions": 0
    },
    "edge_functions": {
      "detected": false,
      "functions": 0
    },
    "postgrest": {
      "detected": true,
      "uses_sdk": true
    }
  },
  "connectivity": {                                      // REQUIRED. D9
    "ipv4": true,
    "ipv6": true,
    "ipv6_only": false,
    "ipv4_addon": "enabled|disabled|unknown",
    "restrictions": "none"                               // network restrictions summary, or "unknown"
  },
  "extensions": [                                        // REQUIRED, may be empty. D11
    {
      "name": "pgcrypto",
      "version": "1.3",
      "aurora": "compatible|unsupported|needs_review",
      "aurora_source": "docs|fixed_list|cluster",       // OPTIONAL. Which check decided `aurora`
      "aurora_doc_checked_version": "17.7",              // OPTIONAL, string. The Aurora minor column of the docs table
      "used": true                                       // OPTIONAL boolean. True when an application object depends on the extension (the dependency check in discovery-queries.md D11), false when none does. Absent means unknown and is read as used
    }
  ],
  "connections": {                                       // REQUIRED. D12
    "active": 14,
    "max": 60
  },
  "performance": {                                       // REQUIRED. D13. Aggregates only, never query text
    "source": "pg_stat_statements|unavailable",
    "slow_queries": 4,                                   // number or null
    "cpu_avg_pct": 22                                    // number or null
  },
  "application": {                                       // REQUIRED. D14
    "framework": "Next.js",
    "hosting": "Vercel",
    "uses_supabase_sdk": true,
    "uses_supabase_auth_calls": true,                    // OPTIONAL, boolean or null. D14. true when the app source has Supabase Auth calls, auth middleware, or login routes; false when it has none; null when the source was not read. Rule 8 of auth-comparison.md reads it
    "driver": "supabase-js",
    "pooler": "Supavisor"
  },
  "unavailable": [                                       // REQUIRED, may be empty. Items that could not be collected
    { "id": "D13", "reason": "pg_stat_statements not enabled" }
  ]
}
```

### Field notes

- Every D item from `intake-catalog.md` maps to one block: D1 and D10 to `project`, D2 to `database`, D3 to `objects`, D4 to `tables_without_pk`, D5 to `type_flags`, D6 to `foreign_keys`, D7 to `rls`, D8 to `features`, D9 to `connectivity`, D11 to `extensions`, D12 to `connections`, D13 to `performance`, D14 to `application`.
- An item that could not be collected keeps its block with `null` or `"unknown"` values and gets an entry in `unavailable`, so the plan can say "not collected" with the reason.
- `features` records what discovery found. The replacement intent for each feature (Q16) lives in `preferences.json` under `features.<name>.intent`, not here.
- `connectivity.ipv6_only` is true when `dig AAAA` returns an address and `dig A` returns none. The handling for an IPv6-only source is in `references/shared/prerequisites-and-connectivity.md`.
- `objects.tables` counts application tables only, with exact row counts (`count(*)`). Tables named `awsdms_*` are DMS leftovers: list them in `objects.dms_artifacts`, leave them out of `tables`, the copy, and the validation counts, and carry an open item into the plan. List `awsdms_*` functions in `objects.dms_artifact_functions` and `awsdms_*` event triggers in `objects.dms_artifact_event_triggers` too: the event trigger runs on every DDL statement on the source.
- `rls.public_tables_without_rls` counts `public`-schema tables with row-level security disabled, including `awsdms_*` leftovers, so the count matches the Supabase security advisor. The Supabase API key can read and write such a table through the public API, so a count above 0 is a security exposure: the plan carries a risk row and two open items (see `report-template.md` Section 12). It never forces `conditional_go` and never blocks `go` by itself.
- `project.region` is the Supabase project region as the user states it (Q2), free text, for example `us-east-1` or `East US (North Virginia)`. It is not the target region (Q8). When it is set and is not `unknown`, the `D10` row of the plan shows it.
- `extensions[].aurora_source` says which check decided the `aurora` label. `docs` means Assess read the AWS documentation for the target Aurora PostgreSQL version. `fixed_list` means Assess used the fixed fallback list, so the AWS documentation was not checked. `cluster` means Mobilize asked the target cluster (`pg_available_extensions`). `cluster` is written by Mobilize and overrides the other two. A missing field means an older file; read it as unchecked. `aurora_doc_checked_version` names the Aurora minor column of the documentation table that Assess used, for example `17.7`.
- `performance` stores counts and percentages. Never store the text of a query.
