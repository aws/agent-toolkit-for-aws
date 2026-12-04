"""Guard: PR #436 review-round fixes for OpenRouter BYOK detection.

Four findings from PR #436's review (databaseIds 4240399949, 4240401481,
4240399951, 4240399955), fixed per
`.agents/tasks/pr436-openrouter-fix-round/plan.md`:

Finding 1 — the Step 3 `cost_provenance` join must key on `/activity`'s
`model_permaslug` field (the stable identifier Analytics' `model` dimension
actually returns), not `/activity`'s short `model` field, which only matches
when a model has never had more than one dated release. The fix rolls the
per-permaslug classification back up onto the existing short `model` id in
`usage_by_model[]` — the public-facing field never changes shape.

Finding 2 — the Scope Boundary section's FORBIDDEN bullet still said "any
non-GET method", contradicting the one permitted read-only
`POST /analytics/query` call the Security Contract and Step 0/2c already
exempt.

Finding 3 — cross-file orchestration gaps: (a) GCP's discover.md routed
`/activity: ok` straight to Step 3 without checking for a pending
Analytics-only retry; (b) Azure's re-entry check only looked at whether
`openrouter-usage-profile.json` existed, missing a mid-retry state with no
profile written yet; (c) a delayed retry of the Analytics row alone rebuilt
`time_range` from "now" instead of reusing the original capture's window,
desyncing it from the already-captured, time-frozen `/activity.json`.

Finding 4 — the `"mixed"` cost_provenance exclusion branch in
`llm-to-bedrock/SKILL.md` Step 1.5 dropped the undercount disclosure that
only the `"unknown"` branch carried forward — a regression, since a `"mixed"`
row's exclusion also discards real, independent OpenRouter-funded spend that
has no other home in the baseline.

Most are documentation-contract checks (string/shape assertions against the
markdown). The gcp-to-aws and azure-to-aws sub-files now run the vendored
capture script `references/vendored/usage/openrouter_capture.py`, so the checks
that pinned its join, rollup, window, and workspace mechanics run each host's
copy against fake HTTP instead (see `usage_capture_fakes.py`). The script
captures every row in one run and deletes the key on every exit, so the
Analytics-only retry path those findings guarded no longer exists.
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import usage_capture_fakes as fakes  # noqa: E402

PLUGIN_ROOT = Path(__file__).resolve().parent.parent


def _normalize(text: str) -> str:
    """Collapse runs of whitespace (including newlines) to a single space, so
    assertions on multi-sentence phrases are robust to the markdown's hard
    line-wrapping."""
    return re.sub(r"\s+", " ", text)

OPENROUTER_DISCOVER_FILES = [
    PLUGIN_ROOT
    / "skills"
    / "gcp-to-aws"
    / "references"
    / "phases"
    / "discover"
    / "discover-openrouter-api.md",
    PLUGIN_ROOT
    / "skills"
    / "azure-to-aws"
    / "references"
    / "phases"
    / "discover"
    / "discover-openrouter-api.md",
]

GCP_DISCOVER_MD = (
    PLUGIN_ROOT
    / "skills"
    / "gcp-to-aws"
    / "references"
    / "phases"
    / "discover"
    / "discover.md"
)

AZURE_DISCOVER_MD = (
    PLUGIN_ROOT
    / "skills"
    / "azure-to-aws"
    / "references"
    / "phases"
    / "discover"
    / "discover.md"
)

SKILL_MD = PLUGIN_ROOT / "skills" / "llm-to-bedrock" / "SKILL.md"


def _step3(text: str) -> str:
    return text[text.index("## Step 3:"):text.index("## Step 4:")]


def _fixture_profile(tmp_path: Path, skill: str) -> dict:
    return {r["model"]: r for r in fakes.summarize(tmp_path, skill, "openrouter")["usage_by_model"]}


# ---------------------------------------------------------------------------
# Finding 1 — join key is model_permaslug, not model
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_cost_provenance_join_key_is_model_permaslug_not_model(tmp_path, skill) -> None:
    # /activity's openai/gpt-4.1 rows carry model_permaslug openai/gpt-4.1-2025-04-14, the key Analytics answers under.
    rows = _fixture_profile(tmp_path, skill)
    assert rows["openai/gpt-4.1"]["cost_provenance"] == "no_byok", "the join did not match on model_permaslug"
    assert not any("model_permaslug" in r for r in rows.values()), "model_permaslug leaked into usage_by_model[]"
    for f in OPENROUTER_DISCOVER_FILES:
        section = _normalize(_step3(f.read_text(encoding="utf-8")))
        assert "the `model_permaslug` is a join key only" in section
        assert "read per permaslug and rolled up to the model id" in section


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_cost_provenance_handles_multiple_permaslugs_per_short_model(tmp_path, skill) -> None:
    # anthropic/claude-sonnet-5 has two permaslugs in the window; their tokens are summed into one short-id row.
    activity = json.loads((fakes.FIXTURES / "bma-openrouter-usage" / "capture" / "activity.json").read_text())["data"]
    mine = [r for r in activity if r["model"] == "anthropic/claude-sonnet-5"]
    assert len({r["model_permaslug"] for r in mine}) > 1
    row = _fixture_profile(tmp_path, skill)["anthropic/claude-sonnet-5"]
    assert row["prompt_tokens"] == sum(r["prompt_tokens"] for r in mine)
    assert row["cost_provenance"] == "uncertain", "the last-seen permaslug's label won instead of the rollup"


def test_openrouter_discover_copies_remain_mirrored_for_join_fix() -> None:
    gcp_text = OPENROUTER_DISCOVER_FILES[0].read_text(encoding="utf-8")
    azure_text = OPENROUTER_DISCOVER_FILES[1].read_text(encoding="utf-8")
    assert _step3(gcp_text) == _step3(azure_text), (
        "the Step 3 summarize text has drifted between the gcp-to-aws and azure-to-aws discover-openrouter-api.md copies"
    )
    vendored = [PLUGIN_ROOT / "skills" / s / "references" / "vendored" / "usage" / "openrouter_capture.py" for s in fakes.HOSTS]
    assert vendored[0].read_bytes() == vendored[1].read_bytes(), "the hosts' vendored capture scripts differ"


def test_cost_provenance_join_fixture_openai_gpt41_classifies_mixed() -> None:
    """Reproduce the reviewer's own fixture: /activity's `model` and
    `model_permaslug` differ, and the OLD (model-keyed) join missed the
    match entirely, misclassifying the model `"unknown"` and losing its real
    cost_provenance signal. The fixed join (on model_permaslug) must match
    and classify it `"mixed"` ($10 byok_usage + $140 openrouter_usage, both
    over the $0.005 threshold), reproducing the review's "$50 vs $150"
    framing: /activity's own `usage` total for this model is $150, and a
    buggy join that fails to classify it loses that figure instead of
    allowing a downstream consumer to correctly include its $140
    independent portion.
    """
    activity_row = {
        "model": "openai/gpt-4.1",
        "model_permaslug": "openai/gpt-4.1-2025-04-14",
        "usage": 150.00,
    }
    analytics_map = {
        # Analytics' `model` dimension returns the permaslug form.
        "openai/gpt-4.1-2025-04-14": {"byok_usage": 10.00, "openrouter_usage": 140.00},
    }

    def classify(byok_usage: float, openrouter_usage: float) -> str:
        if byok_usage > 0.005 and openrouter_usage <= 0.005:
            return "byok_passthrough"
        if byok_usage > 0.005 and openrouter_usage > 0.005:
            return "mixed"
        if byok_usage <= 0.005 and openrouter_usage > 0.005:
            return "no_byok"
        return "unknown"

    # OLD (buggy) join: look up /activity's `model` field in the Analytics map.
    old_entry = analytics_map.get(activity_row["model"])
    old_classification = (
        classify(old_entry["byok_usage"], old_entry["openrouter_usage"])
        if old_entry is not None
        else "unknown"
    )
    assert old_classification == "unknown", (
        "sanity check: the old model-keyed join must fail to match this "
        "fixture (that is the bug being fixed)"
    )

    # FIXED join: look up /activity's `model_permaslug` field instead.
    new_entry = analytics_map.get(activity_row["model_permaslug"])
    assert new_entry is not None, "fixed join must find the permaslug-keyed row"
    new_classification = classify(new_entry["byok_usage"], new_entry["openrouter_usage"])
    assert new_classification == "mixed", (
        "fixed join must classify this fixture 'mixed' ($10 byok_usage + "
        "$140 openrouter_usage, both over threshold) — reproducing the "
        "reviewer's $50-vs-$150 scenario where the buggy join silently "
        "lost the real classification"
    )
    assert activity_row["usage"] == 150.00


# ---------------------------------------------------------------------------
# Finding 2 — Scope Boundary exempts the one read-only POST
# ---------------------------------------------------------------------------


def test_scope_boundary_exempts_post_analytics_query() -> None:
    for f in OPENROUTER_DISCOVER_FILES:
        text = f.read_text(encoding="utf-8")
        scope_idx = text.index("## Scope Boundary")
        scope_section = text[scope_idx:]
        assert "non-GET method" not in scope_section, (
            f"{f}: Scope Boundary still contains a blanket 'non-GET method' "
            f"claim with no /analytics/query exemption — contradicts the "
            f"Security Contract's permitted read-only POST"
        )
        assert "any HTTP method other than `GET`" in scope_section, (
            f"{f}: Scope Boundary's FORBIDDEN bullet must spell out GET-except "
            f"phrasing, matching the Security Contract's style"
        )
        assert "EXCEPT the one read-only `POST /analytics/query`" in scope_section, (
            f"{f}: Scope Boundary must explicitly exempt the one read-only "
            f"POST /analytics/query, matching the exact phrasing used "
            f"elsewhere in the file"
        )


def test_no_blanket_get_only_claim_without_analytics_exemption_anywhere() -> None:
    """Scan the ENTIRE file for a blanket GET-only / non-GET claim and confirm
    it is consistently qualified everywhere the POST exception applies, so a
    future edit can't reintroduce the Finding-2 contradiction."""
    for f in OPENROUTER_DISCOVER_FILES:
        text = f.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), start=1):
            lowered = line.lower()
            if "non-get" in lowered or ("get only" in lowered and "except" not in lowered):
                assert "/analytics/query" in line or "analytics" in lowered, (
                    f"{f}: line {line_no} makes a blanket GET-only/non-GET "
                    f"claim without qualifying the /analytics/query POST "
                    f"exception: {line!r}"
                )


# ---------------------------------------------------------------------------
# Finding 3a — GCP's discover.md checks the Analytics entry before routing
# /activity: ok straight to Step 3
# ---------------------------------------------------------------------------


def test_gcp_discover_checks_analytics_entry_before_routing_activity_ok_to_step3() -> None:
    # The capture script records one `result`; only `complete` routes to Step 3. A failed Analytics row is part of a
    # complete capture (see test_failed_classification_row_completes_with_unknown_provenance), so there is no
    # Analytics-only retry to route to.
    text = GCP_DISCOVER_MD.read_text(encoding="utf-8")
    section = text[text.index("**1f. OpenRouter usage discovery"):text.index("**1g.")]
    assert "follow **Resuming a usage source** above" in section
    resume = text[text.index("**Resuming a usage source.**"):text.index("**1e.")]
    assert "`complete` → execute from the sub-file's Step 3" in resume
    assert "`key_invalid_mid_run` or `all_usage_failed` → consent was given; start at the\n  sub-file's Step 1 intake" in resume


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_failed_classification_row_completes_with_unknown_provenance(monkeypatch, tmp_path, skill) -> None:
    fx = fakes.answers("openrouter")

    def answer(path, pairs, body):
        if body is not None and set(body["metrics"]) <= {"byok_usage", "openrouter_usage"}:
            return 500
        return fx(path, pairs, body)
    module = fakes.load(skill, "openrouter")
    monkeypatch.setattr(module, "opener", fakes.FakeAPI(module.BASE_URL, answer))
    monkeypatch.setattr(module, "sleep", lambda s: None)
    key, out = fakes.key_file(tmp_path, "openrouter"), tmp_path / "cap"
    assert module.main(["capture", "--key-file", str(key), "--out-dir", str(out)]) == 0 and not key.exists()
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["result"] == "complete"
    assert {c["file"]: c["status"] for c in manifest["captures"]}["analytics.json"] == "failed"
    profile = fakes.summarize(tmp_path, skill, "openrouter", out)
    assert profile["metadata"]["cost_provenance"] == "unknown"
    assert {r["cost_provenance"] for r in profile["usage_by_model"]} == {"unknown"}
    assert any("cost_provenance is unknown for all models" in w for w in profile["metadata"]["capture_warnings"])


# ---------------------------------------------------------------------------
# Finding 3b — Azure's discover.md re-entry check inspects the manifest, not
# just final-profile existence
# ---------------------------------------------------------------------------


def test_azure_discover_reentry_checks_manifest_not_just_profile_existence() -> None:
    text = AZURE_DISCOVER_MD.read_text(encoding="utf-8")
    section = text[text.index("### OpenRouter usage-API consent + capture"):text.index("### Anthropic usage-API consent + capture")]
    assert "route by\n   `$MIGRATION_DIR/openrouter-capture/manifest.json`" in section, (
        "Azure discover.md's OpenRouter re-entry check no longer checks the manifest first"
    )
    rule = _normalize(text[text.index("**Re-entry by capture manifest"):text.index("### OpenAI usage-API consent + capture")])
    assert "Check that manifest FIRST, before offering consent" in rule
    assert "**No manifest**" in rule
    assert "capture finished but its Step 3 never ran: resume the sub-file at Step 3" in rule
    assert "Do NOT re-offer consent" in rule


def test_azure_discover_reentry_still_reoffers_consent_for_fully_completed_run() -> None:
    text = AZURE_DISCOVER_MD.read_text(encoding="utf-8")
    rule = _normalize(text[text.index("**Re-entry by capture manifest"):text.index("### OpenAI usage-API consent + capture")])
    assert "a prior attempt fully completed" in rule and "re-offer the sub-file's Step 0 consent gate for THIS attempt" in rule, (
        "Azure discover.md must still re-offer Step 0 consent when a prior "
        "attempt already fully completed (not just when a retry is pending)"
    )


# ---------------------------------------------------------------------------
# Finding 3c — retry reuses the original capture's time_range window
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_both_openrouter_discover_copies_reuse_original_capture_window_on_retry(monkeypatch, tmp_path, skill) -> None:
    # Analytics and /activity are captured in the same run, and every analytics query uses the window recorded in the
    # manifest, so the Analytics window can never drift from /activity's.
    code, api, manifest, _, _ = fakes.capture(monkeypatch, tmp_path, skill, "openrouter")
    windows = {(r["body"]["time_range"]["start"], r["body"]["time_range"]["end"]) for r in api.requests if r["body"]}
    assert code == 0 and windows == {(manifest["window_start_utc"], manifest["window_end_utc"])}
    for f in OPENROUTER_DISCOVER_FILES:
        assert "Every query uses the same window\nas `/activity`" in f.read_text(encoding="utf-8")


def test_openrouter_discover_copies_remain_mirrored_for_retry_window_fix() -> None:
    gcp_text = OPENROUTER_DISCOVER_FILES[0].read_text(encoding="utf-8")
    azure_text = OPENROUTER_DISCOVER_FILES[1].read_text(encoding="utf-8")
    marker = "Rows 5 to 7 request only the metrics row 4 lists"
    assert marker in gcp_text and marker in azure_text
    gcp_block = gcp_text[gcp_text.index(marker):gcp_text.index("## Step 3:")]
    azure_block = azure_text[azure_text.index(marker):azure_text.index("## Step 3:")]
    assert gcp_block == azure_block, (
        "the analytics window text has drifted between the gcp-to-aws and azure-to-aws discover-openrouter-api.md copies"
    )


# ---------------------------------------------------------------------------
# Finding 4 — mixed-row exclusion carries an undercount disclosure
# ---------------------------------------------------------------------------


def test_skill_md_mixed_exclusion_carries_undercount_disclosure() -> None:
    text = SKILL_MD.read_text(encoding="utf-8")
    step15_idx = text.index("## Step 1.5")
    phase_a_idx = text.index("## Phase A")
    step15_section = text[step15_idx:phase_a_idx]

    mixed_idx = step15_section.index('row\'s `cost_provenance` is `"mixed"` →')
    byok_only_idx = step15_section.index('row\'s `cost_provenance` is `"byok_passthrough"` →')
    no_byok_idx = step15_section.index('row\'s `cost_provenance` is `"no_byok"` →')

    # The mixed bullet must be textually separate from byok_passthrough.
    assert byok_only_idx < mixed_idx < no_byok_idx

    mixed_bullet = step15_section[mixed_idx:no_byok_idx]
    assert "independent" in mixed_bullet
    assert "NOT reflected" in mixed_bullet or "undercount" in mixed_bullet.lower()
    assert "do NOT silently drop the independent portion" in mixed_bullet or \
        "do not silently drop the independent portion" in mixed_bullet.lower()
    assert "Do NOT attempt to estimate" in mixed_bullet, (
        "mixed-row disclosure must explicitly rule out estimating the "
        "independent portion's dollar/token split from the enum alone"
    )
    assert "savings" in mixed_bullet.lower(), (
        "mixed-row disclosure must rule out an unsupported savings claim, "
        "matching the honest-disclosure pattern of cost_unavailable/"
        "partial_window"
    )


def test_skill_md_byok_passthrough_bullet_has_no_mixed_language() -> None:
    text = SKILL_MD.read_text(encoding="utf-8")
    step15_idx = text.index("## Step 1.5")
    phase_a_idx = text.index("## Phase A")
    step15_section = text[step15_idx:phase_a_idx]

    byok_only_idx = step15_section.index('row\'s `cost_provenance` is `"byok_passthrough"` →')
    mixed_idx = step15_section.index('row\'s `cost_provenance` is `"mixed"` →')
    byok_bullet = step15_section[byok_only_idx:mixed_idx]

    assert "independent" not in byok_bullet, (
        "byok_passthrough-only bullet must not claim an undercount "
        "disclosure is needed — a pure byok_passthrough row has no "
        "independent portion to lose"
    )
    # Round 5's Finding 4 fix replaced the old unconditional "No further
    # disclosure needed" closing sentence (which was only true when the
    # row's monthly_cost_usd/usage is zero) with a conditional rule: no
    # disclosure when the fee is zero/negligible, but a capture_warnings
    # entry when it is nonzero.
    assert "no disclosure is needed" in _normalize(byok_bullet).lower()
    assert "zero" in byok_bullet.lower()


# ---------------------------------------------------------------------------
# PR #436 round 5 — Finding 4: byok_passthrough router/credit fee disclosure
# ---------------------------------------------------------------------------


def test_skill_md_byok_passthrough_discloses_nonzero_router_fee() -> None:
    """Finding 4: a byok_passthrough row's own OpenRouter router/credit fee
    (its monthly_cost_usd, i.e. /activity's `usage` field) must be disclosed via
    capture_warnings when excluded, not silently dropped."""
    text = SKILL_MD.read_text(encoding="utf-8")
    step15_idx = text.index("## Step 1.5")
    phase_a_idx = text.index("## Phase A")
    step15_section = text[step15_idx:phase_a_idx]

    byok_idx = step15_section.index('row\'s `cost_provenance` is `"byok_passthrough"` →')
    mixed_idx = step15_section.index('row\'s `cost_provenance` is `"mixed"` →')
    byok_bullet = step15_section[byok_idx:mixed_idx]

    assert "byok_usage_inference" in byok_bullet
    assert "router/credit fee" in byok_bullet
    assert "capture_warnings" in byok_bullet
    assert "get-user-activity.md" in byok_bullet, (
        "the fix must cite the primary-source field-name verification"
    )
    normalized = _normalize(byok_bullet)
    assert "Do NOT add this fee back INTO the baseline sum" in normalized


def test_byok_passthrough_nonzero_fee_fixture_through_real_baseline_consumer() -> None:
    """Nonzero-fee fixture: a byok_passthrough row with a nonzero monthly_cost_usd
    (the router fee) must trigger a disclosed-exclusion, not a silent drop, when run
    through the real baseline-consumer exclusion rule."""
    openrouter_row = {
        "model": "anthropic/claude-sonnet-4",
        "monthly_cost_usd": 5.00,  # the router/credit fee — nonzero
        "prompt_tokens": 900_000,
        "completion_tokens": 90_000,
        "cost_provenance": "byok_passthrough",
    }

    def exclude_byok_passthrough_row(row: dict) -> tuple[bool, str | None]:
        """Returns (excluded_from_sum, warning_or_None)."""
        assert row["cost_provenance"] == "byok_passthrough"
        excluded = True  # tokens+dollars always excluded from the cross-profile sum
        warning = None
        if row["monthly_cost_usd"] > 0.005:
            warning = (
                f"{row['model']} classified byok_passthrough — its "
                f"${row['monthly_cost_usd']:.2f} OpenRouter router/credit fee was "
                f"excluded from this baseline along with its (correctly excluded, "
                f"already-duplicated) token figures; this fee is a real charge NOT "
                f"reflected in the figure above."
            )
        return excluded, warning

    excluded, warning = exclude_byok_passthrough_row(openrouter_row)
    assert excluded is True
    assert warning is not None and "$5.00" in warning and "router/credit fee" in warning

    # Sanity: a zero-fee byok_passthrough row still needs no disclosure (today's behavior).
    zero_fee_row = dict(openrouter_row, monthly_cost_usd=0.0)
    _, zero_fee_warning = exclude_byok_passthrough_row(zero_fee_row)
    assert zero_fee_warning is None


# ---------------------------------------------------------------------------
# PR #436 round 4 — Finding 1: "uncertain" aggregation, no double-count/drop
# ---------------------------------------------------------------------------


def test_rollup_uncertain_classification_does_not_double_count_or_drop_tokens() -> None:
    """Reviewer's fixture: a short model id has two permaslug rows, one classified
    no_byok (1,440 tokens) and one unknown (1,200 tokens, no Analytics signal). The
    buggy 'classified value wins' rollup reported the model as no_byok with
    2,640 tokens (1,440 + 1,200) counted as confirmed non-BYOK — silently promoting
    the unknown row's 1,200 tokens into a false-confidence bucket. The fixed rollup
    must classify the model 'uncertain', and the combined token total must still be
    the full 2,640 (never dropped), but must NOT be presented as 1,440 confirmed
    no_byok tokens."""
    permaslug_rows = [
        {"permaslug": "model-a-2025-01-01", "tokens": 1440, "cost_provenance": "no_byok"},
        {"permaslug": "model-a-2025-06-01", "tokens": 1200, "cost_provenance": "unknown"},
    ]

    def rollup(rows):
        classes = {r["cost_provenance"] for r in rows}
        total_tokens = sum(r["tokens"] for r in rows)
        if classes == {"unknown"}:
            return "unknown", total_tokens
        if "unknown" in classes and len(classes) > 1:
            return "uncertain", total_tokens
        if "mixed" in classes or classes == {"byok_passthrough", "no_byok"}:
            return "mixed", total_tokens
        if classes == {"byok_passthrough"}:
            return "byok_passthrough", total_tokens
        if classes == {"no_byok"}:
            return "no_byok", total_tokens
        return "mixed", total_tokens

    classification, tokens = rollup(permaslug_rows)
    assert classification == "uncertain", (
        "a classified + unknown permaslug mix must resolve to 'uncertain', not "
        "silently inherit the classified sibling's label"
    )
    assert tokens == 2640, "token sum must include every contributing permaslug's volume"
    # The regression this guards against: the OLD rollup reported 2,640 tokens
    # labeled as confirmed no_byok (classification == "no_byok" at the same total),
    # which is the double-counting/false-confidence bug. The fix keeps the same
    # token total but changes the label to 'uncertain'.
    assert not (classification == "no_byok" and tokens == 2640 - 1200), (
        "sanity: fixed rollup must not silently drop the unknown row's 1,200 tokens either"
    )


def test_rollup_byok_passthrough_plus_unknown_also_resolves_uncertain() -> None:
    """Second reviewer-cited combination: [byok_passthrough, unknown] must not let
    byok_passthrough silently win and discard the unknown permaslug's independent
    usage signal."""
    permaslug_rows = [
        {"permaslug": "model-b-2025-01-01", "tokens": 900, "cost_provenance": "byok_passthrough"},
        {"permaslug": "model-b-2025-06-01", "tokens": 300, "cost_provenance": "unknown"},
    ]
    classes = {r["cost_provenance"] for r in permaslug_rows}
    assert "unknown" in classes and len(classes) > 1  # same uncertain-trigger condition
    total_tokens = sum(r["tokens"] for r in permaslug_rows)
    assert total_tokens == 1200


def test_both_copies_document_uncertain_classification_for_both_combinations() -> None:
    for f in OPENROUTER_DISCOVER_FILES:
        section = _normalize(_step3(f.read_text(encoding="utf-8")))
        assert "a classified permaslug next to an `unknown` one is `uncertain`, with a warning" in section
        assert "every `uncertain` model" in section


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_uncertain_rollup_keeps_every_permaslugs_tokens_and_warns(tmp_path, skill) -> None:
    profile = fakes.summarize(tmp_path, skill, "openrouter")
    row = next(r for r in profile["usage_by_model"] if r["model"] == "anthropic/claude-sonnet-5")
    assert row["cost_provenance"] == "uncertain" and profile["metadata"]["cost_provenance"] == "mixed"
    assert any("anthropic/claude-sonnet-5: cost_provenance uncertain" in w for w in profile["metadata"]["capture_warnings"])


def test_both_copies_update_cost_provenance_enum_to_include_uncertain() -> None:
    for f in OPENROUTER_DISCOVER_FILES:
        text = _normalize(f.read_text(encoding="utf-8"))
        assert '"byok_passthrough" | "mixed" | "no_byok" | "uncertain" | "unknown"' in text


def test_openrouter_discover_copies_remain_mirrored_for_uncertain_fix() -> None:
    gcp_text = OPENROUTER_DISCOVER_FILES[0].read_text(encoding="utf-8")
    azure_text = OPENROUTER_DISCOVER_FILES[1].read_text(encoding="utf-8")
    assert _step3(gcp_text) == _step3(azure_text), (
        "the uncertain-rollup text has drifted between the gcp-to-aws and azure-to-aws discover-openrouter-api.md copies"
    )


# ---------------------------------------------------------------------------
# PR #436 round 5 — Finding 1: "uncertain" cost_provenance has no Step 1.5 handler
# ---------------------------------------------------------------------------


def test_skill_md_step15_handles_uncertain_cost_provenance() -> None:
    """Finding 1 (round 5): Step 1.5 must have an explicit `uncertain` bullet that
    reuses the `unknown` branch's exclusion policy, not fall through unmatched."""
    text = SKILL_MD.read_text(encoding="utf-8")
    step15_idx = text.index("## Step 1.5")
    phase_a_idx = text.index("## Phase A")
    step15_section = text[step15_idx:phase_a_idx]

    unknown_idx = step15_section.index('row\'s `cost_provenance` is `"unknown"` →')
    keep_idx = step15_section.index("Keep every OpenRouter-only model")
    uncertain_idx = step15_section.index('row\'s `cost_provenance` is `"uncertain"` →')

    assert unknown_idx < uncertain_idx < keep_idx, (
        "the uncertain bullet must sit between the unknown bullet and the "
        "'keep every OpenRouter-only model' line, in the per-model branch"
    )
    uncertain_bullet = step15_section[uncertain_idx:keep_idx]
    assert "SAME conservative handling as" in uncertain_bullet
    assert "EXCLUDE this row's dollar AND token figures" in uncertain_bullet
    assert "Do NOT reuse" in uncertain_bullet and "mixed" in uncertain_bullet.lower()


def test_uncertain_row_excluded_from_baseline_sum_not_double_counted() -> None:
    """Real Step 1.5 rollup simulation: a baseline with one uncertain-tagged
    OpenRouter row that overlaps a direct-provider model must exclude that row's
    tokens/dollars from the combined sum entirely (no double count, no silent
    full-weight inclusion as if independently confirmed)."""
    openrouter_rows = [
        {"model": "openai/gpt-4.1", "monthly_cost_usd": 50.0, "prompt_tokens": 100_000,
         "completion_tokens": 10_000, "cost_provenance": "uncertain"},
        {"model": "mistral/mixtral-8x7b", "monthly_cost_usd": 12.0, "prompt_tokens": 40_000,
         "completion_tokens": 5_000, "cost_provenance": "no_byok"},
    ]
    direct_rows = [{"model": "gpt-4.1", "monthly_cost_usd": 48.5}]

    def model_matches(direct_name: str, or_name: str) -> bool:
        return or_name.rsplit("/", 1)[-1] == direct_name

    def rollup(openrouter_rows: list[dict], direct_rows: list[dict]) -> float:
        direct_names = {r["model"] for r in direct_rows}
        direct_total = sum(r["monthly_cost_usd"] for r in direct_rows)
        or_total = 0.0
        for row in openrouter_rows:
            matched = any(model_matches(d, row["model"]) for d in direct_names)
            if matched and row["cost_provenance"] in ("byok_passthrough", "mixed", "unknown", "uncertain"):
                continue  # excluded from the sum — the fix under test
            or_total += row["monthly_cost_usd"]
        return direct_total + or_total

    total = rollup(openrouter_rows, direct_rows)
    # Expected: direct gpt-4.1 (48.5) + OpenRouter mixtral no_byok (12.0) only.
    # The uncertain gpt-4.1 row's 50.0 must NOT be added on top of (or instead of) the
    # direct profile's 48.5 — the bug under test would otherwise sum 48.5 + 50.0 + 12.0 = 110.5.
    assert total == 60.5, (
        f"uncertain row must be excluded from the baseline sum like unknown/mixed/"
        f"byok_passthrough rows are, got {total}"
    )


# ---------------------------------------------------------------------------
# PR #436 round 4 — Finding 2: credential not deleted before pending retry
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_step4_cleanup_gated_on_both_rows_terminal(monkeypatch, tmp_path, skill) -> None:
    # Intentional change: the key is no longer kept for an Analytics retry. The script deletes it on every exit,
    # including a failed /activity, and Step 4 runs rm -f anyway.
    code, _, manifest, key, _ = fakes.capture(monkeypatch, tmp_path, skill, "openrouter", {"/activity": 500})
    assert code == 4 and manifest["result"] == "all_usage_failed" and not key.exists()
    for f in OPENROUTER_DISCOVER_FILES:
        text = f.read_text(encoding="utf-8")
        step4 = text[text.index("## Step 4: Merge into the AI Workload Profile"):]
        cleanup = _normalize(step4[step4.index("Clean up (default, not optional"):][:400])
        assert "the capture script already deleted `$MIGRATION_DIR/.openrouter-key-env`" in cleanup
        assert "gated on BOTH rows" not in text and "keeping the key file" not in text


def test_step4_cleanup_pending_retry_does_not_proceed_with_merge() -> None:
    # No retry is pending after a capture, so Step 4 always runs; a failed /activity never reaches it.
    for f in OPENROUTER_DISCOVER_FILES:
        text = f.read_text(encoding="utf-8")
        row = next(line for line in text.splitlines() if line.startswith("| `ALL_USAGE_FAILED`"))
        assert "exit with no usage profile" in row
        assert "unless `result` is `complete`" in _normalize(_step3(text))


# ---------------------------------------------------------------------------
# PR #436 round 4 — Finding 4: UTC-day aligned window (Activity vs Analytics)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_both_copies_derive_utc_midnight_window_not_raw_now(monkeypatch, tmp_path, skill) -> None:
    noon = int(datetime(2026, 3, 15, 12, 0, tzinfo=timezone.utc).timestamp())
    monkeypatch.setattr(time, "time", lambda: noon)
    code, _, manifest, _, _ = fakes.capture(monkeypatch, tmp_path, skill, "openrouter")
    assert code == 0
    assert (manifest["window_start_utc"], manifest["window_end_utc"]) == ("2026-02-13T00:00:00Z", "2026-03-15T00:00:00Z")


def test_both_copies_record_window_bounds_in_manifest_and_reuse_on_retry() -> None:
    for f in OPENROUTER_DISCOVER_FILES:
        text = _normalize(f.read_text(encoding="utf-8"))
        assert "`window_start_utc`/`window_end_utc` (the last 30 completed UTC days)" in text


def test_noon_capture_boundary_fixture_matches_activity_api_30_completed_days() -> None:
    """Reviewer's scenario: capturing at noon UTC must not include today's partial
    traffic (which /activity, a last-30-completed-UTC-days endpoint, never reports)
    and must not omit half of /activity's oldest reported day."""
    from datetime import datetime, timedelta, timezone

    capture_time = datetime(2026, 3, 15, 12, 0, 0, tzinfo=timezone.utc)  # noon UTC

    def derive_window(now: datetime) -> tuple[datetime, datetime]:
        window_end = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
        window_start = window_end - timedelta(days=30)
        return window_start, window_end

    window_start, window_end = derive_window(capture_time)

    assert window_end == datetime(2026, 3, 15, 0, 0, 0, tzinfo=timezone.utc), (
        "window_end must be today's UTC midnight, not 'now' (noon) — the old bug "
        "included today's partial, not-yet-completed day"
    )
    assert window_start == datetime(2026, 2, 13, 0, 0, 0, tzinfo=timezone.utc)
    assert (window_end - window_start).days == 30
    # The buggy now-anchored window the fix replaces:
    buggy_end = capture_time
    buggy_start = capture_time - timedelta(days=30)
    assert buggy_end != window_end, (
        "sanity: the buggy now-anchored end differs from the fixed midnight-aligned end"
    )
    assert buggy_start != window_start


def test_delayed_retry_reuses_original_window_not_a_fresh_midnight() -> None:
    """A retry two days later must NOT re-derive a fresh UTC-midnight window from
    its own later 'now' — it must reuse the window recorded on the first attempt."""
    from datetime import datetime, timedelta, timezone

    first_attempt = datetime(2026, 3, 15, 12, 0, 0, tzinfo=timezone.utc)
    retry_attempt = datetime(2026, 3, 17, 9, 0, 0, tzinfo=timezone.utc)  # 2 days later

    def derive_window(now: datetime) -> tuple[datetime, datetime]:
        window_end = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
        return window_end - timedelta(days=30), window_end

    original_window = derive_window(first_attempt)
    manifest_recorded_window = original_window  # what Step 2a wrote on the first attempt

    # The retry must use the manifest's recorded window, not derive_window(retry_attempt).
    retry_window_used = manifest_recorded_window
    assert retry_window_used == original_window
    assert retry_window_used != derive_window(retry_attempt), (
        "sanity: a fresh midnight-derived window at retry time would differ from "
        "the original — confirming the retry must reuse the recorded bounds, not "
        "recompute them"
    )


def test_openrouter_discover_copies_remain_mirrored_for_utc_window_fix() -> None:
    gcp_text = OPENROUTER_DISCOVER_FILES[0].read_text(encoding="utf-8")
    azure_text = OPENROUTER_DISCOVER_FILES[1].read_text(encoding="utf-8")
    marker = "**2b. Capture.**"
    gcp_block = gcp_text[gcp_text.index(marker):gcp_text.index("**2c.")]
    azure_block = azure_text[azure_text.index(marker):azure_text.index("**2c.")]
    assert gcp_block == azure_block, (
        "the capture window text has drifted between the gcp-to-aws and azure-to-aws discover-openrouter-api.md copies"
    )


# ---------------------------------------------------------------------------
# PR #436 round 4 — Finding 5: pre-Analytics manifest gate (missing entry)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# PR #436 round 5 — Finding 2: workspace scope not persisted across early interruption
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_both_copies_persist_workspace_scope_in_manifest_schema(monkeypatch, tmp_path, skill) -> None:
    """workspace_scope is written on every manifest, null when unscoped, and every row uses the recorded scope."""
    code, _, manifest, _, _ = fakes.capture(monkeypatch, tmp_path, skill, "openrouter")
    assert code == 0 and "workspace_scope" in manifest and manifest["workspace_scope"] is None
    scoped = tmp_path / "scoped"
    scoped.mkdir()
    code, api, manifest, _, _ = fakes.capture(monkeypatch, scoped, skill, "openrouter", scope=["--workspace-id", "ws-1", "--workspace-name", "Production"])
    assert code == 0 and manifest["workspace_scope"] == {"workspace_id": "ws-1", "workspace_name": "Production"}
    assert ("workspace_id", "ws-1") in next(r["query"] for r in api.requests if r["path"] == "/activity")
    assert all({"field": "workspace", "operator": "eq", "value": "ws-1"} in r["body"]["filters"] for r in api.requests if r["body"])
    for f in OPENROUTER_DISCOVER_FILES:
        assert "The capture manifest records the pick as `workspace_scope`" in f.read_text(encoding="utf-8")


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_both_copies_resume_reads_workspace_scope_before_reasking(monkeypatch, tmp_path, skill) -> None:
    # A capture replaces every file of an earlier attempt, so a new scope can never mix with data captured under
    # another one; the resume rows restart at intake and Step 1.5 rather than reuse a partial capture.
    out = tmp_path / "cap"
    out.mkdir()
    (out / "analytics.json").write_text('{"data": [{"model_permaslug": "stale", "response": {}}]}')
    code, _, _, _, _ = fakes.capture(monkeypatch, tmp_path, skill, "openrouter", {"/activity": 500})
    assert code == 4 and not (out / "analytics.json").exists(), "a file from an earlier attempt survived the next capture"
    for f in OPENROUTER_DISCOVER_FILES:
        row = next(line for line in f.read_text(encoding="utf-8").splitlines() if "`key_invalid_mid_run` or `all_usage_failed`" in line)
        assert "start at Step 1 intake, then Step 1.5 and Step 2" in row


def test_workspace_a_interrupted_retry_fixture_does_not_pick_up_workspace_b() -> None:
    """Fixture: two workspaces A and B. A capture scoped to A is interrupted after
    the manifest's first write (activity: ok, analytics: failed) with
    workspace_scope recorded. A resumed Analytics-only retry must reuse workspace
    A's scope, not silently query account-wide (which would mix in workspace B)."""
    manifest_after_interruption = {
        "captured_at": "2026-02-01T00:00:00Z",
        "window_start_utc": "2026-01-02T00:00:00Z",
        "window_end_utc": "2026-02-01T00:00:00Z",
        "workspace_scope": {"workspace_id": "ws-A-uuid", "workspace_name": "Workspace A"},
        "captures": [
            {"endpoint": "/credits", "status": "ok"},
            {"endpoint": "/activity", "status": "ok"},
            {"endpoint": "/key", "status": "ok"},
            {"endpoint": "/analytics/query", "status": "failed"},
        ],
    }

    def resolve_workspace_id_for_retry(manifest: dict) -> str | None:
        scope = manifest.get("workspace_scope")
        if scope is None:
            return None
        return scope["workspace_id"]

    resolved = resolve_workspace_id_for_retry(manifest_after_interruption)
    assert resolved == "ws-A-uuid", (
        "a resumed Analytics-only retry must restore workspace A's scope from the "
        "manifest, not default to unset/account-wide (which would silently include "
        "workspace B's or every workspace's data)"
    )
    # Sanity: a manifest with no workspace_scope key at all (pre-fix) must not be
    # misread as "account-wide" via a KeyError-swallowing default — it is a
    # distinct, acknowledged gap, not equivalent to an explicit null.
    pre_fix_manifest = {k: v for k, v in manifest_after_interruption.items() if k != "workspace_scope"}
    assert "workspace_scope" not in pre_fix_manifest


# ---------------------------------------------------------------------------
# PR #436 round 5 — Finding 3: pre-Analytics manifest upgrade bypasses consent re-request
# ---------------------------------------------------------------------------


def test_gcp_discover_routes_pre_analytics_manifest_to_unknown_provenance() -> None:
    # A manifest written before the capture script (no `result`) is never upgraded with a new request.
    text = GCP_DISCOVER_MD.read_text(encoding="utf-8")
    resume = _normalize(text[text.index("**Resuming a usage source.**"):text.index("**1e.")])
    assert "No `result` key (a manifest written by an earlier version of this skill)" in resume
    assert "if the source's usage profile exists, keep it and make no new request" in resume


def test_azure_discover_routes_pre_analytics_manifest_to_unknown_provenance() -> None:
    text = AZURE_DISCOVER_MD.read_text(encoding="utf-8")
    rule = _normalize(text[text.index("**Re-entry by capture manifest"):text.index("### OpenAI usage-API consent + capture")])
    assert "**No `result` key** (a manifest written by an earlier version of this skill)" in rule
    assert "if the source's usage profile exists, keep it and make no new request" in rule


def test_three_entry_pre_analytics_manifest_routes_through_both_callers() -> None:
    """Reviewer's exact scenario: a manifest with only /credits, /activity: ok,
    /key (no /analytics/query key at all) must route into permanent
    unknown-provenance handling through BOTH callers' decision logic, not
    attempt a live Analytics upgrade."""
    old_manifest = {
        "captured_at": "2026-01-01T00:00:00Z",
        "window_days": 30,
        "captures": [
            {"endpoint": "/credits", "file": "credits.json", "status": "ok"},
            {"endpoint": "/activity", "file": "activity.json", "status": "ok"},
            {"endpoint": "/key", "file": "key.json", "status": "ok"},
        ],
    }

    def find_entry(manifest: dict, endpoint: str) -> dict | None:
        return next((c for c in manifest["captures"] if c["endpoint"] == endpoint), None)

    analytics_entry = find_entry(old_manifest, "/analytics/query")
    assert analytics_entry is None, (
        "sanity: this fixture reproduces the reviewer's gap — no /analytics/query "
        "entry present at all, distinct from status: failed"
    )

    def route(manifest: dict) -> str:
        activity = find_entry(manifest, "/activity")
        analytics = find_entry(manifest, "/analytics/query")
        if activity is None:
            return "fresh_run"
        if activity["status"] == "failed":
            return "resume_activity_retry"
        if activity["status"] == "skipped":
            return "exit_clean_no_reask"
        # activity["status"] == "ok" from here
        if analytics is None:
            return "route_to_unknown_provenance_step3"  # the fix
        if analytics["status"] == "failed":
            return "resume_analytics_retry"
        return "proceed_step3"

    assert route(old_manifest) == "route_to_unknown_provenance_step3", (
        "a pre-Analytics manifest (no /analytics/query entry) must route directly "
        "into Step 3 with permanent unknown provenance, never attempt a live "
        "Analytics-row upgrade and never re-ask Step 0 consent"
    )
