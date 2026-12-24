# Development

How to run the plugin's checks and independently accept a migration run. For using the plugin, start at the [README](../README.md).

## Development checks

From the repository root, run `mise -C plugins/aws-startup-advisor run ci`.
The plugin's [`mise.toml`](../mise.toml) inherits the root tool configuration. It runs the lint tasks, including model-reference lint, and every test suite: the contract tests in `tests/`, the agent-advisor, llm-to-bedrock, render-to-aws, and skill-script suites, telemetry, and the Heroku source-review tests.
It also declares Terraform under `[tools]`: the Render replay test runs `terraform fmt`, `init -backend=false`, and `validate` against each generated migration pack and fails closed if the binary is missing, so the workflow installs it through mise rather than relying on the runner image.
To add a check, define a task in this file and add it to `tasks.ci.depends`; the workflow keeps calling the same `ci` task. To add a tool a check needs, pin it under `[tools]` in this file; the workflow's `mise-action` step installs whatever this file declares.

To refresh the Bedrock lifecycle registry (`plugins/aws-startup-advisor/skills/shared/ai/ai-model-lifecycle.md`), run `mise -C plugins/aws-startup-advisor run lint:model-lifecycle-drift`. It reads the AWS legacy lifecycle page and lists models that became Legacy, EOL dates that changed, and rows whose EOL date has passed. `python3 plugins/aws-startup-advisor/tools/model-lifecycle-sync.py --write-dates` recomputes the Days to EOL and Status cells and the table heading's "as of" date in the canonical file. After it, change the matching Status cells in `plugins/aws-startup-advisor/skills/shared/ai/bedrock-pricing-cache.md` by hand, run `python3 plugins/aws-startup-advisor/tools/sync-vendored.py`, and run `python3 plugins/aws-startup-advisor/tools/model-lifecycle-sync.py --offline --strict` until it reports nothing. Moving a row to Removed, choosing a replacement and the prose notes stay manual. The page covers only models launched before 2026-09-07, so newer models still need their model cards read. The same comparison runs weekly in `.github/workflows/startup-advisor-model-lifecycle.yml`, which opens or updates an issue titled "Bedrock model lifecycle drift report" when it finds a difference and closes that issue when it finds none.

The Startup advisor workflow runs on pull requests that change this plugin, the root `mise.toml`, or `.github/workflows/startup-advisor.yml`. It also supports manual runs.

### Independently accept a migration run

From `plugins/aws-startup-advisor` in a repository checkout, use the local
acceptance checker after a GCP, Heroku or Render infrastructure run. It
re-runs the contract, report, Terraform policy and generated-artifact checks
instead of trusting a job's `Completed` label or its saved `PASS` reports.
`--skill` is `gcp-to-aws`, `heroku-to-aws` or `render-to-aws`; the Render
run is held to its own Generate contract (`validation-report.json`, both
report validators, the policy validator, shell syntax) and a decide-only
Render run has no decision pack, so its decision scope covers the four phase
artifacts. `fixtures/render-generate/after-generate/` is a complete Render
execution run the checker passes.
Python 3.10 or newer is required.

```sh
python3 scripts/accept-migration-run.py \
  --run-dir /path/to/.migration/1030-1400 \
  --skill gcp-to-aws \
  --output /path/to/review/acceptance.json
```

The input directory stays unchanged; the output must be a new file outside it.
Exit `0` means `PASS`, `1` means `FAIL`, and `2` means `UNVERIFIED`. The JSON
includes the input and checker hashes, findings, and actual command results.
Checker hashes include the contract documents selected by the artifact manifest.
A decision-only pass covers the decision pack, including its rendered report;
it does not approve retained Terraform from an earlier execution run.

Execution packs remain `UNVERIFIED` until Terraform checks actually run.
After reviewing the generated configuration, add
`--terraform /absolute/path/to/terraform` to allow `fmt`, `init -backend=false`
and `validate` in a temporary copy. This downloads and executes only the
official HashiCorp AWS provider, with a separate Terraform CLI configuration
and no inherited cloud credentials. Modules, other providers, nested or JSON
configurations, and filesystem-reading functions need separate review and
remain `UNVERIFIED`. No plan, apply, migration script or telemetry runs.

For GCP execution packs, the Terraform floor includes `main.tf`, `variables.tf`,
`outputs.tf`, `baseline.tf`, its `README.md`, and a nonempty domain file.
Missing or empty prerequisite and validation scripts also fail acceptance.
Data, container, and secrets scripts are required when the current design
contains the corresponding resource categories.

For Heroku execution packs, missing Redis scripts, selected Elastic Beanstalk
deployment files, or required EKS files and resources fail acceptance. EKS packs
remain `UNVERIFIED` even when these outputs exist because Kubernetes manifests
and node-group wiring still need separate review.

This is a local, bounded acceptance check. It does not change ATX job status,
support AI/billing-only routes, or prove deployment and data-migration success.

For GCP workshop runs, acceptance also checks scenario identities, snapshot
paths, and saved inventory/design/preference fingerprints. Generate and
acceptance share the v2 Terraform-report contract. The generated-artifact
checker catches unsupported RDS instance password arguments and resolvable
local ECS secret-selection mismatches.

The PostgreSQL script examples support a full offline copy with writers frozen
and a tested data verifier. Online replication and final delta synchronization
require a separate implementation. A missing verifier or unsupported transfer
must remain on HOLD in the generated guide and report.
