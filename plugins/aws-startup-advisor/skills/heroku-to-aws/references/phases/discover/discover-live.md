---
_fragment: live
_of_phase: discover
_contributes:
  - heroku-resource-inventory.json (resource entries, apps, metadata, live_metadata sections)
---

# Discover Phase: Live Discovery (Parse Captured CLI Output)

> Self-contained live-discovery fragment. Reads the raw CLI captures that
> `discover-live-capture.md` wrote to `$MIGRATION_DIR/live-capture/` and maps them
> to inventory entries. **Parse-only**: this fragment runs inside the dispatched
> worker — it has no shell and MUST NOT run any `heroku` command, prompt the user,
> or re-capture anything. If `live-capture/manifest.json` does not exist, exit
> cleanly with no output.

**Execute ALL steps in order. Do not skip or optimize.**

---

## Step 0: Read the Manifest

Read `$MIGRATION_DIR/live-capture/manifest.json`. It indexes every capture file with
a `status` of `ok`, `failed`, or `skipped`. Process only `ok` captures. Carry every
`failed`/`skipped` entry forward into `live_metadata.capture_warnings`.

## Step 1: Map Apps — `apps.json` + `app-<app>.json`

For each app in `apps.json` that is in the manifest's `apps_selected`:

| Capture field | Inventory field (`apps[]` entry)                                                                                                |
| ------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| `name`        | `app_name`                                                                                                                      |
| `id`          | `app_id` (real UUID — live discovery always has this)                                                                           |
| `region.name` | `region` (preserve the source Heroku region name; use `null` if unavailable)                                                     |
| `space.name`  | `space` (or `null`)                                                                                                             |
| `internal_routing` | `internal_routing` (`true` only when the app-info capture says so; `false` otherwise, including apps outside a space)         |
| `stack.name`  | `stack` (preserve the source name, or `null`); also feeds `heroku_generation`: `heroku-20`/`heroku-22`/`heroku-24` → `"cedar"`; contains `fir` or `cnb` → `"fir"`; else `"unknown"` |

Set `generation_action: "detect_only"`, `discovery_status: "success"`. An app whose
per-app captures all failed (manifest `failed`) gets `discovery_status:
"discovery_failed"` with `failure_reason` from the manifest note — it still gets an
`apps[]` entry and still counts in `metadata.total_apps_discovered` (it was
discovered; its details were not).

## Step 2: Map Formations — `ps-<app>.json`

Group the dyno list by `type`:

| Derivation                                              | Inventory field (`formation` config)               |
| ------------------------------------------------------- | -------------------------------------------------- |
| dyno `type`                                             | `process_type`                                     |
| count of dynos of that type                             | `quantity`                                         |
| dyno `size`, lowercased (`Standard-1X` → `standard-1x`) | `dyno_type` — normalize to match the sizing tables |
| dyno `command`                                          | `command`                                          |

Resource entry: `resource_id: "formation:{app_name}:{process_type}"`,
`resource_type: "formation"`, `source: "live"`.

**Known limitation:** `heroku ps` shows running dynos only — a process type scaled
to zero is invisible to live discovery. Record the limitation string
`"formations scaled to zero are not visible to live discovery"` once in
`live_metadata.limitations`. (When Terraform or a Procfile also ran, the assembler
recovers those process types from that source.)

## Step 3: Map Add-ons — `addons.json` (+ `pg/redis/kafka` info captures)

For each add-on attached to a selected app:

| Capture field                                     | Inventory field (`addon` config)                                                                                                                                                |
| ------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `plan.name` (e.g. `heroku-postgresql:standard-0`) | split into `addon_service` and `plan` (same rule as Terraform discovery)                                                                                                        |
| `addon_service.name`                              | `provider` — `"heroku"` when the service name starts with `heroku-` (first-party data add-ons), otherwise the service name itself (matches the Terraform fragment's convention) |
| `name`                                             | `addon_name` — the add-on's actual Heroku-assigned name                                                                                                                         |
| `plan.price` (`cents`, `unit`)                    | `monthly_price_usd` = `cents / 100` when `unit == "month"` (optional field)                                                                                                     |
| `attachments[]` (`app.name`)                      | `attached_apps` — the OTHER apps this add-on is attached to (owning app excluded, de-duplicated, sorted). Always write the field: `[]` when the add-on has no cross-app attachments. If the capture carries no `attachments` key at all, write `[]` and add `"add-on attachments not present in capture; shared data stores cannot be detected"` once to `live_metadata.limitations` |

Resource entry: `resource_id: "addon:{app_name}:{addon_service}:{plan}:{addon_name}"`,
`resource_type: "addon"`, `source: "live"`. `addon_name` is that add-on's `name`
field from `addons.json` — the same identifier already used to build this app's
`pg-advanced-<app>-<addon_name>.out` capture filename.

**Enrich from info captures** (parse the `Key: Value` text lines; on unparseable
text, keep the plan-only entry and record a warning):

- `pg-advanced-<app>-<addon_name>.out`, one file per heroku-postgresql add-on
  attached to `<app>` (`<addon_name>` matches that add-on's `name` from
  `addons.json`, the same join used to build row 7b's capture commands) — parsed
  only when that specific file's manifest capture status is `ok` (Advanced tier —
  checked first, before the Classic/Essential capture below), and associated ONLY
  with the resource entry for the add-on named `<addon_name>`. An app with
  multiple Postgres add-ons has multiple such files; never fan out one add-on's
  pool data across the app's other add-ons. Parse `pg_version` and `data_size_gb`
  from the same `Key: Value` / unit-conversion rules as Classic (`PG Version:`,
  `Data Size:`; convert e.g. `10.5 GB`; MB → GB — these appear once per database,
  above the pool blocks). Set `tier: "advanced"`. Then, for each
  `=== Leader pool ...` / `=== Follower pool <name> ...` block: `role` is
  `"leader"` if the heading starts `Leader pool`, else `"follower"` with `name`
  set to the token between `Follower pool` and `(attached`; find that block's
  `<N> instances of <LEVEL>(...):` line and set `instance_count = N`,
  `level = LEVEL`, `ha = true` iff the line ends `(HA):`, else `ha = false`.
  Append one entry per pool to that add-on's `advanced_pools[]`. If any pool-block
  line inside an `ok` `pg-advanced-<app>-<addon_name>.out` doesn't match this
  shape, keep the plan-only entry for that add-on (no `tier`/`advanced_pools`),
  fall through to the `pg-<app>.out` bullet below for that same add-on, and record
  a warning.
- `pg-<app>.out`, used per add-on when its `pg-advanced-<app>-<addon_name>.out`
  capture is not `ok` (i.e. that database is Classic/Essential tier, or its
  Advanced probe itself failed/was skipped) → `pg_version`, `data_size_gb`
  (convert e.g. `10.5 GB`; MB → GB), `table_count`, `connection_pooling` (`true` if
  a Connection Pooling line is present, `false` if absent — never omit the field).
  `pg-<app>.out` captures `pg:info`'s default-attachment/multi-block output and may
  describe more than one database for apps with several Postgres add-ons — match
  each block to its resource entry by the add-on name it names, not by app alone.
  The `data_size_gb` value feeds downstream database-migration tool selection.
  Also set `pg_role`: `"follower"` when a `Following:` line is present, `"fork"`
  when a `Forked From:` line is present, otherwise `"leader"`; copy the referenced
  attachment name (e.g. `HEROKU_POSTGRESQL_TEAL`) into `pg_leader` (or `null` for a
  leader). Also record `pg_attachment_names`: the attachment names in the block's
  `=== ...` header with the `_URL` suffix removed (e.g. `=== DATABASE_URL, HEROKU_POSTGRESQL_TEAL_URL`
  → `["DATABASE", "HEROKU_POSTGRESQL_TEAL"]`); Design matches a follower's `pg_leader`
  against its siblings' `pg_attachment_names` to find the leader. One app commonly owns a
  leader plus one or more followers — without `pg_role` the Design phase sizes every one
  of them as a separate database and the data-volume total double-counts. (Advanced-tier add-ons carry the same information
  in `advanced_pools[]`; `pg_role` there is `"leader"` for the add-on itself.)
- `redis-<app>.out` → `redis_version`, `maxmemory_policy`; set `ha_enabled: true`
  when the plan tier starts with `premium` or `private`, and
  `encryption_in_transit: true` for those tiers.
- `kafka-<app>.out` → `topic_count`, `partitions_per_topic`, `replication_factor`
  when present.

## Step 4: Map Domains, Config, Pipelines, Spaces

**Domains** (`domains-<app>.json`): one entry per custom domain —
`resource_id: "domain:{app_name}:{hostname}"`, `resource_type: "domain"`, config
`{ "hostname": ..., "sni_endpoint": <sni_endpoint.name from the capture, or null> }`.
Skip default `*.herokuapp.com` hostnames — record their count as
`live_metadata.default_heroku_domains_skipped` (exact field name), not as resources.

**Config** (`config-keys-<app>.json`): `resource_id: "config:{app_name}"`,
`resource_type: "config"`, config `{ "config_var_keys": [...] }`. Keys only — if a
capture file unexpectedly contains values (objects, not a string array), DISCARD it,
do not copy any part into the inventory, and record a warning.

**Pipelines** (`pipelines.json` + `pipeline-<pipeline>.json`):
`resource_id: "pipeline:{pipeline_name}"`, `resource_type: "pipeline"`, config
`{ "pipeline_name": ..., "stages": [{ "stage": ..., "app": ... }], "review_apps_enabled": false, "detection_status": "detect-only" }`.
Populate `stages` from the per-pipeline capture; if `review_apps_enabled` is not
derivable, set it `false` and append a note to `live_metadata.capture_warnings`.

**Spaces** (`spaces.json` + `space-<space>.json` + `space-peerings-<space>.json` +
`space-trusted-ips-<space>.json` + `space-vpn-<space>.json`):
`resource_id: "space:{space_name}"`, `resource_type: "space"`, config per the schema —
`space_name`, `region`, `shield`, and `peering` filled from the peerings capture
(`detected: true` with `vpc_id`/`peer_cidr` when an active peering exists; this is
data Terraform discovery usually cannot see); `trusted_ip_ranges` = the CIDR list from
the trusted-ips capture (`[]` when the space has none, and `[]` with a
`live_metadata.capture_warnings` note when the capture failed, never omitted);
`vpn_connections` = one `{ "name", "public_ip" }` per connection from the VPN capture
(`[]` when none or when the command was skipped, again with a warning note).

All entries: `heroku_app` = owning app name, or `"unassociated"` for spaces and
pipelines. `source: "live"` on every entry this fragment contributes.

## Step 5: Output Contribution for the Assembler

The assembler (`discover-assemble.md`) owns the inventory's structure and the merge
with Terraform-sourced entries. This fragment contributes:

- **Resources:** all entries from Steps 2–4, each with `source: "live"`.
- **Apps:** the `apps[]` entries from Step 1.
- **Discovery sources:** contribute `"live"` to `metadata.discovery_sources`.
- **Confidence:** `"full"` when every capture for the selected apps has manifest
  status `ok`; `"reduced"` otherwise (with `confidence_note` naming what failed or
  was skipped).
- **`live_metadata`:**

```json
{
  "live_metadata": {
    "found": true,
    "captured_at": "2026-07-15T18:20:00Z",
    "apps_captured": 3,
    "apps_failed": 0,
    "capture_warnings": [],
    "limitations": ["formations scaled to zero are not visible to live discovery"]
  }
}
```

---

## Error Handling

| Error Category                                | Behavior                                                                |
| --------------------------------------------- | ----------------------------------------------------------------------- |
| `manifest.json` missing                       | Exit cleanly with no output (capture never ran)                         |
| Capture file named in manifest is missing     | Record warning, skip that capture, continue                             |
| Malformed JSON in a capture file              | Record warning, skip that file, continue                                |
| Unparseable `pg/redis/kafka` info text        | Keep the plan-only addon entry, record warning, continue                |
| Config capture contains values (not key list) | Discard the file entirely, record warning, continue — never copy values |

**Key principle:** partial results are better than no results. Any single capture
failure degrades confidence; it never halts the fragment.

---

## Scope Boundary

**This fragment covers parsing of `live-capture/` files ONLY.**

FORBIDDEN — Do NOT include ANY of:

- Running `heroku` (or any shell) commands — capture already happened in the main window
- Prompting the user
- AWS service names, recommendations, or equivalents
- Migration strategies, timelines, cost estimates, or effort estimates
- Merging or de-duplicating against Terraform-sourced entries — the assembler owns the merge

**Your ONLY job: turn raw CLI captures into inventory entries. Nothing else.**

After producing entries, the assembler handles merging into the final inventory; do
NOT update `.phase-status.json` from this fragment.
