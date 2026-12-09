# llm-to-bedrock: existing usage profile (Step 1.5)

`SKILL.md` loads this file for a full migration, before Phase A when a prior `bma-*` run holds a
usage profile, and after A2 when Phase A's Discover captured a fresh one ("Standalone
invocation" below). Access-only mode never loads it. `<SKILL_BASE>`, `$SCRIPTS`, `$HELPERS`, `$BMA_BASE` and `$REPO` are the ones `SKILL.md` defines.
Phase A, A2 and A3 are in `references/assess.md`.

## Step 1.5 — Check for an existing usage profile

Before Phase A begins, check whether a prior bedrock-migration-assessment run already
captured real OpenAI/OpenRouter/Anthropic usage-API spend for this repo. If so, reuse it as
the cost baseline instead of later falling back to golden-dataset extrapolation. This step
runs strictly before Phase A, because A1 decides which assessment run to start or resume
and the baseline figures must already be in hand when it does.

1. **Glob** every `.migration/bma-*/<provider>-usage-profile.json` under `$REPO`. Only a
   bedrock-migration-assessment run has a `bma-` directory name (its `discover.md` Step 4
   names the run `bma-MMDD-HHMM`):

   ```bash
   for p in anthropic openai openrouter; do
     find "$REPO/.migration" -mindepth 2 -maxdepth 2 -path "*/.migration/bma-*/${p}-usage-profile.json" \
       -not -path "*/.bedrock-*/*" 2>/dev/null
   done
   ```

   `-mindepth 2 -maxdepth 2` matches exactly `.migration/<run-dir>/<provider>-usage-profile.json`.
   `-not -path "*/.bedrock-*/*"` excludes llm-to-bedrock's own `$BEDROCK_RUN_DIR`
   (`.migration/.bedrock-bma-<MMDD-HHMM>/`): that directory is this skill's OWN output, never
   an assessment run.
2. **Zero matches across all three** → no change to current behavior; proceed to Phase A
   exactly as today.
3. **Check each candidate run with readiness, then pick one (deterministic tiebreak,
   source-run status surfaced).** Never read a candidate's `.phase-status.json` yourself.
   For each distinct run directory with at least one match, run bedrock-migration-assessment's
   readiness script (the absolute `$BMA_BASE` path makes it work from any directory):

   ```bash
   python3 "$BMA_BASE/scripts/readiness.py" "<candidate run dir>" --through design
   ```

   Exit 0 (`ready: true`) means the run is complete through Design. On exit 1, a `reason` of
   `not_this_skill`, `status_not_found`, `status_unreadable` or `status_invalid` means the
   directory is not a usable bedrock-migration-assessment run: drop it. Any other non-ready
   `reason` (for example `phase_incomplete`) keeps it as a candidate: its usage profiles are
   still real captured data, but surface the `reason` and `detail` as its status, since it
   tells the user the session was likely abandoned or declined partway. Any other exit code,
   or output that is not one JSON object, is an error: stop and show the user the output.

   The **primary** sort key is the greatest `metadata.captured_at` (a full ISO-8601 UTC
   timestamp, which DOES carry the year) across the candidate's usage profiles. All three
   bedrock-migration-assessment usage readers (`$BMA_BASE/scripts/openai-usage.py`,
   `$BMA_BASE/scripts/anthropic-usage.py`, `$BMA_BASE/scripts/openrouter-usage.py`) write it. **Do not treat the
   directory's own `bma-<MMDD-HHMM>` name as chronological on its own:** a plain
   lexicographic comparison of `<MMDD-HHMM>` is only chronological WITHIN a single calendar
   year. `bma-1231-1200` (Dec 31) sorts after `bma-0102-1200` (Jan 2) of the FOLLOWING,
   objectively later year, so using the name alone can pick a stale run. Fall back to the
   `<MMDD-HHMM>` directory name ONLY when a candidate's `captured_at` is missing or
   unparseable, and when you do, say so explicitly: that fallback is a same-year assumption,
   not a general chronological guarantee, and must never be presented to the user as
   equivalent to a real timestamp comparison. **State both pieces to the user explicitly
   before adopting the figures:** *"Found an existing [provider] usage profile from your
   `bma-<MMDD-HHMM>` run (status: `<ready through design | readiness reason>`), using that
   one."* **Genuine tie or ambiguity** (two or more candidates all lack a usable
   `captured_at`, so only the same-year-limited `<MMDD-HHMM>` fallback is available for them,
   or their timestamps are otherwise ambiguous): do NOT silently guess. Surface every
   ambiguous candidate to the user (directory name and status for each) and ask which one to
   use, reusing the "state both pieces to the user explicitly" pattern above rather than
   picking one automatically.
4. For the winning run directory, read **every** usage-profile file present in it (a run can
   have several providers' profiles at once).
5. For each profile: check `metadata.capture_warnings` first. A warning that names
   `usage-completions-hourly.json`, `usage-completions-minute.json`,
   `usage-messages-hourly.json`, `usage-messages-minute.json`, or
   `analytics-hourly.json` means the peak is uncertain. Keep that profile's daily
   volume and cost. Any other non-empty warning means some endpoint failed and
   that category's volume is UNKNOWN, not zero; propagate the caveat forward.
6. Compute `summary.monthly_cost_usd` SUMMED across every profile in the winning run (never
   max/pick-one; bedrock-migration-assessment's Estimate Step 0 likewise sums measured spend
   across every usage profile into `source_measured_monthly`), combining `usage_by_model[]`
   with the same normalization rules (OpenRouter `prompt_tokens`/`completion_tokens` →
   `input_tokens`/`output_tokens`; Anthropic `cache_read_tokens` stay in the volume
   sum. `cache_creation_tokens` is NOT folded into `input_tokens`. When the row has
   `cache_creation_5m_tokens` and `cache_creation_1h_tokens`, copy both onto the
   baseline row as `cache_write_5m` and `cache_write_1h`. They are the split of
   `cache_creation_tokens`; do not add them on top of that sum. When only the
   aggregate `cache_creation_tokens` is present (an older profile), copy it as
   `cache_write_unsplit` and do not price it at the ordinary input rate. OpenAI
   `input_tokens` already includes `input_cache_write_tokens`. When that field is
   present, subtract it from the baseline row's `input_tokens` and copy it to
   `cache_write_unsplit`. Do not leave those tokens in `input_tokens`, and do not
   add them on top. The usage response does not name a 5-minute or 1-hour write
   duration, so this stays the unpriced component rather than an ordinary-input
   price. `input_cached_tokens` stay inside `input_tokens`. See Step 3 of
   `skills/bedrock-migration-assessment/references/phases/discover/discover-anthropic-api.md`
   for the Anthropic row fields: `input_tokens` is uncached input, and
   `cache_creation_tokens` is the sum of `cache_creation_5m_tokens` and
   `cache_creation_1h_tokens`). Apply the
   `metadata.partial_window` exception: a
   partial-window profile's figures are a reference figure labeled with `active_days`, never
   blended into the monthly baseline (schema consequence specified below). **Second, parallel
   exception — `metadata.cost_status` (written by every bedrock-migration-assessment usage
   profile; only the Anthropic usage profile and bedrock-migration-assessment's OpenAI usage
   profile can be `"cost_unavailable"`, since the OpenRouter profile writes only
   `"partial_window"` or `"complete"`):** a profile whose `cost_status` is `"cost_unavailable"` has `null` for
   `summary.monthly_cost_usd` — EXCLUDE it from this dollar SUM entirely (never add `null`,
   never substitute `0`), but STILL include its `usage_by_model[]` token totals in
   `usage_by_model[]` below — usage succeeded for that profile, only its cost side failed. This
   mirrors the `partial_window` exception's shape (one disqualifies dollars only, the other
   disqualifies dollars only) but is a distinct, independent condition — a profile can be
   `partial_window: false` and still `cost_status: "cost_unavailable"`. **Third exception —
   OpenRouter BYOK/overlap de-duplication:** when BOTH an `openrouter-usage-profile.json` and
   a direct provider profile (`anthropic-usage-profile.json` or `openai-usage-profile.json`)
   exist in the winning run directory, resolve the overlap. Match models across the two
   profiles the same way regardless of which branch below applies — OpenRouter's
   `usage_by_model[].model` uses a `provider/model-name` form (e.g. `"openai/gpt-4.1"`); a
   model is "the same" as the direct profile's bare model name (e.g. `"claude-sonnet-5"`) if
   the direct name equals the OpenRouter model name's substring after its last `/`.

   **Gate on field presence, not on the profile-level value, for backward compatibility:**
   if the OpenRouter profile has NO `usage_by_model[].cost_provenance` field at all (an OLD
   profile written before per-model detection existed), fall straight into the pre-existing
   blanket-unknown behavior described below — do not require the per-model field to be
   present, since old `.migration/` run directories on disk will not have it. If the field
   IS present (a new-format profile), use the **per-model branch** instead:

   - For each OpenRouter `usage_by_model[]` row whose model name-matches a model on the direct
     profile:
     - row's `cost_provenance` is `"byok_passthrough"` → EXCLUDE this row's dollar AND token
       figures from this SUM entirely (not dollars alone — the direct profile already counts
       that traffic's tokens, so including OpenRouter's figures too would double-count both;
       the same underlying provider spend would otherwise be counted twice — once via the
       direct provider's own usage API, once via OpenRouter routing the same traffic). Prefer
       the direct provider's own figure for this model as ground truth. **Exception —
       OpenRouter's own router/credit fee is a REAL, distinct charge, not a duplicate:** a
       pure-BYOK row's `monthly_cost_usd` is OpenRouter's own `/activity.usage` field (per
       https://openrouter.ai/docs/api/api-reference/analytics/get-user-activity.md,
       `usage` = "Total cost in USD (OpenRouter credits spent)"), which is SEPARATE from the
       external provider's own inference bill (`/activity.byok_usage_inference` — "BYOK
       inference cost in USD (external credits spent)") that the direct profile already
       counts. Excluding the row's TOKEN figures is always correct (the direct profile already
       counts those tokens). But if this row's `monthly_cost_usd` (i.e. its summed `usage`) is
       nonzero, that dollar amount is OpenRouter's router fee, NOT the duplicated inference
       cost — dropping it silently would undercount by exactly that fee. When excluding a
       `byok_passthrough` row with a nonzero `monthly_cost_usd`, append a
       `capture_warnings` entry (reusing the exact mechanism round 4's `"mixed"`-row
       disclosure already established): `"<model> classified byok_passthrough — its $<amount>
       OpenRouter router/credit fee was excluded from this baseline along with its (correctly
       excluded, already-duplicated) token figures; this fee is a real charge NOT reflected in
       the figure above."` When `monthly_cost_usd` is zero (or negligible, same $0.005
       threshold `discover-openrouter-api.md`'s classification already uses), no disclosure is
       needed — there is no fee to lose, matching today's behavior exactly. When the row
       has `byok_fees_usd` greater than the same $0.005 threshold, ADD `byok_fees_usd` to
       the dollar sum and do not emit the exclusion warning for that amount: tokens stay
       excluded (they are already on the direct profile) and `byok_fees_usd` is the router
       fee alone, which `monthly_cost_usd` is not. When `byok_fees_usd` is absent — a
       profile written before that field — Do NOT add this fee back INTO the baseline sum.
       That older `monthly_cost_usd` is one combined figure, so disclosure is the accurate
       fix and adding it would double-count inference.
     - row's `cost_provenance` is `"mixed"` → EXCLUDE this row's dollar AND token figures from
       this SUM entirely, for the same double-counting reason as `byok_passthrough` above.
       **UNLIKE `byok_passthrough`, do NOT silently drop the independent portion:** a `"mixed"`
       row has BOTH BYOK-passthrough traffic (already counted via the direct profile) AND
       genuinely independent, OpenRouter-credit-funded traffic that this exclusion also removes
       with no other home — that independent portion is real spend missing from the baseline,
       not spend double-counted elsewhere. Carry an explicit undercount disclosure for every
       excluded `"mixed"` row into both the computed baseline's warnings (append to
       `capture_warnings` — see below) and the user-facing summary: `"<model> classified mixed
       (BYOK + independent OpenRouter usage) — excluded entirely to avoid double-counting the
       BYOK portion, but this also drops its independent OpenRouter-funded usage from the
       baseline, which is NOT reflected in the figure above."`        Do NOT attempt to estimate or
       back out the independent portion's dollar/token split from the enum alone — the enum has
       no signal for how much of the row's usage is which; only disclose that it is missing.
       If `byok_request_count` and `analytics_request_count` are both present, you may state
       the request share in that same disclosure. Do not apply that ratio to tokens or to
       inference dollars. Do
       NOT make any unsupported "complete cost" or "savings" claim when this warning fires —
       match the honest-disclosure pattern already used for `cost_unavailable`/
       `partial_window` above.
     - row's `cost_provenance` is `"no_byok"` → do **NOT** exclude; this is a confirmed
       non-overlapping-provider case, so OpenRouter's own figures for this model are the
       correct spend to sum (more precise than the blanket-unknown fallback below).
     - row's `cost_provenance` is `"unknown"` → fall back to the conservative "match by name,
       exclude everything that matches" behavior for this row only (same as the old-profile
       path below), and keep the same caveat sentence, but scope it to just the rows that
       actually used the fallback this run (not every overlapping model, since some may have
       resolved via `no_byok`/`byok_passthrough`/`mixed`).
     - row's `cost_provenance` is `"uncertain"` → apply the SAME conservative handling as
       `"unknown"` immediately above: EXCLUDE this row's dollar AND token figures from this
       SUM entirely (match-by-name exclusion), using the identical caveat sentence scoped to
       rows that used this fallback this run. Do NOT reuse `"mixed"`'s undercount-disclosure
       branch — `"uncertain"` means at least one contributing permaslug had NO Analytics
       signal (partial verification), not a confirmed independent OpenRouter-funded portion
       like `"mixed"` has; there is nothing concrete to disclose beyond what
       `discover-openrouter-api.md`'s own `capture_warnings` entry for this model already
       states at capture time. Reusing `"unknown"`'s policy here, rather than inventing a
       distinct `"uncertain"` rule, keeps the SAME double-counting protection for a value that
       is strictly less certain than `"unknown"`'s already-conservative default.
   - Keep every OpenRouter-only model (no match on the direct profile) in the sum as before.
   - The profile-level `metadata.cost_provenance` field is NOT read to decide whether this
     per-model branch runs — only the presence of the per-model field decides that (see gate
     above).

   **Old-profile fallback (no per-model field present):** there is no reliable signal to
   resolve the overlap automatically — match models across the two profiles (same name-match
   rule above). For every OpenRouter `usage_by_model[]` row whose model matches a model present
   on the direct profile, EXCLUDE that row's dollar AND token figures from this SUM entirely.
   Keep every OpenRouter-only model (no match on the direct profile) in the sum as before. Flag
   the exclusion in the summary presented to the user as "OpenRouter and \<provider\> usage
   profiles both present; N overlapping model(s) excluded from OpenRouter's totals to avoid
   double-counting BYOK traffic — provenance is unknown, so this exclusion assumes full overlap
   for those models, which may undercount if OpenRouter is only partially BYOK-routing them."
7. **Hold these computed figures — do not write them yet.** `$BEDROCK_RUN_DIR` does not exist
   at this point in the document (it is only established in "### A3 — Locate Assess output,
   then establish this skill's own run state" in `references/assess.md`, after Phase A runs); writing to it here
   would write to a directory variable that is not yet assigned. Carry the computed
   `source_run_dir`, `source_profiles`,
   `captured_at`, `capture_warnings`, `windows`, `summary`, and `usage_by_model[]` values
   forward (the shape is specified in "New artifact" below) and present the short summary now:
   *"Found existing usage data: $X/month across N models (source: [provider list], captured
   `<date>`). I'll use this as your current-cost baseline instead of estimating from sampled
   golden-dataset traffic."* The actual file write happens in A3, immediately after
   `$BEDROCK_RUN_DIR` is set — see the cross-reference there.
8. **This step never prompts for consent** — it only reads a file a prior, already-consented
   run already wrote. No new attack surface; no new consent gate needed.
9. **Idempotency:** this step is safe to re-run on every invocation of this skill, including
   a session that A1 step 2 resumes. It performs read-only file operations only — the actual write
   of `usage-baseline.json` happens later, in A3 (see step 7 above), and that write is itself
   idempotent — overwriting `usage-baseline.json` on a rerun with the same inputs produces the
   same output, and a rerun with DIFFERENT inputs (e.g. a newer profile appeared since the
   last run) correctly re-resolves and overwrites. Re-running this step on a resume where it
   already ran is therefore harmless; it is not gated behind any "already ran" check.

### New artifact: `$BEDROCK_RUN_DIR/usage-baseline.json`

Written to `$BEDROCK_RUN_DIR` (`$REPO/.migration/.bedrock-<id>/`) in "### A3 — Locate Assess
output, then establish this skill's own run state" in `references/assess.md`, immediately after
`$BEDROCK_RUN_DIR` is set — **not** at Step 1.5 itself, since `$BEDROCK_RUN_DIR` does not
exist yet when Step 1.5 runs (Step 1.5's steps 1–6 above still run here, before Phase A, so
Phase A1's own fresh-Discover fallback decision can short-circuit correctly; only the file
WRITE is deferred). This gives Phase C's report-generator a stable, already-resolved place
to read from without re-globbing `.migration/*/` itself (that glob belongs only to this
step).

**Schema (per-provider window-status map, so a mixed partial/full combination is
representable):**

```json
{
  "source_run_dir": ".migration/bma-0315-1030",
  "source_profiles": ["anthropic-usage-profile.json", "openai-usage-profile.json"],
  "captured_at": "<ISO 8601, max across source profiles>",
  "capture_warnings": [],
  "windows": {
    "anthropic": { "window_days": 30, "active_days": 12, "partial_window": true, "cost_status": "partial_window" },
    "openai": { "window_days": 30, "active_days": 30, "partial_window": false, "cost_status": "complete" }
  },
  "summary": {
    "monthly_cost_usd": 0.0,
    "monthly_cost_usd_is_blended_estimate": true,
    "currency": "USD",
    "models_seen": 0
  },
  "usage_by_model": [
    {
      "model": "string",
      "provider": "openai|anthropic|openrouter",
      "partial_window": true,
      "input_tokens": 0,
      "output_tokens": 0,
      "cache_write_5m": 0,
      "cache_write_1h": 0,
      "cache_write_unsplit": 0,
      "num_model_requests": 0
    }
  ]
}
```

**Validation rules:**

- `source_profiles` is non-empty (the file is only written when this step found at least one
  profile — absence of the file, not an empty array, signals "no existing profile found").
- `windows` is keyed by every provider contributing to `usage_by_model[]`; a provider absent
  from `windows` must not appear in `usage_by_model[]` either.
- `usage_by_model[].provider` disambiguates source; `usage_by_model[].partial_window` is a
  direct copy of that row's provider's `windows.<provider>.partial_window` — carried per-row
  (not only per-provider) so a consumer reading `usage_by_model[]` alone, without
  cross-referencing `windows`, can still tell which rows are reference-only.
- **`summary.monthly_cost_usd_is_blended_estimate`**: `true` whenever `windows` contains ANY
  provider with `partial_window: true` — when `true`, the consumer (`llm2bedrock-report-generator.md`
  §6) MUST present `monthly_cost_usd` as a labeled reference figure (with the partial
  provider's `active_days` shown), never as an unqualified monthly baseline. When every
  contributing provider is full-window, this flag is `false` and `monthly_cost_usd` is a
  normal blended monthly baseline. This satisfies step 6 above's discipline WITHOUT splitting
  `summary` into two separate top-level figures — the one `monthly_cost_usd` number remains
  the SUM step 6 computes, and the boolean tells the consumer how to present it.
- **`windows.<provider>.cost_status`**: `"complete" | "partial_window" | "cost_unavailable"`,
  copied straight from that provider's source usage-profile `metadata.cost_status`. Every
  bedrock-migration-assessment usage profile writes this field, the OpenRouter one included
  (see Step 3 of each reader under
  `skills/bedrock-migration-assessment/references/phases/discover/`; the OpenRouter profile
  writes only `"partial_window"` or `"complete"`). A profile that lacks the field (an older
  file) defaults to `"complete"` when `partial_window` is `false` and `"partial_window"` when
  it is `true`.
  When ANY `windows.<provider>.cost_status` is `"cost_unavailable"`, that provider's dollars
  were already excluded from `summary.monthly_cost_usd` in step 6 above — a consumer reading
  `windows` to explain a dollar total that is lower than the token volume would suggest finds
  the reason here, per-provider, without re-opening the source profile file.
- **`source_run_dir` path resolution, stated explicitly:** `source_run_dir` is POSIX,
  **relative to `$REPO`** (the same `$REPO` passed in every subagent's context block as the
  `Repository:` line) — never an absolute path, and never relative to `$BEDROCK_RUN_DIR`.
  This keeps the artifact portable across a cloned/moved repo. Both the writer (step 7 above,
  which MUST strip the `$REPO/` prefix from the winning run directory's absolute
  `find`-produced path before writing it here) and the reader
  (`llm2bedrock-report-generator.md` §6) resolve it the same way: join `$REPO` +
  `source_run_dir` to get the absolute path, when either needs to re-open a source profile
  file directly rather than trusting `usage-baseline.json`'s own already-summed figures.

### Standalone invocation with no existing profile

When this step finds zero matches, **rely entirely on Phase A's inline execution of
`$BMA_BASE/references/phases/discover/discover.md`**. Its Step 2c already offers OpenAI,
OpenRouter and Anthropic usage discovery through each usage reader's own consent gate. No new
"offer live discovery" entry point is designed here: re-implementing it in this step would
duplicate the security-contract capture logic and the offer/consent flow, and risk drift
between call sites. Phase A names that file by path and tells the reader to execute it in
full, which is the "reference by path, don't reimplement" mechanism.

One adjustment: when Phase A's inline Discover captures a FRESH profile in a NEW
`$MIGRATION_DIR`, re-run steps 4–7 above against that run's own directory (no cross-run
search needed) after A2's readiness check passes, and hold the resulting figures the same
way (step 7's deferred-write discipline applies here too, since `$BEDROCK_RUN_DIR` does not
exist until A3) so Phase C always reads from one consistent place, whether the profile came
from this step (reuse) or from Phase A's fresh capture.

**Additive, optional — existing flow unaffected:** `usage-baseline.json` absent means no
behavior change — the existing behavior-delta comparison and golden-dataset-sample
extrapolated cost table (`llm2bedrock-report-generator.md` §6.3) run exactly as today.
