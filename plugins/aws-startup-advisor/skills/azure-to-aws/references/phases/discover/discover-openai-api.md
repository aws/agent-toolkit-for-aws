# Discover Phase: OpenAI Usage API Discovery

> Self-contained OpenAI usage discovery sub-file. Captures real cost and
> token-usage data directly from the OpenAI Admin API — read-only, consent-gated,
> aggregate counts only, scoped to the OpenAI projects the user selects — as an
> alternative to the user exporting billing CSVs by hand. Produces
> `openai-usage-profile.json` and, when `ai-workload-profile.json` exists, fills
> its `current_costs` section with real spend. If the user declines consent or
> has no Admin API key, exits cleanly with no output.
>
> **This captures usage from the direct OpenAI API, not Azure OpenAI Service.**
> This source captures usage from the **direct OpenAI API** (an `sk-admin-...`
> key) — it does NOT cover **Azure OpenAI Service** deployments, which bill
> through Azure Cost Management and are already covered by this skill's
> billing-export discovery when one exists for this run. Use this source only
> if your application calls OpenAI's own API directly (not through an Azure
> OpenAI resource).
>
> The vendored capture script `<AZURE_BASE>/references/vendored/usage/openai_capture.py`
> makes every API call (`<AZURE_BASE>` as in
> `references/shared/ai-handoff.md` § Paths). This file runs it and merges its output into this
> skill's profile.

**Execute ALL steps in order. Do not skip or optimize.**

---

## Security Contract (applies to every step)

1. **Exact-endpoint allowlist, GET only.** Call ONLY the endpoints in the Step 2
   Capture Endpoint Table, and only through the capture script. All are `GET`
   against `https://api.openai.com`; the script refuses any other path. Never
   call the API another way (no curl, no script you write), never management
   endpoints (`/v1/organization/projects`, users, API keys — those need
   `api.management.read`, which this flow deliberately does not request), never
   endpoints that return request/response content.
2. **The Admin key must never enter this conversation (HARD RULE).** Do not ask
   the user to paste the key in chat, and never echo, cat, or interpolate its
   VALUE into any command, question, or output — the agent only ever handles the
   file path `$MIGRATION_DIR/.openai-admin-env` (`chmod 600`, inside the
   gitignored `.migration/` tree). If the user pastes a key into the chat
   unprompted, do not use it: tell them it is now part of the transcript,
   recommend rotating it, and continue with the Step 1 intake paths.
3. **Only the script reads the key file, and the script deletes it.** Never open
   `$MIGRATION_DIR/.openai-admin-env` with any tool (`Read`, `cat`, `grep`,
   `sed`, and so on); the format check is the script's `check-key`. The script
   deletes the file after every capture, however it ends (including a network
   error), and after every probe that does not succeed. On every skip or
   decline, run `rm -f "$MIGRATION_DIR/.openai-admin-env"`.
4. **Scoped, aggregate data only.** The usage endpoints return bucketed token
   counts and cost amounts — no prompts, no completions, no file contents.
   Captures are filtered to the OpenAI projects the user selects in Step 2b —
   never attribute whole-org spend to this application. The script never sends
   `group_by=user_id` or `group_by=api_key_id` and refuses both: model-level
   granularity is all downstream phases need.
5. **Consent first.** Nothing data-touching happens before the user answers
   `[A]` in Step 0 — no key intake, no key file on disk, no API call. The
   Step 0 consent is THE consent gate for this source (the orchestrator only
   decides whether to load this file).

---

## Step 0: Consent Gate

Output exactly, then wait for the user's choice:

```
─── OpenAI Usage Discovery (read-only) ───

I can pull your organization's OpenAI cost and usage data directly
from the OpenAI Admin API. This runs GET requests only, against a
fixed list of usage/cost endpoints:

  ✓ Captured: daily cost totals by line item and project; token
    counts per model (completions, embeddings, images, audio),
    including cached and cache-write tokens and text/image/audio
    splits; batch versus service-tier splits; request counts; and
    the busiest day plus peak tokens per minute — scoped to the
    OpenAI project(s) YOU select as belonging to this application.
  ✗ Never captured: prompts or completions content, uploaded
    files, API keys, org members, per-user/per-key attribution, or
    data from projects you don't select. No management endpoints.
    No request that creates, changes, or deletes anything will run.

This captures the direct OpenAI API only — it does NOT cover Azure
OpenAI Service deployments (those bill through Azure Cost Management
and are a separate source). Use this only if your application calls
OpenAI's own API directly, not through an Azure OpenAI resource.

Window: last 30 days. You'll need an OpenAI ADMIN API key with
Usage set to Read (I'll walk you through it — the key
is written to a chmod-600 file inside the gitignored .migration/
directory, never echoed, and deleted when capture completes).

[A] Proceed with OpenAI usage discovery
[B] Skip — use exported billing files only (or none)
```

- **[A]** → continue to Step 1.
- **[B]** → run `rm -f "$MIGRATION_DIR/.openai-admin-env"` (a key file an earlier attempt left), then exit cleanly with no output (record the decline for the orchestrator).

## Step 1: Key Intake and Preflight

1. **Runtime available:** `python3 --version`. The capture script needs
   `python3`; there is no other runtime path. If it is missing → tell the user,
   run `rm -f "$MIGRATION_DIR/.openai-admin-env"`, and exit cleanly.
2. **Explain the key requirement** (before asking for anything):
   "OpenAI usage discovery needs an **Admin API key** (`sk-admin-...`) — regular
   project keys (`sk-proj-...`) cannot read org usage. Create one at
   platform.openai.com → Settings → Organization → Admin keys. In the key
   permissions, set **Usage** to **Read** and leave every other permission
   off. (The API reports that as `api.usage.read` — you will not see that
   string in the UI.) This is for the **direct OpenAI API** only — it does not
   cover Azure OpenAI Service deployments."
3. **Check the environment first** (presence only, never the value):

   ```bash
   [ -n "$(printenv OPENAI_ADMIN_KEY)" ] && echo ENV_KEY_PRESENT || echo ENV_KEY_ABSENT
   ```

4. **Key intake.** Ask: "How would you like to provide the Admin key?" (offer
   `[A]` only on `ENV_KEY_PRESENT`):
   - **[A] Use the `OPENAI_ADMIN_KEY` already in my environment** →
     materialize env var to file in one command — the value never appears in
     the transcript:

     ```bash
     printf 'OPENAI_ADMIN_KEY=%s\n' "$(printenv OPENAI_ADMIN_KEY)" > "$MIGRATION_DIR/.openai-admin-env" && chmod 600 "$MIGRATION_DIR/.openai-admin-env"
     ```

   - **[B] I'll write it to a file myself** → give the user this command to run
     in THEIR OWN terminal (not through the agent) — `read -rs` collects the key
     without echoing it:

     ```bash
     read -rs k && printf 'OPENAI_ADMIN_KEY=%s\n' "$k" > "<MIGRATION_DIR>/.openai-admin-env" && chmod 600 "<MIGRATION_DIR>/.openai-admin-env" && unset k
     ```

     Substitute the literal run-directory path when presenting it (the path is
     not a secret). Continue when the user says it's done.
   - **[C] Skip OpenAI usage discovery** → run `rm -f "$MIGRATION_DIR/.openai-admin-env"`, then exit cleanly with no output.
5. **Format check** (the script prints only `KEY_FORMAT_OK` or
   `KEY_FORMAT_BAD`, never the key) — Admin keys are `sk-admin-...`; rejecting
   other prefixes catches a pasted project key early:

   ```bash
   python3 <AZURE_BASE>/references/vendored/usage/openai_capture.py check-key --key-file "$MIGRATION_DIR/.openai-admin-env"
   ```

   On `KEY_FORMAT_BAD`: tell the user the file does not contain one
   `OPENAI_ADMIN_KEY=sk-admin-...` line and re-run intake (do not echo file
   contents).

**IMPORTANT:** Do NOT rely on the environment variable during capture — env vars
do not persist across Bash tool calls. The capture script reads the file path
above.

## Step 2: Capture

**2a. The capture script.** Only `<AZURE_BASE>/references/vendored/usage/openai_capture.py`
touches the key and calls the API. Run it exactly as shown below; never write
or run another capture script.

**2b. Probe and project scoping.**

```bash
python3 <AZURE_BASE>/references/vendored/usage/openai_capture.py probe --key-file "$MIGRATION_DIR/.openai-admin-env"
```

The probe is row 1 grouped by `project_id`, without `project_ids`: the one
read not filtered by project. It prints one `{"project_id", "spend_usd"}` line
per project, largest first, and writes nothing to disk.

- On `KEY_REJECTED` (exit 2) the script has deleted the key file. Tell the
  user: "The key was rejected. Confirm it is an **Admin** key (`sk-admin-...`)
  with **Usage** set to **Read** — project keys cannot read org usage." Offer
  to re-run Step 1 intake or skip.
- On success: present the list (project id + window spend, sorted
  descending). Then ask: "Which of these OpenAI projects belong to THIS
  application? (The Admin API exposes project IDs, not names — check
  platform.openai.com → Settings → Projects to match IDs if unsure.) List the
  IDs, or answer `all` only if this org serves just this app." Set
  `$PROJECT_IDS` to the selection. **Never default to `all`** — org-wide spend
  attributed to one app corrupts the migrate-or-stay numbers downstream. The
  user may also give each selected ID a label (e.g. "proj_abc = production");
  pass labels to Step 3.
- **Confirm before capture** (applies equally when the answer was `all`):
  "Selected projects account for $X of $Y total org spend in this window.
  Capture these? [Y] Proceed / [N] Re-select". On [N], re-show the list once.

**2c. Capture.** One command, with one `--project` per ID in `$PROJECT_IDS`:

```bash
python3 <AZURE_BASE>/references/vendored/usage/openai_capture.py capture --key-file "$MIGRATION_DIR/.openai-admin-env" --out-dir "$MIGRATION_DIR/openai-capture" --project proj_abc --project proj_def
```

The script deletes capture files and the manifest from any earlier attempt,
calls each row of the Capture Endpoint Table in order, follows `next_page`,
retries a `429` once after 30 seconds, writes one file per row and
`$MIGRATION_DIR/openai-capture/manifest.json`, deletes the key file, and
prints `<file> ok|failed|skipped <buckets>`. The manifest records
`project_filter` (the `$PROJECT_IDS` selection), `window_days`, `result`
(`complete`, `key_invalid_mid_run`, or `all_usage_failed`), and one
`captures[]` entry per row. A failed row is recorded and the capture
continues.

**Capture Endpoint Table:**

| # | Endpoint (GET, `https://api.openai.com`)          | Query                                                                                       | File                              |
| - | ------------------------------------------------- | ------------------------------------------------------------------------------------------- | --------------------------------- |
| 1 | `GET /v1/organization/costs`                      | `bucket_width=1d`, `group_by=line_item`, `limit=180`                                        | `costs.json`                      |
| 2 | `GET /v1/organization/usage/completions`          | `bucket_width=1d`, `group_by=model&group_by=batch&group_by=service_tier`, `limit=31`        | `usage-completions.json`          |
| 3 | `GET /v1/organization/usage/embeddings`           | `bucket_width=1d`, `group_by=model`, `limit=31`                                             | `usage-embeddings.json`           |
| 4 | `GET /v1/organization/usage/images`               | `bucket_width=1d`, `group_by=model`, `limit=31`                                             | `usage-images.json`               |
| 5 | `GET /v1/organization/usage/audio_speeches`       | `bucket_width=1d`, `group_by=model`, `limit=31`                                             | `usage-audio-speeches.json`       |
| 6 | `GET /v1/organization/usage/audio_transcriptions` | `bucket_width=1d`, `group_by=model`, `limit=31`                                             | `usage-audio-transcriptions.json` |
| 7 | `GET /v1/organization/usage/completions`          | `bucket_width=1h`, `group_by=model&group_by=batch&group_by=service_tier`, `limit=168`       | `usage-completions-hourly.json`   |
| 8 | `GET /v1/organization/usage/completions`          | `bucket_width=1m`, the busiest on-demand UTC day from row 7, same `group_by` as row 7, `limit=1440` | `usage-completions-minute.json` |

Every row also sends `start_time` (30 days ago) and one `project_ids=<id>` per
selected project. The limits are each endpoint's maximum for that bucket width.
Row 8 runs only after row 7, for the UTC day with the highest
`input_tokens + output_tokens` among hourly rows whose `batch` is false, and is
`skipped` when there is none. A failed row 7 or 8 never fails the capture.

Exit codes: `0` done; `3` `KEY_INVALID_MID_RUN` (a 401 after the probe
succeeded: the key was revoked or rotated mid-run); `4` `ALL_USAGE_FAILED`
(every daily usage row 2–6 failed). The script deleted the key file on every
one of them.

## Step 3: Summarize into the Usage Profile

```bash
python3 <AZURE_BASE>/references/vendored/usage/openai_capture.py summarize --capture-dir "$MIGRATION_DIR/openai-capture" --out "$MIGRATION_DIR/openai-usage-profile.json" --label proj_abc=production
```

Pass one `--label <id>=<label>` per label from Step 2b. The script reads only
files the manifest records as `ok`, refuses with `CAPTURE_NOT_COMPLETE` (exit 7)
unless `result` is `complete`, writes `$MIGRATION_DIR/openai-usage-profile.json`,
and prints its `summary`. Do not Read the raw capture files into context.

- `summary.monthly_cost_usd` is the last-30-days ACTUAL total from row 1, never
  scaled up from fewer days; `metadata.active_days` and `partial_window` say
  when the org has less than 30 days of spend. `summary` also has `currency`,
  `models_seen`, and `total_requests`; `costs_by_line_item[]` holds the
  per-line-item totals.
- `metadata.cost_status` is `cost_unavailable` when row 1 failed: then
  `summary.monthly_cost_usd` is `null`, never `0`, and token usage is still
  reported. Otherwise it is `partial_window` or `complete`.
- `usage_by_model[]` has one row per `(model, endpoint_type, batch,
  service_tier)` (`batch` and `service_tier` are `null` outside completions)
  with summed `input_tokens`, `output_tokens`, and `num_model_requests`, the
  completions cache and modality fields (`input_cached_tokens` and
  `input_cache_write_tokens` are already inside `input_tokens`), and a `peak`:
  the busiest UTC day, and for completions the busiest hour divided by 60,
  replaced by the sampled minute only when that minute is higher
  (`peak_source` `hour`, `minute`, or `day`; `peak_window` `full_window` or
  `sampled_day`). Rows are sorted by `input_tokens + output_tokens`,
  descending, and only rows with usage are kept.
- `metadata.projects` lists the selected projects and their labels.
  `metadata.capture_warnings` names every `failed` or `skipped` file, so a
  failed category reads as UNKNOWN, not zero. A warning for
  `usage-completions-hourly.json` or `usage-completions-minute.json` means only
  the peak is uncertain.

## Step 4: Merge into the AI Workload Profile (if it exists), Then Clean Up

If `$MIGRATION_DIR/ai-workload-profile.json` exists (from app-code or live `az`
discovery), update it — the API data is authoritative for direct OpenAI spend
and volume:

1. `metadata.sources_analyzed.openai_usage_api` = `true`.
2. `current_costs` — provider-aware merge. The API measures **direct OpenAI**
   spend; an Azure Cost Management export measures **Azure** spend (including
   Azure OpenAI). They are different providers, so never pick one with max():
   - **No existing `current_costs`** → set
     `{ "monthly_ai_spend": <summary.monthly_cost_usd>, "services_detected":
     [<distinct endpoint_type values, prefixed "OpenAI ">], "source":
     "openai_usage_api", "partial_window": <this profile's metadata.partial_window>,
     "cost_status": <this profile's metadata.cost_status, or the
     partial_window-derived default per SKILL.md's rule if this profile doesn't
     write cost_status itself> }` — stamp both fields here even in the
     single-provider case, so later readers of `current_costs` can check them
     without re-opening the usage-profile file itself.
   - **Existing Azure-Cost-Management costs for a DIFFERENT provider** (e.g.
     `ai_source` is `both`, the export captured Azure OpenAI spend) → SUM the
     providers: `monthly_ai_spend` = OpenAI + Azure, `source: "mixed"`, and
     record the per-provider split in `breakdown[]`:
     `[{ "provider": "openai", "monthly_spend": X, "source": "openai_usage_api",
     "partial_window": <this profile's metadata.partial_window>, "cost_status":
     <this profile's metadata.cost_status> },
     { "provider": "azure", "monthly_spend": Y, "source": "billing_data" }]`.
   - **Existing costs for the SAME provider** (an export that already
     contains direct-OpenAI spend, same window) → the API wins (`source:
     "openai_usage_api"`); move the displaced figure into
     `current_costs.conflicting_sources[]` — never silently resolved,
     same rule as live-discovery drift.
3. Append to `detection_signals[]`:
   `{ "method": "openai_usage_api", "pattern": "billed usage for <model>",
   "confidence": 0.99, "evidence": "<N> requests, <X> tokens in last 30d" }`
   for each of the top 5 models by usage.
4. **These are two INDEPENDENT checks over every `usage_by_model` entry — run
   both:**

   a. **Model row:** for any `usage_by_model` model absent from `models[]`:
      append `{ "model_id": "<model>", "service": "openai_api",
      "detected_via": ["usage_api"], "evidence": [{ "source": "usage_api",
      "pattern": "billed usage in last 30 days" }], "capabilities_used":
      [<from endpoint_type: completions→"text_generation",
      embeddings→"embeddings", images→"image_generation",
      audio_speeches→"speech_generation",
      audio_transcriptions→"transcription">], "usage_context": "Observed in
      OpenAI usage data — call sites not yet located in code" }`.
      Code-derived entries always win on conflict; usage-only entries tell
      Clarify what code analysis missed.
   b. **Workload row:** for any `usage_by_model` model with NO `workloads[]`
      entry whose `model_id` matches it (any `sdk_method`) — append
      `{workload_id: "wl_" + sha256(model_id + "|usage_api|plain")[:6],
      model_id: "<model>", sdk_method: "usage_api", capability: [<from
      endpoint_type: completions→"text_generation",
      embeddings→"embeddings", images→"image_generation",
      audio_speeches→"speech_generation",
      audio_transcriptions→"transcription">], capability_confidence: "low",
      structured_output: false, call_sites: [{"file": "<usage_api>", "line":
      0}]}` (per `schema-discover-ai.md` § workloads[] "Usage-only
      workloads"). Without this, the model can exist in `models[]` with no
      corresponding `workloads[]` entry — Clarify's multi-workload
      confirmation table and Design's per-workload iteration both read
      `workloads[]`, not `models[]`. Before appending, confirm no existing
      `workloads[]` entry already has this exact `workload_id` (the sha256
      is deterministic per model, so a second merge of the same model
      naturally collides on it instead of duplicating).
   c. **Mantle signal (`projects`):** when `$PROJECT_IDS` (the `project_filter`
      written in Step 2) names more than one project, or a project the user
      identified as non-default, append `{ "selector": "projects", "file":
      "<usage_api>", "line": 0, "construct": "openai-usage-profile.json
      project_filter: <ids>" }` to `mantle_signals` of every direct-OpenAI
      workload row in `workloads[]` (existing or usage-only; create the array
      if absent, skip an identical entry). Project ids only — never a key
      value. Clarify confirms the signal (`schema-discover-ai.md` § workloads[]).

   Recompute `summary.total_models_detected` to include any (a) addition.
5. If `summary.ai_source` is `"azure_openai"` and direct OpenAI usage was
   found, set it to `"both"` (azure has no `gemini` value).

If `ai-workload-profile.json` does NOT exist, Clarify and Estimate read
`openai-usage-profile.json` directly for spend and volumes — but it is a
supplement, not an anchor: the run still needs at least one primary artifact
(resource inventory, AI workload profile, or live-capture manifest) to pass the
Discover handoff gate.

**Clean up (default, not optional):** the capture script already deleted
`$MIGRATION_DIR/.openai-admin-env`; run `rm -f "$MIGRATION_DIR/.openai-admin-env"` anyway. Tell
the user it was deleted and that they can also revoke the Admin key at
platform.openai.com if it was created just for this run.

Report: "OpenAI usage discovery: $X/month across N models (projects:
[selected ids]; window: 30 days[, partial: only M active days])."

The parent `discover.md` owns the phase status update — do not touch
`.phase-status.json` here.

---

## Error Handling

| Error                                                       | Behavior                                                                                                                       |
| ----------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| `python3` missing, or user skips or declines at any step    | Run `rm -f "$MIGRATION_DIR/.openai-admin-env"`, then exit cleanly with no output (orchestrator falls back to billing files)     |
| `KEY_FORMAT_BAD`                                            | Re-run intake once (do not echo file contents), or skip. On `probe` or `capture` the script already deleted the key file                                                                        |
| `KEY_REJECTED` on probe (exit 2)                            | Not an Admin key or Usage is not set to Read (API error may say `api.usage.read`). The key file is gone — offer re-intake or skip |
| `KEY_INVALID_MID_RUN` (exit 3)                              | The key stopped working mid-run; the script deleted it. Tell the user; offer Step 1 re-intake ("create/fix the key, then tell me to continue") then Step 2, or skip |
| Capture stops: at least one `--project` is required | The script deleted the key file; run Step 1 intake, then Step 2 again and pick at least one project in 2b, or skip |
| `ALL_USAGE_FAILED` (exit 4)                                 | Exit with no usage profile; tell the user the key likely lacks Usage read                                                      |
| The script stops on a network error, a timeout, or any other HTTP error (for example a 403 on the OpenAI probe)              | The script deleted the key file; offer re-intake once, or skip                                                                 |
| One row `failed` (including a second `429`)                 | Continue; Step 3 lists it in `capture_warnings` — zero usage on an endpoint is normal, never a halt                            |
| Row 1 (costs) `failed`                                      | Continue; `cost_status: "cost_unavailable"`, spend `null`, token usage kept                                                    |
| Selected projects have zero usage in the window             | Re-show the per-project spend list from 2b and let the user re-select once; still zero → write the profile with zeros          |
| Probe lists no projects | Nothing to scope: tell the user, run `rm -f "$MIGRATION_DIR/.openai-admin-env"`, exit with no usage profile |
| All buckets zero for the projects the user named (new org, no usage yet) | Write the profile with zeros (`partial_window: true`); warn that Estimate will fall back to token-volume tiers |
| Resumed run, manifest `result` is `complete`                | Route per `discover.md` § Re-entry by capture manifest: re-offer Step 0 when the usage profile exists; start at Step 3 when it does not                                                                          |
| Resumed run, `result` is `key_invalid_mid_run` or `all_usage_failed` | Consent was given: start at Step 1 intake, then Step 2. The next capture replaces these files                         |
| Resumed run, manifest has no `result` key (written before this skill used the capture script) | First run `rm -f "$MIGRATION_DIR/.openai-admin-env"` (the earlier version could keep the key for a retry). Then go to Step 0 (the earlier consent did not name every request this script sends), never straight to Step 1 intake. If `openai-usage-profile.json` exists, do not keep it silently: re-offer Step 0 for this attempt and, on decline, delete or rename the manifest and the profile, per `discover.md` § Re-entry by capture manifest |

**Key principle:** partial results are better than no results. Record what failed;
never fabricate what wasn't captured.

## Scope Boundary

**This sub-file covers direct OpenAI usage capture ONLY.**

FORBIDDEN — Do NOT include ANY of:

- AWS service names, recommendations, or equivalents
- Migration strategies, phases, timelines, cost estimates, or effort estimates
- Any non-GET request, any endpoint not listed in Step 2, any management
  endpoint, any per-user or per-key grouping, or any API call not made by the
  capture script
- Unscoped org-wide capture — every Step 2c capture carries the user's
  `project_ids` selection
- The Admin key value anywhere outside `.openai-admin-env` (no echoes, no
  command args, no artifacts, no context) — and that file is deleted by the
  capture script, then `rm -f` in Step 4
- Azure OpenAI Service usage — that bills through Azure Cost Management, a
  separate source this fragment never touches

**Your ONLY job: capture what this app spent and used on the direct OpenAI API.
Nothing else.**
