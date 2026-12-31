# Quality Alarm Details

Read for `pass-rate` or `no-scoring`, and before changing monitoring under change-workflow.md.

## Establish the metric contract

Use [results-workflow.md](results-workflow.md) § Summary metric contract for the raw run-summary probe, dimension values and a range covering the configuration's last run. Fill `[METRIC_NAME]`, `[METRIC_NAMESPACE]` and `[QUALITY_DIMENSION_NAMES]` from the verified contract; put the dimension names in endpoint/configuration order. For `pass-rate`, a summary whose window had no rate declares no pass-rate metric: probe with ``and ispresent(`criterion_verdict.pass_rate`)`` added to the filter, and with no such summary in the range, wait for a run that has a rate.

Without a run summary, use a known publisher namespace with `aws cloudwatch list-metrics --namespace <namespace> --region <region> --max-items 100 --output json`. If the namespace is unknown, use `--recently-active PT3H` instead of `--namespace`; that approximates activity in the past three hours ([ListMetrics](https://docs.aws.amazon.com/AmazonCloudWatch/latest/APIReference/API_ListMetrics.html)). Retain series whose dimension values identify this endpoint and configuration, and show their names, namespaces and dimension names. Disclose the filter, 100-item cap and any continuation token; an empty or truncated result is incomplete. Ask the user to identify the intended metric or supply the publisher's exact name, namespace and dimension names, or wait for a run summary. Never guess them. Customer-supplied coordinates remain unverified until a matching publication is observed; disclose that before confirmation.

Use results-workflow.md's pass-rate definition and compare its counts with the emitted rate. For `no-scoring`, use threshold `0` and alarm-workflow.md § Choose the alarm kind for counts. Why scoring is absent belongs to Step 7C.

## Confirm missing data and namespace changes

Run the alarm workflow's exact-series `list-metrics` lookup. A point may take about 15 minutes to appear and a series can disappear from that listing after two weeks without a point ([ListMetrics](https://docs.aws.amazon.com/AmazonCloudWatch/latest/APIReference/API_ListMetrics.html); these bounds may change).

A verified run summary establishes coordinates even when listing is empty. An empty listing proves neither a different namespace nor a healthy endpoint. For an unlisted or customer-supplied series, explain that missing-data treatment can persist until the service publishes matching points. With `breaching`, this can enter `ALARM` before the first matching point and invoke enabled actions on that transition, including notifications that cannot be recalled. Older points and evaluation timing affect the result; do not promise a first-evaluation time. ⏸ Ask whether to create with that limitation or wait for verified publication.

For a replacement, read its existing namespace. Changing only that namespace to the confirmed coordinates needs a confirmation summary showing old → new and `[ALLOW_NAMESPACE_CHANGE]` `True`; the template still refuses changes to the metric, dimensions or comparison.

## Check alarms before changing monitoring

For a schedule or criteria change, pause or delete:

1. Establish the pass-rate and scored-count coordinates through the contract above and inspect their published namespaces.
2. Query `aws cloudwatch describe-alarms-for-metric --namespace <namespace> --metric-name <metric> --dimensions <pair> --region <region>` for every established coordinate pair.
3. Use [directory-management](../../../directory-management/overview.md) § Run Log's `list` command with `--project-dir <project-dir> --kind artifact`. Select alarm ARNs and recorded definitions identifying this endpoint/configuration regardless of step or namespace, then read those names too.

Report the coordinate pairs checked. A missing contract, denied lookup or unreadable recorded alarm leaves the check incomplete: say **alarms not fully checked**. Neither one empty lookup nor `list-metrics` proves no older alarm exists.

## When scoring stops

Read each alarm's missing-data policy and evaluation counts before pausing or deleting monitoring. Apply § Confirm missing data and namespace changes for the consequence of missing points. Apply the alarm workflow's notification and approval choices before changing or deleting an alarm.
