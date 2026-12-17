# Discover Phase: Anthropic Usage API Discovery

> Self-contained Anthropic usage discovery sub-file. Captures real cost and
> token-usage data directly from the Anthropic Admin API — read-only,
> consent-gated — as an alternative to the user exporting billing CSVs by
> hand. Produces `anthropic-usage-profile.json` and, when
> `ai-workload-profile.json` exists, fills its `current_costs` section with
> real spend. Scoped to Claude Console / Claude Platform (API) organizations
> only — Claude Enterprise (claude.ai) orgs use a different Analytics API and
> are out of scope (see the Step 2b organization-type exit). If the user
> declines consent or has no Admin API key, exits cleanly with no output.
>
> The vendored capture script `<AZURE_BASE>/references/vendored/usage/anthropic_capture.py`
> makes every API call (`<AZURE_BASE>` as in
> `references/shared/ai-handoff.md` § Paths). This file runs it and merges its output into this
> skill's profile.

**Execute ALL steps in order. Do not skip or optimize.**

---

## Security Contract (applies to every step)

1. **Exact-endpoint allowlist, GET only.** Call ONLY the two endpoints below,
   both `GET` against `https://api.anthropic.com`, and only through the
   capture script, which refuses any other path:
   - `GET /v1/organizations/usage_report/messages`
   - `GET /v1/organizations/cost_report`

   Never any other endpoint, never any other HTTP method, never the API another
   way (no curl, no script you write). The SAME Admin key could technically
   call Admin (member/workspace/invite management), Compliance, Spend Limits,
   and Rate Limits endpoints — this flow never calls them, regardless of what
   the key is capable of. This is a bigger deal than for most providers' keys
   (same key, broader blast radius) — never widen this allowlist, even to a
   read-only-looking Admin endpoint.
2. **The Admin key must never enter this conversation (HARD RULE).** Do not
   ask the user to paste the key in chat, and never echo, cat, or interpolate
   its VALUE into any command, question, or output — the agent only ever
   handles the file path `$MIGRATION_DIR/.anthropic-admin-env` (`chmod 600`,
   inside the gitignored `.migration/` tree). If the user pastes a key into
   the chat unprompted, do not use it: tell them it is now part of the
   transcript, recommend rotating it, and continue with the Step 1 intake
   paths.
3. **Only the script reads the key file, and the script deletes it.** Never
   open `$MIGRATION_DIR/.anthropic-admin-env` with any tool (`Read`, `cat`,
   `grep`, `sed`, and so on); the format check is the script's `check-key`.
   The script deletes the file after every capture, however it ends
   (including `KEY_INVALID_MID_RUN` and a network error), and after every
   probe that does not succeed (including the organization-type exit). On
   every skip or decline, run `rm -f "$MIGRATION_DIR/.anthropic-admin-env"`.
4. **Scoped, aggregate data only; no per-key/per-user grouping; workspace
   scoping required.** The usage/cost endpoints return bucketed token counts
   and cost amounts — no prompts, no completions, no file contents. Captures
   are filtered to the Anthropic workspace(s) the user selects in Step 2b —
   never attribute whole-org spend to this application. The script never
   sends `group_by[]=api_key_id`, `account_id`, or `service_account_id`, and
   refuses them: it groups the usage endpoint by `model`, `service_tier`,
   `context_window`, `inference_geo`, and `workspace_id` (the API's maximum of
   5 `group_by[]` dimensions), and the cost endpoint by `workspace_id` and
   `description`, only.
5. **Consent first.** Nothing data-touching happens before the user answers
   `[A]` in Step 0 — no key intake, no key file on disk, no API call. The
   Step 0 consent is THE consent gate for this source (the orchestrator only
   decides whether to load this file).

---

## Step 0: Consent Gate

Output exactly, then wait for the user's choice:

```
─── Anthropic Usage Discovery (read-only) ───

I can pull your organization's Anthropic (Claude API) cost and usage data
directly from the Anthropic Admin API. This runs GET requests only, against
a fixed list of two usage/cost endpoints:

  ✓ Captured: token counts by model, service tier, context window
    (0-200k vs 200k-1M), inference geo, and speed (standard vs fast) —
    input, output, cache read, and cache creation split into the 5-minute
    and 1-hour pools — plus web-search request counts, the busiest day,
    and peak tokens per minute. USD cost by workspace or by
    model/inference-geo. Scoped to the workspace(s) YOU select as
    belonging to this application.
  ✗ Never captured: prompts or completions content, org member data,
    per-key/per-user attribution, or any non-GET request. No request that
    creates, changes, or deletes anything will run — and no Admin,
    Compliance, Spend Limits, or Rate Limits endpoint is ever called, even
    though the same key can reach them. Per-model/per-description DATA from
    workspaces you don't select is never captured — but building the
    workspace picker below (Step 2b) necessarily reads an org-wide,
    per-workspace SPEND TOTAL first, before you choose; that one probe call
    is the single exception to "workspaces you don't select are never read."

Window: last 30 days. You'll need an Anthropic ADMIN API key
(`sk-ant-admin01-...`). Important: Anthropic's Console-tier Admin key has NO
selectable scopes — it is all-or-nothing, and it also grants access to
organization member/workspace management, compliance, spend limits, and rate
limits, not just usage data. There is currently no narrower "usage-only" key
for Console/API organizations (unlike some other providers). I will only call
the two endpoints listed above with it. (The key is written to a chmod-600
file inside the gitignored .migration/ directory, never echoed, and deleted
when capture completes.)

This flow supports Claude Console / Claude Platform (API) organizations only.
Claude Enterprise (claude.ai) orgs use a separate Analytics API that this
flow does not yet support — if you're on Enterprise, skip this and I'll note
it as not yet implemented.

[A] Proceed with Anthropic usage discovery
[B] Skip — use exported billing files only (or none)
```

- **[A]** → continue to Step 1.
- **[B]** → run `rm -f "$MIGRATION_DIR/.anthropic-admin-env"` (a key file an earlier attempt left), then exit cleanly with no output (record the decline for the orchestrator).

## Step 1: Key Intake and Preflight

1. **Runtime available:** `python3 --version`. The capture script needs
   `python3`; there is no other runtime path. If it is missing → tell the user,
   run `rm -f "$MIGRATION_DIR/.anthropic-admin-env"`, and exit cleanly.
2. **Explain the key requirement** (before asking for anything):
   "Anthropic usage discovery needs an **Admin API key**
   (`sk-ant-admin01-...`), created in the Anthropic Console under
   organization settings. As noted above, this key has no selectable scopes
   — I will only call the two usage/cost endpoints with it, never anything
   else."
3. **Check the environment first** (presence only, never the value):

   ```bash
   [ -n "$(printenv ANTHROPIC_ADMIN_KEY)" ] && echo ENV_KEY_PRESENT || echo ENV_KEY_ABSENT
   ```

4. **Key intake.** Ask: "How would you like to provide the Admin key?" (offer
   `[A]` only on `ENV_KEY_PRESENT`):
   - **[A] Use the `ANTHROPIC_ADMIN_KEY` already in my environment** →
     materialize env var to file in one command — the value never appears in
     the transcript:

     ```bash
     printf 'ANTHROPIC_ADMIN_KEY=%s\n' "$(printenv ANTHROPIC_ADMIN_KEY)" > "$MIGRATION_DIR/.anthropic-admin-env" && chmod 600 "$MIGRATION_DIR/.anthropic-admin-env"
     ```

   - **[B] I'll write it to a file myself** → give the user this command to run
     in THEIR OWN terminal (not through the agent) — `read -rs` collects the key
     without echoing it:

     ```bash
     read -rs k && printf 'ANTHROPIC_ADMIN_KEY=%s\n' "$k" > "<MIGRATION_DIR>/.anthropic-admin-env" && chmod 600 "<MIGRATION_DIR>/.anthropic-admin-env" && unset k
     ```

     Substitute the literal run-directory path when presenting it (the path is
     not a secret). Continue when the user says it's done.
   - **[C] Skip Anthropic usage discovery** → run `rm -f "$MIGRATION_DIR/.anthropic-admin-env"`, then exit cleanly with no output.
5. **Format check** (the script prints only `KEY_FORMAT_OK` or
   `KEY_FORMAT_BAD`, never the key) — Admin keys are `sk-ant-admin01-...`;
   rejecting other prefixes catches a pasted regular/non-admin key early:

   ```bash
   python3 <AZURE_BASE>/references/vendored/usage/anthropic_capture.py check-key --key-file "$MIGRATION_DIR/.anthropic-admin-env"
   ```

   On `KEY_FORMAT_BAD`: tell the user the file does not contain one
   `ANTHROPIC_ADMIN_KEY=sk-ant-admin01-...` line and re-run intake (do not
   echo file contents).

**IMPORTANT:** Do NOT rely on the environment variable during capture — env vars
do not persist across Bash tool calls. The capture script reads the file path
above.

## Step 2: Capture

**2a. The capture script.** Only `<AZURE_BASE>/references/vendored/usage/anthropic_capture.py`
touches the key and calls the API, sending `x-api-key` and
`anthropic-version: 2023-06-01` on every request. Run it exactly as shown
below; never write or run another capture script.

**2b. Probe and workspace scoping.**

```bash
python3 <AZURE_BASE>/references/vendored/usage/anthropic_capture.py probe --key-file "$MIGRATION_DIR/.anthropic-admin-env"
```

The probe is row 1 grouped by `workspace_id` only: the one read of every
workspace's spend total. It prints one `{"workspace_id", "spend_usd"}` line per
workspace, largest first, and writes nothing to disk. The organization's
default workspace is listed as `default`.

- On `KEY_REJECTED` (exit 2, a 401 or 403) the script has deleted the key
  file. Tell the user: "The key was rejected. Confirm it is an **Admin** key
  (`sk-ant-admin01-...`)." Offer to re-run Step 1 intake or skip.
- On `ORG_NOT_SUPPORTED` (exit 8, a 404) the script has deleted the key file.
  Tell the user: "This looks like a Claude Enterprise organization —
  Enterprise Analytics API support is not yet implemented in this flow", and
  exit cleanly (not a hard failure, not `KEY_INVALID_MID_RUN`).
- On success: present the list (workspace id + window spend, sorted
  descending). Then ask: "Which of these Anthropic workspaces belong to THIS
  application? List the workspace IDs, or answer `all` only if this org serves
  just this app." Set `$WORKSPACE_IDS` to the selection. **Never default to
  `all`** — org-wide spend attributed to one app corrupts the migrate-or-stay
  numbers downstream. The user may also give each selected ID a label (e.g.
  "wrkspc_abc = production"); pass labels to Step 3.
- **Confirm before capture** (applies equally when the answer was `all`):
  "Selected workspaces account for $X of $Y total org spend in this window.
  Capture these? [Y] Proceed / [N] Re-select". On [N], re-show the list once.

**2c. Capture.** One command, with one `--workspace` per ID in
`$WORKSPACE_IDS` (`--workspace default` for the default workspace):

```bash
python3 <AZURE_BASE>/references/vendored/usage/anthropic_capture.py capture --key-file "$MIGRATION_DIR/.anthropic-admin-env" --out-dir "$MIGRATION_DIR/anthropic-capture" --workspace wrkspc_abc --workspace default
```

The script deletes capture files and the manifest from any earlier attempt,
calls each row of the Capture Endpoint Table in order, follows `next_page`,
retries a `429` once after 30 seconds, keeps only rows of the selected
workspaces, writes one file per row and
`$MIGRATION_DIR/anthropic-capture/manifest.json`, deletes the key file, and
prints `<file> ok|failed|skipped <buckets>`. The manifest records
`workspace_filter` (the `$WORKSPACE_IDS` selection), `window_days`, `result`
(`complete`, `key_invalid_mid_run`, or `all_usage_failed`), and one
`captures[]` entry per row. A failed row is recorded and the capture
continues.

**Capture Endpoint Table:**

| # | Endpoint (GET, `https://api.anthropic.com`)     | Query                                                                                                              | File                         |
| - | ----------------------------------------------- | ------------------------------------------------------------------------------------------------------------------ | ---------------------------- |
| 1 | `GET /v1/organizations/cost_report`             | `bucket_width=1d`, `group_by[]=workspace_id&group_by[]=description`, `limit=31`                                    | `cost-report.json`           |
| 2 | `GET /v1/organizations/usage_report/messages`   | `bucket_width=1d`, `group_by[]=model&group_by[]=service_tier&group_by[]=context_window&group_by[]=inference_geo&group_by[]=workspace_id`, `limit=31`, read once unfiltered and once with `speeds[]=fast` | `usage-messages.json` |
| 3 | `GET /v1/organizations/usage_report/messages`   | `bucket_width=1h`, same `group_by[]` and two reads as row 2, `limit=168`                                           | `usage-messages-hourly.json` |
| 4 | `GET /v1/organizations/usage_report/messages`   | `bucket_width=1m`, the busiest non-batch UTC day from row 3, same `group_by[]` and two reads as row 2, `limit=1440` | `usage-messages-minute.json` |

Every row sends `starting_at` (30 days ago). The usage endpoint accepts at most
5 `group_by[]` dimensions, so speed is not a grouping: each usage row is read
once unfiltered (the complete total) and once with `speeds[]=fast`, and the
script writes the fast share with `speed: "fast"` and the remainder with
`speed: "standard"`. The cost endpoint has no workspace filter, so the script
keeps only the selected workspaces' rows by `workspace_id` before writing
`cost-report.json`. The usage rows also send one `workspace_ids[]=<id>` per
selected workspace, unless the default workspace is selected: it has no ID the
filter accepts, so the script then filters those rows by `workspace_id` too.
Rows of unselected workspaces are never written. Code-execution costs appear
only in `cost-report.json`. Row 4 runs only after row 3, for the UTC day with
the most uncached input, cache-write, and output tokens among rows whose
`service_tier` is not `batch`, and is `skipped` when there is none. A failed
row 3 or 4 never fails the capture.

Exit codes: `0` done; `3` `KEY_INVALID_MID_RUN` (a 401 after the probe
succeeded: the key was revoked or rotated mid-run); `4` `ALL_USAGE_FAILED`
(row 2 failed). The script deleted the key file on every one of them.

## Step 3: Summarize into the Usage Profile

```bash
python3 <AZURE_BASE>/references/vendored/usage/anthropic_capture.py summarize --capture-dir "$MIGRATION_DIR/anthropic-capture" --out "$MIGRATION_DIR/anthropic-usage-profile.json" --label wrkspc_abc=production
```

Pass one `--label <id>=<label>` per label from Step 2b. The script reads only
files the manifest records as `ok`, refuses with `CAPTURE_NOT_COMPLETE` (exit 7)
unless `result` is `complete`, writes
`$MIGRATION_DIR/anthropic-usage-profile.json`, and prints its `summary`. Do not
Read the raw capture files into context.

- `summary.monthly_cost_usd` is the last-30-days ACTUAL total in USD (the API
  reports cents), never scaled up from fewer days; `metadata.active_days` and
  `partial_window` say when the org has less than 30 days of activity.
  `summary` also has `currency`, `models_seen`, and `total_tokens` (uncached
  input, cache reads, cache writes, and output, summed). The API reports no
  request counts, so the profile has none.
- `metadata.cost_status` is `cost_unavailable` when row 1 failed: then
  `summary.monthly_cost_usd` is `null`, never `0`, and token usage is still
  reported. It is `partial_window` when the window is short, or when usage
  includes a service tier `cost_report` does not report (it reports only
  `standard` and `batch`; Priority Tier is billed separately):
  `metadata.uncosted_service_tiers` names those tiers and
  `metadata.capture_warnings` says the total excludes their spend. Otherwise
  it is `complete`.
- `usage_by_model[]` has one row per `(model, service_tier, context_window,
  inference_geo, speed)` with `input_tokens` (uncached input),
  `output_tokens`, `cache_read_tokens`, `cache_creation_5m_tokens`,
  `cache_creation_1h_tokens`, their sum `cache_creation_tokens`, and
  `web_search_requests`. The three input pools are mutually exclusive. Each
  row has a `peak`: the busiest UTC day, then the busiest hour divided by 60,
  replaced by the sampled minute only when that minute is higher
  (`peak_source` `hour`, `minute`, or `day`). The peak input counts uncached
  input plus cache writes, not cache reads. A `batch` row still gets a peak;
  downstream must not use it as the on-demand quota. Rows are sorted by total
  volume (all four token pools), descending, and only rows with usage are kept.
- `costs_by_description[]` has one row per cost line, with its `model`,
  `inference_geo`, `workspace_id`, `cost_type`, and `monthly_cost_usd`.
- `metadata.workspaces` lists the selected workspaces and their labels.
  `metadata.capture_warnings` names every `failed` or `skipped` file, so a
  failed category reads as UNKNOWN, not zero. A warning for
  `usage-messages-hourly.json` or `usage-messages-minute.json` means only the
  peak is uncertain.

## Step 4: Merge into the AI Workload Profile (if it exists), Then Clean Up

If `$MIGRATION_DIR/ai-workload-profile.json` exists (from app-code or live `az`
discovery), update it — the API data is authoritative for Anthropic spend and
volume:

1. `metadata.sources_analyzed.anthropic_usage_api` = `true`.
2. `current_costs` — provider-aware merge. The API measures **Anthropic**
   spend; an Azure Cost Management export measures **Azure** spend (including
   Azure OpenAI). They are different providers, so never pick one with max():
   - **No existing `current_costs`** → set
     `{ "monthly_ai_spend": <summary.monthly_cost_usd>, "services_detected":
     ["Anthropic Claude API"], "source": "anthropic_usage_api", "partial_window":
     <this profile's metadata.partial_window>, "cost_status": <this profile's
     metadata.cost_status> }` — stamp both fields here even in the single-provider
     case, so later readers of `current_costs` can check them without re-opening
     the usage-profile file itself.
   - **Existing Azure-Cost-Management costs for a DIFFERENT provider** (e.g.
     `ai_source` is `both`, the export captured Azure OpenAI spend) → SUM the
     providers: `monthly_ai_spend` = Anthropic + Azure (+ any other provider
     already present), `source: "mixed"`, and record the per-provider split
     in `breakdown[]`:
     `{ "provider": "anthropic", "monthly_spend": X, "source": "anthropic_usage_api",
     "partial_window": <this profile's metadata.partial_window>, "cost_status": <this
     profile's metadata.cost_status> }`
     alongside the other providers' existing entries (each stamped with its own
     `partial_window`/`cost_status` the same way).
   - **Existing costs for the SAME provider** (an export that already
     contains Anthropic spend, same window) → the API wins (`source:
     "anthropic_usage_api"`); move the displaced figure into
     `current_costs.conflicting_sources[]` — never silently resolved, same
     rule as the other usage-API sources.
3. Append to `detection_signals[]`:
   `{ "method": "anthropic_usage_api", "pattern": "billed usage for <model>",
   "confidence": 0.99, "evidence": "<X> tokens in last 30d" }`
   for each of the top 5 models by usage.
4. **These are two INDEPENDENT checks over every `usage_by_model` entry — run
   both:**

   a. **Model row:** for any `usage_by_model` model absent from `models[]`,
      append `{ "model_id": "<model>", "service": "anthropic_api",
      "detected_via": ["usage_api"], "evidence": [{ "source": "usage_api",
      "pattern": "billed usage in last 30 days" }], "capabilities_used":
      ["text_generation"], "usage_context": "Observed in Anthropic usage
      data — call sites not yet located in code" }` (Anthropic's Messages API
      is text/multimodal generation only — no embeddings/image/audio endpoint
      types to branch on, so this is always `text_generation`). Code-derived
      entries always win on conflict; usage-only entries tell Clarify what
      code analysis missed.
   b. **Workload row:** for any `usage_by_model` model with NO `workloads[]`
      entry whose `model_id` matches it (any `sdk_method`) — append
      `{workload_id: "wl_" + sha256(model_id + "|usage_api|plain")[:6],
      model_id: "<model>", sdk_method: "usage_api", capability:
      "text_generation", capability_confidence: "low", structured_output:
      false, call_sites: [{"file": "<usage_api>", "line": 0}]}` (per
      `schema-discover-ai.md` § workloads[] "Usage-only workloads"). Without
      this, the model can exist in `models[]` with no corresponding
      `workloads[]` entry — Clarify's multi-workload confirmation table and
      Design's per-workload iteration both read `workloads[]`, not
      `models[]`. Before appending, confirm no existing `workloads[]` entry
      already has this exact `workload_id` (the sha256 is deterministic per
      model, so a second merge of the same model naturally collides on it
      instead of duplicating).
   c. **Mantle signal (`workspaces`):** when `$WORKSPACE_IDS` (Step 2) names
      more than one workspace, or a workspace the user identified as
      non-default, append `{ "selector": "workspaces", "file": "<usage_api>",
      "line": 0, "construct": "anthropic-usage-profile.json workspace_ids:
      <ids>" }` to `mantle_signals` of every Anthropic workload row in
      `workloads[]` (existing or usage-only; create the array if absent, skip
      an identical entry). Workspace ids only — never a key value. Clarify
      confirms the signal (`schema-discover-ai.md` § workloads[]).

   Recompute `summary.total_models_detected` to include any (a) addition.
5. If `summary.ai_source` is `"azure_openai"` or `"openai"` and Anthropic
   usage was found, set it to `"both"` (azure has no `gemini` value; the
   schema's `ai_source` enum is `azure_openai|openai|anthropic|both|other`).

If `ai-workload-profile.json` does NOT exist, Clarify and Estimate read
`anthropic-usage-profile.json` directly for spend and volumes — but it is a
supplement, not an anchor: the run still needs at least one primary artifact
(resource inventory, AI workload profile, or live-capture manifest) to pass
the Discover handoff gate.

**Clean up (default, not optional):** the capture script already deleted
`$MIGRATION_DIR/.anthropic-admin-env`; run `rm -f "$MIGRATION_DIR/.anthropic-admin-env"` anyway. Tell
the user it was deleted and that they can also rotate the Admin key at the
Anthropic Console if it was created just for this run.

Report: "Anthropic usage discovery: $X/month across N models (workspaces:
[selected ids]; window: 30 days[, partial: only M active days])."

The parent `discover.md` owns the phase status update — do not touch
`.phase-status.json` here.

---

## Error Handling

| Error | Behavior |
|---|---|
| `python3` missing, or user skips or declines at any step | Run `rm -f "$MIGRATION_DIR/.anthropic-admin-env"`, then exit cleanly with no output (orchestrator falls back to billing files) |
| `KEY_FORMAT_BAD` | Re-run intake once (do not echo file contents), or skip. On `probe` or `capture` the script already deleted the key file |
| `KEY_REJECTED` on probe (exit 2) | Not an Admin key. The key file is gone — offer re-intake or skip |
| `ORG_NOT_SUPPORTED` on probe (exit 8) | Tell the user Enterprise Analytics API is not yet implemented in this flow; the script deleted the key file; exit cleanly |
| `KEY_INVALID_MID_RUN` (exit 3) | The key stopped working mid-run; the script deleted it. Tell the user; offer Step 1 re-intake then Step 2, or skip |
| Capture stops: at least one `--workspace` is required | The script deleted the key file; run Step 1 intake, then Step 2 again and pick at least one workspace in 2b, or skip |
| `ALL_USAGE_FAILED` (exit 4) | Exit with no usage profile; tell the user which scope is missing |
| The script stops on a network error, a timeout, or any other HTTP error | The script deleted the key file; offer re-intake once, or skip |
| One row `failed` (including a second `429`) | Continue; Step 3 lists it in `capture_warnings` — zero usage on an endpoint is normal, never a halt |
| Row 1 (`cost_report`) `failed`, usage rows succeed | Still write the profile — usage/token volume is known. `metadata.cost_status: "cost_unavailable"` and `summary.monthly_cost_usd: null` (never `0`, never a stale figure) |
| Priority Tier usage detected (a `usage_by_model` row whose `service_tier` is not `standard` or `batch`) | `cost_status: "partial_window"`, `monthly_cost_usd` from the rows `cost_report` returned (never `null`), and a `capture_warnings` line saying the total excludes that tier |
| Selected workspaces have zero usage in the window | Re-show the per-workspace spend list from 2b and let the user re-select once; still zero → write the profile with zeros |
| Probe lists no workspaces | Nothing to scope: tell the user, run `rm -f "$MIGRATION_DIR/.anthropic-admin-env"`, exit with no usage profile |
| All buckets zero for the workspaces the user named (new org, no usage yet) | Write the profile with zeros (`partial_window: true`); warn that Estimate will fall back to token-volume tiers |
| Resumed run, manifest `result` is `complete` | Route per `discover.md` § Re-entry by capture manifest: re-offer Step 0 when the usage profile exists; start at Step 3 when it does not |
| Resumed run, `result` is `key_invalid_mid_run` or `all_usage_failed` | Consent was given: start at Step 1 intake, then Step 2. The next capture replaces these files |
| Resumed run, manifest has no `result` key (written before this skill used the capture script) | First run `rm -f "$MIGRATION_DIR/.anthropic-admin-env"` (the earlier version could keep the key for a retry). Then go to Step 0 (the earlier consent did not name every request this script sends), never straight to Step 1 intake. If `anthropic-usage-profile.json` exists, do not keep it silently: re-offer Step 0 for this attempt and, on decline, delete or rename the manifest and the profile, per `discover.md` § Re-entry by capture manifest |

**Key principle:** partial results are better than no results. Record what failed;
never fabricate what wasn't captured.

## Scope Boundary

**This fragment covers Anthropic usage capture ONLY.**

FORBIDDEN — Do NOT include ANY of:

- AWS service names, recommendations, or equivalents
- Migration strategies, phases, timelines, cost estimates, or effort estimates
- Any non-GET request, any endpoint not listed in Step 2, any Admin,
  Compliance, Spend Limits, or Rate Limits management endpoint — even though
  the same Admin key can technically call them — or any API call not made by
  the capture script
- Any per-key, per-user, or per-account grouping
- Unscoped org-wide capture — the usage rows carry the user's
  `workspace_ids[]` selection (or are filtered by `workspace_id` when the
  default workspace is selected), and row 1's response is filtered to the
  same selection before anything is stored
- Claude Enterprise (claude.ai) Analytics API calls — out of scope for v1
- The Admin key value anywhere outside `.anthropic-admin-env` (no echoes, no
  command args, no artifacts, no context) — and that file is deleted by the
  capture script, then `rm -f` in Step 4

**Your ONLY job: capture what this app spent and used on Anthropic. Nothing else.**
