# Discover Phase: OpenRouter Usage API Discovery

> Self-contained OpenRouter usage discovery sub-file. Captures real cost and
> token-usage data directly from the OpenRouter API — read-only, consent-gated,
> aggregate per-model/per-day counts only — as an alternative to the user
> exporting usage by hand. Produces `openrouter-usage-profile.json` and, when
> `ai-workload-profile.json` exists, fills its `current_costs` section with real
> spend. If the user declines consent or has no OpenRouter key, exits cleanly
> with no output.
>
> **Why this matters for a Bedrock migration.** OpenRouter is a multi-provider
> router: the app-code scan (`discover-app-code.md`) detects the OpenRouter
> transport (`gateway_type: llm_router`) but often cannot tell WHICH models
> actually carry the spend. `/activity` reports it directly — per model, per day,
> with token counts and dollar cost — so Estimate can size the Bedrock target
> against real volume instead of guessing.
>
> The vendored capture script `<AZURE_BASE>/references/vendored/usage/openrouter_capture.py`
> makes every API call (`<AZURE_BASE>` as in
> `references/shared/ai-handoff.md` § Paths). This file runs it and merges its output into this
> skill's profile.

**Execute ALL steps in order. Do not skip or optimize.**

---

## Security Contract (applies to every step)

1. **Exact-endpoint allowlist, GET + one scoped POST.** Call ONLY the endpoints
   in the Step 2 Capture Endpoint Table and the Step 1.5 probe, and only
   through the capture script. All are against `https://openrouter.ai/api/v1`;
   all are `GET` EXCEPT `POST /analytics/query`, which is a read-only aggregate
   query: the script sends only `metrics`, `time_range`, an hourly
   `granularity`, `limit`, and equality `filters` on one model and on the
   workspace, and refuses any other body (including any `dimensions`). Never
   any other endpoint, never any other HTTP method on any OTHER endpoint, never
   the API another way (no curl, no script you write), never a
   chat/completion or `/generation` call (those run inference and can return
   prompt/response content — this flow reads aggregate usage only), never a
   key-management endpoint.
2. **The OpenRouter key must never enter this conversation (HARD RULE).** Do not
   ask the user to paste the key in chat, and never echo, cat, or interpolate its
   VALUE into any command, question, or output — the agent only ever handles the
   file path `$MIGRATION_DIR/.openrouter-key-env` (`chmod 600`, inside the
   gitignored `.migration/` tree). If the user pastes a key into the chat
   unprompted, do not use it: tell them it is now part of the transcript,
   recommend rotating it at openrouter.ai/keys, and continue with the Step 1
   intake paths.
3. **Only the script reads the key file, and the script deletes it.** Never
   open `$MIGRATION_DIR/.openrouter-key-env` with any tool (`Read`, `cat`,
   `grep`, `sed`, and so on); the format check is the script's `check-key`.
   The script deletes the file after every capture, however it ends
   (including `KEY_INVALID_MID_RUN`, a failed `/activity`, and a network
   error), and after every probe that does not succeed. On every skip or
   decline, run `rm -f "$MIGRATION_DIR/.openrouter-key-env"`.
4. **Aggregate data only.** `/activity` returns per-day, per-model bucketed token
   counts and cost — no prompts, no completions, no request content. A
   workspace-scoping request from the user is honored ONLY by filtering —
   `workspace_id` on `/activity` and a `workspace` equality filter on
   `/analytics/query` — never by grouping: the script never sends
   `group_by`, `api_key_hash`, or `user_id`, and refuses them.
   `/analytics/query` is likewise aggregate-only — its response rows are
   per-model totals, never per-generation content; the script sends one query
   per `model_permaslug`, filtered to that model, with no `dimensions`.
5. **Consent first.** Nothing data-touching happens before the user answers
   `[A]` in Step 0 — no key intake, no key file on disk, no API call. The Step 0
   consent is THE consent gate for this source (the orchestrator only decides
   whether to load this file).

---

## Step 0: Consent Gate

Output exactly, then wait for the user's choice:

```
─── OpenRouter Usage Discovery (read-only) ───

I can pull your OpenRouter cost and per-model usage directly from the
OpenRouter API. This runs GET requests against a fixed list of
usage/credits endpoints, plus one read-only POST to `/analytics/query` for an
aggregate BYOK-vs-credits cost split per model — no request anywhere
creates, changes, or deletes anything:

  ✓ Captured: daily usage per model — request counts, prompt /
    completion / reasoning token counts, and dollar cost — plus your
    credits purchased/used total, and an aggregate BYOK-vs-credits cost
    split per model (how much of each model's spend ran on your own
    upstream key vs. OpenRouter credits). The same read-only POST also
    returns, still as aggregates: cached tokens, the BYOK platform fee,
    BYOK versus total request counts, p95 latency and p95 output
    tokens/sec, web-search cost, guardrail counts, and an hourly peak.
    No prompts or per-request content.
  ✓ Also read: your workspace list (GET /workspaces, so you can pick
    one; shown here, not saved) and the list of metrics the analytics
    query offers (GET /analytics/meta).
  ✗ Never captured: prompts or completions content, API keys, or
    anything from a chat/generation endpoint. No request that creates,
    changes, or deletes anything will run.

Window: last 30 days. You'll need an OpenRouter PROVISIONING (management)
key — a plain inference key cannot read account usage. Create one at
openrouter.ai/settings/provisioning-keys. (The key is written to a
chmod-600 file inside the gitignored .migration/ directory, never echoed,
and deleted when capture completes.)

[A] Proceed with OpenRouter usage discovery
[B] Skip — use the code scan / exported usage files only
```

- **[A]** → continue to Step 1.
- **[B]** → run `rm -f "$MIGRATION_DIR/.openrouter-key-env"` (a key file an earlier attempt left), then exit cleanly with no output (record the decline for the orchestrator).

## Step 1: Key Intake and Preflight

1. **Runtime available:** `python3 --version`. The capture script needs
   `python3`; there is no other runtime path. If it is missing → tell the user,
   run `rm -f "$MIGRATION_DIR/.openrouter-key-env"`, and exit cleanly.
2. **Explain the key requirement** (before asking for anything):
   "OpenRouter usage discovery needs a **provisioning key** (also called a
   management key) — a regular inference key (`sk-or-v1-...`) cannot read account
   usage or credits. Create one at openrouter.ai/settings/provisioning-keys.
   It is read-only for this flow — I only call those GET usage/credits
   endpoints and one read-only POST to `/analytics/query`."
3. **Check the environment first** (presence only, never the value):

   ```bash
   [ -n "$(printenv OPENROUTER_PROVISIONING_KEY)" ] && echo ENV_KEY_PRESENT || echo ENV_KEY_ABSENT
   ```

4. **Key intake.** Ask: "How would you like to provide the provisioning key?"
   (offer `[A]` only on `ENV_KEY_PRESENT`):
   - **[A] Use the `OPENROUTER_PROVISIONING_KEY` already in my environment** →
     materialize env var to file in one command — the value never appears in the
     transcript:

     ```bash
     printf 'OPENROUTER_PROVISIONING_KEY=%s\n' "$(printenv OPENROUTER_PROVISIONING_KEY)" > "$MIGRATION_DIR/.openrouter-key-env" && chmod 600 "$MIGRATION_DIR/.openrouter-key-env"
     ```

   - **[B] I'll write it to a file myself** → give the user this command to run in
     THEIR OWN terminal (not through the agent) — `read -rs` collects the key
     without echoing it:

     ```bash
     read -rs k && printf 'OPENROUTER_PROVISIONING_KEY=%s\n' "$k" > "<MIGRATION_DIR>/.openrouter-key-env" && chmod 600 "<MIGRATION_DIR>/.openrouter-key-env" && unset k
     ```

     Substitute the literal run-directory path when presenting it (the path is not
     a secret). Continue when the user says it's done.
   - **[C] Skip OpenRouter usage discovery** → run `rm -f "$MIGRATION_DIR/.openrouter-key-env"`, then exit cleanly with no output.
5. **Format check** (the script prints only `KEY_FORMAT_OK` or
   `KEY_FORMAT_BAD`, never the key):

   ```bash
   python3 <AZURE_BASE>/references/vendored/usage/openrouter_capture.py check-key --key-file "$MIGRATION_DIR/.openrouter-key-env"
   ```

   On `KEY_FORMAT_BAD`: tell the user the file does not hold one
   `OPENROUTER_PROVISIONING_KEY=...` line and re-run intake (do not echo file
   contents). An inference key passes this check and is rejected by the probe.

**IMPORTANT:** Do NOT rely on the environment variable during capture — env vars
do not persist across Bash tool calls. The capture script reads the file path
above.

## Step 1.5: Probe and Workspace Scoping

```bash
python3 <AZURE_BASE>/references/vendored/usage/openrouter_capture.py probe --key-file "$MIGRATION_DIR/.openrouter-key-env"
```

The probe calls `GET /credits` and `GET /workspaces` (paginated). It prints one
`{"total_credits", "total_usage"}` line (lifetime, account-wide) and one
`{"workspace_id", "name", "slug"}` line per workspace, and writes nothing to disk.

1. **On `KEY_REJECTED`** (exit 2, a 401 or 403) the script has deleted the key
   file. Tell the user: "The key was rejected. Confirm it is a **provisioning /
   management** key (openrouter.ai/settings/provisioning-keys), not a plain
   inference key — inference keys return 403 and cannot read account usage."
   Offer to re-run Step 1 intake or skip.
2. **0 or 1 workspace on the account:** do not ask — there is nothing to scope.
   Leave `$WORKSPACE_ID` unset.
3. **More than one workspace:** show the list and ask —

   ```
   This OpenRouter account has multiple workspaces:
     [name / slug / id for each]

   Scope this capture to one workspace, or capture all?
   [A] All workspaces (default — matches today's unscoped behavior)
   [B] Pick one workspace
   ```

   Never silently default to a single workspace, and never silently default to
   "all" without showing the list — the choice must be stated, not assumed.
4. **On `[B]`:** record the chosen workspace's `id` as `$WORKSPACE_ID` and its
   `name` for the profile metadata. OpenRouter filters by one workspace at a
   time. The capture manifest records the pick as `workspace_scope`.
5. **On `[A]`, or with 0 or 1 workspace:** leave `$WORKSPACE_ID` unset — capture
   proceeds unscoped, across all workspaces.

## Step 2: Capture

**2a. The capture script.** Only `<AZURE_BASE>/references/vendored/usage/openrouter_capture.py`
touches the key and calls the API. Run it exactly as shown below; never write
or run another capture script.

**2b. Capture.** Add `--workspace-id "$WORKSPACE_ID" --workspace-name "<name>"`
only when the user picked one in Step 1.5:

```bash
python3 <AZURE_BASE>/references/vendored/usage/openrouter_capture.py capture --key-file "$MIGRATION_DIR/.openrouter-key-env" --out-dir "$MIGRATION_DIR/openrouter-capture"
```

The script deletes capture files and the manifest from any earlier attempt,
calls each row of the Capture Endpoint Table in order, retries a `429` once
after 30 seconds, writes one file per row and
`$MIGRATION_DIR/openrouter-capture/manifest.json`, deletes the key file, and
prints `<file> ok|failed|skipped <rows>`. The manifest records
`window_start_utc`/`window_end_utc` (the last 30 completed UTC days),
`workspace_scope` (`null`, or `{ "workspace_id", "workspace_name" }` for
`$WORKSPACE_ID`), `result` (`complete`, `key_invalid_mid_run`, or
`all_usage_failed`), and one `captures[]` entry per row.

**2c. Capture Endpoint Table.** Rows 1–4 are `GET` against
`https://openrouter.ai/api/v1`. Rows 5–7 are `POST` to that same base,
read-only (an aggregate query; no body field creates, mutates, or deletes
anything).

| # | Endpoint                  | Query or body                                                                                                                                                                                                 | File                    |
| - | ------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------- |
| 1 | `GET /credits`            | none; lifetime `total_credits` and `total_usage`, account-wide                                                                                                                                                | `credits.json`          |
| 2 | `GET /activity`           | `workspace_id` when `$WORKSPACE_ID` is set (this FILTERS the response to that workspace's rows); daily rows per model with `requests`, `prompt_tokens`, `completion_tokens`, `reasoning_tokens`, `cached_tokens`, `usage`, and `byok_usage_inference` | `activity.json` |
| 3 | `GET /key`                | none; only the calling key's `limit`, `limit_remaining`, `limit_reset`, `include_byok_in_limit`, and `is_free_tier` are kept, for context (`skipped` on any error)                                            | `key.json`              |
| 4 | `GET /analytics/meta`     | none; the metrics the analytics query offers                                                                                                                                                                  | `analytics-meta.json`   |
| 5 | `POST /analytics/query`   | metrics `byok_usage`, `openrouter_usage`, for `cost_provenance` classification                                                                                                                                | `analytics.json`        |
| 6 | `POST /analytics/query`   | metrics `tokens_prompt`, `tokens_completion`, `reasoning_tokens`, `cached_tokens`, `byok_fees`, `byok_request_count`, `request_count`, `p95_latency`, `p95_throughput`, `usage_web`, `guardrail_invoked_count` | `analytics-volume.json` |
| 7 | `POST /analytics/query`   | metrics `tokens_prompt`, `tokens_completion`, `request_count`; granularity `hour`, for the peak                                                                                                               | `analytics-hourly.json` |

Rows 5 to 7 request only the metrics row 4 lists; a row with none of them, or
with no model in `/activity`, is `skipped`. Each row sends one query per
`model_permaslug` in `/activity`, filtered by that permaslug, because a reply
grouped by model labels models by display name, which cannot be joined back to
`/activity`; each file stores the replies keyed by permaslug. At most 50 models
are queried, and the manifest names the rest. Every query uses the same window
as `/activity` (`time_range` from 30 days before the last UTC midnight to that
midnight) and, when `$WORKSPACE_ID` is set, a `workspace` filter with its ID.
A truncated reply is retried once with `limit` 5000; if it is still truncated,
that model's reply is left out and named. `/credits` has no workspace filter:
its figures are always account-wide.

Exit codes: `0` done; `3` `KEY_INVALID_MID_RUN` (a 401 or 403 on row 1 or 2:
the key stopped working); `4` `ALL_USAGE_FAILED` (`/activity` failed: there is
no per-model signal to build a profile from). A failed or skipped row 3 to 7
never stops the capture; a failed `analytics.json` only makes
`cost_provenance` unknown. The script deleted the key file on every exit.

## Step 3: Summarize into the Usage Profile

```bash
python3 <AZURE_BASE>/references/vendored/usage/openrouter_capture.py summarize --capture-dir "$MIGRATION_DIR/openrouter-capture" --out "$MIGRATION_DIR/openrouter-usage-profile.json"
```

The script reads only files the manifest records as `ok`, refuses with
`CAPTURE_NOT_COMPLETE` (exit 7) unless `result` is `complete`, writes
`$MIGRATION_DIR/openrouter-usage-profile.json`, and prints its `summary`. Do not
Read the raw capture files into context. Workspace scope was already applied
at capture time.

- `usage_by_model[]` has one row per short OpenRouter model id (for example
  `openai/gpt-4.1`; the `model_permaslug` is a join key only), summed over the
  window: `requests`, `prompt_tokens`, `completion_tokens`,
  `reasoning_tokens`, `cached_tokens` (part of `prompt_tokens`, not added to
  it), `monthly_cost_usd` (OpenRouter credits spent, from `usage`), and
  `byok_inference_cost_usd` (inference billed by the user's own provider key).
  `provider_name` is the serving provider when every row agrees, else `null`.
  Rows are sorted by `prompt_tokens + completion_tokens`, descending, and only
  rows with usage are kept.
- `cost_provenance` per model comes from `analytics.json`, read per permaslug
  and rolled up to the model id, with a $0.005 threshold: BYOK cost only is
  `byok_passthrough`; both is `mixed`; credits only is `no_byok`; neither is
  `unknown`. Across permaslugs of one model: any `mixed`, or both
  `byok_passthrough` and `no_byok`, is `mixed`; a classified permaslug next to
  an `unknown` one is `uncertain`, with a warning. When `analytics.json` is not
  `ok`, every model is `unknown`. `metadata.cost_provenance` is the single value
  when all models agree (except `uncertain`), else `mixed`; `unknown` when
  nothing is classified. The enum is `"byok_passthrough" | "mixed" | "no_byok" |
  "uncertain" | "unknown"`; `no_byok` is a positive-signal classification
  distinct from `unknown`.
- From `analytics-volume.json`, summed across permaslugs: `byok_fees_usd`,
  `byok_request_count`, `analytics_request_count` (`requests` stays from
  `/activity`), `web_search_cost_usd`, and `guardrail_invoked_count`;
  `p95_latency_ms` and `p95_throughput_tokens_per_sec` are the slowest
  permaslug's. A metric that was not offered or not reported is `null`, never
  `0`, with a warning. Never split a mixed model's tokens or dollars by its
  request share.
- `peak` is the busiest UTC day from `/activity`, and from
  `analytics-hourly.json` the busiest hour divided by 60 for tokens and
  requests (`peak_source: "hour"`); without a usable hourly reply the
  per-minute fields are `null` and `peak_source` is `"day"`.
- `summary.monthly_cost_usd` is the credits total for the window, never scaled
  up from fewer days; `summary` also has `byok_inference_cost_usd`, `currency`,
  `models_seen`, `total_requests`, and `total_tokens`. `metadata.active_days`,
  `partial_window`, and `cost_status` (`partial_window` or `complete`) describe
  the window. `metadata.credits_lifetime` is account-wide even when a
  workspace was picked, and `metadata.workspace_scope` records the pick.
- `metadata.capture_warnings` names every failed, skipped, or truncated file,
  every `uncertain` model, BYOK inference spend not in `monthly_cost_usd`, and
  an empty `/activity` on an account whose lifetime usage is above zero (spend
  exists outside the window — "$0 last 30 days" is not "$0 ever"). A warning
  for `analytics-hourly.json` makes only the peak uncertain.

## Step 4: Merge into the AI Workload Profile (if it exists), Then Clean Up

If `$MIGRATION_DIR/ai-workload-profile.json` exists (from app-code or live `az`
discovery), update it — the API data is authoritative for OpenRouter spend and
volume:

1. `metadata.sources_analyzed.openrouter_usage_api` = `true`.
2. `current_costs` — provider-aware merge, the same rule as the OpenAI usage path:
   - **No existing `current_costs`** → set
     `{ "monthly_ai_spend": <summary.monthly_cost_usd>, "services_detected":
     ["OpenRouter"], "source": "openrouter_usage_api" }`.
   - **Existing costs for a DIFFERENT provider** (e.g. an Azure Cost Management
     export captured Azure OpenAI spend, or the direct-OpenAI usage path
     captured OpenAI spend) → SUM the providers: `source: "mixed"`, and
     record the per-provider split in `breakdown[]` (`{ "provider":
     "openrouter", "monthly_spend": X, "source": "openrouter_usage_api" }`,
     plus the other provider's entry). OpenRouter is a router — its spend
     already includes the upstream providers it fronts, so do NOT also add a
     separate "openai via openrouter" line; that would double-count.
   - **Existing costs from the SAME source window** → the API wins
     (`source: "openrouter_usage_api"`); move the displaced figure into
     `current_costs.conflicting_sources[]` — never silently resolved.
3. Append to `detection_signals[]`:
   `{ "method": "openrouter_usage_api", "pattern": "billed usage for <model>",
   "confidence": 0.99, "evidence": "<N> requests, <X> tokens in last 30d" }` for
   each of the top 5 models by usage. (`openrouter_usage_api` is a live-usage
   detection method, parallel to `openai_usage_api`.)
4. **These are two INDEPENDENT checks over every `usage_by_model` entry — run
   both, even for a model that already satisfies one of them (e.g. from an
   earlier run against a saved/retained `ai-workload-profile.json`).** Checking
   workload presence only when the model was ALSO just added to `models[]`
   misses the case where a prior run (or a resumed one reusing an existing
   profile) already inserted the model row without its workload row, or where
   a resume merges a retained profile that already has the model from a
   DIFFERENT capture pass.

   a. **Model row:** for any `usage_by_model` model absent from `models[]`,
      append `{ "model_id": "<model>", "service": "openrouter_api",
      "detected_via": ["usage_api"], "evidence": [{ "source": "usage_api",
      "pattern": "billed usage in last 30 days" }], "capabilities_used":
      ["text_generation"], "usage_context": "Observed in OpenRouter usage data —
      call sites not yet located in code" }`. Code-derived entries always win on
      conflict; usage-only entries tell Clarify what the code scan missed (a
      model routed at runtime but not literal in the source).
   b. **Workload row:** for any `usage_by_model` model with NO `workloads[]`
      entry whose `model_id` matches it AND `sdk_method: "usage_api"` — checked
      by model identity alone, regardless of whether step (a) just inserted its
      `models[]` row this pass or the row was already present from before —
      append `{workload_id: "wl_" + sha256(model_id + "|usage_api|plain")[:6],
      model_id: "<model>", sdk_method: "usage_api", capability:
      "text_generation", capability_confidence: "low", structured_output: false,
      call_sites: [{"file": "<usage_api>", "line": 0}]}` (per
      `schema-discover-ai.md` § workloads[] "Usage-only workloads"). Without
      this, the model can exist in `models[]` with no corresponding
      `workloads[]` entry — Clarify's multi-workload confirmation table and
      Design's per-workload iteration both read `workloads[]`, not `models[]`,
      so a usage-only model present only in `models[]` is never surfaced for
      confirmation and never gets a `design_block`. Before appending, confirm no
      existing `workloads[]` entry already has this exact `workload_id` (the
      sha256 is deterministic per model, so a second merge of the same model
      naturally collides on it instead of duplicating).
   c. **Mantle signal (`web_search`):** for any `usage_by_model` model string
      carrying the `:online` suffix (OpenRouter's web-search plugin shorthand),
      append `{ "selector": "web_search", "file": "<usage_api>", "line": 0,
      "construct": "openrouter-usage-profile.json model: <string>" }` to
      `mantle_signals` of that model's workload row (create the array if
      absent, skip an identical entry). OpenRouter's `workspace_id` scoping
      (Step 1.5) is OpenRouter's own account concept and is NOT a `workspaces`
      signal. Clarify confirms the signal (`schema-discover-ai.md` § workloads[]).

   Recompute `summary.total_models_detected` to include any (a) addition (it
   counts `models[]` length, not just code-derived models).
5. If `summary.ai_source` does not already reflect the OpenRouter-fronted
   providers, leave it as the code scan set it — OpenRouter is a transport, and
   `ai_source` is about the source SDK/provider family, which the code scan owns.

If `ai-workload-profile.json` does NOT exist, Clarify and Estimate read
`openrouter-usage-profile.json` directly for spend and volumes — but it is a
**supplement, not an anchor**: the run still needs at least one primary artifact
(resource inventory, AI workload profile, or live-capture manifest) to pass the
Discover handoff gate.

**Clean up (default, not optional):** the capture script already deleted
`$MIGRATION_DIR/.openrouter-key-env`; run `rm -f "$MIGRATION_DIR/.openrouter-key-env"` anyway. Tell
the user it was deleted and that they can also revoke the provisioning key at
openrouter.ai/settings/provisioning-keys if it was created just for this run.

Report: "OpenRouter usage discovery: $X/month across N models (window: 30
days[, partial: only M active days])[, scoped to workspace '<name>']." When
`$WORKSPACE_ID` was set, append the workspace-scope clause above AND ", lifetime
credits figures remain account-wide" — so the workspace-scoped monthly figure
and the account-wide lifetime credits are never conflated in the one message.
If `metadata.capture_warnings` is non-empty (including the stale-lifetime-usage
case above), append it plainly —
e.g. "Note: no billed usage in the last 30 days, but your account shows
$<total_usage> in lifetime usage — that spend falls outside this window and
isn't reflected in the figure above." Do NOT let a `$0/month` report stand
unqualified when a capture warning says otherwise; the warning is what
distinguishes "confirmed no recent spend" from "confirmed no recent spend, but
real spend exists we can't attribute to a model."

The parent `discover.md` owns the phase status update — do not touch
`.phase-status.json` here.

---

## Error Handling

| Error | Behavior |
|---|---|
| `python3` missing, or user skips or declines at any step | Run `rm -f "$MIGRATION_DIR/.openrouter-key-env"`, then exit cleanly with no output |
| `KEY_FORMAT_BAD` | Re-run intake once (do not echo file contents), or skip. On `probe` or `capture` the script already deleted the key file |
| `KEY_REJECTED` on probe (exit 2) | Likely an inference key, not a provisioning key. The key file is gone — offer re-intake or skip |
| `KEY_INVALID_MID_RUN` (exit 3) | The key stopped working on `/credits` or `/activity`; the script deleted it. Tell the user; offer Step 1 re-intake then Step 2, or skip |
| `ALL_USAGE_FAILED` (exit 4) | `/activity` could not be read: exit with no usage profile, and tell the user OpenRouter usage discovery produced no profile this run |
| The script stops on a network error, a timeout, or any other HTTP error | The script deleted the key file; offer re-intake once, or skip |
| A row 3 to 7 `failed` or `skipped` | Continue; Step 3 lists it in `capture_warnings` |
| `analytics.json` `failed` or `skipped` | Continue; every model's `cost_provenance` is `unknown` |
| Resumed run, manifest `result` is `complete` | Route per `discover.md` § Re-entry by capture manifest: re-offer Step 0 when the usage profile exists; start at Step 3 when it does not |
| Resumed run, `result` is `key_invalid_mid_run` or `all_usage_failed` | Consent was given: start at Step 1 intake, then Step 1.5 and Step 2. The next capture replaces these files |
| Resumed run, manifest has no `result` key (written before this skill used the capture script) | First run `rm -f "$MIGRATION_DIR/.openrouter-key-env"` (the earlier version could keep the key for a retry). Then go to Step 0 (the earlier consent did not name every request this script sends), never straight to Step 1 intake. If `openrouter-usage-profile.json` exists, do not keep it silently: re-offer Step 0 for this attempt and, on decline, delete or rename the manifest and the profile, per `discover.md` § Re-entry by capture manifest |

## Scope Boundary

**This fragment covers OpenRouter usage capture ONLY.**

FORBIDDEN — Do NOT include ANY of:

- AWS service names, recommendations, or Bedrock equivalents
- Migration strategies, phases, timelines, cost estimates, or effort estimates
- Any chat/completion/`/generation` call, any HTTP method other than `GET`
  EXCEPT the one read-only `POST /analytics/query` aggregate query, any API
  call not made by the capture script, or any key printing
- Prompt or completion CONTENT anywhere

**Your ONLY job: capture aggregate OpenRouter usage. Nothing else.**
