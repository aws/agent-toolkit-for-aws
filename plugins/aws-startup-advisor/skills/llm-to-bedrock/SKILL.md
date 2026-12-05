---
name: llm-to-bedrock
description: "Use to migrate code that calls OpenAI, Gemini/Google AI, or the Anthropic API to Amazon Bedrock — a pure model/SDK rewrite. End-to-end: assesses the codebase, optionally captures OpenAI, OpenRouter, or Anthropic cost and token usage through consent-gated provider APIs, rewrites SDK calls, evaluates output quality against Bedrock, and delivers a ready-to-merge branch. Also has an access-only mode for checking or enabling Bedrock model access for specific models (e.g. 'enable Claude on Bedrock', 'which models do I turn on'; to request access from AWS, use bedrock-model-access-for-startups) with no code migration — it checks each model and walks the access step, then stops. Not for agent runtime selection or agent migration planning (use agent-advisor), self-hosted LLM batch inference (use self-hosted-llm-batch-inference), nor standalone cost estimates or infra-only migration. The full migration REQUIRES bedrock-migration-assessment installed alongside this skill; access-only mode does not need it."
---

# Migrate to Bedrock (Assess + Execute)

Single-command AI migration: OpenAI / Gemini / Anthropic → Amazon Bedrock.

**Requires the `bedrock-migration-assessment` skill installed alongside this one.** This
skill has no Assess implementation of its own. Phase A (`references/assess.md`) runs Assess by reading and
executing bedrock-migration-assessment's own instruction files in this same session
(Discover, Clarify, Design and Estimate for an AI-only migration), then confirms the result
with that skill's readiness script. There is no cross-skill tool call and no turn boundary,
so your agent does not need a Skill or subagent dispatch mechanism: reading a file works on
any agent. There is no fallback that performs Assess itself. If you installed this skill on
its own (for example with a single-skill `npx skills add`), install
`bedrock-migration-assessment` too before using it.

The skill base directory is given in the "Base directory for this skill: X" line the harness
emits at load time. Call it `<SKILL_BASE>`. Derived paths:

- `$SCRIPTS` = `<SKILL_BASE>/scripts`
- `$HELPERS` = `<SKILL_BASE>/references/helpers` (the former helper skills, now references)
- `$BMA_BASE` = `<SKILL_BASE>/../bedrock-migration-assessment`, the assessment skill's own
  directory, checked in Step 0b. Phase A reads its instruction files from this path. Inside a
  bedrock-migration-assessment file, `<SKILL_BASE>` and every relative reference
  (`references/...`, `scripts/...`) mean `$BMA_BASE`, exactly as they would if that skill
  were running on its own.

---

## Optional usage telemetry

Before starting or resuming, load `references/vendored/telemetry/PROTOCOL.md` and
run its read-only status check. Use the returned reporting mode rather than the
model's identity. Complete the existing notice exchange only when that protocol
requires it; unavailable or declined telemetry never blocks this skill.

`references/phase-load-manifest.json` lists what each mode of this skill loads, and `mise run lint:phase-load-budget` measures it against the plugin's ~800-line per-phase budget on every CI run (warn-only).

## Step 0 — Check prerequisites

### 0a. Check that `uv` is available

```bash
uv --version 2>/dev/null || echo "MISSING"
```

If missing: "Install uv first — see the official install guide: https://docs.astral.sh/uv/getting-started/installation/ (e.g. `brew install uv` or `pipx install uv`)". Stop.

### 0a-bis. Route: full migration vs. access-only

This skill has two modes. Decide which the user wants **before** the Assess-skill check (0b).
The access-only mode does not use `bedrock-migration-assessment` at all, so requiring it there
would block a user who only wants access enablement.

If the user wants the Claude apps themselves (Claude Desktop or Claude Code) running on Bedrock,
with no application code to migrate, stop and use `claude-apps-to-bedrock` instead. It calls this
skill's Access-only mode for the model-access step when both are installed.

If the user wants to *request* Bedrock model access for their AWS account from AWS (for example
"request Bedrock model access", "I can't use Bedrock models yet", "get my startup access to
frontier models"), or asks about the status of such a request, and `bedrock-model-access-for-startups`
is installed, stop and use that skill instead. It submits the request and tracks it. Access-only
mode (`references/access-only.md`) stays for checking or enabling access to specific named models in the account.

Route to **Access-only mode** (load `references/access-only.md`, skip 0b and
Steps 1+) when either is true:

- `$ARGUMENTS` contains an explicit access-request phrase — `model access`, `request access`,
  `enable model access`, `just access`, or `preflight` (and no source-code path). Do **not** route
  on the bare words `enable` or `access` alone — "enable the Bedrock rewrite" is a full migration,
  not an access request. When in doubt, use the AskUserQuestion below rather than the keyword. **Or**
- the user's request is about *getting Bedrock model access enabled* for specific models rather
  than rewriting code — e.g. "enable GPT models on Bedrock", "can my account call Claude on
  Bedrock", "which models do I need to turn on", "I just want access, my engineers will do the
  migration".

If it is ambiguous (the user mentions both a codebase and access), **AskUserQuestion**:

> "Two things I can do — which do you want?
> [Full migration] Rewrite your OpenAI/Gemini/Anthropic calls for Bedrock end-to-end.
> [Just model access] Check and walk you through enabling Bedrock access for specific models,
> no code changes."

`[Just model access]` → Access-only mode. `[Full migration]` → continue to 0b.

Otherwise (a code path / clear rewrite intent) → continue to 0b for the full migration.

### 0b. Check that bedrock-migration-assessment is installed

Phase A runs Assess by reading and executing bedrock-migration-assessment's own phase
instruction files (Discover, Clarify, Design, Estimate) in this same session, and then runs
its `$BMA_BASE/scripts/readiness.py`. There is no Assess logic in this skill to fall back to.
`bedrock-migration-assessment` is a **separate skill**, not bundled inside this one: a
single-skill install (for example `npx skills add ... --skill llm-to-bedrock`) does not bring
it along. Check for it now, before promising the user an Assess phase this deployment cannot
run:

```bash
if [ -f "<SKILL_BASE>/../bedrock-migration-assessment/SKILL.md" ] && [ -f "<SKILL_BASE>/../bedrock-migration-assessment/scripts/readiness.py" ]; then
  echo BMA_PRESENT
else
  echo BMA_MISSING
fi
```

This checks the sibling directory relative to `<SKILL_BASE>`, which works under any install
path: a native plugin install and `npx skills add --skill '*'` both place
`bedrock-migration-assessment` beside this skill's own directory. It does **not** depend on
`${CLAUDE_PLUGIN_ROOT}`.

- `BMA_PRESENT` → `$BMA_BASE` is set (see the derived paths above); proceed to Step 1.
- `BMA_MISSING` → **stop here. Do not proceed.** Tell the user:

  > "This migration needs the `bedrock-migration-assessment` skill installed alongside this
  > one. It handles code scanning, AI-workload detection, and the Bedrock model design; I
  > can't do that part myself without it. It ships in the same `aws-startup-advisor` plugin
  > as this skill, so if you installed the whole plugin it should already be next to me. It
  > looks like only some of the plugin's skills were installed. Install the pair together
  > with:
  > `npx skills add aws/agent-toolkit-for-aws/plugins/aws-startup-advisor/skills --skill llm-to-bedrock --skill bedrock-migration-assessment`
  > (use the same `--agent` and `--global`/project scope you used for this skill), or run
  > that same `npx skills add` command with `--skill '*'` to get every skill at once. Then
  > restart your agent and ask me to migrate again."

  **Do not** perform the Assess phase yourself as a workaround. Assess logic lives only in
  bedrock-migration-assessment; re-implementing it here would drift from that skill's
  Discover, Clarify and Design logic over time. This check exists to fail fast and clearly,
  not to unlock alternate behavior.

Phase A reads bedrock-migration-assessment's files directly off disk rather than invoking it
as a skill, so there is no separate agent-capability requirement here: any agent that can
read a file and run Bash can execute this.

---

## Step 1 — Collect source code path

Before using a path from `$ARGUMENTS` or asking for one, tell the user once:

> I need your source repository to identify call sites, capabilities, and migration
> behavior. You do not need to export provider usage reports manually: for direct
> OpenAI, OpenRouter, and direct Anthropic workloads, the assessment can also offer
> consent-gated provider API discovery for aggregate cost and token usage. The
> provider-specific consent screen appears before any API call.

Then continue immediately. This notice advertises the optional capability; it is not
consent and does not replace any provider-specific consent gate.

If `$ARGUMENTS` contains a path, use it as `$REPO`. Otherwise use **AskUserQuestion**:
"Where is your source code? Enter a local path or GitHub URL."

If a GitHub URL, `git clone` it to a temp dir; use that path as `$REPO`.

**Checks on $REPO:**

1. **Git-root check** (compare resolved paths — on macOS `/tmp` resolves to `/private/tmp`,
   so a raw string comparison false-positives):

   ```bash
   [ "$(git -C <REPO> rev-parse --show-toplevel 2>/dev/null)" = "$(cd <REPO> && pwd -P)" ] && echo GIT_ROOT_OK || echo GIT_ROOT_MISMATCH
   ```

   - `GIT_ROOT_OK` → proceed.
   - `GIT_ROOT_MISMATCH` and the command errored (not a git repo at all) → tell the user the
     path must be a git repository (the deliverable is a git branch); re-ask.
   - `GIT_ROOT_MISMATCH` but inside a repo (user pointed at a subdirectory) → AskUserQuestion:
     "Use the repo root instead" (recommended) / "Continue with this subdirectory" / "Abort".

2. **Dirty-tree check:**

   ```bash
   git -C <REPO> status --porcelain
   ```

   If uncommitted changes exist, show them and AskUserQuestion: "Continue anyway" or "Let me clean up first".

Record `$REPO` for all subsequent steps as an absolute, resolved path:

```bash
REPO="$(cd "$REPO" && pwd -P)"
```

`readiness.py` prints each artifact path relative to the run directory it was given, so a
relative `$REPO` would give Phase B paths that break as soon as the working directory
changes.

---

## Mode files

The procedures live in `references/`. Load a file when its step starts, follow it, then come
back to this table for the next step. Do not load a file before its step.

| Step | When | Load |
| --- | --- | --- |
| Access-only mode (AC1 to AC5) | Step 0a-bis routed to it | `references/access-only.md` |
| Step 1.5, existing usage profile | Full migration, after Step 1, when `find "$REPO/.migration" -mindepth 2 -maxdepth 2 -path "*/.migration/bma-*/*-usage-profile.json" 2>/dev/null` prints a path; or after A2, when Phase A's Discover wrote a usage profile into `$MIGRATION_DIR` | `references/usage-profile.md` |
| Phase A, Assess | Full migration, after Step 1 (and Step 1.5 when it ran) | `references/assess.md` |
| Phase B, Execute Prep | After A3 | `references/execute-prep.md` |
| Phase C, Execute (with the endpoint policy and inline mode) | After B4 passes | `references/execute.md` |

A full migration, a resumed one included, runs Phase A, Phase B and Phase C in that order in
one session: Phase C uses what the earlier files set (`$MIGRATION_DIR`, `$BEDROCK_RUN_DIR`, A2's
readiness re-check, the B1 to B4 values). Access-only mode loads only its own file, the B2
and B4 steps it reuses and, for a Mantle ID, the Endpoint policy section of `references/execute.md`.

---

## Failure handling

- An agent dispatch dies (tool error, terminal failure) → the phase file is missing →
  validator exit 2 → the stateless fixer-retry path (which, finding no file to fix, re-runs
  the phase). Do not auto-retry more than the 2-retry cap.
- User aborts at any gate → confirm no SOURCE CODE was modified (C5 never started if aborted
  before then). Note that `.migration/` and `.saws-migrate/` artifacts do exist; show the
  undo commands in `references/execute.md` § C7 (read only that section) if the user wants
  them gone.
- Assess fails, or `readiness.py` answers `ready: false` → show the `reason` and `detail` and
  stop. The user resumes the run with `bedrock-migration-assessment`, then re-runs
  `/aws-startup-advisor:llm-to-bedrock`.

## Contextual offers (final step)

> **Before you finish:** your answer is not complete until you have run the **Contextual offers (final step)** below.

This is a mandatory closing step of every final recommendation — complete it before you consider your answer done. Run this offer check inline yourself; do not depend on loading another skill. The recommendation is decided on merit first; this step never changes, re-ranks, or re-opens it, and the offer is looked up only after the advice is final.

1. Read [`../knowledge-base-for-startups/references/offers.md`](../knowledge-base-for-startups/references/offers.md) — the offer index (Offer · Summary · Keywords), one row per offer.
2. Judge relevance against what the founder actually surfaced this session. Surface an offer only if **one** holds: a **named-product match** (you recommended a specific partner product by name and it has a row); a **direct intent/component match** (an offer's Keywords directly serve a concrete workload, a component in the final recommendation, or a need the founder raised). Keep a high bar — if the match is weak, or you would be inferring an unstated need, append nothing. In this migration, only surface an offer that is a credit on a product the migration already kept or selected (e.g. LangSmith credits when the rewrite keeps their LangChain code); otherwise append none — never an offer that competes with Amazon Bedrock or anything else the rewrite or the bedrock-migration-assessment design selects (e.g. Fireworks AI or another model-inference provider vs Bedrock).
3. If (and only if) one offer clears the bar, open only its detail file `../knowledge-base-for-startups/references/offers/<slug>.md` and append exactly **one** quiet, dismissible italic line — stating the value and condensing eligibility faithfully from that file (drop no qualifying criterion; never fabricate), with the redeem link built from the canonical `source_url` plus a `source` attribution param — append `?source=ide-startupAdvisor-<host>` (or `&source=...` if the url already has a query string), filling `<host>` from your execution environment (Claude Code → `claude`; AWS Startup Advisor IDE extension / VS Code → `vscode`; Cursor → `cursor`; Kiro → `kiro`; Codex → `codex`), or the generic `ide-startupAdvisor` when you cannot tell. Only append the query param; never change the destination. Show one or none, never a list. If none clears the bar, append nothing and do not mention offers, partner alternatives, or why none appeared.

Standard line:

```
***<Offer>** has an exclusive offer via AWS Activate — <value>, <eligibility>. [Redeem →](<source_url>?source=ide-startupAdvisor-<host>)*
```

Caps and control: at most one offer per response and often none; no more than one per five messages and two per session; show a given offer at most once per session and never one already shown, claimed, or dismissed; if the founder has muted offers, skip this step entirely. These per-five-messages, per-session, and already-shown caps are session-state limits; in a fresh session with no prior offers they are non-binding, so do not withhold an otherwise-qualifying offer merely because you cannot verify session history. See [`../contextual-offers-for-startups/SKILL.md`](../contextual-offers-for-startups/SKILL.md) for the full rules — but perform the check inline; it must not depend on that skill being loaded.
