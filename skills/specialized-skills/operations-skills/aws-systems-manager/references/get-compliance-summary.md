# Get Compliance Summary

## Overview
This skill identifies and summarizes the compliance of a customer's managed nodes, either based on a provided patch group or specified instances. If a patch group is provided, first, a request is made to `DescribePatchGroupState`, which provides a high-level overview of the compliance status. To obtain the instances within the patch group, a request is made to `DescribeInstancePatchStatesForPatchGroup`. Next, a request is made to `ListResourceComplianceSummaries`, filtering for top non-compliant instances. If an instance or list of instances is provided, first a request is made to `DescribeInstancePatchStates` and then a request is made to `ListResourceComplianceSummaries` using the same instances provided, filtering for top non-compliant instances. For both use cases of if a patch group or specific instances are provided, the response values from both requests are then used to provide a digestible summary of the compliance status of customer managed nodes.

## Usage

Use this skill when:

- The customer wants to understand the compliance of their instances in a patch group
- The customer wants to identify the compliance status of their managed nodes
- The customer is troubleshooting patch compliance issues and wishes to gain a summarized report of compliance

## Instructions

### Prerequisites

Before executing the skill, the customer must provide at minimum:

- **Patch Group** OR **Instance ID(s)** — Either a patch group name or one or more specific instance IDs
- **Region** — The region the instances live in

If the customer provides a **patch group**, follow Steps 1–4.
If the customer provides **specific instance IDs** (without a patch group), skip to Step 1B.

### Step 1: Get Patch Group Compliance State

Call `DescribePatchGroupState` to get the high-level compliance overview for the patch group:

```bash
aws ssm describe-patch-group-state \
  --patch-group '<customer-provided-patch-group>' \
  --region '<region>'
```

From the response, extract:

- `Instances` — Total number of instances in the patch group
- `InstancesWithInstalledPatches` — Count of instances with patches installed
- `InstancesWithInstalledOtherPatches` — Count with patches installed outside the baseline
- `InstancesWithInstalledPendingRebootPatches` — Count pending reboot
- `InstancesWithInstalledRejectedPatches` — Count with rejected patches installed
- `InstancesWithMissingPatches` — Count with missing patches
- `InstancesWithFailedPatches` — Count with failed patches
- `InstancesWithNotApplicablePatches` — Count with non-applicable patches

### Step 1B: Get Compliance for Specific Instances (No Patch Group)

If the customer provides specific instance IDs instead of a patch group, use this flow.

Call `DescribeInstancePatchStates` with the provided instance IDs:

```bash
aws ssm describe-instance-patch-states \
  --instance-ids '<instance-id-1>' '<instance-id-2>' ... \
  --region '<region>'
```

**Batching:** `DescribeInstancePatchStates` accepts at most 50 instance IDs per call. If the customer provides more than 50, split the instance IDs into batches of ≤50 and call once per batch, then combine the per-instance results before calculating fleet-level totals.

**Pagination:** If the response contains a `NextToken`, continue calling with the same parameters plus `NextToken` until all results are retrieved.

From the response, extract for each instance:

- `InstanceId`
- `FailedCount`
- `MissingCount`
- `InstalledCount`
- `InstalledPendingRebootCount`
- `InstalledRejectedCount`
- `BaselineId`
- `PatchGroup`
- `OperationEndTime`

Calculate fleet-level totals from the individual instance states, applying the patch compliance-state rule in SKILL.md ("Patch compliance states") to classify each instance:

- Total instances = number of instances provided
- Compliant vs. non-compliant = classify each instance by the SKILL.md rule (compliant only when it has zero Failed, Missing, InstalledPendingReboot, and InstalledRejected patches)

Collect the non-compliant instance IDs. If there are any, proceed directly to **Step 3** (ListResourceComplianceSummaries) using those IDs, followed by **Step 4** (Present Compliance Report). If every instance is compliant, skip Step 3, because its `ResourceId` filter needs at least one ID, and go to **Step 4**.

### Step 2: Identify Non-Compliant Instances in the Patch Group

Call `DescribeInstancePatchStatesForPatchGroup` to get per-instance patch state data scoped to the patch group (server-side filtered — no client-side filtering needed):

```bash
aws ssm describe-instance-patch-states-for-patch-group \
  --patch-group '<customer-provided-patch-group>' \
  --region '<region>'
```

**Pagination:** If the response contains a `NextToken`, continue calling with the same parameters plus `NextToken` until all results are retrieved.

From the response, extract every Non-Compliant instance — any instance with a patch in a Non-Compliant state per the SKILL.md rule (`FailedCount > 0`, `MissingCount > 0`, `InstalledPendingRebootCount > 0`, or `InstalledRejectedCount > 0`). For each non-compliant instance, note:

- `InstanceId`
- `FailedCount`
- `MissingCount`
- `InstalledPendingRebootCount`
- `InstalledRejectedCount`
- `BaselineId`
- `OperationEndTime`

Collect the instance IDs of non-compliant instances for use in Step 3. If every instance in the patch group is compliant, skip Step 3 and go to **Step 4**.

### Step 3: Get Detailed Compliance Summaries

Using the instance IDs identified in Step 2, call `ListResourceComplianceSummaries` with server-side filtering. `ListResourceComplianceSummaries` uses `ComplianceStringFilter` keys; to scope to specific instances, filter on `ResourceId` (paired with `ResourceType: ManagedInstance`) — `InstanceId` is not a valid key for this API:

```bash
aws ssm list-resource-compliance-summaries \
  --filters \
    Key=ComplianceType,Values=Patch,Type=EQUAL \
    Key=Status,Values=NON_COMPLIANT,Type=EQUAL \
    'Key=ResourceId,Values=<instance-id-1>,<instance-id-2>,<instance-id-3>,...,Type=EQUAL' \
    Key=ResourceType,Values=ManagedInstance,Type=EQUAL \
  --region '<region>'
```

Note: If there are multiple non-compliant instances from Step 2, list each instance ID as a comma-separated value in the `ResourceId` filter's `Values` (e.g., `Values=i-0abc123,i-0def456,i-0ghi789`). The API accepts multiple values and returns compliance summaries for all specified instances in a single call.

**Pagination:** If the response contains a `NextToken`, continue calling with the same parameters plus `NextToken` until all results are retrieved.

### Step 4: Present Compliance Report

Format the results as a concise, easy-to-digest compliance report. The report must be understandable by both technical and non-technical audiences.

**Report Structure:**

---

**Patch Compliance Summary — Patch Group: `<patch-group-name>`** (or **Instances: `<instance-id-1>, <instance-id-2>, ...`** if no patch group)

**Overall Status:** [COMPLIANT / NON-COMPLIANT]

**Fleet Overview:**

- Total instances: X
- Fully compliant: Y (Z%)
- Non-compliant: A (B%)
- Pending reboot: C

**Patch Counts:**

- Patches installed successfully: X
- Missing patches: Y
- Failed patches: Z
- Pending reboot: W

**Non-Compliant Instances (top issues):**

| Instance ID | Severity | Missing | Failed | Pending Reboot | Rejected | Action Needed |
|-------------|----------|---------|--------|----------------|----------|---------------|
| i-0abc123 | CRITICAL | 3 | 0 | 0 | 0 | Install missing patches |
| i-0def456 | HIGH | 0 | 2 | 0 | 0 | Investigate failures |
| i-0ghi789 | MEDIUM | 0 | 0 | 2 | 0 | Reboot and re-scan |

**Key Takeaways:**

- [1-2 sentence plain-language summary of the most important finding]
- [Recommended next action]

---

**Formatting guidelines:**

- Apply the SKILL.md compliance rule when classifying each instance for the "Fully compliant" / "Non-compliant" tally
- Use percentages alongside counts for quick comprehension
- Sort non-compliant instances by severity (CRITICAL first)
- Limit the instance table to the top 10 most critical — summarize the rest as "and X more"
- Use plain language in "Key Takeaways" (e.g., "3 instances have critical security patches missing and should be patched immediately")
- Suggest next steps (e.g., "Get the failure details for i-0abc123 to see why patches failed", handled with `next_route: get-patch-failures`)

## Error Handling

| Scenario | Action |
|----------|--------|
| Patch group not found | Ask customer to verify the patch group name; list available patch groups with `DescribePatchGroups` if helpful |
| No instances in patch group | Inform customer the patch group has no registered instances |
| All instances compliant | Report full compliance with a positive confirmation |
| API throttling | Retry with exponential backoff |
| Insufficient permissions | Note that `ssm:DescribePatchGroupState` and `ssm:ListResourceComplianceSummaries` permissions are required |

## Common Patterns

**Quick compliance check:**

1. DescribePatchGroupState → get fleet-level counts
2. If all compliant → report success, done
3. If non-compliant → DescribeInstancePatchStatesForPatchGroup → identify problem instance IDs
4. ListResourceComplianceSummaries (filtered by instance IDs) → get severity breakdown
5. Present report with recommended actions

**Deep dive on non-compliant instance:**

1. Complete the compliance summary
2. Customer asks about a specific instance
3. Offer the failure details for that instance (return `next_route: get-patch-failures` to the dispatcher)

## Common Mistakes

**Mistake 1**: Presenting raw API numbers without context.
**Fix**: Always include percentages, plain-language summaries, and recommended actions. "3 out of 50 instances are non-compliant (6%)" is better than just "InstancesWithMissingPatches: 3".

**Mistake 2**: Listing every single non-compliant instance when there are many.
**Fix**: Show the top 10 by severity and summarize the rest. The goal is a digestible overview, not a data dump.

**Mistake 3**: Not distinguishing between "missing" and "failed" patches.
**Fix**: Missing means not yet attempted. Failed means attempted and errored. These require different actions (schedule install vs. troubleshoot failure).

**Mistake 4**: Not suggesting next steps.
**Fix**: Always end with actionable recommendations based on the findings.

## Security Considerations

Defer to the Shared safety envelope in SKILL.md for the generic IAM, least-privilege, encryption, and data-sensitivity guidance — do not restate it here. Operation-specific details:

- **IAM.** Minimum required permissions: `ssm:DescribePatchGroupState`, `ssm:DescribeInstancePatchStates`, `ssm:DescribeInstancePatchStatesForPatchGroup`, `ssm:ListResourceComplianceSummaries`.
- **Least privilege.** Restrict access to specific patch groups or accounts via IAM conditions.
- **Data sensitivity.** Compliance summary reports reveal fleet-wide vulnerability posture — non-compliant instance counts, missing patch severities, and failed patch details identify unpatched systems and exploitable gaps.
