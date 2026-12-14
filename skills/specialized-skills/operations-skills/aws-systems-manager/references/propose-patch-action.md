# Propose Patch Action

## Overview

Once failed patches and corresponding error logs have been identified, this skill proposes a remediation plan to resolve patch failures. Based on the error in the error log, a one-time patch installation will be suggested or it will be suggested to develop a patch schedule that addresses any dependency issues and proper resolutions.

## Usage

Use this skill when:

- The customer has identified failed patches and wants to understand how to resolve them
- The customer wants to develop a plan to resolve identified failed patches on an instance

## Instructions

### Prerequisites

Before executing this skill, confirm the following with the customer:

- **Instance ID** — The target EC2 instance ID (e.g., `i-0abc123def456`)
- **Region** — The region the instance lives in
- **Failed Patches** — The patches that have failed with their corresponding error output (from the `get-patch-failures` skill)

### Step 1: Classify the Error

Analyze the error output from each failed patch and classify it into one of the following categories:

**IMPORTANT:** Do NOT infer error classification from the package name. Classify based solely on the actual error output (dnf/yum messages, exit codes, error strings). Focus on the **error logs** (what actually went wrong), not the **command parameters** (how the command was configured). The override list path, S3 bucket, or baseline ID are context — not the cause of the failure. Remediation should be suggested purely from what the error logs indicate and the known steps that can address those specific errors.

**CRITICAL:** Never fabricate error messages, error codes, KB numbers, package names, or log signatures that are not present in the provided output. If the logs only contain generic "Failed to install package" warnings without specific error details (no dependency conflicts, no permission errors, no disk space errors), report exactly that: "The logs contain no specific error detail beyond the generic failure message." When there is no diagnostic output, do NOT default to any specific class (in particular, do NOT assume "Package not found") — report that the output lacks detail and ask for fuller logs.

**Ask when the log is insufficient.** If the error text is truncated, generic, or lacks BOTH a documented exit code AND a specific error string, do NOT guess a classification. First ask the customer for: (a) the full stdout/stderr from the orchestration log path (see the Unclassified fallback below), (b) the command ID, and (c) the instance OS/platform if it was not stated. Only fall to the best-effort Unclassified path once the customer confirms no further detail is available.

| Error Category | Indicators |
|----------------|-----------|
| **Dependency conflict** | "conflicts with", "requires", "dependency resolution failed", "nothing provides" |
| **Repository unreachable** | "Could not retrieve mirrorlist", "Failed to connect", "Cannot find a valid baseurl", "timed out" |
| **Disk space** | "No space left on device", "insufficient disk space", "not enough space" |
| **Package locked** | "another process is using", "lock file", "yum.pid" (if the same log also shows a privilege indicator, apply the lock vs. permission tie-breaker below) |
| **Permission denied** | "Permission denied", "access denied", "insufficient privileges" |
| **Package not found** | "No package", "not available", "404 Not Found", "no match for" |
| **Unclassified** | Error does not match any of the above categories |

**Lock vs. permission tie-breaker.** A lock-file error is *Package locked* only when it names another process, PID, or an in-progress operation (e.g. "another process has acquired yum lock", "held by process 1234", "Another patching operation is in progress") — resolve it by waiting for or stopping that process. A lock-file error that carries a privilege indicator instead ("Permission denied", "are you root?", `open (13: Permission denied)` / errno 13 on opening the lock file) is *Permission denied*, NOT Package locked — waiting will not clear it; resolve it via the Permission Denied playbook below (verify the SSM Agent's root/Administrator execution context and its instance-profile IAM role), not by retrying.

**OS-specific classification signatures.** Do not assume yum/dnf. Match the signature to the instance's package manager:

| Package manager (OS) | Dependency conflict | Lock / interrupted | GPG / signature |
|---|---|---|---|
| **dnf/yum** (Amazon Linux, RHEL, CentOS, Rocky, Oracle) | "nothing provides", "conflicts with", "requires" | "another process has acquired yum lock", "yum.pid" | "GPG check FAILED", "public key not available" |
| **apt/dpkg** (Ubuntu, Debian) | "unmet dependencies", "held broken packages" | "Could not get lock /var/lib/dpkg/lock", "dpkg was interrupted" | "NO_PUBKEY", "the following signatures couldn't be verified" |
| **zypper** (SLES, SUSE) | "nothing provides", "cannot install ... conflicts" | "System management is locked by ... zypp" | "Signature verification failed", "key ... is not trusted" |
| **Homebrew** (macOS, EC2 Mac only) | formula dependency errors | — | — |

**Run Command exit codes (the patch step's `ResponseCode`):**

The two tables below list the public Run Command codes a customer can see as the `ResponseCode` of the failed patch step (`PatchLinux`, `PatchMacOS`, or `PatchWindows`). Classify primarily from the log signature, and use the code to corroborate it. Where a row says "Read the log", the code gives no remediation by itself, so read the step's log and classify from it. A code that is not in these tables is **Unclassified**, so report the exact code and follow the Unclassified fallback below. The exception is a code whose printed message the Linux message tables below decode, which you classify on that message.

Linux and macOS (`PatchLinux`, `PatchMacOS`):

| Exit code | Name | Meaning | Remediation |
|-----------|------|---------|-------------|
| 0 | `SUCCESS` | The patch step succeeded | None needed |
| 1 | `FAILURE` | Generic failure. A failed install returns 1 whatever the cause, so the code does not identify it | Classify from the log signatures behind exit code `1` below; do not treat 1 alone as Unclassified |
| 2 | `DEPENDENCY_CHECK_FAILURE` | The payload's dependency check failed | Read the log |
| 3 | `PATCH_MANAGER_TOO_MANY_REBOOTS_FAILURE` | The reboot limit for the operation was reached | Investigate why patches keep requesting reboots; do not simply reboot and re-run |
| 4 | `ERROR_CANNOT_ACQUIRE_LOCK` | Another patch operation holds the concurrent-patching lock | See the concurrent-patching lock note below |
| 12 | `ERROR_CODE_CURL` | A curl error stopped the patch payload download | Read the log |
| 13 | `ERROR_CODE_PYTHON_MISSING` | The node has no Python interpreter the payload can use | Read the log |
| 15 | `ERROR_CODE_DOWNLOAD` | The patch payload download failed | Read the log |
| 16 | `ERROR_CODE_CHECKSUM` / `ERROR_CODE_PYTHON_VERSION` | On Linux, either the node has no Python and package manager combination the document supports, or the downloaded payload failed its checksum check. On macOS, 16 is only the checksum failure | Tell the two apart with the log signatures behind exit code `16` below |
| 17 | `ERROR_CODE_LOCAL_IO` | A file read or write on the node failed | Read the log. If it shows "No space left on device", follow the Disk Space playbook in Step 3 |
| 21 | `ERROR_CODE_DOWNLOAD_TLS` | The patch payload download failed in the TLS handshake | Read the log |
| 22 | `ERROR_CODE_DOWNLOAD_CERT_AUTH` | The patch payload download failed certificate validation | Read the log |
| 32 | `PATCH_MANAGER_INVALID_OR_UNREACHABLE_CUSTOMER_REPOSITORY_URL` | A repository URL is invalid or can't be reached | Follow the Repository Unreachable playbook in Step 3 |
| 33 | `PATCH_MANAGER_CLI_PARSER_FAILURE` | The payload couldn't parse its command-line arguments | Read the log |
| 194 | `REBOOT` | The payload asked SSM Agent to reboot the node. The agent reboots and runs the step again, so 194 is an interim attempt, not the final result | None needed. Classify the final code of the rerun |

An unreachable repository does not always return 32, and a live run against an unreachable repository returned `1`. Classify a repository failure from the log text, such as "Failed to connect" or "Cannot download repomd.xml", whatever the code.

The Linux payload can also exit with a status above 128 that is not in this table, printed after a payload message, for example `Invalid snapshot fetched from S3.failed to run commands: exit status 150`. The Linux message tables under Error code and message lookup below decode those messages, so classify on the message. If the message is not there either, the failure is Unclassified.

Windows (`PatchWindows`):

| Exit code | Name | Meaning | Remediation |
|-----------|------|---------|-------------|
| -1 | Nonzero exit code, failure in Run Command | The step failed, and Run Command reports no more specific code | Read the log, and decode any HRESULT in it with the Windows Update table below |
| 0 | Standard console exit code for success | The patch step succeeded | None needed |
| 1 | `FAILURE` | Generic failure | Read the log, and decode any HRESULT in it with the Windows Update table below |
| 3 | Exit code when reboot limit is reached | The reboot limit for the operation was reached | Investigate why updates keep requesting reboots; do not simply reboot and re-run |
| 4 | `ERROR_CODE_CANNOT_ACQUIRE_LOCK` | Another patch operation holds the concurrent-patching lock | See the concurrent-patching lock note below |
| 14 | `ERROR_CODE_PAYLOAD_BUCKET_ACCESS_DENIED` | The node was denied access to the S3 bucket that holds the patch payload | Read the log |
| 15 | `ERROR_CODE_PAYLOAD_BUCKET_UNREACHABLE` | The node couldn't reach the patch payload bucket | Read the log |
| 16 | `ERROR_CODE_CHECKSUM_MISMATCH` | The downloaded payload failed its checksum check | Read the log |
| 17 | `ERROR_CODE_LOCAL_IO_ERROR` | A file read or write on the node failed | Read the log. If it shows the disk is full, follow the Disk Space playbook in Step 3 |
| 18 | `ERROR_CODE_OS_OR_SSM_AGENT_VERSION` | The Windows version or the SSM Agent version is not supported | Read the log to see which one |
| 21 | `ERROR_CODE_PAYLOAD_BUCKET_TLS` | The connection to the payload bucket failed in the TLS handshake | Read the log |
| 22 | `ERROR_CODE_PAYLOAD_BUCKET_CERT_AUTH` | The connection to the payload bucket failed certificate validation | Read the log |
| 160 | `FAILED_UPDATES_NO_REBOOT_REQUIRED` | Some updates failed, and no reboot is required | Classify each failed update on its own HRESULT with the Windows Update table below |
| 3010 | Standard console exit code for reboot required | Updates were installed, and a reboot is required to finish | Reboot, then run a `Scan`; the node stays Non-Compliant until reboot + Scan |

**Log signatures behind exit code `1`:** a failed install exits with the generic `1`, so classify the cause from the log:

- **Package installation failure, full or partial:** the log names the packages that failed to install, and some packages may have installed. Classify each failed package from its own log signature with the Step 1 tables, e.g., "No match for argument" is Package not found, a lock message is Package locked, and "nothing provides" or "conflicts with" is a Dependency conflict. Follow the matching Step 3 playbook for each of those classes. "GPG check FAILED" or "NO_PUBKEY" is a missing or untrusted GPG key, which has no Step 3 playbook, so treat it as the "GPG key missing" case in Step 2 B (configuration fix, then re-patch). Apply Multi-Error Logs when packages fail for different reasons.
- **Repository unreachable:** the log shows "Failed to connect" or "Cannot download repomd.xml". Follow the Repository Unreachable playbook in Step 3, whether the code is `1` or `32`.
- **Override list access denied:** the log shows `Access denied to provided InstallOverrideList: <url>`. The payload could not read the override list, so no patch was installed. With an `https://` URL, the node fetched the file without credentials, so a private object returns access denied; resend with `s3://<bucket>/<key>`. With an `s3://` URI, check that the instance role has `s3:GetObject` on the key, and `kms:Decrypt` if the object uses SSE-KMS.
- **Out of memory:** the log shows `Killed` or `Cannot allocate memory`. Upgrade to a larger instance type, free memory by stopping non-essential services, or check for memory leaks. Verify OOM kills with `sudo journalctl -r` or `sudo dmesg -T`.

**Log signatures behind exit code `16`:** if the step failed before the log printed "Using python binary:", it is the Python check; otherwise it is the checksum.

- **Python and package manager check (Linux only):** the log shows "Unable to import yum module, please check version compatibility between Yum and Python" or "An unsupported package manager and python version combination was found." Report which message appeared. Install a Python and package manager combination that Patch Manager supports on that OS, then rerun.
- **Payload checksum:** the log shows "`<payload>` sha256 check failed, should be X, but is Y". The payload was corrupted or altered in transit. Rerun, and if it fails again, check for proxies or TLS inspection between the node and the patch payload S3 bucket.

**Reboots on Linux and macOS.** The payload exits `194` to ask SSM Agent for a reboot ([Handling reboots when running commands](https://docs.aws.amazon.com/systems-manager/latest/userguide/send-commands-reboot.html)). The agent reboots the node and runs the step again, so `194` is never the final `ResponseCode`, and no final Linux or macOS exit code means "reboot pending". Report a pending reboot from patch state instead. Under `NoReboot`, installed patches are `InstalledPendingReboot`, and the node stays Non-Compliant until a reboot and a `Scan`. Under `RebootIfNeeded`, the node reboots, and the step then reports `0` if every package installed, or `1` if some packages failed, so classify those failures from the log. Package-manager exit codes (yum/dnf/apt/zypper) can also appear in the log. They are not Run Command exit codes, so interpret them from the log.

**Do not fabricate exit codes.** Values such as `247`, and constant names like `YUMERR_LOCK` and `YUMERR_REBOOT_NEEDED`, are **not** Run Command exit codes, so do not attribute them to the patch operation or invent meanings for them. If such a value appears in a log, treat it as a package-manager code from that log. Exit code `17` is `ERROR_CODE_LOCAL_IO` (`ERROR_CODE_LOCAL_IO_ERROR` on Windows), a local file read or write failure, and it does not mean lock contention. Classify lock, permission, and package-availability failures on their log signatures, not on invented codes.

**Concurrent-patching lock (exit code `4`):** A patch operation that exits with code `4` hit the SSM concurrent-patching lock — another patch operation is already running on the node (`Cannot acquire lock ... Another patching operation is in progress`). This applies to Linux, Windows and macOS. Remediation: wait for the in-flight patch operation to finish and avoid launching concurrent patch operations (for example, overlapping maintenance windows, State Manager associations, or a manual `Patch now`), then retry. Do not treat exit `4` as "no applicable patches", and do not force-delete the concurrent lock while another patch operation is still running.

**Windows Update error codes (Windows instances only):**

Windows Update HRESULTs (the `0x8……` codes) are Windows Update Agent / CBS servicing-stack errors — a **different layer** from the patch-operation exit codes above. Do not conflate the two: an HRESULT such as `0x80070570` is a Windows Update install error, not a patch payload exit code (the Windows payload's own reboot exit code is `3010`). Classify each Windows failure on its HRESULT and apply only OS-appropriate remediation for that specific error; look the code up in the Microsoft reference below rather than treating it as a patch-operation exit code.

The table below decodes common Windows Update HRESULTs to their meaning and remediation. Every row is consistent with the Microsoft reference cited below (**T1**, the authoritative source for this table); look up any code not listed here in that reference rather than inferring a meaning, and never fabricate a decode.

| HRESULT | Name | Meaning and remediation |
|---------|------|-------------------------|
| 0x80070005 | E_ACCESSDENIED | Access denied on a servicing object. Check file-system/registry permissions and review CBS.log for the denied object, then restore the correct permissions. |
| 0x80070422 | ERROR_SERVICE_DISABLED — the Windows Update service (wuauserv) is disabled or not running | Check whether the Windows Update service is running. |
| 0x80070490 | ERROR_NOT_FOUND | Missing architecture info in the driver registry. Manually add the missing `Arch` value under `HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\ComponentBasedServicing\DriverOperations`. |
| 0x80070570 | ERROR_FILE_CORRUPT | Component-store corruption. Repair with `DISM /Online /Cleanup-Image /RestoreHealth` then `sfc /scannow`, and restart. |
| 0x800706be | (failed cumulative update) | The last cumulative update is corrupted. Correct the package's `CurrentState` value in the registry (for example `0x00000070` = installed, `0x00000020` = resolved). |
| 0x80070bc9 | ERROR_FAIL_REBOOT_REQUIRED | A restart is pending to complete or roll back servicing, often with TrustedInstaller startup set to Manual. Restart, and set the Windows Modules Installer (TrustedInstaller) service startup to Automatic. |
| 0x80072ee2 | WININET_E_TIMEOUT | The operation timed out. Unable to **scan** for updates because the node cannot reach Windows Update, Configuration Manager, or WSUS. This is a network-reachability failure, not a servicing-stack fault — do not repair the component store for it. Confirm the node can reach the update source it is configured for by working through the network layers in the Repository Unreachable playbook in Step 3; do not assume which layer is responsible before checking them. |
| 0x80072f8f | WININET_E_DECODING_FAILED | TLS 1.2 is not configured. Install KB3140245 to enable TLS 1.1/1.2 as default secure protocols in WinHTTP. |
| 0x800f081f | CBS_E_SOURCE_MISSING | Component-store corruption. Repair with `DISM /Online /Cleanup-Image /RestoreHealth` then `sfc /scannow`, and restart. |
| 0x800f0821 | CBS_E_ABORT | CBS servicing-stack transaction timeout. Install servicing-stack update KB4493473 or later, then retry. |
| 0x800f0831 | CBS_E_STORE_CORRUPTION | Component-store corruption. Repair with `DISM /Online /Cleanup-Image /RestoreHealth` then `sfc /scannow`, and restart. |
| 0x80073701 | ERROR_SXS_ASSEMBLY_MISSING | Component-store corruption. Repair with `DISM /Online /Cleanup-Image /RestoreHealth` then `sfc /scannow`, and restart. |

For the component-store / CBS corruption codes (`0x80070570`, `0x800f081f`, `0x800f0831`, `0x80073701`), see also the Windows Component Store Corruption remediation in Step 3.

Reference: [Microsoft — Windows Update common errors](https://learn.microsoft.com/en-us/troubleshoot/windows-client/installing-updates-features-roles/common-windows-update-errors) — **T1** authoritative reference for the HRESULT decode table above.

#### Error code and message lookup

The tables in this section decode Windows Update HRESULTs that the Windows Update table above does not list, and the messages that `AWS-RunPatchBaseline` and the Linux package managers print in the `PatchLinux` step log. Classify with them, then follow the Step 3 playbook named in the row.

- Match on the code or message in the log. In a message, `{...}` stands for a value that varies, and ` / ` separates variants of the same message. Package manager wording differs between OS releases, so match on the distinctive part of the message.
- Decode only what a table or its cited source covers. A code or message that is in neither is reported verbatim and handled with the Unclassified fallback below.
- The Source column of the Linux message tables, other than the table of messages that are not the failure, says where the guidance comes from:
  - **AWS doc** is the [Patch Manager troubleshooting guide](https://docs.aws.amazon.com/systems-manager/latest/userguide/patch-manager-troubleshooting.html).
  - **Observed** means the fix has been seen to work in practice, but AWS documentation doesn't describe it. Present it to the customer as an undocumented fix, check that the evidence on this node matches, and let the customer decide.
  - **Message** means the action follows from what the message itself says, and AWS documentation doesn't describe it.
  - **Payload behavior** means the meaning comes from how the `AWS-RunPatchBaseline` payload code handles the message, and AWS documentation doesn't describe it.
- An action that changes the node, such as installing or removing a package, editing a configuration file, deleting cache files or rebooting, is shown to the customer and run only with their approval, under the Shared safety envelope in SKILL.md. Changes to IAM, VPC endpoint policies, routes or other infrastructure are outcomes to describe, as Step 2 says, and the customer makes them through their own change process.
- Take a `{...}` value that an action puts into a command, such as a repository name or a cache path, from the node's repository configuration or from the customer, not from the log text. Before you use it, reject it if it contains whitespace or any character that the [Repository Unreachable](#repository-unreachable) playbook rejects for `<repository-url>`, and single-quote it in the command.

##### Windows Update HRESULTs not in the table above

These rows add to the Windows Update table above. HRESULTs are hexadecimal, so match them without regard to letter case. The meaning and action in each row is summarized from Microsoft's [Windows Update common errors](https://learn.microsoft.com/en-us/troubleshoot/windows-client/installing-updates-features-roles/common-windows-update-errors) page, except `0x80240016`, which is from the [Windows Update error code reference](https://learn.microsoft.com/en-us/windows/deployment/update/windows-update-error-reference). Read the code's entry on that page for the full steps.

The HRESULT appears in the `PatchWindows` step log, for example `Exception from HRESULT: 0x80072EE2` after `An error occurred when attempting to search Windows Update.` Some payload versions also print a line of the form `HResult: <code> [<facility>] <name>: <hint>`, and the code in that line is the one to look up. Look the code up in both tables: `0x80072EE2` in this example is in the Windows Update table above, not in this one. A scan that can't reach Windows Update or WSUS can retry for a long time before it fails, so a long-running `Scan` doesn't show that the node reaches its update source.

| HRESULT | Name | Meaning and action | Playbook |
|---------|------|--------------------|----------|
| `0x80240022` | WU_E_ALL_UPDATES_FAILED | The operation failed for all updates, often because antivirus software blocks folders such as SoftwareDistribution. Read CBS.log to find the blocked file or folder. | None |
| `0x80240016` | WU_E_INSTALL_NOT_ALLOWED | Another installation was in progress, or the system was waiting for a mandatory restart. Microsoft lists no fix steps, so check for a concurrent install or a pending restart. | Package Locked, when another install is running |
| `0x80244022` | WU_E_PT_HTTP_STATUS_SERVICE_UNAVAILABLE | The update source returned HTTP 503. Check the network path and the proxy between the node and the update source. | Repository Unreachable |
| `0x80072EFE` | WININET_E_CONNECTION_ABORTED | BITS couldn't transfer the file. List the BITS jobs with `bitsadmin /list /allusers /verbose`, and check that the update URL is reachable through the node's proxy. | Repository Unreachable |
| `0x80072EFD`, `0x80D02002` | TIME_OUT_ERRORS | The operation timed out. Check that no firewall or proxy blocks the Microsoft download URLs. A network trace shows where the traffic stops. | Repository Unreachable |
| `0x8024401B` | WU_E_PT_HTTP_STATUS_PROXY_AUTH_REQ | The proxy requires authentication (HTTP 407). Check the node's WinHTTP and WinINet proxy settings. | Repository Unreachable |
| `0x8024402F` | WU_E_PT_ECP_SUCCEEDED_WITH_ERRORS | External .cab file processing completed with errors, which web filtering software can cause. Add the node to the filtering software's exception list. | Repository Unreachable |
| `0x80200053` | BG_E_VALIDATION_FAILED | Check that no firewall filters the downloads, because filtering can corrupt the responses the Windows Update client receives. | Repository Unreachable |
| `0x80244007` | WU_E_PT_SOAPCLIENT_SOAPFAULT | A SOAP fault, because Windows can't renew its Windows Update cookies. It is seen when the node scans against WSUS. Follow the article that Microsoft's entry for this code links. | None |
| `0x8007371B` | ERROR_SXS_TRANSACTION_CLOSURE_INCOMPLETE | Members of a servicing transaction are missing, which is component store corruption. | Windows Component Store Corruption |
| `0x800F0825` | CBS_E_CANNOT_UNINSTALL | A package can't be uninstalled, which is component store corruption. | Windows Component Store Corruption |
| `0x800F0922` | CBS_E_INSTALLERS_FAILED | The update rolled back because licence and product key tokens failed to update. Microsoft's fix gives the "User" and "Network Service" accounts write access to `C:\Windows\System32\spp`, which is a permission change for the customer to approve. | None |
| `0x800F0920` | CBS_E_HANG_DETECTED | A servicing hang, which follows `0x800F0821`. Apply the action for `0x800f0821` in the table above, and add CPU and memory if the node is undersized. | None |
| `0x8007000D` | ERROR_INVALID_DATA | The downloaded update is invalid or corrupt. Download the update again and install it. | None |
| `0x80070003` | ERROR_PATH_NOT_FOUND | The servicing stack can't reach a path. Find the invalid path in the latest CBS.log under `%Windir%\Logs\CBS`. | None |
| `0x80070020` | ERROR_SHARING_VIOLATION | A file is in use, often by a non-Microsoft filter driver such as antivirus software. Do a clean restart, then use Process Monitor and CBS.log to find the process. | None |
| `0x8024000B` | WU_E_CALL_CANCELLED | The user or a service cancelled the operation. | None |
| `0x80242014` | WU_E_UH_POSTREBOOTSTILLPENDING | The update's post-restart step is still pending. Restart the node, then run a `Scan`. | None |
| `0x8024000E` | WU_E_XML_INVALID | The update's XML data is invalid. Install the latest Windows Update Agent. | None |
| `0x8024D009` | WU_E_SETUP_SKIP_UPDATE | The Windows Update Agent self-update was skipped. A WSUS server may not be offering the self-update. | None |
| `0x80240020` | WU_E_NO_INTERACTIVE_USER | No interactive user is signed in. Microsoft's fix is to sign in and allow the restart, but `AWS-RunPatchBaseline` runs as SYSTEM with no signed-in user, so report the code and the update it names instead of asking the customer to sign in. | None |
| `0x80242006` | WU_E_UH_INVALIDMETADATA | The update contains invalid metadata. Rename the `SoftwareDistribution\DataStore`, `SoftwareDistribution\Download` and `catroot2` folders to `.bak` with Microsoft's steps, then download the updates again. | None |
| `0x80246017` | WU_E_DM_UNAUTHORIZED_LOCAL_USER | The account that ran the download isn't allowed to download updates. Microsoft's fix is an account with Local Administrator rights. | Permission Denied |
| `0x8024A10A` | USO_E_SERVICE_SHUTTING_DOWN | The update service shut down after a long idle period. Microsoft's fix is to keep the system active while updates install. For a Patch Manager run, run the operation again, and report the code if it happens again. | None |

`0x800F0805` and `0x80240439` also appear in Patch Manager logs, but neither Microsoft page has an entry for them. Report the code and the log lines around it, and use the Unclassified fallback. Don't give either code a meaning.

##### Linux payload and package manager messages

The `PatchLinux` step log carries these messages, and stderr often joins the last one to the exit status, for example `Invalid snapshot fetched from S3.failed to run commands: exit status 150`. Exit statuses above 128, other than `194`, aren't in the exit code tables above. The same number can mean different things in different payload versions, and the AWS troubleshooting guide shows some of these messages with other exit statuses than a current run prints, so classify on the message and not on the number.

###### Messages that wrap another error

These lines report that something failed earlier. Classify on the lines before them, or on the `Caused By:` text after them, and not on the wrapper.

| Message | Meaning | Action | Source |
|---------|---------|--------|--------|
| `Patching Operation failed with exit code {N} but instance needs reboot` / `Patching exit code is {N} and inventory reporting failed but reboot is required` | The payload logs this just before it asks SSM Agent for a reboot. Run Command sees the reboot request `194`, and the rerun after the reboot reports `1`. The second variant means the inventory upload failed, and it can appear even when every package installed. | Classify each failed package from its own lines above, or read `Caused By:` for the inventory failure. If an output shows exit status `195`, treat it as this message. | Payload behavior |
| `Failure occurred in the operation, patching exit code is {N} and inventory exit code is {N}` | The patch step failed. | Classify on the errors above it. | Message |
| `Error loading entrance module.` | The payload failed while loading its OS-specific module, and a trace follows. | Classify on the trace and the `Caused By:` line, using the missing-prerequisite rows below. | Message |
| `ImportError during payload execution: {error}` | The payload couldn't import a Python module. | Classify on the error text, using the missing-prerequisite rows below. | Message |
| `Patching operation completed with no result from APT. This can be a sign of exception during patching. Exiting with failure.` | The apt operation returned no result, usually after an earlier error. | Read the errors before it. Common causes are a network firewall that blocks port 80 to the Ubuntu repositories, and a repository with no Release file. | Observed |
| `Unable to perform local file operation.` | A local file operation failed (exit code `17`). | Read the error before it. `No space left on device` goes to the Disk Space playbook. | Message |
| `Unable to create dir: {path}` | The payload couldn't create its working directory. | Read the trace after it. `No space left on device` is Disk space, and a permission error is Permission denied. | Message |
| `Unable to save processed snapshot.json.` | Writing the patch snapshot to the node failed. | Read `Caused By:`. `No space left on device` is Disk space, and a permission error is Permission denied. | Message |
| `Unable to download BaselineOverride: {path}` | The baseline override object couldn't be downloaded. | Read `Caused By:`. A connection error goes to the Repository Unreachable playbook, and an access error to the BaselineOverride access row below. | Message |
| `Unable to upload inventory report.` / `Could not upload inventory report after retries.` | Uploading the patch inventory failed. | Read `Caused By:`. `ItemSizeLimitExceededException` or `TotalSizeLimitExceededException` goes to the inventory size row below. | Message |
| `All methods to obtain patches locally have failed, check logs for details` | Both zypper methods for listing patches failed. | Read the earlier zypper errors. | Message |
| `Failed to execute zypper command ['zypper', '--cache-dir', '{dir}', 'refresh']` | A zypper command failed. | Read the zypper error in the trace (`CLIInvokerException: Subprocess returned error code {n}`). `System management is locked by the application with pid {pid} (zypper)` is Package locked. This failure has been observed with SAP-specific SUSE repositories, but other repositories can cause it too. | Observed |

###### Missing or broken prerequisites on the node

| Message | Meaning | Action | Source |
|---------|---------|--------|--------|
| `Unable to find python.` | The node has none of `python3`, `python2.6`, `python2.7` or `python` (exit code `13`). | Install a Python that the node's package manager supports from the OS repositories, then rerun. Don't use `pip install` for this. A RHEL node with only `platform-python` has this problem. | Observed |
| `Neither curl nor wget is installed on the instance, abort.` | The payload downloads with curl or wget and found neither (exit code `12`). | Install curl or wget from the OS repositories, then rerun. | Message |
| `KeyError: 'SSM_COMMAND_ID'` | An older SSM Agent doesn't set the `SSM_COMMAND_ID` environment variable. | Update the SSM Agent. | Observed |
| `('Error importing module apt_entrance for ubuntu', 1) Caused By: No module named 'apt_pkg'` / `ModuleNotFoundError: No module named 'apt_pkg'` / `ModuleNotFoundError: No module named 'apt'` | The default `python3` isn't the OS Python that has the `python3-apt` module, for example after another Python was made the default. | Restore the OS default `python3`, reinstall `python3-apt`, then rerun. Don't use `pip install` to get past the import error. | Observed |
| `('Error importing module suse_entrance for suse', 1) Caused By: No module named '_bz2'` | A custom Python without the `_bz2` library ran the payload on SLES. | Use the OS Python, or repair the custom Python so that it includes the module. | Observed |
| `ModuleNotFoundError: No module named 'yum_package'` (with `Error importing module yum_generic_entrance for amazon_linux_2`) | A custom `dnf` binary on Amazon Linux 2 made Patch Manager choose Python 3, and yum needs Python 2.7. | After a backup such as an AMI, the operator removes the custom `dnf` so that Patch Manager uses Python 2.7 and yum. | Observed |
| `AttributeError: module 'lib' has no attribute 'X509_V_FLAG_NOTIFY_POLICY'` / `No module named '_cffi_backend'` | A pip-installed pyOpenSSL or cryptography package under `/usr/local/lib/python{X}/site-packages` conflicts with the OS packages. `No IMDS credentials found on instance.` often follows it. | Remove or repair the pip-installed packages so that the OS packages are used. | Observed |
| `WARNING: Could not install the python3-apt, this may cause the patching operation to fail.` | Installing `python3-apt` failed before patching started. | Classify on the apt error above it. Common causes are a dpkg lock held by a hung `apt-get` process, a full root filesystem, and third-party repositories with a missing GPG key or a certificate mismatch. | Observed |
| `FileNotFoundError: [Errno 2] No such file or directory: b'zstd'` | A repository publishes its update metadata as `.zst`, and the node has no `zstd` command. | Install `zstd` from the OS repositories, or disable the repository that publishes `.zst` metadata. | Observed |
| `Failed to successfully read updateinfo.xml files from DNF cache. Exiting, as this may result in missing security updates.` | The scan couldn't read a repository's `updateinfo.xml`. A missing `zstd` command is one cause. | Read the lines before it. A `zstd` error goes to the row above or to the decompression rows below. | Observed |
| `OSError: Unable to decompress updateinfo.xml file: /var/cache/dnf/{repo}/repodata/{file}-updateinfo.xml.zst. Error: {error}` | The payload couldn't decompress a repository's metadata. | Read the `Error:` text. A `FileNotFoundError` for `zstd` goes to the row above, and `already exists; not overwritten` to the row below. | Message |
| `zstd: /var/cache/dnf/{repo}/repodata/{file}-updateinfo.xml already exists; overwrite (y/N) ? not overwritten` | A decompressed copy left by an earlier run blocks decompression. | Run `dnf clean all`, or delete the stale decompressed `updateinfo.xml` files under `/var/cache/dnf/{repo}/repodata/`, then rerun. | Observed |
| `An error occurred (UnsupportedOperatingSystem) when calling the GetDeployablePatchSnapshotForInstance operation` / `This Operating System is not supported by SSM Patch Manager.` | Systems Manager doesn't recognise or support the node's OS. | Check the OS and release against the [Patch Manager prerequisites](https://docs.aws.amazon.com/systems-manager/latest/userguide/patch-manager-prerequisites.html). Updating an old SSM Agent that can't identify the release fixes it, and so does removing a duplicate `NAME=` line from `/etc/os-release`. | Observed |

###### Payload, snapshot and network failures

| Message | Meaning | Action | Source |
|---------|---------|--------|--------|
| `All {N} download attempts failed. Error code returned from {curl or wget} is {rc}` / `Unable to download payload: {url}.` | Every attempt to download the patch payload from S3 failed. `{rc}` is curl's or wget's own return code. | The outcome required is that the node reaches S3 on outbound TCP 443. Work through the network layers in the Repository Unreachable playbook. For curl return code `23`, the curl in use lacks permission to write to the filesystem, for example because a snap build replaced the package manager's curl. Reinstall the package manager's curl, or put its directory first in `PATH`. | AWS doc |
| `Unable to download payload: {url}. TLS related error was detected.` | The download failed in the TLS handshake (exit code `21`). | Check for a proxy or TLS inspection between the node and S3, and the node's TLS and CA configuration. | Message |
| `Unable to download payload: {url}. Certificate authentication related error was detected.` | Certificate verification failed (exit code `22`). | Check the node's CA certificates, its crypto policy, and any proxy that replaces certificates. The RHEL 9 `FUTURE` crypto policy rejects the S3 certificates with `SSL certificate problem: EE certificate key too weak`. | Observed |
| `Unable to extract tar file: {path}.` / `Unable to load and extract the content of payload, abort.` | Two `AWS-RunPatchBaseline` runs overlapped on the node, or `/var` doesn't have enough free space. | Make sure that no maintenance window has two Run Command tasks with the same priority and targets, and that only one maintenance window or State Manager association runs the document on the same targets and schedule. Check free space with `df -h /var`, and use the Disk Space playbook if it is low. | AWS doc |
| `('Get Snapshot failed', 143) Caused By: {error}` (stderr `Retrieving snapshot failed.`) | No response came back from Systems Manager, because of a connection error, a timeout, a DNS failure or a failure to load credentials. | Read `Caused By:`. A connection or timeout error goes to the Repository Unreachable playbook, checked against the Systems Manager endpoint. A dual-ENI node with the wrong default route is one cause. | Observed |
| `('Get Snapshot failed', 144) Caused By: {error}` (stderr `GetDeployablePatchSnapshotForInstance failed.`) | Systems Manager returned an error for `GetDeployablePatchSnapshotForInstance`. | Read the error code after `Caused By:`. `AccessDeniedException` means the node's identity needs `ssm:GetDeployablePatchSnapshotForInstance`. `ThrottlingException` means fewer nodes should patch at once, or the schedules should be staggered. Report any other code. | Message |
| `Could not download a valid snapshot` | Downloading the patch snapshot from its presigned S3 URL failed. | Read `Caused By:`. A connection error means the node can't reach the S3 endpoint, so check the network path and the S3 endpoint policy. | Message |
| `Invalid snapshot fetched from S3.` / `Unable to decompress snapshot file as gzip` / `Patch snapshot gzip is invalid json` | The download returned something other than the snapshot, usually an access-denied response. | The outcome required is that any S3 gateway endpoint policy on the node's route allows `s3:GetObject` on the AWS managed buckets that [SSM Agent communications with AWS managed S3 buckets](https://docs.aws.amazon.com/systems-manager/latest/userguide/ssm-agent-technical-details.html#ssm-agent-minimum-s3-permissions) lists. | Observed |

###### Repository and package manager failures

| Message | Meaning | Action | Source |
|---------|---------|--------|--------|
| `APT cache unable to fetch updates from sources, exiting` | `apt update` failed, and the underlying apt error is often not printed. | Read the apt errors above it. Common causes are an expired repository signing key, and a firewall that blocks the Ubuntu archives on port 80. | Observed |
| `Attempted to make dnf cache with all enabled repos but was unable to. Trying again with skip_if_unavailable.` | `dnf makecache` failed because a repository is unreachable, and the payload retries without it. | Find the unreachable repository, and fix or disable it. | Observed |
| `Errors during downloading metadata for repository '{repo}'` / `Failed to download metadata for repo '{repo}': Cannot download repomd.xml` / `Cannot prepare internal mirrorlist` | dnf couldn't download a repository's metadata. | Use the Repository Unreachable playbook. Causes include dnf proxy settings that differ from a working node, and `/etc/dnf/vars/awsregion` set to `default` instead of a Region code. | Observed |
| `[Errno 256] No more mirrors to try.` / `NoMoreMirrorsRepoError: failure: repodata/repomd.xml from {repo}` | The yum cache is corrupted, or a repository URL can't be reached. | Check that the node's repositories are configured and working. Report a failing third-party repository to its maintainer. Until it is fixed, the operator can disable it with `yum-config-manager --disable {repo-name}` and patch again. | AWS doc |
| `RepoError: Cannot retrieve metalink for repository: {repo}. Please verify its path and try again` | dnf can't fetch the repository's metalink. | The outcome required is a network path from the node to the repository. Otherwise the operator disables the repository with `yum-config-manager --disable {repo}`. | Observed |
| `Could not retrieve mirrorlist {url} error was {n}: curl#6 - Could not resolve host: mirrorlist.centos.org` | The CentOS 7 mirror list was retired after CentOS 7 reached end of life. | Tell the customer that scans fail because the configured repositories no longer serve CentOS 7. | Observed |
| `Failed to parse output from cli. Output from 'dnf updateinfo --all --list' did not...` / `Unable to find required pattern {pattern} in update notice` | A repository's update metadata breaks the parsing of `dnf updateinfo`. | Run the read-only `sudo dnf updateinfo --all --list` to find the repository. No documented fix exists. | Message |
| `Unable to find any updateinfo.xml files in /var/cache/dnf or the cachedir specified in /etc/dnf/dnf.conf.` | The dnf cache has no `updateinfo.xml`, because the repository publishes none or the metadata refresh failed. | Run `dnf clean all` and `dnf makecache --refresh`, check `dnf updateinfo list available`, and scan again. For a patch source that publishes no `updateinfo.xml`, the baseline needs the default repositories or non-security updates enabled. | Observed |
| `Repository {name} is listed more than once in the configuration` | Two files define the same repository, for example a stale `.rpmsave` copy. | Remove the duplicate definition and rebuild the yum cache. | Observed |
| `This system is not registered with an entitlement server. You can use rhc or subscription-manager to register.` / `Unable to read consumer identity` | The subscription-manager dnf plugin is enabled on RHUI-based RHEL that isn't registered with Red Hat. | Mostly a warning, but it can slow every dnf run. Disabling the plugin (`auto_enable_yum_plugins=0`, `manage_repos=0`) removed it. | Observed |
| `The following signatures couldn't be verified because the public key is not available: NO_PUBKEY {key id}` | The repository's GPG key expired or is missing. | Take the key ID and repository from the log, and refresh or re-add the key by the repository vendor's documented method. Until the vendor fixes a failing key, the operator can comment out the repository in `/etc/apt/sources.list`. | AWS doc |
| `EXPKEYSIG {key id}` / `The repository '{url}' is not signed` / `The repository '{url}' does not have a Release file` / `repomd.xml GPG signature verification error: Bad GPG signature` | A repository's key expired, the repository is unsigned, or it was removed or moved. | Refresh the vendor's key, or remove the repository if the node doesn't use it. | Observed |
| `W: Some index files failed to download. They have been ignored, or old ones used instead.` | apt couldn't fetch one or more repository indexes. | Read the lines above it for the failing repository and its key or network error. | Observed |

###### Locks, dependencies and package state

| Message | Meaning | Action | Source |
|---------|---------|--------|--------|
| `install errors: dpkg: error: dpkg frontend is locked by another process` | Another process is using the package manager. | After that process completes, run a new patch operation. Use the Package Locked playbook. | AWS doc |
| `E: Could not get lock /var/lib/apt/lists/lock. It is held by process {pid} (apt-get)` / `E: Unable to lock directory /var/lib/apt/lists/` / `E: Unable to acquire the dpkg frontend lock (/var/lib/dpkg/lock-frontend), is another process using it?` | Another apt or dpkg process holds the lock, often an `apt-daily` job. | Use the Package Locked playbook. Stopping the `apt-daily` and `apt-daily-upgrade` timers from overlapping the patch window prevents it. | Observed |
| `E: dpkg was interrupted, you must manually run 'dpkg --configure -a' to correct the problem.` | One or more packages are misconfigured. | Run the read-only checks `sudo apt-get check` and `sudo dpkg -C`. The operator then runs `sudo dpkg --configure -a`, and `sudo apt --fix-broken install` if needed. | AWS doc |
| `APT cache has broken packages, exiting` | The apt cache reports broken package dependencies. | Run the read-only `sudo apt-get check`. The operator then runs `sudo apt --fix-broken install`. | Observed |
| `E: Unmet dependencies. Try 'apt --fix-broken install' with no packages (or specify a solution).` / `E:Unable to correct problems, you have held broken packages.` | apt package dependencies are broken, or packages are held. | Use the Dependency Conflicts playbook. The operator runs `apt --fix-broken install` and `apt-get check`, then reruns. | Observed |
| `Failed to install package: {name}-{version}.{arch}` | dnf couldn't install that package, and the reason is in the dnf output before it. | Read the dnf output. EKS-optimized Amazon Linux 2023 AMIs version-lock `kernel`, `containerd` and `amazon-ec2-net-utils`, so those packages fail. Reject them in a custom patch baseline, because Patch Manager does not apply exclusions set in the package manager configuration. | Observed |
| `Commit subprocess had dependency check issues. Exit Code: 4` / `CLIInvokerError(error_message='Dependency check failure during commit process', error_code='4')` | zypper couldn't resolve package dependencies during the commit. The `4` is zypper's own code, not Run Command exit code `4`. | Use the Dependency Conflicts playbook. Updating `libzypp` and `libsolv-tools`, or excluding an old AWS CLI version 1 package, resolves it. | Observed |
| `Package: {name} not updated by yum- this could be because the requested version is already installed, or yum failed to upgrade the package` / `Protected multilib versions: {pkg}.noarch != {pkg}.x86_64` | Two builds of the same package are installed, for example a `noarch` and an `x86_64` `amazon-efs-utils`. | The operator removes the conflicting `noarch` package and reinstalls, or uses `yum swap`, then reruns. | Observed |
| `Error unpacking rpm package {pkg}` (often with `{pkg} was supposed to be removed but is not!`) | The package is installed both by pip and by yum or dnf, for example `urllib3`. | Keep the package only in the default package manager. AWS's example is `sudo pip uninstall urllib3`, which the operator runs. | AWS doc |
| `error: cannot open Packages database in /var/lib/rpm` / `error: db5 error(-30973) from dbenv-failchk: BDB0087 DB_RUNRECOVERY: Fatal error, run database recovery` / `error: rpmdb: BDB0113 Thread/process {id} failed: BDB1507 Thread died in Berkeley DB library` | The RPM database is corrupted or has stale locks, for example after a step timeout ended a dnf run. | After a backup such as an AMI, the operator moves the `__db*` files out of `/var/lib/rpm`, runs `dnf clean all`, reboots to clear the stale locks, and reruns. | Observed |

###### Permissions and configuration

| Message | Meaning | Action | Source |
|---------|---------|--------|--------|
| `Unable to download file from S3: s3://aws-quicksetup-patchpolicy-{id}/baseline_overrides.json` / `botocore.exceptions.ClientError: An error occurred (403) when calling the HeadObject operation: Forbidden` | The Quick Setup patch policy was created without the option to add the required IAM policies to existing instance profiles, or the role lacks the `QSConfigId` tag. `No IMDS credentials found on instance.` often follows it. | Present both documented fixes: recreate the patch policy with that option, or add the required permissions and tags to each instance profile and service role. A `QSConfigId` tag value with a trailing space also causes it. | AWS doc |
| `No IMDS credentials found on instance.` | This line usually follows another error, and the instance metadata credential is rarely the cause. | Don't conclude an IMDS problem from this line alone. Read the lines before it. A `baseline_overrides.json` 403 goes to the row above, and `X509_V_FLAG_NOTIFY_POLICY` to the pip-installed package row. If neither is there, verify the instance profile and its credentials from the instance metadata service, then use the Permission Denied playbook. | Observed |
| `No IMDS token found. Failing operation.` / `No IMDS role found. Failing operation.` / `Unable to use Instance Metadata Credentials.` | The payload couldn't get a token, a role or credentials from the instance metadata service. | Verify the instance profile and the node's access to the instance metadata service, then use the Permission Denied playbook. | Message |
| `GetDeployableSnapshotForInstance had access denied and no metadata credentials were available` / `DescribeAssociation had access denied and no metadata credentials were available` | The node's identity was denied the call. For `GetDeployableSnapshotForInstance`, stderr may show `Unexpected error (exit code 145)` instead. | The outcome required is that the node's identity has `ssm:GetDeployablePatchSnapshotForInstance` and `ssm:DescribeAssociation`. The customer can confirm the denial in CloudTrail. | Payload behavior |
| `DescribeAssociation failed.` / `get_patch_baseline failed` / `get_patch_baseline had access denied.` / `DescribePatchBaselines failed` / `DescribePatchBaselines had access denied.` / `GetResources failed` / `GetResources had access denied.` | A Systems Manager or tagging API call returned an error or was denied. | Read `Caused By:`. For access denied, the node's identity needs `ssm:DescribeAssociation`, `ssm:GetPatchBaseline`, `ssm:DescribePatchBaselines` or `tag:GetResources`, matching the call. The stderr summary for `DescribePatchBaselines` can name the wrong case, so trust `Caused By:`. | Message |
| `Access denied to provided BaselineOverride: {path}` | The payload couldn't read the baseline override object. | Same as the override list access denied signature under exit code `1` above: resend an `https://` URL as `s3://{bucket}/{key}`, or give the role `s3:GetObject` on the key and `kms:Decrypt` for SSE-KMS. | Message |
| `More than one baseline with tag key: {key} values {values} and operating system: {os}.` (stderr `Multiple baselines matching tag key, value pair for Operating System found. Unable to determine which baseline to use. Failing operation.`) | More than one patch baseline matches the node's tags and OS. | The customer changes the tags or baselines so that exactly one matches. | Message |
| `Provided Baseline Override was not a JSON Array` / `Multiple Baseline Overrides provided for given OS: {os}` / `Unable to find Baseline Override for Operating System: {os}, in BaselineOverride.` | The baseline override is malformed, or it doesn't have exactly one baseline for the node's OS. | The customer corrects the override to a JSON array with exactly one baseline for each OS. | Message |
| `Cannot provide both Baseline Override and Install Override List` / `Cannot provide both Patch Configuration Id and Baseline Override` | Two options that can't be combined were both set. | The customer supplies only one of the two. | Message |
| `Baseline tags must match regex {regex} but do not. Tags provided were: {tags}` | The baseline tags don't match the allowed pattern. | The customer corrects the tags. | Message |
| `Exception: Unknown operation: {type}` | The `Operation` parameter wasn't `Scan` or `Install`. | Rerun with a valid value. | Message |

###### Reboot and inventory messages

| Message | Meaning | Action | Source |
|---------|---------|--------|--------|
| `Execution reboot count exceeded limit of {N}, failing execution.` / `Patch operation has rebooted too many times, aborting.` / `Patching payload failed to reboot {N}x in a row, reporting failure code 3` | The reboot limit was reached (exit code `3`). | Follow exit code `3` in the Linux exit code table above. | Message |
| `LastNoRebootInstallOperation time has been damaged,please reboot system to keep it compliant` / `LastNoRebootOperationTime has been damaged. Please reboot the system to remain compliant.` | The stored time of the last no-reboot install is invalid. | Reboot the node, as the message says, then run a `Scan`. | Message |
| `Encounter service side error when uploading the inventory` | The inventory upload failed. AWS documents two `AWS-RunPatchBaseline` runs at the same time on the node as one cause. | Read `Caused By:`. If it shows overlapping runs, make sure that no State Manager association, maintenance window task or other schedule runs the document on the same node at around the same time. | AWS doc |
| `ItemSizeLimitExceededException` / `TotalSizeLimitExceededException: ... PutInventory operation: Instance [{id}]'s inventory data size [{n} KB] of type [AWS:ComplianceItem] exceeded the limit of {n} KB.` | The patch inventory upload exceeded an inventory size limit. | Reduce other inventory collection, such as `AWS:Application`, and scan again. Check Service Quotas for whether the limit is adjustable. | Observed |

###### Messages that are not the failure

These lines appear in logs of runs that succeed. Don't classify on them, and read the rest of stdout and stderr for the real error.

| Message | Why it is not the failure |
|---------|---------------------------|
| `Encountered error while loading dependency "{module}" to log the dynamically resolved version. Continuing...` (often with `No module named 'botocore'`) | The payload only logs library versions here, and the run continues. |
| `Exceeded Inventory Size Limit, retry without uploading {data}` | The payload retries with less data. It is a failure only if `Could not upload inventory report after retries.` follows. |
| `Shell command yum returned Non-Zero exit code. stderr: b'Error: No matching Packages to list\n'` | The payload checks for kernel live patch packages, and yum exits non-zero when none are installed. |
| `Unable to gain SELinux access for possible kernel updates, code: 1. This warning can be safely ignored if SELinux is not enabled.` / `/usr/bin/chcon: failed to get security context of '/usr/bin/yum': No data available` | Harmless when SELinux is off or the run succeeded. If the run failed, look for another error before suspecting SELinux labels. |
| `Can't determine Package Manager version` | Informational. |
| `Could not read inventory summary locally at /var/log/amazon/ssm/patch-configuration/patch-inventory-from-last-operation.json` | No inventory was saved by an earlier run, for example on the first run. Fix any nearby `Error importing module` first. |
| `Unable to locate yum, code: 1.` | Expected on apt-based nodes, which have no yum. |
| `Failed to get unit file state for kpatch.service: No such file or directory` | Kernel Live Patching isn't enabled. On EKS-optimized Amazon Linux 2023 nodes it can appear next to a real failure, so check for `Failed to install package` lines. |
| `RuntimeWarning: The default behavior of tarfile extraction has been changed to disallow common exploits (including CVE-2007-4559)` | A Python warning that doesn't stop the run. |
| `Failed to parse dependency {dependency} into nevra components, only full taxonomy will be used` | Informational. The payload falls back to the full package name. |
| `SNIMissingWarning: An HTTPS request has been made, but the SNI (Server Name Indication) extension to TLS is not available on this platform.` | The message doesn't indicate an error by itself. |

#### Unclassified fallback

If the error is classified as **Unclassified** or the exit code does not match any of the above, skip Steps 2–3 and instead:

1. Report the exact exit code and the raw error message, after redaction, to the customer — do not guess or fabricate an interpretation
2. Use general knowledge of the OS package manager (yum/dnf/apt/Windows Update) to reason about potential causes based on the error context, exit codes, and package manager output
3. Suggest the customer check the stdout/stderr logs on the instance. The log path follows this general structure:
   - **macOS:** `/opt/aws/ssm/data/<instance-id>/document/orchestration/<command-id>/<plugin-name>/<step-name>/`
   - **Linux** `/var/lib/amazon/ssm/<instance-id>/document/orchestration/<command-id>/<plugin-name>/<step-name>/`
   - **Windows:** `C:\ProgramData\Amazon\SSM\InstanceData\<instance-id>\document\orchestration\<command-id>\<plugin-name>\<step-name>\`

   The `<plugin-name>` and `<step-name>` vary depending on the document used and the instance OS. For example:
   - `AWS-RunPatchBaseline` uses `awsrunShellScript/PatchLinux` on Linux, `awsrunPowerShellScript/PatchWindows` on Windows, or `awsrunShellScript/PatchMacOS` on macOS
   - `AWS-RunShellScript` uses `awsrunShellScript/runShellScript`
   - Association-based executions may use different step names

   Rather than hardcoding, determine the correct path by checking the command's document name and the instance platform from the error context. If unsure, list the orchestration directory for the command ID to identify the correct subdirectory.
4. Reference the SSM Patch Manager troubleshooting documentation: https://docs.aws.amazon.com/systems-manager/latest/userguide/patch-manager-troubleshooting.html
5. Propose a best-effort remediation if possible, clearly indicating it is best-effort and should be verified before executing
6. If no reasonable remediation can be determined, suggest the customer contact AWS Support with the command ID and exit code for further investigation

### Step 2: Determine Remediation Approach

**Describe infrastructure outcomes; do not create infrastructure.** This skill is executed by an
agent that may hold credentials with write access, and a remediation phrased as an action reads as an
instruction to perform it. Several remediations in this file are phrased that way — "adding a VPC
endpoint", "increasing the EBS volume size", "creating a maintenance window". Treat all of them as
things to describe, not to do. For anything beyond the patch operation itself and read-only
diagnostics:

- State the **outcome required** — for example "the node needs to reach the Microsoft Update
  endpoints on TCP 443" — and leave the mechanism and the implementation to the customer.
- Assume the environment is managed as infrastructure as code (CloudFormation, CDK, Terraform, or
  similar). A resource you create directly will be drift: it will conflict with the next deployment,
  may be reverted or duplicated, and will not exist in the customer's source of truth. Even a
  correct fix applied out of band is the wrong fix.
- Hand the outcome to the customer to implement through their own change process. If they ask you to
  make the change, confirm which tool owns that resource and change it there, not through the API.
- This applies to networking (routes, gateways, security groups, NACLs, endpoints), IAM, storage, and
  maintenance windows alike. It does not restrict reading state, or running the patch operation
  itself once the customer has approved it.

Based on the error classification, determine whether to propose:

**A. One-time patch installation** — For transient issues that can be resolved immediately:

- Repository temporarily unreachable (retry)
- Disk space that can be freed

**B. Configuration fix + re-patch** — For issues requiring a configuration change before retrying:

- Repository misconfiguration
- GPG key missing
- Permission issues
- Network/VPC configuration
- Windows component-store / CBS corruption (repair the component store with the standard Windows servicing-stack tooling before re-patching)

**C. Patch schedule adjustment** — For issues requiring a broader remediation plan:

- Dependency conflicts requiring patch ordering
- Multiple interdependent packages failing
- Patches requiring a reboot sequence

### Step 3: Generate Remediation Plan

For each failed patch, produce a remediation plan based on the error category:

#### Dependency Conflicts

1. Identify the conflicting packages from the error output
2. Check the current installed versions:

   ```bash
   jq -n --arg instanceId '<instance-id>' \
     '[{Key: "AWS:InstanceInformation.InstanceId", Values: [$instanceId], Type: "Equal"}]' \
     > '<workdir>/inventory-filters.json'
   aws ssm get-inventory \
     --filters 'file://<workdir>/inventory-filters.json' \
     --result-attributes '[{"TypeName": "AWS:Application"}]' \
     --region '<region>'
   ```

3. Propose a resolution:
   - Surface the specific conflicting packages and versions so the conflict can be resolved before retrying — a dependency conflict is reported as `Failed-NonCompliant` and will keep failing on a blind retry
   - Recommend creating a custom patch baseline that excludes the conflicting patch until the dependencies are resolved
   - Defer the OS-level dependency-resolution mechanics (which package to change and in what order) to the operator and the instance's native package manager rather than prescribing them here

#### Repository Unreachable

1. Verify network connectivity from the instance:
   Use `AWS-RunShellScript` for Linux/macOS or `AWS-RunPowerShellScript` for Windows (determine from the instance platform).

   Take `<repository-url>` / `<repository-host>` from the node's repository configuration or from the customer, not from free log text. Strip any `user:pass@` first, then check the URL against `^https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~/%-]*)?$` and the host against `^[A-Za-z0-9.-]+$`. Reject any value that contains whitespace, `` ` ``, `'`, `"`, `$`, `;`, `|`, `&`, `<`, `>`, `(` or `)`. Single-quote the value in the command. On Windows, `<repository-port>` is the port in the node's `WUServer` URL when that value is set, for example 8530 or 8531 for WSUS, or 80 or 443 from the URL scheme when the URL names no port. It is 443 for public Microsoft Update. It must be digits only, from 1 to 65535. The command runs as root (Linux) or SYSTEM (Windows).

   Build the parameters file with `jq` in the private directory (SKILL.md Shared safety envelope), so the JSON quoting is done by a tool. Show the customer the document name, the full command text and the instance ID, and wait for an explicit yes.

   ```bash
   # Linux/macOS
   jq -n --arg url '<repository-url>' '{commands: ["curl -I \u0027\($url)\u0027 --connect-timeout 5"]}' \
     > '<workdir>/repo-check.json'
   aws ssm send-command \
     --instance-ids '<instance-id>' \
     --document-name AWS-RunShellScript \
     --parameters 'file://<workdir>/repo-check.json' \
     --region '<region>'

   # Windows
   jq -n --arg host '<repository-host>' --arg port '<repository-port>' \
     '{commands: ["Test-NetConnection -ComputerName \u0027\($host)\u0027 -Port \($port)"]}' \
     > '<workdir>/repo-check.json'
   aws ssm send-command \
     --instance-ids '<instance-id>' \
     --document-name AWS-RunPowerShellScript \
     --parameters 'file://<workdir>/repo-check.json' \
     --region '<region>'
   ```

2. Establish the node's network path to the update source it is configured for. Check each layer
   below and report what each one showed. Any single layer can be the cause, more than one can be
   wrong at the same time, and the order here is an investigation order, not a ranking of likelihood
   — do not assume one layer is the more probable culprit or stop at the first thing that looks
   unusual.

   - **Route table.** Find the table that actually applies to the node's subnet:

     ```bash
     aws ec2 describe-route-tables \
       --filters 'Name=association.subnet-id,Values=<subnet-id-of-the-instance>' \
       --region '<region>'
     ```

     **An empty result does not mean there is no route table.** The `association.subnet-id` filter
     matches only route tables *explicitly* associated with the subnet; a subnet with no explicit
     association implicitly uses the VPC's main route table. If the call returns nothing, look up the
     main table before drawing any conclusion:

     ```bash
     aws ec2 describe-route-tables \
       --filters Name=association.main,Values=true 'Name=vpc-id,Values=<vpc-id-of-the-instance>' \
       --region '<region>'
     ```

     Evaluate whichever table applies, and compare its routes against **where the update source
     actually is**. A route to that destination may be a default route (`0.0.0.0/0`) via an internet
     gateway, NAT gateway, transit gateway, virtual private gateway, or a firewall or appliance
     endpoint, or it may be a more specific prefix, a peering route, or a route learned over Direct
     Connect or VPN. The absence of a `0.0.0.0/0` route is not by itself a fault: a node reaching an
     internal update source over peering or a private circuit does not need one. What matters is
     whether a route exists for the source's address range.
   - **Security group egress.** `DescribeSecurityGroups` for the node's groups. Confirm the required
     destination and port are permitted outbound. Security groups are stateful, so return traffic is
     implicitly allowed.
   - **Network ACLs.** `DescribeNetworkAcls` for the subnet. These are stateless and evaluated
     independently of security groups, so both the outbound and the return direction must be
     permitted, including ephemeral ports.
   - **Proxy configuration on the node.** A WinHTTP or WinINet proxy (Windows) or `http_proxy`
     environment and package-manager proxy settings (Linux) can direct update traffic to an
     unreachable or wrong destination even when the VPC path is correct.
   - **DNS.** If names fail to resolve, look at VPC DNS attributes, a private hosted zone, or a
     custom resolver. If names resolve but TCP fails, DNS is working and the cause is elsewhere in
     this list.

   Draw the conclusion from the combination, not from one layer in isolation. For example, if the
   security group permits the traffic and NACLs permit it but the applicable route table has no route
   covering the update source's address range, then the path is missing and no repository-side or
   server-side change will fix it. Equally, a correct route table proves nothing on its own if a NACL
   or a proxy is dropping the traffic.
3. Propose a resolution:
   - Address the specific layer or layers that Step 2 showed to be blocking, and say which. When
     proposing **security group or NACL rules**, scope them to the required destination (a prefix
     list, a specific CIDR, or the update source's address) — **NEVER recommend `0.0.0.0/0` as a
     security group or NACL rule**; it is overly permissive and violates least-privilege. For
     AWS-service repositories, a VPC endpoint keeps the traffic off the internet and is preferable to
     opening egress. (This prohibition concerns security group and NACL rules. A `0.0.0.0/0` **route
     table entry** targeting a NAT or transit gateway is a normal private-subnet egress pattern and
     is not the same thing — but flag that a route table change affects every instance in that
     subnet.)
   - If DNS resolution is failing → check VPC DNS attributes, any private hosted zone, and any custom
     resolver.
   - If transient → suggest scheduling a retry with `AWS-RunPatchBaseline`, scoped to the failed patch with an `InstallOverrideList` as in [Step 4](#step-4-propose-execution-method)
   - **Windows nodes and their update source.** Establish which source the node is configured for
     before proposing anything, by reading the `WindowsUpdate` policy on the node:
     `HKLM\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate` — a `WUServer` value means it is
     pointed at an internal server (WSUS or Configuration Manager); no `WUServer` means it targets
     public Microsoft Update. The fix differs:
     - **`WUServer` is set** — the node has an internal update source and the problem is reaching it.
       Verify connectivity to that host and port from the node, work through the network layers in item 2
       of this playbook against that internal address, and confirm the server itself is healthy and actually carries
       the approved updates. Whatever the layer turns out to be, it is not a reason to change the
       update source.
     - **No `WUServer`** — the node targets public Microsoft Update, and there is **no AWS VPC
       endpoint for Windows Update**; it is a Microsoft-hosted internet service, so "add a VPC
       endpoint" cannot resolve it. The interface endpoints for `ssm`, `ssmmessages` and
       `ec2messages` keep the node visible to Systems Manager but give it no path to Microsoft, which
       is why a node can report `Online` and still fail every scan.

       **The outcome required is that the node can reach the Microsoft Update endpoints on outbound
       TCP 443.** Report that as the gap, and report which layer from item 2 is blocking it. Stop
       there — how that connectivity is delivered is the customer's architectural decision, and per
       the guardrail in Step 2 you should not create it.

       Do not name a mechanism as *the* fix. There is no single right answer: organisations reach
       external endpoints through centralised egress on a transit gateway, an inspection or proxy
       tier, a managed NAT in a shared-services account, or an on-premises path over Direct Connect
       or VPN, among others. Many already have a sanctioned pattern and a node that cannot reach
       Microsoft Update is simply not attached to it, which may need no new infrastructure at all. Ask
       what their existing egress path is rather than proposing one, and let them tell you how their
       estate does this.

       If they ask what the options cost, note that several egress mechanisms are billed resources
       with ongoing hourly and data-processing charges, direct them to the relevant AWS pricing pages
       for current rates rather than quoting figures, and let them choose.

     If the subnet must stay isolated and there is no internal update source, say plainly that the
     node cannot be patched from public Microsoft Update in that configuration, and let the customer
     decide between changing the network posture and introducing an internal source.

#### Disk Space

1. Check available disk space:
   Use `AWS-RunShellScript` for Linux/macOS or `AWS-RunPowerShellScript` for Windows (determine from the instance platform). Show the customer the document name, the full command text and the instance ID, and wait for an explicit yes.

   ```bash
   # Linux/macOS
   aws ssm send-command \
     --instance-ids '<instance-id>' \
     --document-name AWS-RunShellScript \
     --parameters '{"commands": ["df -h"]}' \
     --region '<region>'

   # Windows (outer double-quotes so PowerShell's single quotes stay literal; JSON quotes and $ are escaped for the shell)
   aws ssm send-command \
     --instance-ids '<instance-id>' \
     --document-name AWS-RunPowerShellScript \
     --parameters "{\"commands\": [\"Get-PSDrive -PSProvider FileSystem | Select-Object Name, @{N='Free(GB)';E={[math]::Round(\$_.Free/1GB,2)}}, @{N='Used(GB)';E={[math]::Round(\$_.Used/1GB,2)}}\"]}" \
     --region '<region>'
   ```

2. Propose a resolution:
   - Identify large files or reclaimable space (old kernels, logs, package-manager caches) that can be cleared to complete the download
   - Free the space using the instance's native package-manager cache-clean / cleanup tooling — determine the correct command from the instance platform rather than assuming one, and do not apply another OS's cleanup command (see the OS-mismatch guardrail)
   - Recommend increasing the EBS volume size if the shortfall recurs

#### Package Locked

1. Confirm the lock error names another process, PID, or an in-progress operation — not a privilege indicator. A lock error that carries a privilege indicator instead is *Permission denied*, not Package locked — see the lock vs. permission tie-breaker in Step 1.
2. Propose a resolution: wait for or stop the other process holding the lock (e.g. `unattended-upgrades`, or another `AWS-RunPatchBaseline` run from State Manager / a maintenance window / Patch now). Clear a stale lock file only after confirming no live process holds it — never force-delete a lock while a real process is using it.
3. Schedule the retry after the lock is released.

#### Permission Denied

1. Do not treat this as a package problem — it is a privilege/execution issue
2. Propose a resolution:
   - Verify the SSM Agent is running as root (Linux/macOS) or as an Administrator (Windows); Patch Manager assumes elevated privileges
   - Check the SSM Agent version and the instance profile / IAM role
   - Inspect the SSM Agent logs for why the operation lacks privileges (e.g. `/var/lib/amazon` mounted `noexec`, which surfaces as `Permission denied`)
3. Validate the fix and retry patching

#### Package Not Found

1. Classify from the "No match for argument", "No package", "404 Not Found", or "no match" signature — do not classify as a dependency conflict, and do not fabricate a package name that is not in the log
2. Propose a resolution:
   - Confirm the intended package is actually approved by the patch baseline in effect — check that the baseline's approval rules select it and that it is not in the rejected-patches list (a package excluded by the baseline will never be installed even though it exists). See [How patches are installed](https://docs.aws.amazon.com/systems-manager/latest/userguide/patch-manager-how-it-works-installation.html).
   - Verify the package name is correct and available in the repositories configured for the instance
   - Defer the OS-level metadata refresh/retry to the instance's native package manager once the baseline and name are confirmed

#### Windows Component Store Corruption

1. Confirm the HRESULT indicates component-store / CBS corruption (`0x80070570`, `0x800f081f`, `0x800f0831`, `0x80073701`, or a code that the Step 1 lookup tables map to this playbook), which is a Windows Update Agent / CBS servicing-stack error, not a patch-operation exit code
2. Repair the component store using the standard Windows servicing-stack tooling, then restart the instance; collect CBS.log to identify the specific servicing failure. Defer the exact repair commands to the OS's own servicing tooling rather than prescribing them here.
3. Re-run the patch scan and patch installation after the component store is repaired
4. For non-corruption Windows HRESULTs, apply the OS-appropriate remediation for that specific error (see the Microsoft reference) instead — do not default to a component-store repair

#### Multi-Error Logs

When a single failed-patch log contains more than one distinct error class, enumerate and classify each one separately. Order remediation by root-cause dependency — for example, free disk space before resolving a dependency conflict, and restore repository connectivity before retrying package downloads — and then by patch severity. Do not collapse multiple distinct failures into a single classification, and do not drop any of them.

### Step 4: Propose Execution Method

Based on the remediation plan, recommend one of the following execution approaches:

**For immediate one-time fix:**

Scope the install to the specific failed patch(es) with an `InstallOverrideList` (an S3-hosted list of just those patches — the same mechanism the install-patches workflow builds). Reference a file in a private bucket as `s3://<bucket>/<key>`, which the node downloads with its instance role, so the role needs `s3:GetObject` on the key. The node fetches an `https://` URL without credentials, so use `https://` only for a publicly readable object. Confirm the bucket is in this account first (SKILL.md Shared safety envelope, S3 bucket ownership). Without it, `AWS-RunPatchBaseline` with `Operation: Install` installs **every** approved-and-missing patch on the node, not only the patch being remediated — a node-wide blast radius that contradicts the targeted intent of this remediation. Show the customer the document name, the full command text and the instance ID, and wait for an explicit yes.

```bash
jq -n \
  --arg overrideList '<s3://bucket/key of the list of the specific patches to remediate>' \
  --arg rebootOption '<NoReboot or RebootIfNeeded — confirm with the customer; prefer NoReboot>' \
  '{Operation: ["Install"], InstallOverrideList: [$overrideList], RebootOption: [$rebootOption]}' \
  > '<workdir>/install-parameters.json'
aws ssm send-command \
  --instance-ids '<instance-id>' \
  --document-name AWS-RunPatchBaseline \
  --parameters 'file://<workdir>/install-parameters.json' \
  --region '<region>'
```

Leave `RebootOption` as a placeholder — the reboot behavior is the caller's choice and must be confirmed with the customer, not hardcoded. `AWS-RunPatchBaseline` defaults to `RebootIfNeeded` when the parameter is omitted, so a reboot must not be forced implicitly; prefer `NoReboot` unless the customer has explicitly approved a reboot for this remediation.

Alternatively, hand off to the install-patches workflow by returning `next_route: install-patches` to the dispatcher; it builds the `InstallOverrideList` and performs the scoped install, so this step does not trigger an unintended node-wide install while "fixing one patch."

**For scheduled remediation:**
Recommend creating a maintenance window with the appropriate patch baseline:

- Suggest a maintenance window schedule that accounts for dependency ordering
- Recommend a pre-patch step (via the appropriate run-script document for the instance OS) to resolve prerequisites before patching
- Suggest a post-patch validation step to confirm resolution

### Step 5: Present Remediation Plan

For each failed patch, present:

1. **Patch identification** — title, KB ID, severity
2. **Error classification** — which category the error falls into
3. **Root cause** — what specifically caused the failure
4. **Remediation steps** — ordered list of actions to resolve
5. **Execution method** — one-time command or scheduled maintenance window
6. **Validation** — how to confirm the fix worked. Re-run a patch scan (`Operation: Scan`) and check compliance via `DescribeInstancePatchStates`. On Windows, after a component-store repair, confirm the servicing-stack repair reported success before re-patching — do not re-patch while corruption is still only detected but unrepaired.

Format the plan clearly, prioritizing Critical and Important severity patches first.  Focus on presenting remediation plan results. If a command could have consequences affecting the way the current instance is set-up, can the customer be notified of the risks.

## Error Handling

| Scenario | Action |
|----------|--------|
| Error output is empty or unclear | Suggest running a patch scan (`Operation: Scan`) to get fresh compliance data |
| Multiple conflicting remediations | Present options and let the customer choose |
| Remediation requires instance downtime | Clearly warn the customer and suggest scheduling during a maintenance window |
| Remediation requires elevated permissions | Note which IAM permissions are needed before proceeding |
| Unable to classify the error | Present the raw error output and suggest contacting AWS Support with the error details |

## Common Patterns

**Single patch, transient failure:**

1. Classify error → transient (network timeout, repo unreachable)
2. Propose an immediate retry of the failed patch only, through the scoped install in [Step 4](#step-4-propose-execution-method): `AWS-RunPatchBaseline` with an `InstallOverrideList` that lists just that patch, or the `next_route: install-patches` handoff. Show the customer the patch, the reboot option, the instance ID and the document, and wait for an explicit yes. A retry is an Install and can reboot the node under the default `RebootIfNeeded`.

**Multiple patches, dependency chain:**

1. Classify errors → dependency conflicts
2. Determine install order
3. Propose phased patching: resolve dependencies first, then install target patches

**Recurring failures:**

1. Classify error → persistent (disk space, misconfiguration)
2. Propose configuration fix
3. Recommend scheduled maintenance window for re-patching after fix

## Common Mistakes

**Mistake 1**: Proposing a patch retry without addressing the root cause.
**Fix**: Always classify the error first. Retrying a dependency conflict will fail again.

**Mistake 2**: Suggesting destructive actions without warning (e.g., removing packages to resolve conflicts).
**Fix**: Avoid presenting removal as a resolution unless it is absolutely necessary.

**Mistake 3**: Not considering reboot requirements in the remediation plan.
**Fix**: Include `RebootOption` guidance and warn if the remediation requires a reboot.

**Mistake 4**: Proposing changes to production instances without a maintenance window.
**Fix**: For non-urgent fixes, always recommend scheduling via a maintenance window rather than immediate execution.

**Mistake 5**: Proposing OS-mismatched remediation (e.g. Windows-only servicing steps on Linux, `yum`/`dnf`/`apt` on Windows, or a dnf-family command on an apt-based host).
**Fix**: Apply only remediation that matches the instance's OS and package manager. If the OS is unknown, ask before giving OS-specific commands.

**Mistake 6**: Inventing an exit code, KB number, package name, or log signature to justify a classification.
**Fix**: Classify only from what the log actually contains. If the code or message is not in the documented set, report it exactly, mark it Unclassified, and ask for fuller logs rather than fabricating a meaning.

## Security Considerations

Defer to the Shared safety envelope in SKILL.md for the generic IAM, least-privilege, encryption, and data-sensitivity guidance — do not restate it here. Operation-specific details:

- **IAM.** Minimum required permissions: `ssm:SendCommand`, `ssm:GetInventory`, and for the network reachability checks in the Repository Unreachable playbook, `ec2:DescribeRouteTables`, `ec2:DescribeSecurityGroups`, `ec2:DescribeNetworkAcls`, `ec2:DescribeVpcAttribute` (VPC DNS attributes) and, where a private hosted zone is in play, `route53:ListHostedZones`, `route53:GetHostedZone` and `route53:ListResourceRecordSets`.
- **Least privilege.** Scope to specific instance IDs for `SendCommand`, and restrict document names to `AWS-RunPatchBaseline`, `AWS-RunShellScript`, and `AWS-RunPowerShellScript`.
- **Data sensitivity.** Remediation plans and diagnostic commands may reveal vulnerability posture, network topology (security group rules, VPC configurations), and system internals (disk usage, installed packages).
- **Encryption.** When remediation involves S3-based repositories, use VPC endpoints rather than public internet access to keep traffic within the AWS network.
- **Quoted log lines.** Log lines quoted from the Step 1 lookup tables can carry repository URLs, proxy settings and presigned S3 URLs. Redact them as the envelope describes before showing them.
- **Trust failures.** Fix a signature, TLS or certificate failure by restoring trust, such as refreshing the vendor's key or correcting the CA bundle or crypto policy. Never propose turning off GPG checks, TLS verification or certificate validation to get past one.
- **IAM rows.** IAM rows in the Step 1 lookup tables name only the action the failed call needs. Grant it on the node's own role, scoped to the resources the call uses, and through the customer's change process.
