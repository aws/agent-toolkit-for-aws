---
_phase: generate
_title: "Generate: HTML Migration Report"
_input:
  - preferences.json
  - { file: aws-design.json, _when: "aws-design.json exists" }
  - { file: aws-design-ai.json, _when: "aws-design-ai.json exists" }
  - { file: aws-design-billing.json, _when: "aws-design-billing.json exists" }
  - { file: estimation-infra.json, _when: "estimation-infra.json exists" }
  - { file: estimation-ai.json, _when: "estimation-ai.json exists" }
  - { file: estimation-billing.json, _when: "estimation-billing.json exists" }
  - { file: generation-infra.json, _when: "generation-infra.json exists" }
  - { file: generation-ai.json, _when: "generation-ai.json exists" }
  - { file: generation-billing.json, _when: "generation-billing.json exists" }
  - { file: migration-preview.json, _when: "migration-preview.json exists" }
  - { file: ai-workload-profile.json, _when: "ai-workload-profile.json exists" }
  - { file: validation-report.json, _when: "validation-report.json exists" }
  - { file: scenarios/index.json, _when: "scenarios/index.json exists" }
_assemble:
  _file: phases/generate/generate-artifacts-report.md
_produces:
  - { file: migration-report.html, _when: "the `_assemble` unit's Step 0 returns VALIDATE_OK and its Pre-Write Sanity Check passes" }
_interactive: false
_exec:
  _agent: rw
---
# Generate Phase: HTML Report Dispatch

> Loaded by generate.md § HTML Report, after the Terraform validation step. This file is a dispatch unit, not a lifecycle phase: generate.md owns the entry gate, the completion gate and `.phase-status.json`.

A second `rw` worker writes `migration-report.html` and nothing else. Every command of the report step runs in the main window, in the steps marked `(MAIN WINDOW)`. **Execute the steps in order.**

## Step A: Artifact validation (MAIN WINDOW, before dispatch)

Load and execute `shared/validate-artifacts.md`, including the command of check 16. Stop at its `VALIDATE_OK` line: its Pre-write sanity section and what follows belong to the worker.

- On any `GATE_FAIL`: output the failure lines to the user, do **NOT** dispatch, do **NOT** write `migration-report.html`, do **NOT** patch artifacts, and return to generate.md, which continues with § Final infrastructure artifact checks.
- On `VALIDATE_OK`: go to Step B.

## Step B: Dispatch (worker)

Before the dispatch or the inline run, the main window checks for a `migration-report.html` left by an earlier Generate attempt. If one exists, rename it to `migration-report.previous.html` (do not delete it), so a `migration-report.html` on disk after the worker returns was written by this dispatch.

Dispatch a second `generic-phase-worker-rw` per `references/vendored/dsl/INTERPRETER.md` § How to dispatch, with this context block:

```
Skill: gcp-to-aws
Phase: generate
Phase file: references/phases/generate/generate-report.md
```

Add the `Skill root`, `Migration dir` and `Input artifacts` lines as that section defines them, from this file's `_input`.

The worker skips every step marked `(MAIN WINDOW)` and runs only the `_assemble` unit. It writes only `migration-report.html`: it runs no command, prompts no one and does not touch `.phase-status.json`. In the unit's Step 0 it skips check 16, which Step A ran. A `GATE_FAIL` in the unit's Step 0 or a failed Pre-Write Sanity Check ends the worker with `WORKER_BLOCKED` naming the check, and the worker writes no report.

On a host with no sub-agent tool, run the `_assemble` unit inline here, then continue below.

When the worker returns, do not trust its status line: re-read `$MIGRATION_DIR` from disk.

- `WORKER_BLOCKED`: show the user the reason the worker named, as a warning.
- `migration-report.html` does not exist: tell the user the report was not written, do not run Steps C and D, return to generate.md and continue with § Final infrastructure artifact checks. The report is optional output, so this does not fail Generate.
- `migration-report.html` exists, whatever the worker reported: run Step C, which decides whether it is presented.

## Step C: Post-write validation (MAIN WINDOW, after the worker returns)

Run this step only when `migration-report.html` exists. On a combined run, first run the bedrock-migration-assessment Access check against this run so the model-access section carries the per-model table for the current design: `python3 "<BMA_BASE>/scripts/access-check.py" "$MIGRATION_DIR" --availability "$BMA_DIR/model-availability.json" --region <target Region> --out "$MIGRATION_DIR/access-readiness.json"` (`$MIGRATION_DIR` holds `aws-design-ai.json` and `preferences.json` after `accept`, which is all it reads, and it makes no AWS call; `$BMA_DIR/model-availability.json` is the founder's capture from the assessment's Access check — drop `--availability` when that file does not exist). Run it every time: it rewrites `access-readiness.json` from the current `aws-design-ai.json`, so a re-accepted design cannot leave an earlier run's models showing as reachable; with the capture the rows show real reachability, without it they read "Not verified" (see `references/vendored/report/report-integration-validation.md` § How the run directory gets access-readiness.json). Then run the `integration-validation.py report` command that generate.md § HTML Report gives, so the validator checks the report with its integration check section in place. Then, when `ai-handoff.json` exists with a `status` other than `deferred`, run `python3 "<BMA_BASE>/scripts/report-ai.py" host-section "$MIGRATION_DIR"`: `<BMA_BASE>` is the `bma_base` path the handoff probe printed in this phase (`references/shared/ai-handoff.md` § Paths; run the probe again if this window does not have it). The script inserts bedrock-migration-assessment's model mapping, cost and workload tables into Appendix D; you do not edit the HTML. The same command adds the unranked "AI migration risks" group at the end of `exec-risks` and, at the end of `appendix-glossary`, the AI terms the report uses and its glossary does not define. After any later change to the report, run the command again before the validator: the AI terms block records the rest of the report. A non-zero exit means the block was not inserted: show `error` and `detail` and continue to the validator, which then fails the report. When a readability or executive-vocabulary failure quotes words inside one of these blocks, do not edit the block, because the next run puts the words back: the words come from `aws-design-ai.json` or `generation-ai.json`, so have bedrock-migration-assessment redo the phase that wrote that file with the sentence reworded, run the handoff's `accept` step again (`references/shared/ai-handoff.md`), then run this command again.

**Run automated validator (mandatory when HTML was written):**

Load `shared/validate-migration-report.md`. Resolve script from plugin root: `$PLUGIN_ROOT/scripts/validate-migration-report.py`.

The validator is **stdlib Python only**. Do **not** ask the user to install Vale,
Pa11y, axe, Lighthouse, Chromium, or any other prose/accessibility tooling. Do
**not** skip validation because those tools are missing — they are never required.

```bash
python3 "$PLUGIN_ROOT/scripts/validate-migration-report.py" \
  "$MIGRATION_DIR/migration-report.html" \
  --estimation-infra "$MIGRATION_DIR/estimation-infra.json" \
  --estimation-ai "$MIGRATION_DIR/estimation-ai.json" \
  --aws-design "$MIGRATION_DIR/aws-design.json" \
  --migration-dir "$MIGRATION_DIR"
```

Pass `--estimation-infra` / `--estimation-ai` / `--aws-design` only when those files exist in `$MIGRATION_DIR`. Use `--no-readability` only for non-customer test fixtures — not for normal Generate runs.

- On `REPORT_OK`: proceed to Step D.
- On `REPORT_FAIL`: **rename** to `migration-report.incomplete.html` (default; do not delete), emit all failure lines to the user, and report to parent: "Report generation incomplete — re-run report step or expand appendix per fixtures/migration-report-reference.html". Do **not** claim a complete report was delivered or present a stub/numbered/jargon report as complete. Do **not** edit the HTML in this window: the rendering rules load only in the report worker. A retry is Step B and Step C once more; if the second validation also fails, stop retrying, keep the incomplete file and the failure lines, do not run Step D, and return to generate.md, which continues with § Final infrastructure artifact checks.

## Step D: Open Report in Browser (MAIN WINDOW)

After writing the HTML file, open it in the user's default browser so they can view it immediately.

Run: `open "$MIGRATION_DIR/migration-report.html"` (macOS) or `xdg-open "$MIGRATION_DIR/migration-report.html"` (Linux).

If the open command fails, fall back to presenting the full file path to the user:

```
Migration report ready — open in your browser:
file://$MIGRATION_DIR/migration-report.html
```
