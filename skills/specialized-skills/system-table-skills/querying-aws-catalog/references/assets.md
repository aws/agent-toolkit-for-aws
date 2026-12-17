# Catalog asset tables

Catalog assets are exported to the `aws-catalog` bucket, **one namespace per service and one table per asset type**:

- `glue`: Glue Data Catalog assets.
- `catalog_metadata`: business metadata (glossaries, terms, forms, reference links).
- Other services' assets in their own namespaces, for example `dynamodb.tables`, `redshift.*`, `sagemakerai.*`, `s3tables.*`.

A namespace or table appears only after that kind of asset exists and the owning service publishes it, so list what exists before querying (SKILL.md step 5).

Path in Athena: `"s3tablescatalog/aws-catalog"."<namespace>"."<table>"`.

## Current state, not history

- **One row per asset.** Each write replaces the asset's row (an Iceberg equality delete plus an insert), and deleting the asset removes the row. Athena and Spark apply the deletes, so you see one row per asset.
- **Recent changes:** use time travel, `FOR TIMESTAMP AS OF <timestamp>`, inside the table's snapshot retention window. Read that window from the table's maintenance configuration instead of assuming a value; `maxSnapshotAgeHours` is how far back time travel can reach:

  ```bash
  aws s3tables get-table-maintenance-configuration --table-bucket-arn arn:aws:s3tables:<REGION>:<ACCOUNT>:bucket/aws-catalog \
    --namespace <NAMESPACE> --name <TABLE> --region <REGION> \
    --query 'configuration.icebergSnapshotManagement.settings.icebergSnapshotManagement'
  ```

  - You MUST NOT present time travel as an audit trail.
  - You MUST NOT tell users they can extend the window.
  - For who changed what, or anything older, use AWS CloudTrail.
- **There is no `created_by` or `updated_by` column.**

## Columns

Use the columns listed here. Every asset table (the `glue` tables except `table_columns`, `catalog_metadata.reference_links`, and other services' asset tables) has these shared columns: `id` (string; the asset identifier, an ARN for Glue assets), `ingestion_time` (timestamptz), `update_time` (timestamptz), `schema_version` (string), `created_time` (timestamptz), `name` and `description` (string; the **business** name and description), and `resource_name` and `resource_description` (string; the **technical** ones).

The `aws-catalog` bucket is already per Region, so don't filter on `region_name`: it can be empty, and filtering on it silently drops those assets.

### glue namespace

| Table | Columns in addition to the shared ones |
|---|---|
| `tables` | `region_name` (string), `data_format` (string), `data_location` (string), `format` (string), `type` (string), `database_name` (string), `input_format` (string), `lake_formation_registration_enum` (string), `materialized_view_status_enum` (string), `multi_dialect_view_status_enum` (string), `output_format` (string), `owner` (string), `retention` (int), `serde_library` (string) |
| `table_columns` | `asset_id` (string), `column_name` (string), `description` (string; the column's description), `type` (string), `is_partition_key` (boolean) |
| `databases` | `database_type_enum` (string), `location` (string), `database_identifier` (string), `glue_database_type_enum` (string), `federated_source_federated_connection_type` (string), `federated_source_federated_identifier` (string), `resource_link_target_catalog_id` (string), `resource_link_target_database_name` (string), `resource_link_target_region` (string) |
| `catalogs` | `catalog_type_enum` (string), `location` (string), `parent_catalog_id` (string), `root_catalog_id` (string), `catalog_identifier` (string), `glue_catalog_type_enum` (string), `federated_source_federated_connection_type` (string), `federated_source_federated_identifier` (string), `resource_link_target_catalog_id` (string), `resource_link_target_database_name` (string), `resource_link_target_region` (string) |
| `registries` | `status_enum` (string) |

`glue.table_columns` has one row per column. Of the shared columns it has only `ingestion_time` and `schema_version`; its `description` is the column's own description, and its `asset_id` is the table's `id`.

### catalog_metadata namespace

| Table | All columns |
|---|---|
| `glossaries` | `id` (string), `ingestion_time` (timestamptz), `schema_version` (string), `description` (string), `name` (string), `status_enum` (string) |
| `glossary_terms` | `id` (string), `ingestion_time` (timestamptz), `schema_version` (string), `glossary_id` (string), `long_description` (string), `name` (string), `short_description` (string), `status_enum` (string) |
| `associated_glossary_terms` | `ingestion_time` (timestamptz), `schema_version` (string), `asset_id` (string), `glossary_term_id` (string) |
| `item_associated_glossary_terms` | `ingestion_time` (timestamptz), `schema_version` (string), `asset_id` (string), `iterable_form_name` (string), `item_name` (string), `glossary_term_id` (string) |
| `attachments` | `ingestion_time` (timestamptz), `schema_version` (string), `asset_id` (string), `attachment_name` (string), `form_type_id` (string), `content_json` (string) |
| `item_attachments` | `ingestion_time` (timestamptz), `schema_version` (string), `asset_id` (string), `iterable_form_name` (string), `item_name` (string), `attachment_name` (string), `form_type_id` (string), `content_json` (string) |
| `reference_links` | `id` (string), `ingestion_time` (timestamptz), `update_time` (timestamptz), `schema_version` (string), `name` (string), `description` (string), `resource_name` (string), `resource_description` (string), `created_time` (timestamptz), `region_name` (string), `uri` (string) |

`content_json` is a JSON string: custom form content, or for `relatedTo` the linked asset ids (below).

**How reference links relate to assets:**

- They use the `relatedTo` attachment, stored in `attachments` as a row with `attachment_name = 'relatedTo'` and `form_type_id = 'amazon::RelatedTo'`.
- `asset_id` is the asset that carries the link, for example a table ARN.
- `content_json` is `{"assetIdentifiers": ["<link id>", ...]}`.
- Unnest the array and match on exact `id` equality. Link IDs can share prefixes, so `LIKE` or substring matches over-count.
- An empty array means the asset currently has no links.

## Example queries

**Tables per database and format:**

```sql
SELECT database_name, format, COUNT(*) AS tables
FROM "s3tablescatalog/aws-catalog"."glue"."tables"
GROUP BY database_name, format
ORDER BY tables DESC
```

**Tables missing a description or owner, with undocumented column counts:**

```sql
SELECT t.database_name, t.resource_name AS table_name,
       t.description IS NULL OR t.description = '' AS missing_description,
       t.owner IS NULL OR t.owner = '' AS missing_owner,
       COUNT_IF(c.column_name IS NOT NULL AND (c.description IS NULL OR c.description = '')) AS undocumented_columns
FROM "s3tablescatalog/aws-catalog"."glue"."tables" t
LEFT JOIN "s3tablescatalog/aws-catalog"."glue"."table_columns" c ON c.asset_id = t.id
GROUP BY 1, 2, 3, 4
HAVING bool_or(t.description IS NULL OR t.description = '') OR bool_or(t.owner IS NULL OR t.owner = '')
    OR COUNT_IF(c.column_name IS NOT NULL AND (c.description IS NULL OR c.description = '')) > 0
ORDER BY 1, 2
```

**Assets created in the last 30 days, across namespaces** (list the tables first, then add one branch per asset table)

```sql
SELECT 'glue.tables' AS asset_type, id, coalesce(name, resource_name) AS name, created_time
FROM "s3tablescatalog/aws-catalog"."glue"."tables" WHERE created_time >= current_timestamp - INTERVAL '30' DAY
UNION ALL
SELECT 'glue.databases', id, coalesce(name, resource_name), created_time
FROM "s3tablescatalog/aws-catalog"."glue"."databases" WHERE created_time >= current_timestamp - INTERVAL '30' DAY
ORDER BY created_time DESC
```

**Asset counts by type** use the same `UNION ALL` pattern, with `COUNT(*)` per asset table.

**Reference links that are https, and the tables they are attached to:**

```sql
WITH rel AS (
  SELECT a.asset_id, link_id
  FROM "s3tablescatalog/aws-catalog"."catalog_metadata"."attachments" a
  CROSS JOIN UNNEST(CAST(json_extract(a.content_json, '$.assetIdentifiers') AS ARRAY(VARCHAR))) AS u(link_id)
  WHERE a.attachment_name = 'relatedTo'
)
SELECT l.id AS link, l.uri, t.database_name, t.resource_name AS table_name
FROM "s3tablescatalog/aws-catalog"."catalog_metadata"."reference_links" l
JOIN rel ON rel.link_id = l.id
LEFT JOIN "s3tablescatalog/aws-catalog"."glue"."tables" t ON t.id = rel.asset_id
WHERE l.uri LIKE 'https://%'
```

**Assets carrying a glossary term:**

```sql
SELECT gt.name AS term, a.asset_id
FROM "s3tablescatalog/aws-catalog"."catalog_metadata"."associated_glossary_terms" a
JOIN "s3tablescatalog/aws-catalog"."catalog_metadata"."glossary_terms" gt ON gt.id = a.glossary_term_id
WHERE gt.name = ?
```

**What changed in the last two days (time travel):**

```sql
SELECT coalesce(n.id, o.id) AS id, coalesce(n.resource_name, o.resource_name) AS table_name,
       o.description AS old_description, n.description AS new_description,
       o.owner AS old_owner, n.owner AS new_owner,
       CASE WHEN o.id IS NULL THEN 'added' WHEN n.id IS NULL THEN 'removed' ELSE 'changed' END AS change
FROM "s3tablescatalog/aws-catalog"."glue"."tables" n
FULL OUTER JOIN "s3tablescatalog/aws-catalog"."glue"."tables"
     FOR TIMESTAMP AS OF (current_timestamp - INTERVAL '2' DAY) o ON o.id = n.id
WHERE o.id IS NULL OR n.id IS NULL
   OR coalesce(o.description, '') <> coalesce(n.description, '')
   OR coalesce(o.owner, '') <> coalesce(n.owner, '')
```

This fails if the timestamp is older than the oldest retained snapshot. Say so, and suggest CloudTrail.
