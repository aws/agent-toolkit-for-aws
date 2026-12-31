# Changelog

Changes to the `aws-continuum` plugin that can change how it behaves for a user. Read this when a skill or command stops working as it used to.

## 1.0.3

### Review

- Fixing includes an optional review page. Say **“Let me grade the findings”** at any point, on its own or during `/aws-continuum:fix`, to get `.continuum/reports/review.html`, one offline page with a short overview, exposure-path diagrams, and every Continuum issue (open, probably fixed, mitigated, ruled out, and undecided) with its evidence and proposed patch. For each issue you answer: is it real, how severe is it for you, and would the patch fix it, plus notes. Progress saves in your browser. The review is part of the `continuum-fix` skill, so there is no new skill to allow.
- **Review & export** downloads your grades. The agent records each export, after you confirm, as a new entry under `~/.continuum-plugin/reviews/<environment-id>/`; a rebuilt page starts from your latest recorded grades. Grades stay on your machine and do not change status, fixing or Continuum.
- Each issue reads like its page in the AWS Continuum console: an overview (severity grid, issue details and remediation progress), the risk assessment (exploitability, likelihood and impact with the factors and evidence behind them, then the proof: the code Continuum ran and what it printed, its source analysis, or the exploit request and response, with attack-flow and per-finding results), the remediation with every patch, and the contributing findings. It also shows the exposure route: attacker-controlled input, required conditions, the validator's cited steps, and where it lands. Header values that look like credentials are hidden.
- Exposure-path diagrams and diagrams in Continuum's text are drawn when the page is built, with a pinned Mermaid 13.0.0 that ships with the plugin, so the page carries only finished SVG and stays small. A broken exposure-path diagram stops the build with Mermaid's line and column, so the agent fixes it before handing you the page; a diagram in Continuum's text that cannot be drawn shows its source.
- Each patch shows unified or split, with its delivery status, and can be copied or downloaded. You can comment on any line of the patch you grade; comments are saved with your grade and exported.
- To show every issue, its proof and its patch, the review adds read-only `get-code-issue`, `list-code-issue-artifacts`, `get-code-issue-artifact`, `get-code-finding` and `get-environment` calls to what status already read.

## 1.0.2

### Install

- The skills are renamed `continuum-setup`, `continuum-status` and `continuum-fix` (were `setting-up-continuum`, `reporting-continuum-security` and `fixing-continuum-issues`), so they sort together and match the setup, status and fix commands. If your agent lists allowed skills, update it to the new names.
- Kiro: install the plugin as a power with `kiro-cli powers install`, or import it in the Kiro IDE. If your agent restricts which skills it may use, allow `continuum-setup`, `continuum-status` and `continuum-fix`, or switch to Kiro's default agent.

### Setup

- Before you approve a new environment, the plan says: "Please note that creating an environment will also initiate a scan."
- Setup offers scan frequency in plain words (daily, every 2 days, weekly, or no recurring scans) and keeps the `P1D`-style values in the request JSON.
- If you set up an S3 source with 1.0.0 or 1.0.1, its code prefix holds a `v<N>/` folder for each publish instead of the documented layout, which puts each ZIP directly under the prefix. Setup no longer writes there; ask to set up Continuum on the environment (`/aws-continuum:setup` in Claude Code or Codex) to move it to a new prefix in one approved plan. Only a scan created after the move reads the new prefix.
- Setup uploads each repository as one ZIP directly under the code prefix, as the public integrations guide documents. A refresh replaces each ZIP in place, so an old ZIP can be recovered only with bucket versioning; 1.0.1 wrote a new version folder instead. Setup never deletes objects or overwrites a ZIP that changed after it listed the prefix.
- Setup asks you to choose `patchCreationPolicy` for a new environment instead of always sending `ENABLED`; the API default is `DISABLED`. With `DISABLED` it leaves out the S3 and KMS patch grants unless you ask; add them before you set the policy to `ENABLED`. With `ENABLED` and a patch destination encrypted with a customer-managed KMS key, setup grants both `kms:GenerateDataKey` and `kms:Decrypt` on that key, not only for readback or multipart uploads as 1.0.1 said.
- Setup counts the 10-repository quota per environment, grants `s3:ListBucket` without a condition, and says GitHub integrations are GitHub.com only, using S3 for GitHub Enterprise Server.
- Creating an environment normally starts its first scan. Setup starts no other scan, and says so when creation started none.
- Setup stops on an empty ZIP or an invalid repository name before upload, and on a layout or build error instead of changing the layout.
- Plans give the undo command for each write and link the pricing page. Retries cannot create a second integration or environment.
- After the environment exists, setup offers to add AWS context: a collector in each account and Region where your code runs, one collector data-access role for the environment that allows every associated collector, and the association. For a collector in another account, it adds a grant to the collector's resource policy that keeps every existing statement, signed by that account's AWS CLI profile, which you name and confirm. The plan says AWS Config can charge for recording and links its pricing page.
- Once a collector is active, setup offers to connect the Amazon EKS clusters your code runs on, as the public guide describes. You create the Kubernetes reader role in the AWS Continuum console; setup then creates the access entry for the `continuum:readers` group and, with kubectl and a private kubeconfig, creates whichever of the guide's read-only RBAC objects and ConfigMap grants are missing. It never changes an existing access entry or RBAC object. It changes the authentication mode only for a `CONFIG_MAP` cluster, and the plan says that change cannot be undone. Connecting a cluster requires kubectl.

### Fixing

- For a GitLab source with `ENABLED`, fixing now suggests `DISABLED`, as it does for GitHub, because Continuum may open its own merge requests. To change the policy, the skill gives you the `update-environment` command to run, and for S3 first names the patch grants to add.
- Fixing records a merge-risk note for each pull request, in the local plan's `mergeRiskNotes`, in place of shadow merge predictions. It suggests one post-merge scan for you to start and does not start it itself.

### Reporting

- A `NEEDS_REVIEW` verdict means the validator could not decide; reports show it as unknown and do not wait for it to change. Discarded and `NOT_PURSUED` findings appear only as counts in Limits, which also says when focus mode or an issue budget may have left findings out.
- Status takes the repository host from the integration and reads the S3 ZIPs the service reads. For a prefix in the legacy version-folder layout it checks findings against scan evidence only, because no public response shows which ZIPs a scan read.

## 1.0.1

### Reporting

- Findings with different indentation or whitespace inside strings are no longer merged, so distinct flaws keep their own verdicts. Only identical code in the same file can share a classification.
- Moved braces and other structural lines now require review instead of being marked Open with unchanged code. Every non-blank cited code line must match its exact source position; fuzzy matches only locate evidence.

### Setup

- SSE-KMS setup guidance separates source decryption from destination patch encryption. Encrypted patch uploads require `kms:GenerateDataKey` and the matching key-policy grant; patch readback or multipart uploads also require `kms:Decrypt`.

### Tests

- Offline regression tests now ship beside both scripts and run with `node --test plugins/aws-continuum/skills/*/scripts/test/`. They cover code identity and positions, unsafe paths, and external-ID format, private file permissions and overwrite refusal.

## 1.0.0

Initial release.

### Skills

- `setting-up-continuum` connects a repository to AWS Continuum with explicit identity, quota, permission and write approvals.
- `reporting-continuum-security` writes the current security state as a private, self-contained Markdown report.
- `fixing-continuum-issues` groups validated issues, records decisions and prepares tested draft fixes without merging.

### Commands

- `/aws-continuum:setup` starts the guided setup workflow.
- `/aws-continuum:status` writes or refreshes the security report.
- `/aws-continuum:fix` starts the reviewed remediation workflow.
