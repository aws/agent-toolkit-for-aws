# Describe Instance Patches

## Overview

Given an instance provided by the customer, a high-level overview of the patch states in the instance is obtained using `DescribeInstancePatchStates`. Next, a request is made to `DescribeInstancePatches` where more detailed, per-patch status is provided. The responses from both `DescribeInstancePatchStates` and `DescribeInstancePatches` are summarized and provided to the customer.

## Usage

Use this skill when:

- The customer wishes to understand patch statuses in a given instances
- The customer wants to see what patches they have on an instance
- The customer wants to understand the most severe patches on an instance

## Instructions

### Prerequisites

Before executing the skill, the customer must provide at minimum:

- **Instance ID** — The target EC2 instance ID (e.g., `i-0a1b2c3d4e5f67890`)
- **Region** — The region the instance lives in

### Step 1: Get Instance Patch States Summary

Call `DescribeInstancePatchStates` to get a high-level summary of patch counts for the instance:

```bash
aws ssm describe-instance-patch-states \
  --instance-ids '<customer-provided-instance-id>' \
  --region '<region>'
```

From the response, extract:

- `InstalledCount` — Patches successfully installed
- `InstalledOtherCount` — Patches installed outside the baseline
- `InstalledPendingRebootCount` — Installed but awaiting reboot
- `InstalledRejectedCount` — Rejected patches that are installed
- `MissingCount` — Patches approved but not installed
- `FailedCount` — Patches that failed to install
- `NotApplicableCount` — Patches not applicable to this instance
- `UnreportedNotApplicableCount` — Not applicable and not reported
- `BaselineId` — The patch baseline in use
- `PatchGroup` — The patch group this instance belongs to
- `OperationStartTime` / `OperationEndTime` — When the last patch operation ran
- `Operation` — Last operation type (Scan or Install)

### Step 2: Get Individual Patch Details

Call `DescribeInstancePatches` to get per-patch detail. To provide the most useful information, make multiple calls filtering by state:

**Get failed patches (highest priority):**

```bash
aws ssm describe-instance-patches \
  --instance-id '<customer-provided-instance-id>' \
  --filters Key=State,Values=Failed \
  --region '<region>'
```

**Get missing patches:**

```bash
aws ssm describe-instance-patches \
  --instance-id '<customer-provided-instance-id>' \
  --filters Key=State,Values=Missing \
  --region '<region>'
```

**Get installed patches pending reboot:**

```bash
aws ssm describe-instance-patches \
  --instance-id '<customer-provided-instance-id>' \
  --filters Key=State,Values=InstalledPendingReboot \
  --region '<region>'
```

**Get installed patches that the baseline rejects:**

```bash
aws ssm describe-instance-patches \
  --instance-id '<customer-provided-instance-id>' \
  --filters Key=State,Values=InstalledRejected \
  --region '<region>'
```

**Pagination:** If any response contains a `NextToken`, continue calling with the same parameters plus `NextToken` until all results are retrieved.

From each response, extract for each patch:

- `Title` — Patch name and version
- `KBId` — Knowledge Base ID (if applicable)
- `Classification` — Patch classification (Security, Bugfix, Enhancement, etc.)
- `Severity` — Patch severity (Critical, Important, Medium, Low, Informational)
- `State` — Current state. Valid values: `INSTALLED`, `INSTALLED_OTHER`, `INSTALLED_PENDING_REBOOT`, `INSTALLED_REJECTED`, `MISSING`, `NOT_APPLICABLE`, `FAILED`, `AVAILABLE_SECURITY_UPDATE` (filter values use the PascalCase form, e.g. `Installed`)
- `InstalledTime` — When the patch was installed (if applicable)
- `CVEIds` — Associated CVE IDs. Reported only for patches whose State is `Missing` or `Failed`; empty otherwise.

> Note: `Severity` is a free-form string provided by the OS/patch vendor (e.g. `Critical`, `Important`, `Moderate`), not a fixed AWS enum — the exact labels vary by operating system. For patches in state `INSTALLED_OTHER` or `NOT_APPLICABLE`, Patch Manager omits some fields (including `Classification` and `Severity`), so blanks are expected for those and are not an error.

### Step 3: Present Report

Combine the results from Steps 1 and 2 into a clear, digestible report. Sort patches by severity (Critical first).

**Report Structure:**

---

**Patch Status Report — Instance: `<instance-id>`**

**Summary:**

- Last operation: [Scan/Install] on [date]
- Patch baseline: [baseline-id]
- Patch group: [patch-group]

**Patch Counts:**

| State | Count |
|-------|-------|
| Installed | X |
| Installed (Pending Reboot) | X |
| Installed (Rejected) | X |
| Missing | X |
| Failed | X |
| Not Applicable | X |

**Failed Patches (action required):**

| Patch | Classification | Severity | State |
|-------|----------------|----------|-------|
| [title] | [classification] | [severity] | Failed |

**Missing Patches (not yet installed):**

| Patch | Classification | Severity |
|-------|----------------|----------|
| [title] | [classification] | [severity] |

**Patches Pending Reboot:**

| Patch | Classification | Installed Time |
|-------|----------------|----------------|
| [title] | [classification] | [time] |

**Installed Rejected Patches (non-compliant):**

| Patch | Classification | Severity |
|-------|----------------|----------|
| [title] | [classification] | [severity] |

**Key Takeaways:**

- [1-2 sentence plain-language summary of the most important finding]
- [Recommended next action]

---

**Formatting guidelines:**

- Sort patches within each section by severity (Critical > Important > Medium > Low > Informational)
- If there are many patches in a category (>20), show the top 20 by severity and summarize the rest as "and X more"
- Always include a "Key Takeaways" section with plain-language recommendations
- If there are failed patches, offer detailed error analysis (return `next_route: get-patch-failures` to the dispatcher)
- If there are patches pending reboot, note that a reboot is required to finalize installation

## Error Handling

| Scenario | Action |
|----------|--------|
| Instance ID not found | Ask customer to verify the instance ID and region |
| No patch data available | Check for failed patch operations first (return `next_route: get-patch-failures` to the dispatcher) before suggesting a Scan. If Scans have already run and failed, empty patch state is a *symptom* of that failure, not evidence the node was never scanned — recommending a Scan in that case re-runs an operation that will fail again. Only suggest running a Scan if no failed patch commands exist for the instance. |
| API throttling | Retry with exponential backoff |
| Insufficient permissions | Note that `ssm:DescribeInstancePatches` and `ssm:DescribeInstancePatchStates` permissions are required |

## Common Patterns

**Quick instance check:**

1. DescribeInstancePatchStates → get summary counts
2. Apply the patch compliance-state rule in SKILL.md to reach a verdict — an instance is healthy only when it has zero Failed, Missing, InstalledPendingReboot, and InstalledRejected patches
3. If issues exist → DescribeInstancePatches with state filters → get details
4. Present report sorted by severity

**Deep dive on failures:**

1. Complete the patch status report
2. Customer identifies a failed patch
3. Offer the error logs for that instance (return `next_route: get-patch-failures` to the dispatcher)

## Common Mistakes

**Mistake 1**: Returning all patches without filtering by state.
**Fix**: Use state filters to get only the relevant patches (Failed, Missing, InstalledPendingReboot). The full list of installed patches can be hundreds of items — only show them if the customer specifically asks.

**Mistake 2**: Not sorting by severity.
**Fix**: Always sort Critical and Important patches first. These are the most actionable.

**Mistake 3**: Presenting raw timestamps without context.
**Fix**: Convert epoch timestamps to human-readable dates. Include relative time (e.g., "3 days ago") for quick comprehension.

**Mistake 4**: Not suggesting next steps based on findings.
**Fix**: Always end with actionable recommendations: offer failure details for failures (`next_route: get-patch-failures`), schedule a reboot for pending patches, or schedule a patch operation for missing patches.

## Security Considerations

Defer to the Shared safety envelope in SKILL.md for the generic IAM, least-privilege, encryption, and data-sensitivity guidance — do not restate it here. Operation-specific details:

- **IAM.** Minimum required permissions: `ssm:DescribeInstancePatches`, `ssm:DescribeInstancePatchStates`.
- **Least privilege.** Scope to specific instance IDs.
- **Data sensitivity.** Patch status reports reveal vulnerability posture — missing and failed patches identify unpatched CVEs, installed package versions, and patch baselines in use.
