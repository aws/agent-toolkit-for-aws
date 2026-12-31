# Create Patch Baseline

## Overview

Using `CreatePatchBaseline`, a patch baseline is created with customer-specified fields. The patch baseline targets a customer-defined operating system and the patches that should be approved, rejected, and reported for compliance.

## Usage

Use this skill when:

- The customer wishes to create a patch baseline
- The customer wishes to create a patch baseline targeting specific patches on an operating system
- The customer wants to set up patching using a patch baseline

## Instructions

### Prerequisites

Before executing this skill, the customer must provide at minimum:

- **Region** — The region to create the baseline in

`Name` is a required parameter of `CreatePatchBaseline` (it must be present in every call), but it can be gathered through the guided conversation below rather than supplied upfront. `Name` is a String of length 3–128 matching the pattern `^[a-zA-Z0-9_\-.]{3,128}$`. All other parameters are gathered through the guided conversation.

### Step 1: Guided Conversation

Ask the customer the following questions **one at a time**. If the customer already provided information upfront, skip those questions. Only ask what's missing.

#### Question 1: Operating System

`OperatingSystem` accepts one of a fixed set of values (the API default is `WINDOWS`). The list below is a convenience menu, not an authoritative source — AWS adds operating systems over time, so confirm the current supported values from the API/docs (see the note after the list) rather than treating this enumeration as complete:
> "Which operating system should this baseline target?
>
> - WINDOWS
> - AMAZON_LINUX
> - AMAZON_LINUX_2
> - AMAZON_LINUX_2022
> - AMAZON_LINUX_2023
> - UBUNTU
> - REDHAT_ENTERPRISE_LINUX
> - SUSE
> - CENTOS
> - ORACLE_LINUX
> - DEBIAN
> - MACOS
> - RASPBIAN
> - ROCKY_LINUX
> - ALMA_LINUX"

Do not present this list as the authoritative or complete set of operating systems — supported values change over time (for example, newer OS versions are added), so a static list goes stale. Fetch the current supported values from the [`CreatePatchBaseline` API reference](https://docs.aws.amazon.com/systems-manager/latest/APIReference/API_CreatePatchBaseline.html) or `DescribePatchProperties` rather than relying on the menu above. Likewise, the specific `Product`, `Classification`, and `Severity` values valid for the chosen OS are returned by `DescribePatchProperties` — use it when you need the current per-OS value lists rather than assuming them.

#### Question 2: Baseline Name
> "What would you like to name this patch baseline? (e.g., `team-al2023-security-baseline`)"

The name must be 3–128 characters and match `^[a-zA-Z0-9_\-.]{3,128}$`. If the customer does not provide one, the skill uses the default `CustomBaseline-<os>` (see Step 2) — this is a skill convention, not an AWS default; `Name` has no AWS-assigned default value.

#### Question 3: Approval Rules
> "How should patches be approved for installation? Common options:
>
> - **Auto-approve all security patches** — approve all patches classified as Security
> - **Auto-approve by severity** — only approve Critical and Important patches
> - **Custom** — define specific classifications, severities, and filters"

Convert the customer's response into a `PatchRules` structure. Each rule contains:

- `PatchFilterGroup` — filters by classification, severity, product, etc. The filter **keys depend on the OS**: Linux baselines use the `SEVERITY` key; Windows baselines use `MSRC_SEVERITY` (not `SEVERITY`). The available filter keys for `WINDOWS` are `PATCH_SET`, `PRODUCT`, `PRODUCT_FAMILY`, `CLASSIFICATION`, and `MSRC_SEVERITY`.
- `ComplianceLevel` — one of `CRITICAL`, `HIGH`, `MEDIUM`, `LOW`, `INFORMATIONAL`, `UNSPECIFIED`.
- `EnableNonSecurity` — whether to include non-security updates. This field is **per rule**, defaults to `false`, and applies to **Linux managed nodes only**.

#### Question 4: Approval Timing (required)

For every OS **except `DEBIAN` and `UBUNTU`**, each `PatchRule` must include a value for **either** `ApproveAfterDays` **or** `ApproveUntilDate` — a rule with neither is invalid. Always ask this if the customer has not already provided it; do not assume a default.

**Debian/Ubuntu exception:** `ApproveAfterDays` and `ApproveUntilDate` are **not supported** for `DEBIAN` or `UBUNTU` (Patch Manager can't reliably determine package release dates), so the "must include one" requirement does **not** apply to these OSes — do **not** emit either field for them. Approval rules still work: build each rule from its `PatchFilterGroup` (approval by classification/priority/section, subject to `EnableNonSecurity`), and use the approved/rejected patch lists in Question 5 to include or exclude specific packages.
> "When should patches be approved for installation? Provide at least one of the following:
>
> - **Approve after N days** (`ApproveAfterDays`) — an integer number of days (0–360) after a patch's release date. 0 approves immediately; 3–7 days allows time for testing; 14+ is conservative. Not supported for Debian Server or Ubuntu Server.
> - **Approve until a date** (`ApproveUntilDate`) — a cutoff date in `YYYY-MM-DD` format (e.g., `2025-11-16`); any patch released on or before that date is auto-approved. Also not supported for Debian Server or Ubuntu Server."

#### Question 5: Approved/Rejected Patches (optional)
> "Are there specific patches you want to always include or always exclude?
>
> - **Approved patches** — patches that should always be installed regardless of rules
> - **Rejected patches** — patches that should never be installed (e.g., known-problematic packages)"

The accepted **package-name format depends on the operating system**: Linux formats vary by package manager (YUM/DNF accept Bugzilla/CVE/Advisory IDs and NEVRA name constructions with a single wildcard; APT for Debian/Ubuntu is package-name-only with no architecture or version; Zypper accepts full names or a single wildcard), macOS uses full package names with **no wildcards**, and Windows uses Microsoft Knowledge Base (KB) IDs and Microsoft Security Bulletin IDs. See: https://docs.aws.amazon.com/systems-manager/latest/userguide/patch-manager-approved-rejected-package-name-formats.html

#### Question 6: Patch Sources (optional, Linux only)
> "Do you need to add custom patch repositories? (Applies to Linux managed nodes only.)
> If yes, provide the repository name, products, and configuration."

Up to 20 `Sources` (PatchSource) objects may be supplied. `Sources` applies to Linux managed nodes only.

#### Question 6B: Compliance status for unapproved security updates (Windows Server only)

Ask this only when `OperatingSystem` is `WINDOWS`:
> "For available security updates that this baseline does **not** approve, how should they be reported for compliance — `COMPLIANT` or `NON_COMPLIANT`?"

This sets `AvailableSecurityUpdatesComplianceStatus` (valid values `COMPLIANT | NON_COMPLIANT`), which is supported for Windows Server managed nodes only. Include the chosen value in the Step 5 call.

#### Question 7 (optional): Anything else?
> "Would you like to customize any of the following? If not, I'll use sensible defaults:
>
> - **Description** — a description for the baseline
> - **Rejected patches action** — `ALLOW_AS_DEPENDENCY` (default) or `BLOCK`
> - **Approved patches compliance level** — compliance level for explicitly approved patches (default `UNSPECIFIED`)
> - **Tags** — optional key/value metadata (up to 1000 items)"

Only ask this if the customer seems technical or has complex requirements. Otherwise, use defaults.

**Additional parameters:** If the customer requests a parameter not listed above, include it in the `CreatePatchBaseline` call. The full parameter set is documented at: https://docs.aws.amazon.com/systems-manager/latest/APIReference/API_CreatePatchBaseline.html

### Step 2: Apply Defaults

For anything not specified by the customer, apply these defaults:

| Parameter | Default Value | Notes |
|-----------|--------------|-------|
| Name | `CustomBaseline-<os>` | Skill convention only — `Name` is API-required and has no AWS default |
| Description | `Custom patch baseline for <os>` | Skill convention |
| OperatingSystem | (must be provided by customer) | API default is `WINDOWS`, but always confirm with the customer |
| ApproveAfterDays / ApproveUntilDate | (one must be provided by customer, except DEBIAN/UBUNTU) | Each rule requires one of the two for all OSes except DEBIAN/UBUNTU, where neither is supported (see Question 4) |
| ApprovedPatchesComplianceLevel | `UNSPECIFIED` | Matches the AWS default |
| RejectedPatchesAction | `ALLOW_AS_DEPENDENCY` | Matches the AWS default |
| EnableNonSecurity | `false` | Per-rule field, Linux managed nodes only; matches the AWS default |

### Step 3: Validate and Advise

Before confirming, check the customer's configuration against these guidelines. If any apply, warn the customer proactively:

**Duplicate default-name check (skill convention):**

- This check applies only when the baseline name follows the default pattern `CustomBaseline-<os>` (i.e., the customer did not provide a custom name). The `CreatePatchBaseline` API does **not** enforce name uniqueness, so this is a defensive check the skill performs to avoid confusingly-duplicated default names. Verify a baseline with that name doesn't already exist:

  ```bash
  aws ssm describe-patch-baselines \
    --filters 'Key=NAME_PREFIX,Values=<proposed-default-name>' \
    --region '<region>'
  ```

  If a baseline with the same default name is found, ask the customer for a unique name (e.g., `example-windows-security-baseline`) and do not proceed until they provide one.

**Classification + Severity matching:**

- When an approval rule specifies both `Classification` and `Severity` values, packages are matched on the attributes they carry. Packages that have only a `Classification` attribute (no `Severity`) are matched on `Classification` alone, and the rule's `Severity` requirement is ignored for those packages. Advise the customer this may approve more patches than expected.

**Windows Server supersedence behavior (Windows Server 2019/2022):**

- By default, Windows Server 2019 and Windows Server 2022 remove updates that are replaced by later updates. Setting `ApproveUntilDate` before the latest patch's release date, or a large `ApproveAfterDays` value (AWS notes this typically arises with values generally greater than 30), can leave crucial patches never installed and create a false-compliant gap. AWS advises using caution when setting these values for Windows Server baselines — prefer a moderate approval window rather than a very broad one. (This does not apply if a GPO is modified to keep superseded patches available.)

**Windows Server compliance status for unapproved security updates:**

- For Windows Server only, an available security update the baseline does not approve can be reported as either `Compliant` or `Non-Compliant`, controlled by `AvailableSecurityUpdatesComplianceStatus` (see Question 6B). Confirm the customer's intended value.

**Approved vs. Rejected precedence:**

- If a patch is listed in both the approved and rejected lists of the same baseline, the patch is **rejected** — the rejected list overrides both the approval rules and the approved list. Warn the customer if any overlap is detected.

**CRITICAL CHECK before calling CreatePatchBaseline:**
If `OperatingSystem` is `WINDOWS` and any `PatchFilter` uses `Key=SEVERITY`:

- DO NOT proceed with creation.
- WARN the customer: "Windows baselines use `MSRC_SEVERITY`, not `SEVERITY`."
- Ask whether to switch to `MSRC_SEVERITY` with appropriate Windows values (e.g., `Critical`, `Important`, `Moderate`).

### Step 4: Confirm with Customer

`CreatePatchBaseline` is a mutating operation, so obtain explicit customer confirmation before executing it (per the explicit-authorization rule in the SKILL.md Shared safety envelope — do not restate it here). Present the full configuration in a clear summary, including any warnings from Step 3:

> "Here's the patch baseline I'll create:
>
> - **Name:** [baseline name]
> - **Operating System:** [OS]
> - **Approval Rules:** [human-readable summary of rules, including the approval timing]
> - **Approved Patches:** [list or 'none']
> - **Rejected Patches:** [list or 'none']
> - **Rejected Patches Action:** [ALLOW_AS_DEPENDENCY or BLOCK]
> - **Available Security Updates Compliance:** [COMPLIANT or NON_COMPLIANT]  (Windows only)
> - **Patch Sources:** [list or 'none']  (Linux only)
> - **Tags:** [list or 'none']
>
> Shall I go ahead and create this?"

Include each of the additional fields (Rejected Patches Action, Available Security Updates Compliance, Patch Sources, Tags) only when the customer actually configured it and it is being sent in Step 5 — omit any the customer did not set, so the summary reflects exactly what will be written.

Wait for explicit confirmation before proceeding. If the customer wants changes, adjust and re-confirm.

### Step 5: Create the Patch Baseline

Call `CreatePatchBaseline` with the confirmed parameters. Check each value against the SKILL.md Input allow-lists first: the name, the description (free text), and every patch ID. Write the approval rules to a file in the private directory with `jq`, so no value is spliced into the JSON by hand. Classifications, severities, priorities and sections are comma-separated lists of values from `DescribePatchProperties` for the OS. For approval timing, pass exactly one of `approveAfterDays` (digits, 0 to 360) and `approveUntilDate` (checked against `^[0-9]{4}-[0-9]{2}-[0-9]{2}$`), and leave the other empty. Use the program for the target OS.

Linux except Debian and Ubuntu (`SEVERITY` key):

```bash
jq -n \
  --arg classifications '<classifications, comma-separated>' \
  --arg severities '<severities, comma-separated>' \
  --arg approveAfterDays '<0-360, or empty>' \
  --arg approveUntilDate '<YYYY-MM-DD, or empty>' \
  --arg complianceLevel '<compliance-level>' \
  --argjson enableNonSecurity '<true|false>' \
  '{PatchRules: [({
      PatchFilterGroup: {PatchFilters: [
        {Key: "CLASSIFICATION", Values: ($classifications | split(","))},
        {Key: "SEVERITY", Values: ($severities | split(","))}
      ]},
      ComplianceLevel: $complianceLevel,
      EnableNonSecurity: $enableNonSecurity
    }
    + (if $approveAfterDays != "" then {ApproveAfterDays: ($approveAfterDays | tonumber)} else {} end)
    + (if $approveUntilDate != "" then {ApproveUntilDate: $approveUntilDate} else {} end))]}' \
  > '<workdir>/approval-rules.json'
```

Windows (`MSRC_SEVERITY` key, and no `EnableNonSecurity`, which applies to Linux only):

```bash
jq -n \
  --arg classifications '<classifications, comma-separated>' \
  --arg severities '<MSRC severities, comma-separated>' \
  --arg approveAfterDays '<0-360, or empty>' \
  --arg approveUntilDate '<YYYY-MM-DD, or empty>' \
  --arg complianceLevel '<compliance-level>' \
  '{PatchRules: [({
      PatchFilterGroup: {PatchFilters: [
        {Key: "CLASSIFICATION", Values: ($classifications | split(","))},
        {Key: "MSRC_SEVERITY", Values: ($severities | split(","))}
      ]},
      ComplianceLevel: $complianceLevel
    }
    + (if $approveAfterDays != "" then {ApproveAfterDays: ($approveAfterDays | tonumber)} else {} end)
    + (if $approveUntilDate != "" then {ApproveUntilDate: $approveUntilDate} else {} end))]}' \
  > '<workdir>/approval-rules.json'
```

Debian and Ubuntu (no approval timing, which these OSes don't support; `PRIORITY` and `SECTION` keys instead of `SEVERITY`):

```bash
jq -n \
  --arg priorities '<priorities, comma-separated>' \
  --arg sections '<sections, comma-separated>' \
  --arg complianceLevel '<compliance-level>' \
  --argjson enableNonSecurity '<true|false>' \
  '{PatchRules: [{
      PatchFilterGroup: {PatchFilters: [
        {Key: "PRIORITY", Values: ($priorities | split(","))},
        {Key: "SECTION", Values: ($sections | split(","))}
      ]},
      ComplianceLevel: $complianceLevel,
      EnableNonSecurity: $enableNonSecurity
    }]}' > '<workdir>/approval-rules.json'
```

Drop a filter the customer didn't ask for from the program rather than passing an empty list. For `MACOS`, which has no severity key, use the Linux program without the `SEVERITY` filter.

```bash
aws ssm create-patch-baseline \
  --name '<confirmed-name>' \
  --operating-system '<confirmed-os>' \
  --description '<confirmed-or-default-description>' \
  --approval-rules 'file://<workdir>/approval-rules.json' \
  --approved-patches '<patch-id-1>' '<patch-id-2>' \
  --approved-patches-compliance-level '<compliance-level>' \
  --rejected-patches '<patch-id-1>' '<patch-id-2>' \
  --rejected-patches-action '<ALLOW_AS_DEPENDENCY or BLOCK>' \
  --region '<region>'
```

Include `--approved-patches` and `--rejected-patches` only when the customer listed patches, with each patch ID single-quoted.

For `OperatingSystem=WINDOWS`, also add the Question 6B value to the command:

```bash
  --available-security-updates-compliance-status '<COMPLIANT or NON_COMPLIANT>'
```

If custom patch sources are provided (Linux only), write the repository configuration the customer gave to `<workdir>/repo-config.txt` with a file-write tool (not a shell command, because the text can contain quotes), build the sources file, and add it:

```bash
jq -n \
  --arg name '<source-name>' \
  --arg products '<products, comma-separated>' \
  --rawfile configuration '<workdir>/repo-config.txt' \
  '[{Name: $name, Products: ($products | split(",")), Configuration: $configuration}]' > '<workdir>/sources.json'
```

```bash
  --sources 'file://<workdir>/sources.json'
```

If tags are provided, check the key and value against the tag allow-lists, then add:

```bash
  --tags 'Key=<key>,Value=<value>'
```

### Step 6: Report Results

After the baseline is created, report to the customer:

- **Baseline ID** — from the response (e.g., `pb-0abc123def456`)
- **Name** — the baseline name
- **Operating System** — targeted OS
- **Approval Rules** — summary of what's approved and when
- **Console link** — the Patch Manager console URL is constructed by the skill as `https://<region>.console.aws.amazon.com/systems-manager/patch-manager/baselines/<baseline-id>` (a UI-convenience link, not an API-returned value)

A newly created baseline has no effect until it is associated. Inform the customer that to use it they need to either:

- Register it with a patch group via `RegisterPatchBaselineForPatchGroup`
- Set it as the default baseline for the OS via `RegisterDefaultPatchBaseline`
- Reference it explicitly in a patch policy, maintenance window, or association

## Error Handling

| Scenario | Action |
|----------|--------|
| Invalid operating system value | Present the valid OS enum (Question 1) and ask the customer to choose |
| Baseline name already exists (default name) | Suggest a different name (the API does not enforce uniqueness) |
| Invalid patch filter key/value | Verify the filter keys are valid for the chosen OS (Windows uses `MSRC_SEVERITY`, Linux uses `SEVERITY`) |
| Invalid patch ID in approved/rejected list | Verify patch IDs use the correct package-name format for the OS |
| `ApproveAfterDays` / `ApproveUntilDate` on Debian/Ubuntu | These auto-approval options are not supported for Debian Server or Ubuntu Server |

## Common Patterns

**Security-only baseline for Amazon Linux 2023:**

1. OS: AMAZON_LINUX_2023
2. Rules: Classification = Security, SEVERITY = Critical/Important, ApproveAfterDays = 0–7
3. EnableNonSecurity: false

**Windows critical patches with 7-day delay:**

1. OS: WINDOWS
2. Rules: CLASSIFICATION = SecurityUpdates/CriticalUpdates, MSRC_SEVERITY = Critical, ApproveAfterDays = 7
3. ComplianceLevel: CRITICAL
4. AvailableSecurityUpdatesComplianceStatus: NON_COMPLIANT (if unapproved security updates should be flagged)

**Exclude specific problematic packages:**

1. Define approval rules as normal
2. Add problematic packages to RejectedPatches
3. Set RejectedPatchesAction to BLOCK

## Common Mistakes

**Mistake 1**: Using Linux filter keys for Windows baselines (or vice versa).
**Fix**: Windows uses `MSRC_SEVERITY` (values such as `Critical`, `Important`, `Moderate`) and `CLASSIFICATION` with Windows-specific values (e.g., `CriticalUpdates`, `SecurityUpdates`, `Updates`, `UpdateRollups`). Linux uses `SEVERITY` (e.g., `Critical`, `Important`) and `CLASSIFICATION` (e.g., `Security`, `Bugfix`). The authoritative per-OS value lists come from `DescribePatchProperties`.

**Mistake 2**: Expecting `EnableNonSecurity` to add non-security updates on Windows.
**Fix**: `EnableNonSecurity` is a per-rule field that applies to **Linux managed nodes only** and defaults to `false`. On Linux, set it to `true` if the customer wants bugfixes and other non-security updates in addition to security patches.

**Mistake 3**: Creating a baseline without associating it to anything.
**Fix**: After creation, remind the customer to register it with a patch group, set it as the OS default, or reference it in a patch policy, maintenance window, or association — a baseline that is never associated has no effect.

## Security Considerations

Defer to the Shared safety envelope in SKILL.md for the generic IAM, least-privilege, encryption, and data-sensitivity guidance — do not restate it here. Operation-specific details:

- **IAM.** The permission required to create a patch baseline is `ssm:CreatePatchBaseline` (access level Write); the condition keys `aws:RequestTag/${TagKey}` and `aws:TagKeys` apply when the request includes tags. Querying existing baselines first with `ssm:DescribePatchBaselines` (access level List) is an **optional** pre-check the skill performs to surface existing baselines and avoid duplicate-name confusion — it is **not** required to create a baseline, and `CreatePatchBaseline` succeeds without it.
- **Least privilege.** Restrict `ssm:CreatePatchBaseline` to specific accounts or conditions.
- **Data sensitivity.** Patch baseline configurations reveal your organization's patching strategy, including which patches are approved, rejected, and on what timeline — information that could be used to identify vulnerability windows.
