# Lineage table

`"s3tablescatalog/aws-catalog"."lineage"."events"`: one row per OpenLineage run event. It's an event log, so rows accumulate over time.

## Columns

| Column | Type | Notes |
|---|---|---|
| `event_time` | timestamptz | When the event happened. Filter on it to bound the scan |
| `event_type_enum` | string | For example `COMPLETE` |
| `event_format_enum` | string | For example `OPENLINEAGE_RUN_EVENT` |
| `event_subject_id` | string | Identifier of the event's subject |
| `ingestion_time` | timestamptz | When the row was exported |
| `schema_version` | string |  |
| `producer` | string |  |
| `run_id` | string |  |
| `job_id` | string | Identifies the producer and target, for example `glue_crawler.<CrawlerName>/<database>.<table>` or `glue_manual.<database>.<table>` |
| `parent_run_id` | string |  |
| `parent_job_id` | string |  |
| `root_run_id` | string |  |
| `root_job_id` | string |  |
| `input_dataset_ids` | `array<string>` | Full dataset identifiers: **Glue tables as table ARNs** (`arn:aws:glue:<region>:<account>:table/<database>/<table>`), storage as **S3 paths** (`s3://bucket/prefix`) |
| `input_columns_accessed` | `map<string,array<string>>` | Column-level access per dataset, when the producer reports it |
| `output_dataset_ids` | `array<string>` | Same identifier formats as `input_dataset_ids` |
| `output_columns_accessed` | `map<string,array<string>>` | Column-level access per dataset, when the producer reports it |
| `execution_role` | string |  |
| `submitted_by` | string |  |
| `on_behalf_of` | string |  |
| `on_behalf_of_type` | string |  |
| `query_text` | string |  |
| `statement_type` | string |  |
| `metrics` | map<string,double> |  |
| `error_message` | string | Set when the run failed |
| `account_id` | string |  |
| `region_name` | string |  |
| `platform` | string |  |
| `platform_resource_id` | string |  |
| `platform_run_id` | string |  |
| `tags` | map<string,string> |  |
| `event_payload_json` | string | The raw OpenLineage event |

**Constraints:**

- Match datasets by their full identifier, never a bare table name. Find the identifier first, for example from `glue.tables.id` (references/assets.md), or by searching `output_dataset_ids` with `any_match(output_dataset_ids, x -> x LIKE '%/<database>/<table>')`.
- Use `DISTINCT` on the result. Repeated runs of a job produce repeated edges, and event delivery can repeat.
- Rows only appear for runs whose producer emits lineage. If one job is missing while others (for example, crawlers) appear, that job isn't emitting lineage events. Check its lineage settings and type before suspecting the export.
- **Don't promise either way** whether runs from before the export was enabled will appear.

## Example queries

**Upstream datasets of a table** (one row per upstream dataset and job; drop `job_id` for one row per upstream dataset)

```sql
SELECT DISTINCT u.upstream, e.job_id
FROM "s3tablescatalog/aws-catalog"."lineage"."events" e
CROSS JOIN UNNEST(e.input_dataset_ids) AS u(upstream)
WHERE contains(e.output_dataset_ids, ?)          -- the table ARN
  AND e.event_time >= current_timestamp - INTERVAL '90' DAY
```

**Downstream impact, including indirect dependents:**

```sql
WITH RECURSIVE downstream(dataset_id, job_id, depth) AS (
  SELECT DISTINCT o.out, e.job_id, 1
  FROM "s3tablescatalog/aws-catalog"."lineage"."events" e
  CROSS JOIN UNNEST(e.output_dataset_ids) AS o(out)
  WHERE contains(e.input_dataset_ids, ?)          -- the starting table ARN
  UNION ALL
  SELECT o.out, e.job_id, d.depth + 1
  FROM downstream d
  JOIN "s3tablescatalog/aws-catalog"."lineage"."events" e ON contains(e.input_dataset_ids, d.dataset_id)
  CROSS JOIN UNNEST(e.output_dataset_ids) AS o(out)
  WHERE d.depth < 5
)
SELECT dataset_id, job_id, MIN(depth) AS depth FROM downstream GROUP BY 1, 2 ORDER BY depth
```

Keep a depth limit: lineage graphs can contain cycles. If the engine doesn't support recursive CTEs, iterate one level at a time.

**Runs of a job last week:**

```sql
SELECT event_time, run_id, event_type_enum, input_dataset_ids, output_dataset_ids, error_message
FROM "s3tablescatalog/aws-catalog"."lineage"."events"
WHERE job_id LIKE ?                                -- for example '%nightly_etl%'
  AND event_time >= current_timestamp - INTERVAL '7' DAY
ORDER BY event_time
```
