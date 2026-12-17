# Data quality tables

This reference covers what is specific to the AWS Glue Data Quality export. Guidance shared by all three export families is in SKILL.md and is not repeated here: the export configuration call and CLI version, the `aws-catalog` bucket and its encryption, the KMS key policy, configure and read permissions, the Glue Data Catalog integration, and the read policy.

AWS Glue Data Quality can export its results to four Apache Iceberg tables in the `data_quality` namespace of the AWS managed S3 table bucket `aws-catalog` in your account and Region. Results from AWS Glue ETL jobs, Amazon EMR, and catalog-managed Data Quality runs land in the same tables, so you can query rule outcomes, profiles, distributions, and anomaly detection across runs and platforms with SQL, for example in Amazon Athena.

Prefer the tables over the per-run APIs (`GetDataQualityResult`, `ListDataQualityResults`) when the question spans many runs: "which rules failed most this month" is one `GROUP BY` instead of one API call per result.

## When to use these tables

| User intent | Use this skill? | Table / approach | Alternative |
|---|---|---|---|
| Failed rules, pass/fail rates, rule trends | **Yes** | `aws_data_quality_rule_results` | — |
| Column statistics (completeness, distinct count, ...) | **Yes** | `aws_data_quality_profiles` | — |
| Histogram or value-frequency bins for a column | **Yes** | `aws_data_quality_profiles_distributions` | — |
| Anomaly detection: was a value outside the predicted range | **Yes** | `aws_data_quality_observations` | — |
| Enable / disable the export, export errors, or rows missing from the tables | **Yes** | SKILL.md steps 1-3, then the data quality specifics and Troubleshooting below | — |
| Result of one known run, ad hoc, export not enabled | **Maybe** | — | `GetDataQualityResult` (no setup) |
| Author or tune a DQDL ruleset | **No** | — | Glue Data Quality documentation |
| Athena query history | **No** | — | `querying-aws-athena` |

## Setup specifics for data quality

### Data quality step 0: Check the Current Documentation First

Follow SKILL.md step 0. For data quality, also read:

- The AWS Glue Data Quality export page, when you find one through search.
- Table schemas and column values: the AWS Glue Data Quality S3 Tables export schema reference (search for it; it publishes at general availability). Use it before the Column reference below, which is a backup copy.

If the documentation doesn't mention `DataQuality` yet, use the commands in SKILL.md, which reflect the API model the export launches with.

### Data quality step 1: Check If Configured

Run SKILL.md step 1 and read the `DataQuality` object in the response:

- `DataQuality.S3TablesExport` is the setting: `ENABLED` or `DISABLED`.
- `DataQuality.S3TablesExportState.Status` is always the same as `S3TablesExport` for Data Quality. The enum also has `ENABLING`, `DISABLING` and `FAILED`, but those apply to the catalog metadata and lineage exports, not to Data Quality. So `ENABLED` here doesn't prove results are being written; check the tables (see Troubleshooting).
- No `DataQuality` object → the Data Quality export is not offered in this Region. Do not try to enable it; check the current documentation for the Regions where it's offered.
- An account that never configured any export gets `Assets` with `S3TablesExport` and `Status` both `DISABLED`, and no `S3TablesConfiguration`.

### Data quality step 2: Enable or Disable

The export is an account- and Region-level switch. Enabling turns on all four Data Quality tables for every Data Quality run in the account and Region. There is no per-job, per-table, or per-ruleset opt-in.

Use the `--data-quality` commands in SKILL.md step 2, including its encryption matching. Note that `--export-setting` turns on the catalog metadata export, not Data Quality, so it is never a fallback for this export.

After either call, run `get-data-catalog-export-configuration` to confirm `DataQuality.S3TablesExport`. The status changes as soon as the call succeeds; it does not show whether Data Quality has picked up the change yet (next constraint).

Constraints:

- You MUST tell the user that enabling does not backfill: only results produced after the change are exported, and disabling then re-enabling leaves a permanent gap.
- You MUST tell the user that the change reaches Data Quality asynchronously, with no guaranteed delay: for a while after the call, a run can still be omitted after enabling, or still be published after disabling. Do not promise a specific time.

**Customer managed KMS key.** Set up the key and its key policy as in SKILL.md step 2; Data Quality needs nothing extra. What is specific to Data Quality is what happens when a statement is missing:

Constraints:

- You MUST check for rows after enabling with a customer managed key. Glue does not check the service principal grants. If the writer or maintenance statement is missing, the enable still returns success, the status stays `ENABLED`, and Data Quality runs report `SUCCEEDED`, but the `data_quality` tables are never created and no rows appear.
- The same applies if the key policy loses either statement after the tables exist, for example when someone edits the policy later. The tables and their existing rows remain, runs still report `SUCCEEDED`, but new results stop appearing. If a user reports that rows stopped arriving on a bucket with a customer managed key, check the key policy before anything else.
- After the key policy is fixed, new results export normally without re-enabling. Results produced while the key policy was missing are not exported or backfilled automatically. Data Quality keeps them for 14 days: you MUST tell the user that, if they need those results exported, they should contact AWS Support within 14 days after fixing the key policy. Anything older than 14 days cannot be recovered.

### Data quality step 3: Verify Permissions

Use the configure and read permissions in SKILL.md step 3 and Security Considerations. The Data Quality export works without `s3tables:ListTables`, which only the catalog metadata export needs.

### Data quality step 4: Integrate with the Glue Data Catalog (one time)

Follow SKILL.md step 4.

## Tables

### Data quality step 5: Identify the Target Table

Query path in Athena:

```sql
"s3tablescatalog/aws-catalog"."data_quality"."<table>"
```

| Table | Contents | One row per |
|---|---|---|
| `aws_data_quality_rule_results` | Evaluated rules, outcome (`rule_result`: `PASS`, `FAIL`, `ERROR`), `evaluation_message`, `evaluated_metrics` | rule per run |
| `aws_data_quality_profiles` | Profiling statistics: `statistic_name`, `statistic_value` | statistic per run |
| `aws_data_quality_profiles_distributions` | Distribution bins: `bin_index` (zero-based), numeric `bin_lower_bound`/`bin_upper_bound`, categorical `bin_label`, `bin_count` | bin per distribution statistic per run |
| `aws_data_quality_observations` | Anomaly detection: `actual_value`, `expected_value`, predicted range `lower_bound`/`upper_bound`, `prediction_outcome`, `observation_message`, `recommended_rules` | observed statistic per run |

All four tables are append-only and partitioned by `identity(evaluation_context)`, `identity(platform)`, `day(stored_time)`. For column lists, types and column values (such as the `platform` values and the `evaluation_context` format for each platform), check the public AWS Glue Data Quality documentation first (data quality step 0). The column reference below is a backup copy for when the documentation isn't published yet.

**Relating rows to a run:**

| Run produced by | Columns |
|---|---|
| AWS Glue ETL job | `job_name`, `run_id` |
| Amazon EMR | `cluster_id`, `run_id` |
| Catalog-managed run | `catalog_id`, `database_name`, `table_name`, `run_id` |

**Joining tables.** `dq_result_id` links rows from the same Data Quality result across all four tables, but it is not unique per row: many rules, statistics and bins share one `dq_result_id`. Joining on it alone multiplies rows. Use the full key for each pair:

| Tables | Join on |
|---|---|
| `aws_data_quality_profiles` ↔ `aws_data_quality_profiles_distributions` | `dq_result_id`, `profile_id`, `statistic_id` |
| `aws_data_quality_profiles` ↔ `aws_data_quality_observations` | `dq_result_id`, `statistic_id` |
| `aws_data_quality_rule_results` ↔ any other table | `dq_result_id` only. Aggregate one side to one row per `dq_result_id` first (for example, count failed rules), then join |

You MUST NOT join the tables on `dq_result_id` alone unless one side has been reduced to one row per `dq_result_id`.

**Statistic names differ between tables.** `aws_data_quality_profiles` uses the bare statistic name (`Minimum`, `RowCount`), while `aws_data_quality_observations` qualifies it with its scope (`Column.amount.Minimum`, `Dataset.*.RowCount`). Join or match statistics across these tables on `statistic_id`, not on `statistic_name`. When filtering observations by name, use the qualified form.

`platform` and `evaluation_context` let you compare across execution platforms and evaluated assets. Check the actual values with `SELECT DISTINCT platform ...` rather than guessing them.

## Query

### Data quality step 6: Query

Constraints:

- You MUST take column names and column values used in filters (for example `rule_result` outcomes, `platform` values, `prediction_outcome` values) from the public AWS Glue Data Quality documentation first (data quality step 0), and confirm them on live data with `SELECT DISTINCT <column> ...` when in doubt. The values in the examples below are a backup and can change.
- You MUST filter on `stored_time` to prune the `day(stored_time)` partition. You SHOULD also filter on `platform` or `evaluation_context` when the question allows.
- Run the query without stopping to confirm the work group. Use the work group and result location the user gave; otherwise use the work group's own result location (`primary` unless the user named another). Ask only when no result location is available. Afterwards, state the work group, result location and query you used. You SHOULD prefer a work group that encrypts results with SSE-KMS, because results can contain rule expressions, evaluation messages, and table identifiers; if the one you used doesn't, say so.
- You MUST tell the user the tables are append-only and service-managed: do not `INSERT`, `UPDATE`, or `DELETE`.
- When substituting a user-supplied value (job name, table name, ruleset name) into SQL, validate its shape or pass it as an Athena execution parameter (`?`) instead of string-interpolating it.

**Failed rules for a Glue job, last 7 days:**

```sql
SELECT rule_name, evaluation_message, evaluated_rule, run_id, started_time
FROM "s3tablescatalog/aws-catalog"."data_quality"."aws_data_quality_rule_results"
WHERE job_name = ?
  AND rule_result = 'FAIL'
  AND stored_time >= current_timestamp - INTERVAL '7' DAY
ORDER BY stored_time DESC
```

**Pass/fail rate by ruleset and platform, last 30 days:**

```sql
SELECT ruleset_name, platform,
       COUNT(*) AS rules_evaluated,
       SUM(CASE WHEN rule_result = 'PASS' THEN 1 ELSE 0 END) AS passed,
       SUM(CASE WHEN rule_result = 'FAIL' THEN 1 ELSE 0 END) AS failed,
       SUM(CASE WHEN rule_result = 'ERROR' THEN 1 ELSE 0 END) AS errored
FROM "s3tablescatalog/aws-catalog"."data_quality"."aws_data_quality_rule_results"
WHERE stored_time >= current_timestamp - INTERVAL '30' DAY
GROUP BY ruleset_name, platform
ORDER BY failed DESC
```

For AWS Glue ETL and Amazon EMR runs, `ruleset_name` holds the run's evaluation context, not a ruleset name, so this query groups those runs by evaluation context. Check the public documentation for how `ruleset_name` and `evaluation_context` are set on each platform.

**Most frequently failing rules:**

```sql
SELECT ruleset_name, rule_name, COUNT(*) AS failures, MAX(stored_time) AS last_failure
FROM "s3tablescatalog/aws-catalog"."data_quality"."aws_data_quality_rule_results"
WHERE rule_result = 'FAIL'
  AND stored_time >= current_timestamp - INTERVAL '30' DAY
GROUP BY ruleset_name, rule_name
ORDER BY failures DESC
LIMIT 25
```

**Anomaly detection: observed value against the predicted range:**

```sql
SELECT stored_time, run_id, statistic_name, column_name,
       actual_value, expected_value, lower_bound, upper_bound,
       prediction_outcome, observation_message
FROM "s3tablescatalog/aws-catalog"."data_quality"."aws_data_quality_observations"
WHERE table_name = ?
  AND stored_time >= current_timestamp - INTERVAL '30' DAY
ORDER BY stored_time
```

**Profile statistic over time for one column:**

```sql
SELECT date_trunc('day', stored_time) AS day, statistic_name, AVG(statistic_value) AS value
FROM "s3tablescatalog/aws-catalog"."data_quality"."aws_data_quality_profiles"
WHERE table_name = ? AND column_name = ?
  AND stored_time >= current_timestamp - INTERVAL '14' DAY
GROUP BY 1, 2
ORDER BY 1, 2
```

**Distribution bins from the latest run of a column:**

```sql
SELECT bin_index, bin_label, bin_lower_bound, bin_upper_bound, bin_count
FROM "s3tablescatalog/aws-catalog"."data_quality"."aws_data_quality_profiles_distributions"
WHERE table_name = ? AND column_name = ?
  AND stored_time >= current_timestamp - INTERVAL '7' DAY
  AND run_id = (
    SELECT max_by(run_id, stored_time)
    FROM "s3tablescatalog/aws-catalog"."data_quality"."aws_data_quality_profiles_distributions"
    WHERE table_name = ? AND column_name = ?
      AND stored_time >= current_timestamp - INTERVAL '7' DAY)
ORDER BY bin_index
```

Numeric bins use `bin_lower_bound`/`bin_upper_bound` (stored as strings; cast before comparing). The first and last numeric bins are open-ended: their bounds are `-Infinity` and `Infinity`, which `CAST(... AS DOUBLE)` accepts. Categorical bins use `bin_label` and leave the bounds empty.

The distributions table only gets rows from runs whose ruleset includes a `Distribution` analyzer, for example `Analyzers = [ Distribution "amount" with bins = 10, Distribution "status" ]`. Other analyzers, including `AllStatistics`, don't produce bins, and the table isn't created until the first run with a `Distribution` analyzer is exported. The matching row in `aws_data_quality_profiles` has `statistic_name = 'Distribution'`.

**Failed-rule count next to row-count anomalies, per result** (rule results aggregated first, so the join doesn't multiply rows):

```sql
WITH failures AS (
  SELECT dq_result_id, COUNT(*) AS failed_rules
  FROM "s3tablescatalog/aws-catalog"."data_quality"."aws_data_quality_rule_results"
  WHERE rule_result = 'FAIL'
    AND stored_time >= current_timestamp - INTERVAL '7' DAY
  GROUP BY dq_result_id
)
SELECT o.dq_result_id, o.run_id, o.statistic_name, o.actual_value,
       o.lower_bound, o.upper_bound, o.prediction_outcome,
       COALESCE(f.failed_rules, 0) AS failed_rules
FROM "s3tablescatalog/aws-catalog"."data_quality"."aws_data_quality_observations" o
LEFT JOIN failures f ON f.dq_result_id = o.dq_result_id
WHERE o.table_name = ?
  AND o.stored_time >= current_timestamp - INTERVAL '7' DAY
ORDER BY o.stored_time DESC
```

Anomaly detection runs asynchronously, so a result's observations can arrive later than its rule results, profiles and distributions. A query run soon after a run finishes can find rule results with no observations yet. This example starts from observations, so such runs are simply left out. To list every run, including ones whose observations haven't arrived, start from the rule results and `LEFT JOIN` the observations, and treat a missing observation as "not yet delivered", not as "no anomaly".

## Platform Requirements

- **AWS Glue ETL jobs:** results are exported only from AWS Glue version 6 or later, using the Data Quality transform from the required import. Python: import from `awsdataquality.transforms`. Scala: import `software.amazon.dataquality.EvaluateDataQuality`. A job on an earlier version, or using a different import, runs normally but its results do not appear in the tables.
- **Amazon EMR and catalog-managed runs:** export after the account and Region setting is enabled.

## Key Behaviors

- One account- and Region-level setting controls all four tables.
- No backfill: only results produced after enabling are exported.
- Configuration changes reach Data Quality asynchronously.
- Tables are append-only; disabling keeps published rows.
- Each result is written exactly once, so counts need no de-duplication. The time for a result to appear after its run finishes varies. Observations come from asynchronous anomaly detection and can arrive after the other three tables.
- Dropping a table permanently deletes its data. Re-enable the export to resume writing.
- The Data Quality export isn't offered in every Region. Get leaves out the `DataQuality` member where it isn't.

## Troubleshooting

Shared errors (CLI version, encryption conflicts, KMS key and permission errors, the reserved bucket name, read access) are in SKILL.md Troubleshooting. These are specific to data quality:

| Error / symptom | Cause | Fix |
|---|---|---|
| Status `ENABLED` and runs `SUCCEEDED`, but the `data_quality` tables don't exist, bucket uses a customer managed key | Key policy is missing the `systemtables.catalog.amazonaws.com` encrypt/decrypt statement or the `maintenance.s3tables.amazonaws.com` statement. Glue doesn't check these at enable, and the Data Quality status never shows `FAILED` | Add the statements (data quality step 2). New results export normally without re-enabling. Results from the broken window are not backfilled automatically; contact AWS Support within 14 days to have them exported |
| Tables exist, but new results stopped appearing, bucket uses a customer managed key | The key policy lost the `systemtables.catalog.amazonaws.com` or `maintenance.s3tables.amazonaws.com` statement after the tables were created. Runs still report `SUCCEEDED` and the status stays `ENABLED` | Restore the statements (data quality step 2). New results export without re-enabling. Results from the gap are not backfilled automatically; contact AWS Support within 14 days to have them exported |
| Rule results for a run are present, but its observations are not | Anomaly detection writes observations asynchronously, after the other tables | Wait and query again. Don't read a missing observation as "no anomaly" |
| Glue job results missing while other runs appear | Job is below Glue 6, or does not use the required Data Quality import | Upgrade to Glue 6+ and use `awsdataquality.transforms` (Python) or `software.amazon.dataquality.EvaluateDataQuality` (Scala) |
| A run that just finished is missing, export enabled earlier | Delivery time varies | Wait and query again; each result is written exactly once, so it will not be duplicated later |
| A run right after enabling is missing | The change has not yet reached Data Quality (the status shows `ENABLED` right away regardless) | Expected; later runs are exported. No backfill |
| Results still published right after disabling | Change not yet propagated | Expected; stops shortly |
| Older results missing | Export only covers results after enablement | Expected; use `GetDataQualityResult` for earlier runs |
| `aws_data_quality_profiles_distributions` doesn't exist or has no rows, while the other three tables do | No exported run used a `Distribution` analyzer | Add a `Distribution "<column>"` analyzer to the ruleset; bins appear from the next run onward |
| `CATALOG_NOT_FOUND` / table not found in Athena for a `data_quality` table | The tables were never created (see the key policy row above), or the causes in SKILL.md Troubleshooting | Check the key policy, then SKILL.md Troubleshooting |

## Data quality security notes

### Least-Privilege Read Access

Use the read access in SKILL.md Security Considerations, for the account's access mode, with `data_quality` as the only namespace. This bucket also holds catalog asset and lineage exports, so don't grant the whole bucket.

### Data Sensitivity

Exported results can contain rule expressions, evaluation messages, column and table identifiers, and the execution role ARN. Share them only with intended readers, through IAM or Lake Formation (table-, column-, and row-level permissions). Do not paste raw result rows into tickets or logs without removing sensitive values.

### Audit Trail

In addition to the CloudTrail setup in SKILL.md, consider an EventBridge rule that notifies the owning team when the export configuration changes, delivered to an encrypted SNS topic with authorized subscribers only.

## Additional Resources

- [AWS Glue Data Quality](https://docs.aws.amazon.com/glue/latest/dg/glue-data-quality.html)

## Column reference (backup)

**Check the public documentation first.** The AWS Glue Data Quality documentation is the source of truth for these schemas, column types, nullability and column values (for example the `platform` values and the `evaluation_context` format for each platform). Before relying on a column below, search for and read the current Data Quality S3 Tables export schema reference (with `aws___search_documentation` and `aws___read_documentation` when the AWS MCP server is available). If it differs from this file, follow the documentation and tell the user this file may be out of date.

This file is a backup for when the public documentation is not available yet (the schema reference publishes when the feature becomes generally available). To see the schema actually registered in an account, read the live table:

```bash
aws glue get-table --catalog-id "<ACCOUNT>:s3tablescatalog/aws-catalog" \
  --database-name data_quality --name <table> --region <REGION>
```

Every table is partitioned by `identity(evaluation_context)`, `identity(platform)`, `day(stored_time)`. In the **Can be null?** column, `Y` means the value may be null when the field does not apply to that run or is unavailable (for example `job_name` for a run that is not an AWS Glue ETL job, or `cluster_id` outside Amazon EMR); `N` means the value is always present. For map and list columns, nullability applies to the column itself; map values and list elements may also be null.

## aws_data_quality_rule_results

One row describes one evaluated rule. rule_result contains an outcome such as PASS, FAIL, or ERROR. evaluated_metrics records the metrics used for that evaluation.

| Column | Type | Can be null? |
|---|---|---|
| `schema_version` | `STRING` | Y |
| `evaluation_context` | `STRING` | N |
| `platform` | `STRING` | N |
| `dimensions` | `map<string,string>` | Y |
| `dq_result_id` | `STRING` | N |
| `run_id` | `STRING` | N |
| `cluster_id` | `STRING` | Y |
| `job_name` | `STRING` | Y |
| `rule_name` | `STRING` | Y |
| `rule_description` | `STRING` | Y |
| `rule_result` | `STRING` | Y |
| `evaluation_message` | `STRING` | Y |
| `evaluated_rule` | `STRING` | Y |
| `evaluated_metrics` | `map<string,double>` | Y |
| `labels` | `map<string,string>` | Y |
| `evaluation_level` | `STRING` | Y |
| `columns_referenced` | `list<string>` | Y |
| `column_name` | `STRING` | Y |
| `catalog_id` | `STRING` | Y |
| `database_name` | `STRING` | Y |
| `table_name` | `STRING` | Y |
| `ruleset_name` | `STRING` | N |
| `descriptors` | `map<string,string>` | Y |
| `execution_role_arn` | `STRING` | Y |
| `evaluation_run_mode` | `STRING` | Y |
| `data_quality_evaluation_config` | `STRING` | Y |
| `account_id` | `STRING` | Y |
| `region_name` | `STRING` | Y |
| `started_time` | `TIMESTAMPTZ` | Y |
| `completed_time` | `TIMESTAMPTZ` | Y |
| `stored_time` | `TIMESTAMPTZ` | N |

## aws_data_quality_profiles

One row describes one profiling statistic. statistic_name identifies the statistic, statistic_value holds its numeric value, and referenced_datasets identifies additional dataset aliases when applicable.

| Column | Type | Can be null? |
|---|---|---|
| `schema_version` | `STRING` | Y |
| `evaluation_context` | `STRING` | N |
| `platform` | `STRING` | N |
| `profile_id` | `STRING` | N |
| `dq_result_id` | `STRING` | N |
| `dimensions` | `map<string,string>` | Y |
| `run_id` | `STRING` | N |
| `cluster_id` | `STRING` | Y |
| `job_name` | `STRING` | Y |
| `statistic_id` | `STRING` | Y |
| `statistic_name` | `STRING` | Y |
| `statistic_value` | `DOUBLE` | Y |
| `evaluation_level` | `STRING` | Y |
| `columns_referenced` | `list<string>` | Y |
| `column_name` | `STRING` | Y |
| `referenced_datasets` | `list<string>` | Y |
| `statistic_properties` | `map<string,string>` | Y |
| `catalog_id` | `STRING` | Y |
| `database_name` | `STRING` | Y |
| `table_name` | `STRING` | Y |
| `ruleset_name` | `STRING` | N |
| `descriptors` | `map<string,string>` | Y |
| `execution_role_arn` | `STRING` | Y |
| `evaluation_run_mode` | `STRING` | Y |
| `data_quality_evaluation_config` | `STRING` | Y |
| `account_id` | `STRING` | Y |
| `region_name` | `STRING` | Y |
| `started_time` | `TIMESTAMPTZ` | Y |
| `completed_time` | `TIMESTAMPTZ` | Y |
| `stored_time` | `TIMESTAMPTZ` | N |

## aws_data_quality_profiles_distributions

One row describes one distribution bin. bin_index is zero-based. Numeric bins use bin_lower_bound and bin_upper_bound; categorical bins use bin_label.

| Column | Type | Can be null? |
|---|---|---|
| `schema_version` | `STRING` | Y |
| `evaluation_context` | `STRING` | N |
| `platform` | `STRING` | N |
| `run_id` | `STRING` | N |
| `cluster_id` | `STRING` | Y |
| `job_name` | `STRING` | Y |
| `profile_id` | `STRING` | N |
| `dq_result_id` | `STRING` | N |
| `dimensions` | `map<string,string>` | Y |
| `statistic_id` | `STRING` | Y |
| `column_name` | `STRING` | Y |
| `data_type` | `STRING` | Y |
| `num_bins` | `INT` | Y |
| `bin_index` | `INT` | Y |
| `bin_label` | `STRING` | Y |
| `bin_lower_bound` | `STRING` | Y |
| `bin_upper_bound` | `STRING` | Y |
| `bin_count` | `LONG` | Y |
| `evaluation_level` | `STRING` | Y |
| `columns_referenced` | `list<string>` | Y |
| `catalog_id` | `STRING` | Y |
| `database_name` | `STRING` | Y |
| `table_name` | `STRING` | Y |
| `ruleset_name` | `STRING` | N |
| `descriptors` | `map<string,string>` | Y |
| `execution_role_arn` | `STRING` | Y |
| `evaluation_run_mode` | `STRING` | Y |
| `data_quality_evaluation_config` | `STRING` | Y |
| `account_id` | `STRING` | Y |
| `region_name` | `STRING` | Y |
| `started_time` | `TIMESTAMPTZ` | Y |
| `completed_time` | `TIMESTAMPTZ` | Y |
| `stored_time` | `TIMESTAMPTZ` | N |

## aws_data_quality_observations

One row describes one observed statistic. The predicted range is in lower_bound and upper_bound. Compare actual_value with expected_value and use prediction_outcome and observation_message to interpret the result.

| Column | Type | Can be null? |
|---|---|---|
| `schema_version` | `STRING` | Y |
| `evaluation_context` | `STRING` | N |
| `platform` | `STRING` | N |
| `run_id` | `STRING` | N |
| `cluster_id` | `STRING` | Y |
| `job_name` | `STRING` | Y |
| `dq_result_id` | `STRING` | N |
| `dimensions` | `map<string,string>` | Y |
| `statistic_id` | `STRING` | Y |
| `statistic_name` | `STRING` | Y |
| `lower_bound` | `DOUBLE` | Y |
| `upper_bound` | `DOUBLE` | Y |
| `expected_value` | `DOUBLE` | Y |
| `actual_value` | `DOUBLE` | Y |
| `recommended_rules` | `list<string>` | Y |
| `observation_message` | `STRING` | Y |
| `training_input` | `STRING` | Y |
| `training_status` | `STRING` | Y |
| `prediction_outcome` | `STRING` | Y |
| `observation_mode` | `STRING` | Y |
| `evaluation_level` | `STRING` | Y |
| `columns_referenced` | `list<string>` | Y |
| `column_name` | `STRING` | Y |
| `catalog_id` | `STRING` | Y |
| `database_name` | `STRING` | Y |
| `table_name` | `STRING` | Y |
| `descriptors` | `map<string,string>` | Y |
| `execution_role_arn` | `STRING` | Y |
| `account_id` | `STRING` | Y |
| `region_name` | `STRING` | Y |
| `started_time` | `TIMESTAMPTZ` | Y |
| `completed_time` | `TIMESTAMPTZ` | Y |
| `stored_time` | `TIMESTAMPTZ` | N |
