"""Tests for bedrock-migration-assessment's standalone report: report-ai.py plan, write and check, and its wiring in SKILL.md."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
BMA = PLUGIN_ROOT / "skills" / "bedrock-migration-assessment"
FIXTURES = PLUGIN_ROOT / "fixtures"
SCRIPT = BMA / "scripts" / "report-ai.py"
PLUGIN_VALIDATOR = PLUGIN_ROOT / "scripts" / "validate-migration-report.py"
SKILL = (BMA / "SKILL.md").read_text(encoding="utf-8")
DOC = (BMA / "references/phases/report/report-ai.md").read_text(encoding="utf-8")
ESTIMATE_FIXTURES = ["bma-estimate-measured", "bma-estimate-price-unavailable", "bma-estimate-tier-high-volume"]
GENERATE_FIXTURES = ["bma-generate-same-model", "bma-generate-mixed", "bma-generate-tier-range"]
RUN_ID = "5b0c3d1e-7a2f-4c6b-9e81-2d4f6a8b0c13"
DONE = {"discover": "completed", "clarify": "completed", "design": "completed", "estimate": "completed"}
HOSTILE = '<script>alert("x")</script> & "q" \'s'


def _module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


REPORT = _module("bma_report_ai", SCRIPT)
VALIDATOR = _module("plugin_report_validator", PLUGIN_VALIDATOR)


def _run(tmp_path: Path, fixture: str, **status) -> Path:
    run = tmp_path / "bma-1116-1900"
    shutil.copytree(FIXTURES / fixture, run)
    generate = "completed" if (run / "generation-ai.json").exists() else "pending"
    (run / ".phase-status.json").write_text(json.dumps({
        "migration_id": "bma-1116-1900", "run_id": RUN_ID, "last_updated": "2026-11-16T19:00:00Z", "current_phase": "complete",
        "run_mode": "decide_and_execute" if generate == "completed" else "decide", "phases": {**DONE, "generate": generate}, **status}))
    return run


def _cli(*args: str) -> tuple[int, dict]:
    proc = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)
    return proc.returncode, json.loads(proc.stdout)


def _snapshot(root: Path) -> dict[str, bytes | str]:
    return {str(p.relative_to(root)): (p.read_bytes() if p.is_file() and not p.is_symlink() else f"link:{p.readlink()}" if p.is_symlink() else "dir")
            for p in sorted(root.rglob("*"))}


def _edit(path: Path, change) -> None:
    doc = json.loads(path.read_text())
    change(doc)
    path.write_text(json.dumps(doc, indent=2))


def _html(run: Path) -> str:
    return (run / "migration-report.html").read_text(encoding="utf-8")


def _visible(text: str) -> str:
    return re.sub(r"<style\b.*?</style>", "", text, flags=re.S)


# --------------------------------------------------------------------------- rendering every fixture

@pytest.mark.parametrize("fixture", ESTIMATE_FIXTURES + GENERATE_FIXTURES)
def test_each_fixture_renders_a_report_that_passes_both_checks(tmp_path: Path, fixture: str) -> None:
    run = _run(tmp_path, fixture)
    code, out = _cli("write", str(run))
    assert code == 0 and out["ok"], out
    code, out = _cli("check", str(run))
    assert code == 0 and out["ok"], out
    proc = subprocess.run([sys.executable, str(PLUGIN_VALIDATOR), str(run / "migration-report.html"), "--mode", "ai_only",
                           "--profile", "bedrock", "--estimation-ai", str(run / "estimation-ai.json"), "--migration-dir", str(run)],
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize("fixture", ESTIMATE_FIXTURES + GENERATE_FIXTURES)
def test_key_figures_match_the_artifacts(tmp_path: Path, fixture: str) -> None:
    run = _run(tmp_path, fixture)
    REPORT.write(run, None)
    text = _html(run)
    est = json.loads((run / "estimation-ai.json").read_text())
    design = json.loads((run / "aws-design-ai.json").read_text())
    assert f"<code>{est['recommended_model']['model']}</code>" in text
    for row in design["ai_architecture"]["bedrock_models"]:
        assert f"<code>{row['aws_model_id']}</code>" in text and f"<code>{row['source_model_id']}</code>" in text
    point, rng = est["cost_comparison"]["projected_bedrock_monthly"], est["roi_analysis"]["projected_bedrock_monthly_range"]
    if point is not None:
        assert REPORT.money(point) in text
    elif rng["low"] is not None:
        assert f"{REPORT.money(rng['low'])} to {REPORT.money(rng['high'])}" in text
    for model in est["model_comparison"]:
        cost = model["monthly_cost"]
        if isinstance(cost, dict):
            assert f"{REPORT.money(cost['low'])} to {REPORT.money(cost['high'])}" in text


def test_tier_range_shows_both_bounds_as_whole_dollars(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-tier-high-volume")
    REPORT.write(run, None)
    text = _html(run)
    assert "$3 to $572" in text
    assert "10,000,000 to 100,000,000 tokens a month" in text
    assert "$2.86" not in _visible(text)


def test_price_unavailable_is_never_shown_as_zero(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-price-unavailable")
    REPORT.write(run, None)
    text = _visible(_html(run))
    assert "Price unavailable" in text
    assert not re.search(r"\$0(?:\.00)?\b(?![.\d])", text)
    assert "show Price unavailable" in text


def test_artifact_text_is_shown_verbatim(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    ctx = REPORT.gather(run)
    row = ctx["data"]["aws-design-ai.json"]["ai_architecture"]["bedrock_models"][0]
    row["bedrock_price"] = "$12.49 for 1M tokens"
    ctx["data"]["preferences.json"]["design_constraints"]["target_region"]["value"] = "$2.50 answer"
    ctx["data"]["estimation-ai.json"]["recommendation"]["rationale"] = "A $2.50 setup fee and $2.86 a month."
    text = REPORT.render(ctx)
    assert all(t in text for t in ("$12.49 for 1M tokens", "$2.50 answer", "A $2.50 setup fee and $2.86 a month."))


def _share(text: str) -> str:
    return re.sub(r"\s+", " ", re.search(r'<div class="share-card"><p>(.*?)</p>', text, re.S).group(1))


def _add_service_block(ctx: dict, workload: str, model: str, service: str) -> None:
    ctx["data"]["aws-design-ai.json"]["design_blocks"].append({
        "workload_id": workload, "model_id": model, "target_bedrock_model": None, "target_aws_service": service,
        "capability": "text_to_speech", "capability_confidence": "high", "rationale": "Speech goes to an AWS speech service.",
        "confidence_warning": None})
    ctx["data"]["estimation-ai.json"]["services_not_estimated"].append(
        {"workload_id": workload, "target_aws_service": service, "reason": "not_token_priced"})


def test_the_leadership_brief_counts_only_bedrock_workloads_and_names_the_others(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    ctx = REPORT.gather(run)
    _add_service_block(ctx, "openai_api.tts-1", "tts-1", "polly")
    text = REPORT.render(ctx)
    share = _share(text)
    assert share.startswith("Draft estimate for 1 AI workload that uses gpt-4o: running it on Amazon Bedrock"), share
    assert "2 AI workloads" not in share and "tts-1" not in share.split(":")[0]
    assert ("<code>openai_api.tts-1</code> goes to Amazon Polly; its cost and setup are outside this estimate." in share), share
    assert "<li><code>openai_api.tts-1</code>: Amazon Polly</li>" in text
    report, estimate = tmp_path / "migration-report.html", tmp_path / "estimation-ai.json"
    report.write_text(text, encoding="utf-8")
    estimate.write_text(json.dumps(ctx["data"]["estimation-ai.json"]), encoding="utf-8")
    proc = subprocess.run([sys.executable, str(PLUGIN_VALIDATOR), str(report), "--mode", "ai_only", "--profile", "bedrock",
                           "--estimation-ai", str(estimate), "--migration-dir", str(run)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_the_leadership_brief_groups_workloads_by_aws_service(tmp_path: Path) -> None:
    ctx = REPORT.gather(_run(tmp_path, "bma-generate-mixed"))
    for workload, model, service in (("w.tts", "tts-1", "polly"), ("w.stt", "whisper-1", "transcribe"), ("w.tts-hd", "tts-1-hd", "polly")):
        _add_service_block(ctx, workload, model, service)
    share = _share(REPORT.render(ctx))
    assert share.startswith("Draft estimate for 3 AI workloads that use gpt-5.5, text-embedding-3-small: running them on Amazon Bedrock"), share
    assert ("<code>w.tts</code> and <code>w.tts-hd</code> go to Amazon Polly and <code>w.stt</code> goes to Amazon Transcribe; "
            "their cost and setup are outside this estimate." in share), share


def test_the_leadership_brief_names_no_other_service_when_every_workload_runs_on_bedrock(tmp_path: Path) -> None:
    share = _share(REPORT.render(REPORT.gather(_run(tmp_path, "bma-estimate-measured"))))
    assert share.startswith("Draft estimate for 1 AI workload that uses gpt-4o: running it on Amazon Bedrock"), share
    assert "outside this estimate" not in share


@pytest.mark.parametrize("command", ["plan", "write", "check"])
def test_an_artifact_shape_the_renderer_cannot_read_is_a_named_error(tmp_path: Path, command: str) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    if command == "check":
        REPORT.write(run, None)
    _edit(run / "estimation-ai.json", lambda d: d.update(model_comparison=[1]))
    before = _snapshot(run)
    rc, out = _cli(command, str(run))
    assert rc == 1 and out["ok"] is False and out["error"] == "report_render_failed", out
    assert "appendix-ai" in out["detail"] and "estimation-ai.json" in out["detail"]
    assert _snapshot(run) == before


def test_estimate_asks_for_whole_dollar_figures_in_its_rationale() -> None:
    doc = (BMA / "references/phases/estimate/estimate-ai.md").read_text(encoding="utf-8")
    assert "as whole dollars a month (`$3 to $572`, cents only below $2)" in doc


def test_money_formats_monthly_and_small_figures() -> None:
    assert [REPORT.money(v) for v in (0.02, 1.5, 1.996, 2.5, 19.8, 1234.5, None)] == \
        ["$0.02", "$1.50", "$2", "$3", "$20", "$1,235", "Price unavailable"]
    assert REPORT.money_range(57.2, None) == "from $57"
    assert REPORT.money_range(None, 3) == "Price unavailable"


def test_render_is_reproducible_byte_for_byte(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-generate-mixed")
    assert REPORT.render(REPORT.gather(run)) == REPORT.render(REPORT.gather(run))


def test_the_digest_covers_the_document_with_its_own_value_blanked(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    REPORT.write(run, None)
    text = _html(run)
    meta = REPORT.DIGEST_META.search(text).group(1)
    blank = text.replace(f'content="{meta}"', 'content=""', 1)
    assert meta == hashlib.sha256(blank.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- AI security posture (compliance)

def _set_compliance(run: Path, regimes: list[str]) -> None:
    _edit(run / "preferences.json", lambda d: d["design_constraints"]["compliance"].update(value=regimes))


def test_a_compliance_run_adds_the_security_appendix_that_passes_both_checks(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")  # estimate-only: flipping compliance here needs no guardrail re-render
    _set_compliance(run, ["pci", "hipaa"])
    code, out = _cli("write", str(run))
    assert code == 0 and out["ok"] and "appendix-security" in out["sections"], out
    code, out = _cli("check", str(run))
    assert code == 0 and out["ok"], out
    text = _html(run)
    assert '<section id="appendix-security">' in text and ">AI security posture<" in text
    assert "bedrock:GuardrailIdentifier" in text and "bedrock:ApplyGuardrail" in text
    assert "cardholder data" in text and "health identifiers" in text  # pci + hipaa managed-PII widening
    assert 'href="#appendix-security"' in text  # linked from the table of contents
    proc = subprocess.run([sys.executable, str(PLUGIN_VALIDATOR), str(run / "migration-report.html"), "--mode", "ai_only",
                           "--estimation-ai", str(run / "estimation-ai.json"), "--migration-dir", str(run)],
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_no_compliance_run_has_no_security_appendix(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-generate-same-model")  # compliance is ["none"]
    assert "appendix-security" not in REPORT.plan(run)["sections"]
    REPORT.write(run, None)
    assert '<section id="appendix-security">' not in _html(run)


def test_the_security_appendix_phrasing_switches_on_whether_artifacts_exist(tmp_path: Path) -> None:
    ctx = REPORT.gather(_run(tmp_path, "bma-estimate-measured"))  # estimate-only: no generation-ai.json
    ctx["data"]["preferences.json"]["design_constraints"]["compliance"]["value"] = ["hipaa"]
    assert not ctx["generated"]
    estimate_only = REPORT.render_security(ctx)
    assert "will create" in estimate_only and "will pin" in estimate_only
    assert "Generate the migration artifacts for the costed breakdown" in estimate_only
    ctx["generated"] = True
    ctx["guardrail"] = {"created": True, "pinned": True}  # a conditionable route was generated
    generated = REPORT.render_security(ctx)
    assert "setup_bedrock.sh</code> creates it" in generated and "pins the" in generated
    assert "README's hardening section" in generated


def test_an_unknown_compliance_answer_adds_no_security_appendix(tmp_path: Path) -> None:
    # "unknown" is not a regime (generate-ai.py drops it alongside "none"), so it builds no guardrail
    # and warrants no security appendix — the report must not imply a posture the run never produced.
    ctx = REPORT.gather(_run(tmp_path, "bma-estimate-measured"))
    ctx["data"]["preferences.json"]["design_constraints"]["compliance"]["value"] = ["unknown"]
    assert REPORT._regimes(ctx["data"]["preferences.json"]) == []
    assert "appendix-security" not in REPORT.sections_for(ctx)


def test_a_compat_only_compliance_run_creates_the_guardrail_but_claims_no_pin(tmp_path: Path) -> None:
    # Guardrail created (bedrock:ApplyGuardrail) but no bedrock:GuardrailIdentifier in the policy:
    # the appendix must credit the guardrail yet say it is enforced in app code, not pinned by IAM.
    ctx = REPORT.gather(_run(tmp_path, "bma-estimate-measured"))
    ctx["data"]["preferences.json"]["design_constraints"]["compliance"]["value"] = ["hipaa"]
    ctx["generated"] = True
    ctx["guardrail"] = {"created": True, "pinned": False}
    html = REPORT.render_security(ctx)
    assert "setup_bedrock.sh</code> creates it" in html            # the guardrail is created
    assert "does <strong>not</strong> pin" in html and "enforced in application code" in html
    assert "pins the <code>bedrock:GuardrailIdentifier" not in html  # no false IAM-denial claim
    assert "embedding / reranking model" in html  # F12: the no-pin reason includes embedding routes


def test_a_mantle_only_compliance_run_claims_no_guardrail_and_no_pin(tmp_path: Path) -> None:
    # Mantle-only generated run: no guardrail was created and nothing is pinned, so the appendix must
    # not claim setup_bedrock.sh creates a guardrail or that iam-policy.json pins the condition.
    ctx = REPORT.gather(_run(tmp_path, "bma-estimate-measured"))
    ctx["data"]["preferences.json"]["design_constraints"]["compliance"]["value"] = ["hipaa"]
    ctx["generated"] = True
    ctx["guardrail"] = {"created": False, "pinned": False}
    html = REPORT.render_security(ctx)
    assert "is <strong>not</strong> generated for this run" in html
    assert "setup_bedrock.sh</code> creates it" not in html
    assert "pins the <code>bedrock:GuardrailIdentifier" not in html
    assert "bedrock:ApplyGuardrail" in html  # the recommended application-code enforcement path


def test_a_mixed_compliance_run_names_the_routes_the_guardrail_does_not_cover(tmp_path: Path) -> None:
    # A mixed plan pins its native routes but leaves compat/embedding routes unconditioned
    # (BedrockInvokeModelUnguarded). The appendix must not claim every call is covered — it names
    # those routes, matching the Generate disclosures, so the posture is not overstated (F8).
    ctx = REPORT.gather(_run(tmp_path, "bma-estimate-measured"))
    ctx["data"]["preferences.json"]["design_constraints"]["compliance"]["value"] = ["hipaa"]
    ctx["generated"] = True
    ctx["guardrail"] = {"created": True, "pinned": True, "mixed": True}
    html = REPORT.render_security(ctx)
    assert "attached to every direct model call" not in html  # no longer overstates coverage
    assert "pinned on every native" not in html  # F9: not every native call is pinned
    assert "pinned on the native <code>bedrock:InvokeModel</code> / Converse calls that" in html
    assert "setup_bedrock.sh</code> creates it" in html
    assert "any native route whose foundation-model ARN is shared with a compat route" in html
    assert "enforced in application code, not by IAM" in html
    # a fully-native pinned plan (no unconditioned statement) still says every call is covered
    ctx["guardrail"] = {"created": True, "pinned": True}
    assert "attached to every direct model call" in REPORT.render_security(ctx)


def test_the_security_appendix_names_only_the_regimes_pii_widening(tmp_path: Path) -> None:
    ctx = REPORT.gather(_run(tmp_path, "bma-estimate-measured"))
    ctx["data"]["preferences.json"]["design_constraints"]["compliance"]["value"] = ["soc2"]
    html = REPORT.render_security(ctx)
    assert "managed-PII masking." in html  # soc2 does not widen the managed-PII set
    assert "cardholder data" not in html and "health identifiers" not in html


# --------------------------------------------------------------------------- Data-retention posture (ZDR, AQ2)

def _ctx_with_retention(tmp_path: Path, mode: str | None, row_posture=None, rollup=None, compliance=None, sub="r", model_id=None):
    ctx = REPORT.gather(_run(tmp_path / sub, "bma-estimate-measured"))
    dc = ctx["data"]["preferences.json"]["design_constraints"]
    if compliance is not None:
        dc["compliance"]["value"] = compliance
    if mode is not None:
        dc["data_retention_mode"] = {"value": mode, "chosen_by": "user"}
    arch = ctx["data"]["aws-design-ai.json"]["ai_architecture"]
    if model_id is not None:
        arch["bedrock_models"][0]["aws_model_id"] = model_id
    if row_posture is not None:
        arch["bedrock_models"][0]["retention_posture"] = row_posture
    if rollup is not None:
        arch["retention_posture"] = rollup
    return ctx


def test_retention_posture_is_silent_without_a_confirmed_mode_or_posture(tmp_path: Path) -> None:
    # Base fixture: compliance ["none"], no data_retention_mode, no retention_posture → nothing to
    # disclose, so the block is empty and (without a regime) the security appendix stays dropped.
    ctx = REPORT.gather(_run(tmp_path, "bma-estimate-measured"))
    assert REPORT._retention_block(ctx) == ""
    assert "appendix-security" not in REPORT.sections_for(ctx)


def test_retention_posture_renders_without_a_compliance_regime(tmp_path: Path) -> None:
    # Finding #2: AQ2 is regime-independent. A none-mode design with a per-target posture surfaces the
    # retention posture in the security appendix even though no compliance regime was selected.
    # The target is a genuinely none-capable model (gpt-oss, excluded from retention), so zdr_enforced
    # is a posture the validator accepts — not a general OpenAI model, which it rejects under mode none.
    ctx = _ctx_with_retention(tmp_path, "none", row_posture="zdr_enforced", rollup="zdr_enforced",
                              model_id="openai.gpt-oss-120b")
    assert REPORT._regimes(ctx["data"]["preferences.json"]) == []
    assert "appendix-security" in REPORT.sections_for(ctx)
    html = REPORT.render_security(ctx)
    assert "Bedrock data-retention posture" in html
    assert "<code>none</code>" in html and "zero data retention (ZDR) required" in html
    assert "openai.gpt-oss-120b" in html and "runs under zero data retention" in html
    assert "Overall posture:" in html
    # no guardrail / IAM content without a regime — the section implies no unbuilt posture
    assert "bedrock:GuardrailIdentifier" not in html and "ApplyGuardrail" not in html


def test_retention_posture_is_fail_closed_for_a_non_none_mode(tmp_path: Path) -> None:
    # aws_review: retention applies; the report must NOT assert ZDR/none and defers none-capability
    # to abuse-detection.html.
    ctx = _ctx_with_retention(tmp_path, "aws_review")
    html = REPORT.render_security(ctx)
    assert "<code>aws_review</code>" in html
    assert "not assumed here" in html and "abuse-detection.html" in html
    assert "runs under zero data retention" not in html


def test_retention_posture_unknown_mode_discloses_only_with_a_recorded_posture(tmp_path: Path) -> None:
    # unknown + no posture → silent. unknown + a recorded posture (a Covered Model flagged
    # aws_review_required) → disclose with the not-confirmed caveat, but still no ZDR claim.
    silent = _ctx_with_retention(tmp_path, "unknown", sub="silent")
    assert REPORT._retention_block(silent) == ""
    disclosed = _ctx_with_retention(tmp_path, "unknown", row_posture="aws_review_required", sub="disclosed")
    html = REPORT.render_security(disclosed)
    assert "not confirmed" in html and "no target was treated as running under zero data retention" in html
    assert "retention applies, disclosed as aws_review" in html
    assert "runs under zero data retention" not in html


def test_retention_posture_null_row_under_none_is_not_asserted_as_zdr(tmp_path: Path) -> None:
    # Fail-closed: a row left without a posture under mode none must read "not assessed", never ZDR.
    ctx = _ctx_with_retention(tmp_path, "none", rollup="excluded_retention_required")
    html = REPORT.render_security(ctx)
    assert "not assessed for zero data retention" in html
    assert "<code>us.openai.gpt-5.6-terra</code>: runs under zero data retention" not in html


def test_retention_posture_names_excluded_and_trusted_program(tmp_path: Path) -> None:
    excluded = _ctx_with_retention(tmp_path, "none", row_posture="excluded_retention_required", sub="excluded")
    assert "excluded — requires retention" in REPORT.render_security(excluded)
    exception = _ctx_with_retention(tmp_path, "none", row_posture="trusted_program_exception", sub="exception")
    assert "trusted-access program (OpenAI ZDR / PSP / EFS / EDC)" in REPORT.render_security(exception)


def test_retention_posture_appends_to_the_compliance_security_appendix(tmp_path: Path) -> None:
    # With a regime, the guardrail/IAM posture AND the retention block both render.
    ctx = _ctx_with_retention(tmp_path, "none", row_posture="zdr_enforced", rollup="zdr_enforced",
                              compliance=["hipaa"], model_id="openai.gpt-oss-120b")
    html = REPORT.render_security(ctx)
    assert "bedrock:GuardrailIdentifier" in html            # regime posture kept
    assert "Bedrock data-retention posture" in html         # retention appended
    assert "runs under zero data retention" in html


def test_retention_posture_renders_end_to_end_without_a_regime(tmp_path: Path) -> None:
    # A no-regime generated run with a retention posture writes a report whose security appendix
    # carries the retention block and still passes both the self-check and the plugin validator.
    run = _run(tmp_path, "bma-generate-same-model")  # compliance ["none"]

    def set_mode(d):
        d["design_constraints"]["data_retention_mode"] = {"value": "aws_review", "chosen_by": "user"}

    def mark(d):
        d["ai_architecture"]["retention_posture"] = "aws_review_required"
        for r in d["ai_architecture"]["bedrock_models"]:
            r["retention_posture"] = "aws_review_required"

    _edit(run / "preferences.json", set_mode)
    _edit(run / "aws-design-ai.json", mark)
    code, out = _cli("write", str(run))
    assert code == 0 and out["ok"] and "appendix-security" in out["sections"], out
    text = _html(run)
    assert '<section id="appendix-security">' in text and "Bedrock data-retention posture" in text
    assert "<code>aws_review</code>" in text and "retention applies, disclosed as aws_review" in text
    assert 'href="#appendix-security"' in text  # linked from the table of contents
    code, out = _cli("check", str(run))
    assert code == 0 and out["ok"], out
    proc = subprocess.run([sys.executable, str(PLUGIN_VALIDATOR), str(run / "migration-report.html"), "--mode", "ai_only",
                           "--estimation-ai", str(run / "estimation-ai.json"), "--migration-dir", str(run)],
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


# --------------------------------------------------------------------------- AI regulatory posture (B2)

def _set_ai_regime(run: Path, tier: str, applies: bool) -> None:
    def change(d):
        d.setdefault("design_constraints", {})["ai_regime"] = {
            "value": {"eu_ai_act_tier": tier, "applies": applies}, "chosen_by": "user", "question_id": "AQ1"}
    _edit(run / "preferences.json", change)


def _add_residency_warning(run: Path) -> None:
    # A high-risk run carries the B3 cross-region residency warning the design gate requires.
    warning = {"service": "bedrock-runtime", "target_region": "us-east-1",
               "nearest_available": "bedrock-runtime us-east-1 (single-Region profile)",
               "impact": "a cross-region inference profile routes data out of the chosen Region; use an in-Region / "
                         "single-Region profile to keep data residency for the EU AI Act"}
    _edit(run / "aws-design-ai.json", lambda d: d["regional_warnings"].append(warning))


def test_a_high_risk_run_adds_the_ai_regulatory_appendix_that_passes_both_checks(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")  # estimate-only: adding the wrapper re-renders no artifact
    _set_ai_regime(run, "high_risk", True)
    _add_residency_warning(run)  # the design gate (B3) requires it for a high-risk cross-region profile
    code, out = _cli("write", str(run))
    assert code == 0 and out["ok"] and "appendix-ai-regime" in out["sections"], out
    code, out = _cli("check", str(run))
    assert code == 0 and out["ok"], out
    text = _html(run)
    assert '<section id="appendix-ai-regime">' in text and ">AI regulatory posture<" in text
    assert "high-risk" in text and "Art. 14" in text and "conformity-assessment partner" in text
    assert 'href="#appendix-ai-regime"' in text  # linked from the table of contents
    proc = subprocess.run([sys.executable, str(PLUGIN_VALIDATOR), str(run / "migration-report.html"), "--mode", "ai_only",
                           "--estimation-ai", str(run / "estimation-ai.json"), "--migration-dir", str(run)],
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_a_limited_risk_run_shows_the_ai_disclosure_obligation(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    _set_ai_regime(run, "limited", True)
    REPORT.write(run, None)
    text = _html(run)
    assert '<section id="appendix-ai-regime">' in text and "limited-risk" in text
    assert "Art. 50" in text and "AI-generated" in text and "TODO" not in text


def test_a_minimal_out_of_scope_run_has_no_ai_regulatory_appendix(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    _set_ai_regime(run, "minimal", False)  # applies: false -> EU AI Act out of scope
    assert "appendix-ai-regime" not in REPORT.plan(run)["sections"]
    REPORT.write(run, None)
    assert '<section id="appendix-ai-regime">' not in _html(run)


def test_a_fixture_without_an_ai_regime_wrapper_has_no_ai_regulatory_appendix(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-generate-same-model")  # no ai_regime key at all
    assert "appendix-ai-regime" not in REPORT.plan(run)["sections"]


def test_the_system_card_phrasing_switches_on_whether_artifacts_exist(tmp_path: Path) -> None:
    ctx = REPORT.gather(_run(tmp_path, "bma-estimate-measured"))  # estimate-only: no generation-ai.json
    ctx["data"]["preferences.json"].setdefault("design_constraints", {})["ai_regime"] = {
        "value": {"eu_ai_act_tier": "high_risk", "applies": True}, "chosen_by": "user"}
    assert not ctx["generated"]
    estimate_only = REPORT.render_ai_regime(ctx)
    assert "will record" in estimate_only and "generate the migration artifacts" in estimate_only
    ctx["generated"] = True
    generated = REPORT.render_ai_regime(ctx)
    assert "ai-system-card.md</code> in the migration folder records" in generated


def _regime_ctx(tmp_path: Path, compliance: list[str]):
    ctx = REPORT.gather(_run(tmp_path, "bma-estimate-measured"))
    prefs = ctx["data"]["preferences.json"]
    prefs.setdefault("design_constraints", {})["ai_regime"] = {
        "value": {"eu_ai_act_tier": "high_risk", "applies": True}, "chosen_by": "user"}
    prefs["design_constraints"]["compliance"] = {"value": compliance, "chosen_by": "user"}
    return ctx


def test_high_risk_logging_control_is_a_user_step_when_no_posture_is_designed(tmp_path: Path) -> None:
    # Q1.5 none -> no security posture, so the retention obligation is a step the user takes,
    # not a description of a KMS-encrypted destination that does not exist.
    text = REPORT.render_ai_regime(_regime_ctx(tmp_path, ["none"]))
    assert "step you must take" in text and "security posture" not in text and "Art. 19" in text


def test_high_risk_logging_control_uses_the_posture_when_a_regime_applies(tmp_path: Path) -> None:
    text = REPORT.render_ai_regime(_regime_ctx(tmp_path, ["hipaa"]))
    assert "KMS-encrypted, IAM-restricted destination of the security posture" in text


def test_report_caveats_surface_under_assumptions(tmp_path: Path) -> None:
    ctx = REPORT.gather(_run(tmp_path, "bma-estimate-measured"))
    ctx["data"]["preferences.json"].setdefault("metadata", {})["report_caveats"] = [
        "EU AI Act applicability was not confirmed by the user"]
    assert "EU AI Act applicability was not confirmed by the user" in REPORT.render_assumptions(ctx)


def test_a_minimal_in_scope_run_shows_the_reclassification_note(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    _set_ai_regime(run, "minimal", True)  # applies: true -> in EU scope, minimal risk
    assert "appendix-ai-regime" in REPORT.plan(run)["sections"]
    REPORT.write(run, None)
    text = _html(run)
    assert '<section id="appendix-ai-regime">' in text and "minimal-risk" in text and "Re-classifying" in text


# --------------------------------------------------------------------------- NIST / ISO framework mapping (slice 2)

def test_the_security_appendix_names_the_nist_iso_framework_mapping(tmp_path: Path) -> None:
    # The posture controls are mapped to the NIST AI RMF functions and ISO/IEC 42001, as a governance
    # crosswalk (ai-security-core.md Part 8) — guidance, never a claimed certification.
    ctx = REPORT.gather(_run(tmp_path, "bma-estimate-measured"))
    ctx["data"]["preferences.json"]["design_constraints"]["compliance"]["value"] = ["hipaa"]
    html = REPORT.render_security(ctx)
    assert "Framework mapping" in html and "NIST AI RMF" in html and "ISO/IEC 42001" in html
    for fn in ("Govern", "Measure", "Manage"):
        assert fn in html, fn
    # F1: the mapping is built from the controls actually rendered, each paired with an ISO/IEC
    # 42001 clause — and it must not point the reader at a Part 8 crosswalk file they do not have.
    for control in ("Guardrail", "least-privilege IAM", "model-invocation logging", "VPC endpoint"):
        assert control in html, control
    for clause in ("clause 8", "clause 9.1", "Annex A.6.2"):
        assert clause in html, clause
    assert "Part 8" not in html and "crosswalk" not in html
    assert "not an ISO/IEC 42001 certification" in html  # a mapping, not an attestation


def test_no_compliance_run_shows_no_framework_mapping(tmp_path: Path) -> None:
    # The mapping lives in the security appendix, which a no-regime run never renders: additive, behavior-preserving.
    run = _run(tmp_path, "bma-generate-same-model")  # compliance is ["none"]
    REPORT.write(run, None)
    assert "Framework mapping:" not in _html(run)


def test_a_high_risk_run_names_the_cross_region_residency_obligation(tmp_path: Path) -> None:
    # Slice 2 restates the design-time residency gate as a high-risk obligation with its mitigation.
    text = REPORT.render_ai_regime(_regime_ctx(tmp_path, ["hipaa"]))
    assert "cross-region inference" in text and ("residency" in text or "single-Region" in text)
    assert "in-Region" in text or "disable cross-region inference" in text
    # the regulatory posture intro names the NIST/ISO frameworks without pointing the reader at a
    # Part 8 crosswalk file they do not have (F1)
    assert "informed by the NIST AI RMF" in text and "ISO/IEC 42001" in text
    assert "Part 8" not in text and "crosswalk" not in text


def test_a_limited_risk_run_omits_the_residency_obligation(tmp_path: Path) -> None:
    # Residency is a high-risk obligation; a limited-risk posture must not surface it (additive, tier-gated).
    run = _run(tmp_path, "bma-estimate-measured")
    _set_ai_regime(run, "limited", True)
    REPORT.write(run, None)
    regime = _html(run)
    regime = regime[regime.index('id="appendix-ai-regime"'):]
    assert "Data residency" not in regime


# --------------------------------------------------------------------------- escaping

def test_untrusted_strings_from_the_artifacts_are_escaped(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-generate-mixed")
    _edit(run / "estimation-ai.json", lambda d: d["recommendation"].update(rationale=HOSTILE, migrate_if=HOSTILE))
    _edit(run / "aws-design-ai.json", lambda d: d["design_blocks"][0].update(rationale=HOSTILE))
    _edit(run / "preferences.json", lambda d: d["design_constraints"]["target_region"].update(prompt=HOSTILE))
    _edit(run / "generation-ai.json", lambda d: d["recommendation"]["key_risks"].append(HOSTILE))
    REPORT.write(run, None)
    text = _html(run)
    assert "<script>" not in text and "alert(\"x\")" not in text
    assert text.count("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; &amp; &quot;q&quot; &#x27;s") >= 5
    assert REPORT.check(run)["ok"]


def test_hostile_model_and_workload_ids_are_escaped(tmp_path: Path) -> None:
    ctx = REPORT.gather(_run(tmp_path, "bma-generate-tier-range"))
    design = ctx["data"]["aws-design-ai.json"]
    design["design_blocks"][0]["workload_id"] = HOSTILE
    design["ai_architecture"]["bedrock_models"][0]["source_model_id"] = HOSTILE
    ctx["data"]["estimation-ai.json"]["model_comparison"][0]["model"] = HOSTILE
    ctx["migration_id"] = HOSTILE
    text = REPORT.render(ctx)
    assert "<script>" not in text and '"q"' not in _visible(text).split("</head>")[1]


def test_raw_model_and_call_sites_never_reach_the_report(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-generate-tier-range")
    REPORT.write(run, None)
    profile = json.loads((run / "ai-workload-profile.json").read_text())
    details = [ev.get("detail") for src in profile.get("ai_sources", []) for obs in src.get("model_observations", [])
               for ev in obs.get("evidence", [])]
    assert details and all(details) and not any(d in _html(run) for d in details)


# --------------------------------------------------------------------------- prior hash and the write target

def test_a_fresh_write_succeeds_and_reports_its_hash(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    assert REPORT.plan(run)["state"] == "absent"
    out = REPORT.write(run, None)
    assert out["sha256"] == hashlib.sha256((run / "migration-report.html").read_bytes()).hexdigest() and not out["replaced"]
    plan = REPORT.plan(run)
    assert plan["state"] == "unchanged" and plan["current"] and plan["sha256"] == out["sha256"]
    assert not [p for p in run.iterdir() if p.name.endswith(".tmp")]


@pytest.mark.parametrize("case,code", [("exists_no_hash", "report_exists"), ("stale_hash", "report_hash_mismatch"),
                                       ("hash_no_file", "report_hash_unexpected"), ("symlink", "report_target_invalid"),
                                       ("directory", "report_target_invalid"), ("dangling_symlink", "report_target_invalid")])
def test_every_write_refusal_leaves_the_run_directory_unchanged(tmp_path: Path, case: str, code: str) -> None:
    run = _run(tmp_path, "bma-generate-same-model")
    outside = tmp_path / "outside.html"
    outside.write_text("keep me")
    expected = None
    if case in ("exists_no_hash", "stale_hash"):
        REPORT.write(run, None)
        expected = None if case == "exists_no_hash" else "0" * 64
    elif case == "hash_no_file":
        expected = "a" * 64
    elif case == "symlink":
        (run / "migration-report.html").symlink_to(outside)
    elif case == "dangling_symlink":
        (run / "migration-report.html").symlink_to(tmp_path / "nowhere.html")
    else:
        (run / "migration-report.html").mkdir()
    before = _snapshot(run)
    args = ["write", str(run)] + (["--expected-sha256", expected] if expected else [])
    rc, out = _cli(*args)
    assert rc == 1 and out["error"] == code, out
    assert _snapshot(run) == before
    assert outside.read_text() == "keep me" and not (tmp_path / "nowhere.html").exists()


def test_the_right_hash_replaces_the_report(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    first = REPORT.write(run, None)
    _edit(run / "estimation-ai.json", lambda d: d["recommendation"].update(rationale="A new rationale after Estimate again."))
    plan = REPORT.plan(run)
    assert plan["state"] == "unchanged" and not plan["current"]
    out = REPORT.write(run, plan["sha256"].upper())
    assert out["replaced"] and out["sha256"] != first["sha256"]
    assert "A new rationale after Estimate again." in _html(run) and REPORT.check(run)["ok"]


def test_an_edited_or_foreign_report_is_reported_as_edited(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    (run / "migration-report.html").write_text("<html><body>someone else's report</body></html>")
    assert REPORT.plan(run)["state"] == "edited"
    REPORT.write(run, hashlib.sha256((run / "migration-report.html").read_bytes()).hexdigest())
    (run / "migration-report.html").write_bytes(_html(run).replace("Leadership brief", "Board brief").encode())
    assert REPORT.plan(run)["state"] == "edited"
    (run / "migration-report.html").write_bytes(b"\xff\xfe not utf-8")
    assert REPORT.plan(run)["state"] == "edited"
    assert [e["code"] for e in REPORT.check(run)["errors"]] == ["report_edited"]


def test_a_report_the_os_cannot_read_is_named_in_plan_write_and_check(tmp_path: Path, monkeypatch) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    REPORT.write(run, None)
    original = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self: (_ for _ in ()).throw(PermissionError("denied"))
                        if self.name == "migration-report.html" else original(self))
    for call in (lambda: REPORT.plan(run), lambda: REPORT.write(run, "a" * 64), lambda: REPORT.check(run)):
        with pytest.raises(REPORT.ReportError) as err:
            call()
        assert err.value.code == "report_unreadable"


def test_a_failed_input_check_writes_nothing(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    _edit(run / "estimation-ai.json", lambda d: d["cost_comparison"].update(projected_bedrock_monthly=1.0))
    before = _snapshot(run)
    rc, out = _cli("write", str(run))
    assert rc == 1 and out["error"] == "estimate_invalid"
    assert _snapshot(run) == before


@pytest.mark.parametrize("race,code", [("removed", "artifact_missing"), ("changed", "artifact_changed"), ("usage_unreadable", "artifact_unreadable")])
def test_an_artifact_that_changes_after_the_readiness_check_is_named(tmp_path: Path, monkeypatch, race: str, code: str) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    original = REPORT.readiness.check

    def racing(run_dir: Path, through: str) -> dict:
        result = original(run_dir, through)
        if race == "removed":
            (run_dir / "estimation-ai.json").unlink()
        elif race == "changed":
            _edit(run_dir / "estimation-ai.json", lambda d: d["recommendation"].update(rationale="changed"))
        else:
            monkeypatch.setattr(Path, "read_bytes", lambda self: (_ for _ in ()).throw(PermissionError("denied"))
                                if self.name == "openai-usage-profile.json" else original_read(self))
        return result

    original_read = Path.read_bytes
    monkeypatch.setattr(REPORT.readiness, "check", racing)
    with pytest.raises(REPORT.ReportError) as err:
        REPORT.write(run, None)
    assert err.value.code == code and not (run / "migration-report.html").exists()


def test_usage_profiles_are_inputs(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    assert "openai-usage-profile.json" in REPORT.plan(run)["inputs"]


@pytest.mark.parametrize("failing", ["mkstemp", "replace"])
def test_a_failed_write_is_named_and_keeps_the_old_report(tmp_path: Path, monkeypatch, failing: str) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    sha = REPORT.write(run, None)["sha256"]
    _edit(run / "estimation-ai.json", lambda d: d["recommendation"].update(rationale="changed"))
    before = _snapshot(run)

    def boom(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(REPORT.tempfile if failing == "mkstemp" else REPORT.os, failing, boom)
    with pytest.raises(REPORT.ReportError) as err:
        REPORT.write(run, sha)
    assert err.value.code == "report_write_failed" and _snapshot(run) == before


def test_an_incomplete_estimate_writes_nothing(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    _edit(run / ".phase-status.json", lambda d: d["phases"].update(estimate="in_progress"))
    rc, out = _cli("plan", str(run))
    assert rc == 1 and out["error"] == "phase_incomplete"


# --------------------------------------------------------------------------- check

def _mutated(run: Path, change) -> list[str]:
    (run / "migration-report.html").write_text(change(_html(run)), encoding="utf-8")
    result = REPORT.check(run)
    assert not result["ok"]
    return [e["code"] for e in result["errors"]]


def _section_span(text: str, sid: str) -> str:
    return re.search(rf'<section id="{sid}">.*?</section>\n?', text, re.S).group(0)


def test_check_names_a_deleted_section(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-generate-mixed")
    REPORT.write(run, None)
    assert "report_section_missing" in _mutated(run, lambda t: t.replace(_section_span(t, "exec-risks"), ""))


def test_check_names_a_duplicated_section(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-generate-mixed")
    REPORT.write(run, None)
    assert _mutated(run, lambda t: t.replace(_section_span(t, "appendix-ai"), _section_span(t, "appendix-ai") * 2)) == ["report_section_duplicate"]


def test_check_names_an_edited_section(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-generate-mixed")
    REPORT.write(run, None)
    assert _mutated(run, lambda t: t.replace("Migrate if", "Move if", 1)) == ["report_edited"]


def test_check_names_a_broken_contents_link(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-generate-mixed")
    REPORT.write(run, None)
    assert _mutated(run, lambda t: t.replace('href="#exec-risks"', 'href="#exec-risk"')) == ["report_toc_broken"]


def test_check_names_a_report_whose_inputs_changed(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-generate-mixed")
    REPORT.write(run, None)
    _edit(run / "estimation-ai.json", lambda d: d["recommendation"].update(stay_if="A changed reason."))
    assert [e["code"] for e in REPORT.check(run)["errors"]] == ["report_stale"]


def test_check_names_an_untouched_report_stale_when_a_section_is_added(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    opportunities = json.loads((run / "estimation-ai.json").read_text())["optimization_opportunities"]
    _edit(run / "estimation-ai.json", lambda d: d.update(optimization_opportunities=[]))
    REPORT.write(run, None)
    assert "exec-optimization" not in REPORT.plan(run)["sections"]
    _edit(run / "estimation-ai.json", lambda d: d.update(optimization_opportunities=opportunities))
    assert REPORT.plan(run)["state"] == "unchanged"
    assert [e["code"] for e in REPORT.check(run)["errors"]] == ["report_stale"]


# --------------------------------------------------------------------------- the Bedrock model-access section (PR 3 of #933)

def _access(run: Path, *targets: dict, status: str, design_sha256: str | ... = ...) -> None:
    # Record the sha256 of the current aws-design-ai.json as design_sha256 so section_state treats
    # the result as current; a result for an older design renders the gate. Pass design_sha256
    # explicitly to simulate a result for a different/earlier design.
    sha = hashlib.sha256((run / "aws-design-ai.json").read_bytes()).hexdigest() if design_sha256 is ... else design_sha256
    (run / "access-readiness.json").write_text(json.dumps({
        "ok": True, "check": "access", "status": status, "design_region": "us-east-1",
        "availability_region": "us-east-1", "design_sha256": sha, "availability_read": True, "targets": list(targets)}))


def _target(source: str, aws: str, status: str, detail: str) -> dict:
    return {"source_model_id": source, "aws_model_id": aws, "foundation_model_id": aws.split(".", 1)[-1],
            "endpoint": "bedrock-runtime", "status": status, "detail": detail, "availability": None}


def test_access_section_is_a_go_live_gate_when_the_check_has_not_run(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")  # no access-readiness.json in the fixture
    assert not (run / "access-readiness.json").exists()
    REPORT.write(run, None)
    section = _section_span(_html(run), "exec-access")
    assert "Model access has not been verified for this run" in section
    assert "access is approved separately from quota" in section
    assert "Reachable now" not in section  # the gate never implies a model is reachable
    assert '<a href="#exec-access">' in _html(run)  # and it is linked in the contents


def test_access_section_shows_each_models_status_when_the_check_has_run(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    _access(run,
            _target("gpt-4o", "us.anthropic.claude-sonnet-5", "enabled", "Reachable: the Region serves it."),
            _target("gpt-4-turbo", "us.anthropic.claude-opus-4-5", "needs_account_access",
                    "Bedrock reports this model as not authorized for the account (authorizationStatus NOT_AUTHORIZED)."),
            status="needs_account_access")
    REPORT.write(run, None)
    section = _section_span(_html(run), "exec-access")
    assert "Model access readiness" in section  # the table caption
    assert "<code>us.anthropic.claude-sonnet-5</code>" in section and "Reachable now" in section
    assert "<code>us.anthropic.claude-opus-4-5</code>" in section and "Request account access from AWS" in section
    assert "Overall: Request account access from AWS" in section  # the most serious status
    # and it still passes both report-ai.py check and the plugin validator under the bedrock profile
    code, out = _cli("check", str(run))
    assert code == 0 and out["ok"], out
    proc = subprocess.run([sys.executable, str(PLUGIN_VALIDATOR), str(run / "migration-report.html"), "--mode", "ai_only",
                           "--profile", "bedrock", "--estimation-ai", str(run / "estimation-ai.json"), "--migration-dir", str(run)],
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_access_section_falls_back_to_the_gate_when_the_readiness_is_for_a_different_design(tmp_path: Path) -> None:
    """access-readiness.json for an earlier or different design (design_sha256 does not match this run's
    aws-design-ai.json) must never be read as covering this one: render the go-live gate instead of a
    stale Reachable-now."""
    run = _run(tmp_path, "bma-estimate-measured")
    _access(run, _target("gpt-4o", "us.anthropic.claude-sonnet-5", "enabled", "Reachable."), status="enabled",
            design_sha256="0" * 64)
    REPORT.write(run, None)
    section = _section_span(_html(run), "exec-access")
    assert "Model access has not been verified for this run" in section and "Reachable now" not in section


def test_a_change_to_access_readiness_makes_the_report_stale(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    _access(run, _target("gpt-4o", "us.anthropic.claude-sonnet-5", "enabled", "Reachable."), status="enabled")
    REPORT.write(run, None)
    assert REPORT.check(run)["ok"] is True
    _access(run, _target("gpt-4o", "us.anthropic.claude-sonnet-5", "needs_explicit_enable", "Not enabled yet."), status="needs_explicit_enable")
    assert [e["code"] for e in REPORT.check(run)["errors"]] == ["report_stale"]


def test_a_design_change_renders_the_gate_in_the_ai_report_not_the_old_models_table(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    _access(run, _target("gpt-4o", "us.anthropic.claude-sonnet-5", "enabled", "Reachable."), status="enabled")
    # access-readiness.json now carries design_sha256 for the CURRENT aws-design-ai.json; changing
    # the design after that (a re-run of Design, or a --map result with no design_sha256 at all)
    # must drop back to the gate rather than keep showing the old design's model as reachable.
    _edit(run / "aws-design-ai.json", lambda d: d.update(timestamp="2026-12-10T00:00:00Z"))
    REPORT.write(run, None)
    section = _section_span(_html(run), "exec-access")
    assert "Model access has not been verified for this run" in section
    assert "us.anthropic.claude-sonnet-5" not in section
    assert "Reachable now" not in section


@pytest.mark.parametrize("bad", [
    '{"ok": true, "check": "quota", "status": "enough"}',
    "{not json",
    '{"ok": false, "check": "access"}',
    '{"ok": true, "check": "access", "status": "enabled", "targets": {"a": 1}}',  # targets not a list
    '{"ok": true, "check": "access", "status": "enabled", "targets": ["oops"]}',  # non-object target entry
], ids=["wrong-check", "not-json", "not-ok", "targets-not-list", "non-object-target"])
def test_a_malformed_access_file_falls_back_to_the_gate_not_a_crash(tmp_path: Path, bad: str) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    (run / "access-readiness.json").write_text(bad)
    code, out = _cli("write", str(run))
    assert code == 0 and out["ok"], out
    assert "Model access has not been verified for this run" in _section_span(_html(run), "exec-access")


def test_exec_access_is_required_only_under_the_bedrock_profile(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    REPORT.write(run, None)
    stripped = _html(run).replace(_section_span(_html(run), "exec-access"), "").replace('<li><a href="#exec-access">Bedrock model access</a></li>', "")
    report = tmp_path / "stripped.html"
    report.write_text(stripped, encoding="utf-8")
    base = [sys.executable, str(PLUGIN_VALIDATOR), str(report), "--mode", "ai_only",
            "--estimation-ai", str(run / "estimation-ai.json"), "--migration-dir", str(run)]
    with_profile = subprocess.run(base + ["--profile", "bedrock"], capture_output=True, text=True)
    assert with_profile.returncode == 1 and "exec-access" in with_profile.stdout + with_profile.stderr
    without_profile = subprocess.run(base, capture_output=True, text=True)  # plain ai_only (other skills) does not require it
    assert without_profile.returncode == 0, without_profile.stderr


def test_check_without_a_report(tmp_path: Path) -> None:
    rc, out = _cli("check", str(_run(tmp_path, "bma-estimate-measured")))
    assert rc == 1 and out["error"] == "report_not_found"


# --------------------------------------------------------------------------- reruns and combined runs

def test_rerun_after_estimate_again_drops_the_generate_rows(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-generate-tier-range")
    REPORT.write(run, None)
    assert "Generated migration artifacts" in _html(run) and "ai-migration/routes/" in _html(run)
    _edit(run / ".phase-status.json", lambda d: (d["phases"].update(generate="pending"), d.update(run_mode="decide")))
    shutil.rmtree(run / "ai-migration")
    _edit(run / "estimation-ai.json", lambda d: d["recommendation"].update(rationale="Estimated again on the high band."))
    plan = REPORT.plan(run)
    assert plan["state"] == "unchanged" and not plan["current"] and not plan["generated"]
    REPORT.write(run, plan["sha256"])
    text = _html(run)
    assert "Generated migration artifacts" not in text and "ai-migration/routes/" not in text
    assert "No migration artifacts were generated in this run." in text and "Estimated again on the high band." in text
    assert REPORT.check(run)["ok"]


def test_a_generate_run_left_on_disk_after_a_reset_is_not_rendered(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-generate-same-model")
    _edit(run / ".phase-status.json", lambda d: d["phases"].update(generate="pending"))
    REPORT.write(run, None)
    assert "No migration artifacts were generated in this run." in _html(run)


@pytest.mark.parametrize("marker", ["initiated_by", "host_answers"])
def test_a_combined_run_gets_no_report(tmp_path: Path, marker: str) -> None:
    run = _run(tmp_path, "bma-estimate-measured", **({"initiated_by": "GCP_TO_AWS"} if marker == "initiated_by" else {}))
    if marker == "host_answers":
        (run / "host-answers.json").write_text(json.dumps({"host_skill": "gcp-to-aws", "infrastructure_moves": True,
                                                           "stop_after": "estimate", "design_constraints": {}}))
    before = _snapshot(run)
    for command in ("plan", "write", "check"):
        rc, out = _cli(command, str(run))
        assert rc == 1 and out["error"] == "combined_run", (command, out)
    assert _snapshot(run) == before


@pytest.mark.parametrize("initiated_by", [None, "GCP_TO_AWS"])
def test_a_combined_run_that_asked_for_generate_gets_no_report(tmp_path: Path, initiated_by: str | None) -> None:
    run = _run(tmp_path, "bma-generate-same-model", **({"initiated_by": initiated_by} if initiated_by else {}))
    (run / "host-answers.json").write_text(json.dumps({"host_skill": "gcp-to-aws", "infrastructure_moves": True,
                                                       "stop_after": "generate", "design_constraints": {}}))
    before = _snapshot(run)
    for command in ("plan", "write", "check"):
        rc, out = _cli(command, str(run))
        assert rc == 1 and out["error"] == "combined_run", (command, out)
    assert _snapshot(run) == before


def test_another_skills_run_is_refused(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-estimate-measured")
    _edit(run / ".phase-status.json", lambda d: d.update(migration_id="gcp-1116-1900"))
    rc, out = _cli("plan", str(run))
    assert rc == 1 and out["error"] == "not_this_skill"


# --------------------------------------------------------------------------- docs

def test_skill_runs_the_report_after_estimate_and_generate_but_never_in_a_combined_run() -> None:
    step4 = SKILL.split("## Step 4: Estimate")[1].split("## Step 5")[0]
    step5 = SKILL.split("## Step 5: Generate")[1]
    for step in (step4, step5):
        assert "references/phases/report/report-ai.md" in step
    combined = step4.split("In a combined run")[1].split(".")[0]
    assert "report" not in combined
    assert "never written in a combined run" in SKILL and "Never in a combined run" in DOC


def test_the_readiness_contract_says_the_report_is_not_an_artifact() -> None:
    assert "`artifacts` never lists `migration-report.html`" in SKILL.split("## Definitions")[0]


def test_step_0_offers_the_report_on_a_completed_run() -> None:
    step0 = SKILL.split("## Step 0")[1].split("## Step 1")[0]
    for rule in ("6. ", "7. "):
        line = step0.split(f"\n{rule}")[1].split("\n")[0]
        assert "report-ai.py plan" in line, rule


def test_the_report_doc_names_every_error_code_the_script_emits() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    codes = set(re.findall(r'ReportError\("([a-z_]+)"', source)) | set(re.findall(r'"code": "([a-z_]+)"', source))
    assert codes and all(f"`{code}`" in DOC for code in codes), sorted(c for c in codes if f"`{c}`" not in DOC)


def test_error_codes_are_fixed_identifiers() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    assert not re.search(r'ReportError\(f"', source) and not re.search(r'"code": f"', source)


def test_the_report_is_not_a_readiness_artifact(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-generate-same-model")
    REPORT.write(run, None)
    ready = REPORT.readiness.check(run, "generate")
    assert "migration-report.html" not in ready["artifacts"]


# --------------------------------------------------------------------------- host-section: the AI appendix block in a host report
HOST_REPORT = ('<!DOCTYPE html>\n<html lang="en">\n<body>\n<main>\n<nav class="toc"><ul>\n    <li><a href="#appendix-costs">Appendix B</a></li>\n'
               '    <li><a href="#appendix-artifacts">Appendix E</a></li>\n</ul></nav>\n<section id="appendix-costs">\n<h2>Appendix B</h2>\n'
               '</section>\n<section id="appendix-artifacts">\n<h2>Appendix E</h2>\n</section>\n</main>\n</body>\n</html>\n')
HOST_NOTE = "<p>Re-index the vector store after cutover.</p>"
WITH_SECTION = HOST_REPORT.replace('    <li><a href="#appendix-artifacts">', '    <li><a href="#appendix-ai">Appendix D</a></li>\n    <li><a href="#appendix-artifacts">') \
    .replace('<section id="appendix-artifacts">', f'<section id="appendix-ai">\n<h2>Appendix D — AI Migration</h2>\n{HOST_NOTE}\n</section>\n<section id="appendix-artifacts">')
BLOCK = re.compile(r'<div class="bma-ai-sections"([^>]*)>\n(.*?)\n</div>', re.S)
# A later section with its own <div>, so a block removal that runs past the block has something to take.
WITH_FILES = WITH_SECTION.replace("<h2>Appendix E</h2>\n", '<h2>Appendix E</h2>\n<div class="files">\n<p>main.tf</p>\n</div>\n')
PLACEHOLDER = '<!-- <section id="appendix-ai"> when AI artifacts exist -->\n'


def _host(tmp_path: Path, fixture: str, report: str | None = HOST_REPORT, change=None, name: str = "1204-0855") -> Path:
    """A host skill's run directory: the two AI files, the handoff record of their SHA-256, and the host's report."""
    host = tmp_path / name
    host.mkdir(parents=True)
    for file in REPORT.HOST_INPUTS:
        shutil.copy(FIXTURES / fixture / file, host / file)
    if change:
        change(host)
    (host / "ai-handoff.json").write_text(json.dumps({"status": "assessment_completed", "artifacts": {
        file: hashlib.sha256((host / file).read_bytes()).hexdigest() for file in REPORT.HOST_INPUTS}}))
    if report is not None:
        (host / "migration-report.html").write_text(report, encoding="utf-8")
    return host


def _block(host: Path) -> tuple[dict, str]:
    (found,) = BLOCK.finditer(_html(host))
    return dict(re.findall(r'(data-[a-z0-9-]+)="([^"]*)"', found.group(1))), found.group(2)


def test_the_standalone_report_and_a_host_report_take_the_ai_tables_from_one_builder(tmp_path: Path, monkeypatch) -> None:
    run, host = _run(tmp_path, "bma-generate-mixed"), _host(tmp_path, "bma-generate-mixed")
    monkeypatch.setattr(REPORT, "ai_body", lambda ctx: "<p>one-builder-sentinel</p>")
    assert "<p>one-builder-sentinel</p>" in REPORT.render(REPORT.gather(run))
    assert REPORT.host_section(host)["state"] == "inserted"
    assert _block(host)[1] == "<p>one-builder-sentinel</p>"


@pytest.mark.parametrize("fixture", ESTIMATE_FIXTURES + GENERATE_FIXTURES)
def test_the_host_block_is_byte_identical_to_the_standalone_appendix(tmp_path: Path, fixture: str) -> None:
    run, host = _run(tmp_path, fixture), _host(tmp_path, fixture)
    REPORT.write(run, None)
    out = REPORT.host_section(host)
    standalone = _html(run).split('<section id="appendix-ai">\n<h2>Models and workloads</h2>\n', 1)[1].split("\n</section>", 1)[0]
    attrs, body = _block(host)
    assert body == standalone
    assert attrs["data-block-sha256"] == out["block_sha256"] == hashlib.sha256(body.encode("utf-8")).hexdigest()
    assert {attrs["data-aws-design-ai-sha256"], attrs["data-estimation-ai-sha256"]} == set(out["inputs"].values())
    assert "</div>" not in body and "<section" not in body and "<style" not in body and " class=" not in body


def test_host_section_is_reproducible_byte_for_byte(tmp_path: Path) -> None:
    first, second = _host(tmp_path / "a", "bma-generate-mixed"), _host(tmp_path / "b", "bma-generate-mixed")
    assert [_cli("host-section", str(first))[1]["state"] for _ in range(2)] == ["inserted", "unchanged"]
    once = (first / "migration-report.html").read_bytes()
    assert _cli("host-section", str(second)) == (0, {**_cli("host-section", str(first))[1], "state": "inserted"})
    assert (second / "migration-report.html").read_bytes() == once == (first / "migration-report.html").read_bytes()


def test_host_section_creates_the_section_and_its_contents_link_when_the_report_has_none(tmp_path: Path) -> None:
    host = _host(tmp_path, "bma-generate-mixed")
    REPORT.host_section(host)
    text = _html(host)
    assert text.count('<section id="appendix-ai">\n<h2>Appendix D — AI Migration</h2>\n<div class="bma-ai-sections"') == 1
    assert text.index('<section id="appendix-costs">') < text.index('<section id="appendix-ai">') < text.index('<section id="appendix-artifacts">')
    assert '    <li><a href="#appendix-ai">Appendix D — AI Migration</a></li>\n    <li><a href="#appendix-artifacts">' in text
    assert text.count('href="#appendix-ai"') == 1
    assert BLOCK.sub("", text).replace('<section id="appendix-ai">\n<h2>Appendix D — AI Migration</h2>\n\n</section>\n', "") \
        .replace('    <li><a href="#appendix-ai">Appendix D — AI Migration</a></li>\n', "") == HOST_REPORT


def test_host_section_keeps_what_the_host_wrote_in_the_section_and_replaces_an_old_block(tmp_path: Path) -> None:
    host = _host(tmp_path, "bma-generate-mixed", WITH_SECTION)
    assert REPORT.host_section(host)["state"] == "inserted"
    text = _html(host)
    assert f'<h2>Appendix D — AI Migration</h2>\n<div class="bma-ai-sections"' in text and f"</div>\n{HOST_NOTE}\n</section>" in text
    assert text.count('href="#appendix-ai"') == 1 and text.count("<section id=\"appendix-ai\"") == 1
    assert BLOCK.sub("", text).replace("</h2>\n\n", "</h2>\n") == WITH_SECTION
    body = _block(host)[1]
    (host / "migration-report.html").write_text(text.replace(body, body.replace("Model mapping", "Model map")), encoding="utf-8")
    assert REPORT.host_section(host)["state"] == "replaced"
    assert _html(host) == text and len(BLOCK.findall(text)) == 1


@pytest.mark.parametrize(("old", "new"), [
    ('<section id="appendix-artifacts">', '<section class="appendix" id="appendix-artifacts">'),
    ('<section id="appendix-artifacts">', "<section id='appendix-artifacts' class=\"appendix\">"),
    ('    <li><a href="#appendix-artifacts">', '    <li class="toc-item"><a class="toc-link" href="#appendix-artifacts">'),
    ('    <li><a href="#appendix-artifacts">', "    <li>\n      <a href='#appendix-artifacts'>"),
])
def test_host_section_places_the_section_and_link_when_the_host_tags_carry_other_attributes(tmp_path: Path, old: str, new: str) -> None:
    assert HOST_REPORT.count(old) == 1
    host = _host(tmp_path, "bma-generate-mixed", HOST_REPORT.replace(old, new))
    assert REPORT.host_section(host)["contents_link"] is True
    text = _html(host)
    assert text.index('id="appendix-costs"') < text.index('<section id="appendix-ai">') < text.index("<section", text.index('<section id="appendix-ai">') + 1)
    assert text.index('<section id="appendix-ai">') < text.index("appendix-artifacts", text.index("</nav>"))
    assert text.count('<li><a href="#appendix-ai">Appendix D — AI Migration</a></li>\n') == 1
    assert text.index('href="#appendix-ai"') < text.index("#appendix-artifacts")


def test_host_section_says_when_the_contents_list_has_no_link_to_the_section(tmp_path: Path) -> None:
    bare = HOST_REPORT.replace('    <li><a href="#appendix-artifacts">Appendix E</a></li>\n', "")
    host = _host(tmp_path, "bma-generate-mixed", bare)
    assert [REPORT.host_section(host)[key] for key in ("state", "contents_link")] == ["inserted", False]
    assert REPORT.host_section(host)["contents_link"] is False and 'href="#appendix-ai"' not in _html(host)
    linked = _host(tmp_path / "linked", "bma-generate-mixed", WITH_SECTION)
    assert REPORT.host_section(linked)["contents_link"] is True


@pytest.mark.parametrize("fixture", ESTIMATE_FIXTURES + GENERATE_FIXTURES)
def test_the_ai_appendix_gives_the_token_volume_and_a_period_only_after_a_figure(tmp_path: Path, fixture: str) -> None:
    ctx = REPORT.gather(_run(tmp_path, fixture))
    body = REPORT.ai_body(ctx)
    assert REPORT._volume(ctx["data"]["estimation-ai.json"]) in body.split("<table>", 1)[0]
    assert not re.search(r"(Price unavailable|Unknown) a month", body), body
    summary = body.split("\n")[1]
    assert summary.count(" a month") >= summary.count("$") - summary.count(" to $") >= 0


def test_the_cost_line_names_a_missing_price_without_a_period(tmp_path: Path) -> None:
    body = REPORT.ai_body(REPORT.gather(_run(tmp_path, "bma-generate-mixed")))
    assert "Estimated Bedrock cost: Price unavailable, with <code>openai.gpt-5.5</code> as the main model." in body
    assert REPORT._monthly("$20") == "$20 a month" and REPORT._monthly("from $3") == "from $3 a month" and REPORT._monthly("Unknown") == "Unknown"


@pytest.mark.parametrize("case", ["no_handoff", "deferred", "no_ai_files"])
def test_host_section_writes_nothing_without_an_ai_track(tmp_path: Path, case: str) -> None:
    host = _host(tmp_path, "bma-generate-mixed")
    if case == "no_handoff":
        (host / "ai-handoff.json").unlink()
    elif case == "deferred":
        (host / "ai-handoff.json").write_text(json.dumps({"status": "deferred", "reason": "bma_absent"}))
    else:
        for file in REPORT.HOST_INPUTS:
            (host / file).unlink()
    before = _snapshot(host)
    assert _cli("host-section", str(host)) == (0, {"ok": True, "state": "no_ai_track", "report": "migration-report.html"})
    assert _snapshot(host) == before


def _break(host: Path, case: str) -> None:
    report, handoff = host / "migration-report.html", host / "ai-handoff.json"
    if case == "report_not_found":
        report.unlink()
    elif case == "report_target_invalid":
        report.rename(host / "elsewhere.html")
        report.symlink_to("elsewhere.html")
    elif case == "report_unreadable":
        report.write_bytes(b"\xff\xfe not utf-8")
    elif case == "artifact_missing":
        (host / "estimation-ai.json").unlink()
    elif case == "artifact_unreadable":
        (host / "estimation-ai.json").write_text("{not json")
    elif case == "artifact_changed":
        _edit(host / "estimation-ai.json", lambda d: d.update(timestamp="2030-01-01T00:00:00Z"))
    elif case == "artifacts_not_an_object":
        handoff.write_text(json.dumps({"status": "assessment_completed", "artifacts": "aws-design-ai.json"}))
    elif case == "handoff_a_list":
        handoff.write_text("[]")
    elif case == "handoff_not_json":
        handoff.write_text("{not json")
    elif case == "handoff_too_deep":
        handoff.write_text("[" * 100000)
    elif case == "block_without_a_closing_tag":
        report.write_text(WITH_FILES.replace(HOST_NOTE, f'<div class="bma-ai-sections" data-block-sha256="0">\n<p>Old tables</p>\n{HOST_NOTE}'), encoding="utf-8")
    elif case == "report_section_duplicate":
        report.write_text(WITH_SECTION.replace("</main>", '<section id="appendix-ai">\n<h2>Again</h2>\n</section>\n</main>'), encoding="utf-8")


@pytest.mark.parametrize("case,code", [
    ("report_not_found", "report_not_found"), ("report_target_invalid", "report_target_invalid"), ("report_unreadable", "report_unreadable"),
    ("artifact_missing", "artifact_missing"), ("artifact_unreadable", "artifact_unreadable"), ("artifact_changed", "artifact_changed"),
    ("artifacts_not_an_object", "artifact_changed"), ("handoff_a_list", "handoff_unreadable"), ("handoff_not_json", "handoff_unreadable"),
    ("handoff_too_deep", "handoff_unreadable"), ("report_section_duplicate", "report_section_duplicate"),
    ("block_without_a_closing_tag", "report_block_malformed")])
def test_every_host_section_refusal_is_named_and_leaves_the_run_directory_unchanged(tmp_path: Path, case: str, code: str) -> None:
    host = _host(tmp_path, "bma-generate-mixed")
    _break(host, case)
    before = _snapshot(host)
    rc, out = _cli("host-section", str(host))
    assert rc == 1 and out["ok"] is False and out["error"] == code and out["detail"], out
    assert _snapshot(host) == before


def test_an_ai_file_shape_the_tables_cannot_read_is_a_named_error_in_host_section(tmp_path: Path) -> None:
    host = _host(tmp_path, "bma-generate-mixed", change=lambda d: _edit(d / "aws-design-ai.json", lambda doc: doc.update(design_blocks="none")))
    before = _snapshot(host)
    rc, out = _cli("host-section", str(host))
    assert rc == 1 and out["error"] == "report_render_failed" and "aws-design-ai.json" in out["detail"], out
    assert _snapshot(host) == before


def test_host_section_refuses_a_report_that_changes_while_the_block_is_written(tmp_path: Path, monkeypatch) -> None:
    host = _host(tmp_path, "bma-generate-mixed")
    place = REPORT._place

    def racing(text: str, block: str) -> str:
        (host / "migration-report.html").write_text(HOST_REPORT + "<!-- the host wrote again -->", encoding="utf-8")
        return place(text, block)
    monkeypatch.setattr(REPORT, "_place", racing)
    with pytest.raises(REPORT.ReportError) as caught:
        REPORT.host_section(host)
    assert caught.value.code == "report_hash_mismatch"
    assert _html(host) == HOST_REPORT + "<!-- the host wrote again -->" and sorted(p.name for p in host.iterdir()) == sorted(
        ["ai-handoff.json", "migration-report.html", *REPORT.HOST_INPUTS])


def test_untrusted_strings_are_escaped_in_the_host_block(tmp_path: Path) -> None:
    def hostile(host: Path) -> None:
        _edit(host / "aws-design-ai.json", lambda d: (d["ai_architecture"]["bedrock_models"][0].update(source_model_id=HOSTILE),
                                                      d["design_blocks"][0].update(rationale=HOSTILE)))
    host = _host(tmp_path, "bma-generate-mixed", change=hostile)
    assert REPORT.host_section(host)["state"] == "inserted"
    body = _block(host)[1]
    assert body.count(REPORT.e(HOSTILE)) == 2 and "<script" not in body and HOSTILE not in _html(host)


def _indent_block(text: str) -> str:
    (found,) = BLOCK.finditer(text)
    return text.replace(found.group(0), "\n".join("  " + line for line in found.group(0).split("\n")))


@pytest.mark.parametrize("damage", [
    _indent_block,
    lambda text: text.replace(f"\n</div>\n{HOST_NOTE}", f"\n  </div>\n{HOST_NOTE}"),
], ids=["block_indented", "closing_tag_indented"])
def test_replacing_a_reformatted_block_changes_nothing_outside_it(tmp_path: Path, damage) -> None:
    host = _host(tmp_path, "bma-generate-mixed", WITH_FILES)
    assert REPORT.host_section(host)["state"] == "inserted"
    text = _html(host)
    assert BLOCK.sub("", text).replace("</h2>\n\n<p>", "</h2>\n<p>") == WITH_FILES
    assert damage(text) != text
    (host / "migration-report.html").write_text(damage(text), encoding="utf-8")
    assert any("was edited after it was written" in line for line in VALIDATOR._validate_ai_block(_html(host), host, "full"))
    assert REPORT.host_section(host)["state"] == "replaced"
    assert _html(host) == text and VALIDATOR._validate_ai_block(text, host, "full") == []


def test_a_block_whose_closing_tag_was_removed_is_refused_and_the_later_sections_stay(tmp_path: Path) -> None:
    host = _host(tmp_path, "bma-generate-mixed", WITH_FILES)
    REPORT.host_section(host)
    broken = _html(host).replace(f"\n</div>\n{HOST_NOTE}", f"\n{HOST_NOTE}")
    (host / "migration-report.html").write_text(broken, encoding="utf-8")
    assert "no closing tag inside its section" in VALIDATOR._validate_ai_block(broken, host, "full")[0]
    before = _snapshot(host)
    rc, out = _cli("host-section", str(host))
    assert rc == 1 and out["error"] == "report_block_malformed", out
    assert _snapshot(host) == before and '<div class="files">\n<p>main.tf</p>\n</div>' in _html(host)


def test_host_section_skips_a_commented_out_section_tag_before_the_real_section(tmp_path: Path) -> None:
    host = _host(tmp_path, "bma-generate-mixed", WITH_SECTION.replace('<section id="appendix-ai">', PLACEHOLDER + '<section id="appendix-ai">'))
    assert REPORT.host_section(host)["state"] == "inserted"
    text = _html(host)
    assert f'{PLACEHOLDER}<section id="appendix-ai">\n<h2>Appendix D — AI Migration</h2>\n<div class="bma-ai-sections"' in text
    assert VALIDATOR._validate_ai_block(text, host, "full") == [] and REPORT.host_section(host)["state"] == "unchanged"


def test_host_section_creates_the_section_when_the_report_has_only_a_commented_out_tag(tmp_path: Path) -> None:
    artifacts = '<section id="appendix-artifacts">\n<h2>Appendix E</h2>\n</section>'
    host = _host(tmp_path, "bma-generate-mixed", HOST_REPORT.replace(artifacts, PLACEHOLDER + artifacts))
    assert REPORT.host_section(host) | {"inputs": 0, "block_sha256": 0} == {
        "ok": True, "state": "inserted", "report": "migration-report.html", "contents_link": True, "inputs": 0, "block_sha256": 0,
        "blocks": {"risks": {"state": "no_section"}, "glossary": {"state": "no_section"}}}
    text = _html(host)
    assert f'{PLACEHOLDER}<section id="appendix-ai">\n<h2>Appendix D — AI Migration</h2>\n<div class="bma-ai-sections"' in text
    assert f"</div>\n</section>\n{artifacts}" in text and text.count('href="#appendix-ai"') == 1
    assert VALIDATOR._validate_ai_block(text, host, "full") == [] and REPORT.host_section(host)["state"] == "unchanged"


def test_host_section_links_the_section_when_the_contents_entries_share_a_line(tmp_path: Path) -> None:
    one_line = HOST_REPORT.replace('</li>\n    <li><a href="#appendix-artifacts">', '</li><li><a href="#appendix-artifacts">')
    assert one_line != HOST_REPORT
    host = _host(tmp_path, "bma-generate-mixed", one_line)
    assert REPORT.host_section(host)["contents_link"] is True
    text = _html(host)
    assert '</li><li><a href="#appendix-ai">Appendix D — AI Migration</a></li><li><a href="#appendix-artifacts">' in text
    assert VALIDATOR._validate_ai_block(text, host, "full") == []


def test_a_body_link_is_not_the_contents_entry_and_host_section_adds_the_entry(tmp_path: Path) -> None:
    body_link = '<p>See <a href="#appendix-ai">the AI appendix</a>.</p>\n'
    host = _host(tmp_path, "bma-generate-mixed", WITH_SECTION)
    REPORT.host_section(host)
    text, link = _html(host), '    <li><a href="#appendix-ai">Appendix D</a></li>\n'
    assert text.count(link) == 1
    moved = text.replace(link, "").replace('<section id="appendix-costs">\n<h2>Appendix B</h2>\n', '<section id="appendix-costs">\n<h2>Appendix B</h2>\n' + body_link)
    assert body_link in moved
    (host / "migration-report.html").write_text(moved, encoding="utf-8")
    errors = VALIDATOR._validate_ai_block(moved, host, "full")
    assert len(errors) == 1 and "the contents list has no link to the AI appendix (#appendix-ai)" in errors[0], errors
    assert [REPORT.host_section(host)[key] for key in ("state", "contents_link")] == ["replaced", True]
    assert _html(host) == moved.replace('    <li><a href="#appendix-artifacts">', '    <li><a href="#appendix-ai">Appendix D — AI Migration</a></li>\n    <li><a href="#appendix-artifacts">')
    assert VALIDATOR._validate_ai_block(_html(host), host, "full") == [] and REPORT.host_section(host)["state"] == "unchanged"


def test_host_section_does_not_count_a_body_link_as_the_contents_link(tmp_path: Path) -> None:
    # The contents list has no entry to put the link before, so none is added, and a body link does not stand in for it.
    bare = HOST_REPORT.replace('    <li><a href="#appendix-artifacts">Appendix E</a></li>\n', "")
    bare = bare.replace("<h2>Appendix B</h2>\n", '<h2>Appendix B</h2>\n<p>See <a href="#appendix-ai">the AI appendix</a>.</p>\n')
    host = _host(tmp_path, "bma-generate-mixed", bare)
    assert REPORT.host_section(host)["contents_link"] is False


@pytest.mark.parametrize(("before", "after"), [("<!-- ", " -->"), ("<template>", "</template>")])
def test_host_section_replaces_a_block_the_browser_does_not_render(tmp_path: Path, before: str, after: str) -> None:
    host = _host(tmp_path, "bma-generate-mixed", WITH_SECTION)
    REPORT.host_section(host)
    text = _html(host)
    (found,) = BLOCK.finditer(text)
    hidden = text.replace(found.group(0), before + found.group(0) + after)
    (host / "migration-report.html").write_text(hidden, encoding="utf-8")
    errors = VALIDATOR._validate_ai_block(hidden, host, "full")
    assert len(errors) == 1 and "found 0" in errors[0], errors
    assert REPORT.host_section(host)["state"] == "replaced"
    assert VALIDATOR._validate_ai_block(_html(host), host, "full") == [] and len(BLOCK.findall(_html(host))) == 1


def test_a_removed_contents_link_fails_the_validator_and_host_section_puts_it_back(tmp_path: Path) -> None:
    host = _host(tmp_path, "bma-generate-mixed", WITH_SECTION)
    REPORT.host_section(host)
    text, link = _html(host), '    <li><a href="#appendix-ai">Appendix D</a></li>\n'
    assert text.count(link) == 1
    (host / "migration-report.html").write_text(text.replace(link, ""), encoding="utf-8")
    errors = VALIDATOR._validate_ai_block(_html(host), host, "full")
    assert len(errors) == 1 and "the contents list has no link to the AI appendix (#appendix-ai)" in errors[0], errors
    assert REPORT.host_section(host)["contents_link"] is True
    assert _html(host) == text.replace(link, '    <li><a href="#appendix-ai">Appendix D — AI Migration</a></li>\n')
    assert VALIDATOR._validate_ai_block(_html(host), host, "full") == []


# --------------------------------------------------------------------------- host-section: the AI risks group and the AI glossary terms

RISK_TABLE = ('<table class="risk-table"><thead><tr><th>Risk</th><th>Impact</th><th>Likelihood</th><th>Mitigation</th></tr></thead>'
              "<tbody><tr><td>Cutover window</td><td>High</td><td>Low</td><td>Rehearse the cutover.</td></tr></tbody></table>")
HOST_GLOSSARY = ('<table class="glossary-table"><thead><tr><th>Term</th><th>Meaning</th></tr></thead><tbody>'
                 "<tr><td>Fargate</td><td>Runs containers.</td></tr><tr><td>NAT gateway</td><td>Outbound access.</td></tr>"
                 "<tr><td>RDS</td><td>Managed databases.</td></tr></tbody></table>")
RISKS_SECTION = f'<section id="exec-risks">\n<h2>Top risks</h2>\n{RISK_TABLE}\n</section>\n'
GLOSSARY_SECTION = f'<section id="appendix-glossary">\n<h2>Appendix J</h2>\n{HOST_GLOSSARY}\n</section>\n'
FULL_REPORT = WITH_FILES.replace('<section id="appendix-costs">', RISKS_SECTION + '<section id="appendix-costs">') \
    .replace("</main>", GLOSSARY_SECTION + "</main>")
DECISION_REPORT = f'<!DOCTYPE html>\n<html lang="en">\n<body>\n<main>\n{RISKS_SECTION}</main>\n</body>\n</html>\n'
KIND_BLOCKS = {"appendix": BLOCK, "risks": re.compile(r'<div class="bma-ai-risks"([^>]*)>\n(.*?)\n</div>', re.S),
               "glossary": re.compile(r'<div class="bma-ai-glossary"([^>]*)>\n(.*?)\n</div>', re.S)}
QUIET = "<p>quiet-sentinel</p>"  # a block body that uses no glossary term


def _full(tmp_path: Path, report: str = FULL_REPORT, generation: bool = True, change=None, fixture: str = "bma-generate-mixed") -> Path:
    """A host run whose report has every section a block goes into, with generation-ai.json accepted by the handoff or not."""
    def add(host: Path) -> None:
        shutil.copy(FIXTURES / fixture / "generation-ai.json", host / "generation-ai.json")
        if change:
            change(host)
    host = _host(tmp_path, fixture, report, change=add)
    if generation:
        _edit(host / "ai-handoff.json", lambda d: d["artifacts"].update(
            {"generation-ai.json": hashlib.sha256((host / "generation-ai.json").read_bytes()).hexdigest()}))
    return host


def _kind(host: Path, kind: str, report: str = "migration-report.html") -> tuple[dict, str]:
    (found,) = KIND_BLOCKS[kind].finditer((host / report).read_text(encoding="utf-8"))
    return dict(re.findall(r'(data-[a-z0-9-]+)="([^"]*)"', found.group(1))), found.group(2)


def _without_blocks(text: str) -> str:
    for pattern in REPORT.KIND_BLOCK.values():
        text = pattern.sub("", text)
    return text


def _quiet(monkeypatch) -> None:
    monkeypatch.setattr(REPORT, "ai_body", lambda ctx: QUIET)
    monkeypatch.setattr(REPORT, "risks_list", lambda ctx: QUIET)


def test_the_standalone_report_and_a_host_report_take_the_risk_list_from_one_builder(tmp_path: Path, monkeypatch) -> None:
    run, host = _run(tmp_path, "bma-generate-mixed"), _full(tmp_path)
    monkeypatch.setattr(REPORT, "risks_list", lambda ctx: "<ul><li>one-risk-list-sentinel</li></ul>")
    assert '<section id="exec-risks">\n<h2>Risks</h2>\n<ul><li>one-risk-list-sentinel</li></ul>\n</section>' in REPORT.render(REPORT.gather(run))
    REPORT.host_section(host)
    assert _kind(host, "risks")[1].endswith("</p>\n<ul><li>one-risk-list-sentinel</li></ul>")
    (host / "decision-report.html").write_text(DECISION_REPORT, encoding="utf-8")
    REPORT.host_section(host, decision=True)
    assert _kind(host, "risks", "decision-report.html")[1] == _kind(host, "risks")[1]


def test_the_standalone_report_and_a_host_report_take_the_glossary_table_from_one_builder(tmp_path: Path, monkeypatch) -> None:
    run, host = _run(tmp_path, "bma-generate-mixed"), _full(tmp_path)
    calls = []
    monkeypatch.setattr(REPORT, "glossary_table", lambda caption, terms: calls.append((caption, list(terms))) or "<p>one-glossary-sentinel</p>")
    assert '<section id="appendix-glossary">\n<h2>Glossary</h2>\n<p>one-glossary-sentinel</p>\n</section>' in REPORT.render(REPORT.gather(run))
    out = REPORT.host_section(host)
    assert _kind(host, "glossary")[1] == "<p>one-glossary-sentinel</p>"
    assert calls == [("Terms used in this report", list(REPORT.GLOSSARY)),
                     ("AI terms used in this report", [(t, m) for t, m in REPORT.GLOSSARY if t in out["blocks"]["glossary"]["terms"]])]


def _risks_before_the_blocks(ctx: dict) -> str:
    """render_risks as it stood before the risk list was shared, kept here so the standalone section cannot drift.
    Two lines differ from then: a changed model chosen by rule says so (as upstream added), and a design warning is written as a sentence, where it used to be printed as a JSON object."""
    e, design, gen = REPORT.e, ctx["data"]["aws-design-ai.json"], ctx["data"].get("generation-ai.json")
    risks = [e(r) for r in (gen["recommendation"].get("key_risks") or [])] if gen else []
    for row in design["ai_architecture"]["bedrock_models"]:
        pair = f"{e(row['source_model_id'])} to {e(row['aws_model_id'])}"
        risks += [f"{pair}: {e(gap)}" for gap in row.get("capability_gaps") or []]
        if row.get("model_change"):
            rule = REPORT.RULE_BASES.get(row.get("selection_basis"))
            risks.append(f"{pair} is a model change: compare outputs before you move traffic."
                         + (f" The target was chosen by rule ({rule}) and was not tested on your workload." if rule else ""))
        if row.get("quota_risk") == "high":
            risks.append(f"Quota risk is high for {e(row['aws_model_id'])}: request a quota increase before you move traffic.")
    risks += [f"{e(w['service'])} in {e(w['target_region'])} (nearest available Region: {e(w['nearest_available'])}): {e(w['impact'])}"
              for w in design.get("regional_warnings") or []]
    risks += [e(w["message"]) for w in design.get("multi_model_warnings") or []]
    risks += [REPORT._gap_risk(g) for g in ctx.get("capability_gaps", [])]
    risks = list(dict.fromkeys(risks)) or ["No risk was recorded beyond the confidence of the estimate."]
    return '<section id="exec-risks">\n<h2>Risks</h2>\n<ul>' + "".join(f"<li>{i}</li>" for i in risks) + "</ul>\n</section>"


@pytest.mark.parametrize("fixture", ESTIMATE_FIXTURES + GENERATE_FIXTURES)
def test_sharing_the_renderers_leaves_the_standalone_risks_and_glossary_as_they_were(tmp_path: Path, fixture: str) -> None:
    ctx = REPORT.gather(_run(tmp_path, fixture))
    document = REPORT.render(ctx)
    rows = "".join(f"<tr><td>{REPORT.e(t)}</td><td>{REPORT.e(m)}</td></tr>" for t, m in REPORT.GLOSSARY)
    assert len(REPORT.GLOSSARY) == 6 and document.count(
        '<section id="appendix-glossary">\n<h2>Glossary</h2>\n<table class="glossary-table"><caption>Terms used in this report</caption>'
        f'<thead><tr><th scope="col">Term</th><th scope="col">Meaning</th></tr></thead><tbody>{rows}</tbody></table>\n</section>') == 1
    assert document.count(_risks_before_the_blocks(ctx)) == 1
    assert "bma-ai-risks" not in document and "bma-ai-glossary" not in document and "AI migration risks" not in document


def test_the_host_risks_group_is_the_standalone_list_without_the_catalog_gaps_under_an_unranked_heading(tmp_path: Path) -> None:
    run, host = _run(tmp_path, "bma-generate-mixed"), _full(tmp_path)
    ctx = REPORT.gather(run)
    out = REPORT.host_section(host)
    attrs, body = _kind(host, "risks")
    assert body == ("<h3>AI migration risks</h3>\n<p>These risks come from the AI assessment by bedrock-migration-assessment. They are "
                    "listed in no order and are not rated for impact or likelihood.</p>\n" + REPORT.risks_list({"data": ctx["data"]}))
    assert "<table" not in body and "<div" not in body and "<section" not in body and " class=" not in body
    assert attrs["data-block-sha256"] == out["blocks"]["risks"]["block_sha256"] == hashlib.sha256(body.encode("utf-8")).hexdigest()
    assert attrs["data-aws-design-ai-sha256"] == out["inputs"]["aws-design-ai.json"]
    assert attrs["data-generation-ai-sha256"] == out["inputs"]["generation-ai.json"]
    assert list(attrs) == ["data-block-sha256", "data-aws-design-ai-sha256", "data-generation-ai-sha256"]


@pytest.mark.parametrize(("new", "kept"), [
    ("\n</section>", "\n</section>"), ("</section>", "\n</section>"), ("\n    </section>", "\n    </section>"),
    ("\n<p>A note.</p> <!-- end --></section>", "\n<p>A note.</p> <!-- end -->\n</section>")],
    ids=["own_line", "same_line", "indented", "after_other_markup"])
def test_the_new_blocks_go_last_in_their_sections_and_a_rerun_changes_nothing(tmp_path: Path, new: str, kept: str) -> None:
    """`kept` is the section's end once the block is taken out again: a closing tag that shared its line is left on its own line."""
    old = "\n</section>"
    report = FULL_REPORT.replace(RISK_TABLE + old, RISK_TABLE + new).replace(HOST_GLOSSARY + old, HOST_GLOSSARY + new)
    assert report.count(new) >= 2
    host = _full(tmp_path, report)
    out = REPORT.host_section(host)
    assert out["state"] == "inserted" and [out["blocks"][k]["state"] for k in ("risks", "glossary")] == ["written", "written"]
    text = _html(host)
    for kind, sid, last in (("risks", "exec-risks", RISK_TABLE), ("glossary", "appendix-glossary", HOST_GLOSSARY)):
        section = text.split(f'<section id="{sid}">', 1)[1].split("</section>", 1)[0]
        (found,) = KIND_BLOCKS[kind].finditer(section)
        assert section.index(last) < found.start() and not section[found.end():].strip(), section
        assert section[found.start() - 1] == "\n" and section[found.end()] == "\n"
    assert _without_blocks(text) == report.replace(RISK_TABLE + new, RISK_TABLE + kept).replace(HOST_GLOSSARY + new, HOST_GLOSSARY + kept)
    assert VALIDATOR._validate_ai_block(text, host, "full") == []
    again = REPORT.host_section(host)
    assert again == {**out, "state": "unchanged"} and _html(host) == text


def test_host_section_is_reproducible_byte_for_byte_with_every_block(tmp_path: Path) -> None:
    first, second = _full(tmp_path / "a"), _full(tmp_path / "b")
    assert [_cli("host-section", str(first))[1]["state"] for _ in range(2)] == ["inserted", "unchanged"]
    assert _cli("host-section", str(second))[1] == {**_cli("host-section", str(first))[1], "state": "inserted"}
    assert (second / "migration-report.html").read_bytes() == (first / "migration-report.html").read_bytes()


def test_a_glossary_term_is_written_only_when_the_report_uses_it_and_the_host_did_not_define_it(tmp_path: Path, monkeypatch) -> None:
    _quiet(monkeypatch)
    note = "<p>Requests go through an inference profile and the Converse API on Amazon&nbsp;Bedrock.</p>"
    defined = "<tr><td><strong>Converse</strong> API</td><td>The host's own meaning.</td></tr>"
    report = FULL_REPORT.replace(HOST_NOTE, HOST_NOTE + "\n" + note).replace("<tr><td>RDS</td>", defined + "<tr><td>RDS</td>")
    host = _full(tmp_path, report)
    out = REPORT.host_section(host)
    # present: Amazon Bedrock and Inference profile; absent: bedrock-mantle, Volume band, Price unavailable; defined by the host: Converse
    assert out["blocks"]["glossary"]["terms"] == ["Amazon Bedrock", "Inference profile"]
    body = _kind(host, "glossary")[1]
    assert body == REPORT.glossary_table("AI terms used in this report", [REPORT.GLOSSARY[0], REPORT.GLOSSARY[1]])
    assert "<caption>AI terms used in this report</caption>" in body and body.count("<tr><td>") == 2
    assert "Converse" not in body and "bedrock-mantle" not in body and "Volume band" not in body
    assert _html(host).count(defined) == 1
    again = REPORT.host_section(host)
    assert again["state"] == "unchanged" and again["blocks"]["glossary"]["terms"] == ["Amazon Bedrock", "Inference profile"]


def test_the_glossary_block_does_not_count_its_own_text_or_hidden_markup_as_use_of_a_term(tmp_path: Path, monkeypatch) -> None:
    _quiet(monkeypatch)
    hidden = '<!-- price unavailable --><script>var x = "volume band";</script><style>.bedrock-mantle { color: red; }</style>'
    report = FULL_REPORT.replace(HOST_NOTE, HOST_NOTE + "\n<p>Two inference profiles.</p>" + hidden)
    host = _full(tmp_path, report)
    # The definition of "Inference profile" says "Bedrock"; that is the block's own text, so it does not bring in "Amazon Bedrock".
    assert "Bedrock" in dict(REPORT.GLOSSARY)["Inference profile"]
    for state in ("inserted", "unchanged"):
        out = REPORT.host_section(host)
        assert (out["state"], out["blocks"]["glossary"]["terms"]) == (state, ["Inference profile"])
    assert "bedrock-migration-assessment" in _kind(host, "risks")[1]  # the skill's name is not a use of "Amazon Bedrock"


def test_a_report_that_uses_no_ai_term_gets_an_empty_glossary_block_that_still_validates(tmp_path: Path, monkeypatch) -> None:
    _quiet(monkeypatch)
    host = _full(tmp_path)
    out = REPORT.host_section(host)
    assert out["blocks"]["glossary"] == {"state": "written", "block_sha256": hashlib.sha256(b"").hexdigest(), "terms": []}
    attrs, body = _kind(host, "glossary")
    assert body == "" and list(attrs) == ["data-block-sha256", "data-report-sha256"]
    assert VALIDATOR._validate_ai_block(_html(host), host, "full") == []
    assert REPORT.host_section(host)["state"] == "unchanged"


def test_the_glossary_block_records_the_rest_of_the_report_and_any_later_edit_is_repaired_by_a_rerun(tmp_path: Path) -> None:
    host = _full(tmp_path)
    REPORT.host_section(host)
    text = _html(host)
    rest = REPORT.KIND_BLOCK["glossary"].sub("", text)
    assert _kind(host, "glossary")[0]["data-report-sha256"] == hashlib.sha256(rest.encode("utf-8")).hexdigest()
    edited = text.replace(HOST_NOTE, "<p>Re-index the vector store before cutover. Rates marked price unavailable are not summed.</p>")
    (host / "migration-report.html").write_text(edited, encoding="utf-8")
    errors = VALIDATOR._validate_ai_block(edited, host, "full")
    assert len(errors) == 1 and "the AI glossary block was written for another version of this report" in errors[0], errors
    out = REPORT.host_section(host)
    assert out["state"] == "replaced" and "Price unavailable" in out["blocks"]["glossary"]["terms"]
    assert VALIDATOR._validate_ai_block(_html(host), host, "full") == []
    assert _without_blocks(_html(host)) == _without_blocks(edited)


def _indent(kind: str):
    def damage(text: str) -> str:
        (found,) = KIND_BLOCKS[kind].finditer(text)
        return text.replace(found.group(0), "\n".join("  " + line for line in found.group(0).split("\n")))
    return damage


def _indent_close(kind: str):
    def damage(text: str) -> str:
        (found,) = KIND_BLOCKS[kind].finditer(text)
        return text.replace(found.group(0), found.group(0)[:-len("</div>")] + "    </div>")
    return damage


@pytest.mark.parametrize("kind", ["appendix", "risks", "glossary"])
@pytest.mark.parametrize("damage", [_indent, _indent_close], ids=["block_indented", "closing_tag_indented"])
def test_replacing_a_reformatted_block_of_one_kind_changes_nothing_outside_it(tmp_path: Path, kind: str, damage) -> None:
    host = _full(tmp_path)
    REPORT.host_section(host)
    text = _html(host)
    damaged = damage(kind)(text)
    assert damaged != text
    (host / "migration-report.html").write_text(damaged, encoding="utf-8")
    assert REPORT.host_section(host)["state"] == "replaced"
    assert _html(host) == text and VALIDATOR._validate_ai_block(text, host, "full") == []
    for other in set(KIND_BLOCKS) - {kind}:
        assert _kind(host, other) == tuple(_kind_of(text, other))


def _kind_of(text: str, kind: str) -> tuple[dict, str]:
    (found,) = KIND_BLOCKS[kind].finditer(text)
    return dict(re.findall(r'(data-[a-z0-9-]+)="([^"]*)"', found.group(1))), found.group(2)


@pytest.mark.parametrize(("kind", "label"), [("risks", "AI migration risks"), ("glossary", "AI glossary")])
def test_a_new_block_whose_closing_tag_was_removed_is_refused_and_nothing_is_taken_with_it(tmp_path: Path, kind: str, label: str) -> None:
    host = _full(tmp_path)
    REPORT.host_section(host)
    text = _html(host)
    (found,) = KIND_BLOCKS[kind].finditer(text)
    broken = text.replace(found.group(0), found.group(0)[:-len("\n</div>")])
    (host / "migration-report.html").write_text(broken, encoding="utf-8")
    assert any(f"the {label} block has no closing tag inside its section" in line for line in VALIDATOR._validate_ai_block(broken, host, "full"))
    before = _snapshot(host)
    rc, out = _cli("host-section", str(host))
    assert rc == 1 and out["error"] == "report_block_malformed" and f"an {label} block" in out["detail"], out
    assert _snapshot(host) == before and '<div class="files">\n<p>main.tf</p>\n</div>' in _html(host)


def test_a_misplaced_or_repeated_block_is_removed_wherever_it_sits_and_written_once_in_its_section(tmp_path: Path) -> None:
    host = _full(tmp_path)
    REPORT.host_section(host)
    text = _html(host)
    (risks,), (terms,) = KIND_BLOCKS["risks"].finditer(text), KIND_BLOCKS["glossary"].finditer(text)
    moved = text.replace(risks.group(0) + "\n", "").replace("<h2>Appendix B</h2>\n", "<h2>Appendix B</h2>\n" + risks.group(0) + "\n" + terms.group(0) + "\n")
    (host / "migration-report.html").write_text(moved, encoding="utf-8")
    assert len(VALIDATOR._validate_ai_block(moved, host, "full")) >= 2
    assert REPORT.host_section(host)["state"] == "replaced" and _html(host) == text


def test_a_report_without_the_risk_or_glossary_section_gets_only_the_appendix_block(tmp_path: Path) -> None:
    host = _full(tmp_path, WITH_FILES)
    out = REPORT.host_section(host)
    assert out["state"] == "inserted" and out["blocks"] == {"risks": {"state": "no_section"}, "glossary": {"state": "no_section"}}
    text = _html(host)
    assert "bma-ai-risks" not in text and "bma-ai-glossary" not in text and len(BLOCK.findall(text)) == 1
    assert REPORT.host_section(host)["state"] == "unchanged"


@pytest.mark.parametrize("sid", ["exec-risks", "appendix-glossary"])
def test_two_sections_for_a_new_block_are_refused(tmp_path: Path, sid: str) -> None:
    host = _full(tmp_path, FULL_REPORT.replace("</main>", f'<section id="{sid}">\n<h2>Again</h2>\n</section>\n</main>'))
    before = _snapshot(host)
    rc, out = _cli("host-section", str(host))
    assert rc == 1 and out["error"] == "report_section_duplicate" and sid in out["detail"], out
    assert _snapshot(host) == before


def test_the_risks_group_reads_generation_ai_only_when_the_handoff_recorded_it(tmp_path: Path) -> None:
    key_risks = json.loads((FIXTURES / "bma-generate-mixed" / "generation-ai.json").read_text())["recommendation"]["key_risks"]
    assert key_risks
    recorded, stray = _full(tmp_path / "a"), _full(tmp_path / "b", generation=False)
    out = REPORT.host_section(recorded)
    assert "generation-ai.json" in out["inputs"] and REPORT.e(key_risks[0]) in _kind(recorded, "risks")[1]
    out = REPORT.host_section(stray)
    attrs, body = _kind(stray, "risks")
    assert "generation-ai.json" not in out["inputs"] and attrs["data-generation-ai-sha256"] == "none" and REPORT.e(key_risks[0]) not in body
    assert VALIDATOR._validate_ai_block(_html(stray), stray, "full") == []


@pytest.mark.parametrize(("case", "code"), [("changed", "artifact_changed"), ("missing", "artifact_missing"), ("unreadable", "artifact_unreadable")])
def test_a_recorded_generation_ai_that_changed_or_went_missing_is_refused(tmp_path: Path, case: str, code: str) -> None:
    host = _full(tmp_path)
    target = host / "generation-ai.json"
    if case == "changed":
        _edit(target, lambda d: d["recommendation"].update(key_risks=["Another risk"]))
    elif case == "missing":
        target.unlink()
    else:
        target.write_text("{not json")
    before = _snapshot(host)
    rc, out = _cli("host-section", str(host))
    assert rc == 1 and out["error"] == code and "generation-ai.json" in out["detail"], out
    assert _snapshot(host) == before


def test_a_generation_ai_shape_the_risk_list_cannot_read_is_a_named_error(tmp_path: Path) -> None:
    host = _full(tmp_path, change=lambda d: _edit(d / "generation-ai.json", lambda doc: doc.update(recommendation="none")))
    before = _snapshot(host)
    rc, out = _cli("host-section", str(host))
    assert rc == 1 and out["error"] == "report_render_failed" and "exec-risks" in out["detail"], out
    assert _snapshot(host) == before


def test_untrusted_risk_text_is_escaped_in_the_host_risks_group(tmp_path: Path) -> None:
    def hostile(host: Path) -> None:
        _edit(host / "generation-ai.json", lambda d: d["recommendation"].update(key_risks=[HOSTILE]))
        _edit(host / "aws-design-ai.json", lambda d: (d["ai_architecture"]["bedrock_models"][0].update(capability_gaps=[HOSTILE]),
                                                      d.update(multi_model_warnings=[{"type": "embeddings_reindex", "message": HOSTILE + " again"}],
                                                               regional_warnings=[dict.fromkeys(REGIONAL_WARNING, HOSTILE)])))
    host = _full(tmp_path, change=hostile)
    REPORT.host_section(host)
    body = _kind(host, "risks")[1]
    assert body.count(REPORT.e(HOSTILE)) == 7 and "<script" not in body and HOSTILE not in _html(host)
    assert VALIDATOR._validate_ai_block(_html(host), host, "full") == []


REGIONAL_WARNING = {"service": "Claude Sonnet 4.5", "target_region": "eu-central-1", "nearest_available": "eu-west-1",
                    "impact": "Requests leave eu-central-1 until the model is offered there."}
MULTI_MODEL_WARNING = {"type": "embeddings_reindex", "message": "Re-embed every document and rebuild the index before cutover."}
def _warn(path: Path) -> None:
    _edit(path, lambda d: d.update(regional_warnings=[REGIONAL_WARNING], multi_model_warnings=[MULTI_MODEL_WARNING]))
def test_design_warnings_are_sentences_in_both_report_kinds_and_never_json_objects(tmp_path: Path) -> None:
    run = _run(tmp_path, "bma-generate-mixed")
    _warn(run / "aws-design-ai.json")
    host = _full(tmp_path, change=lambda d: _warn(d / "aws-design-ai.json"))
    lines = ("<li>Claude Sonnet 4.5 in eu-central-1 (nearest available Region: eu-west-1): "
             "Requests leave eu-central-1 until the model is offered there.</li>"
             "<li>Re-embed every document and rebuild the index before cutover.</li>")
    standalone = _section_span(REPORT.render(REPORT.gather(run)), "exec-risks")
    REPORT.host_section(host)
    body = _kind(host, "risks")[1]
    for text in (standalone, body):
        assert lines in text and "{" not in text and "embeddings_reindex" not in text and "nearest_available" not in text, text
    assert VALIDATOR._validate_ai_block(_html(host), host, "full") == []
@pytest.mark.parametrize("key", ["regional_warnings", "multi_model_warnings"])
def test_a_design_warning_the_risk_list_cannot_read_is_a_named_error(tmp_path: Path, key: str) -> None:
    host = _full(tmp_path, change=lambda d: _edit(d / "aws-design-ai.json", lambda doc: doc.update({key: ["free text"]})))
    before = _snapshot(host)
    rc, out = _cli("host-section", str(host))
    assert rc == 1 and out["error"] == "report_render_failed" and "exec-risks" in out["detail"], out
    assert _snapshot(host) == before
def test_decision_writes_only_the_risks_group_into_the_decision_report(tmp_path: Path) -> None:
    host = _full(tmp_path, generation=False)
    (host / "decision-report.html").write_text(DECISION_REPORT, encoding="utf-8")
    before = _snapshot(host)
    rc, out = _cli("host-section", str(host), "--decision")
    assert rc == 0 and out | {"inputs": 0} == {"ok": True, "state": "inserted", "report": "decision-report.html", "inputs": 0, "blocks": {
        "risks": {"state": "written", "block_sha256": hashlib.sha256(_kind(host, "risks", "decision-report.html")[1].encode()).hexdigest()}}}
    assert sorted(out["inputs"]) == ["aws-design-ai.json", "estimation-ai.json"]
    after = _snapshot(host)
    assert {name for name in after if after[name] != before.get(name)} == {"decision-report.html"}
    text = (host / "decision-report.html").read_text(encoding="utf-8")
    assert f'{RISK_TABLE}\n<div class="bma-ai-risks"' in text and "bma-ai-sections" not in text and "bma-ai-glossary" not in text
    assert "appendix-ai" not in text and KIND_BLOCKS["risks"].sub("", text).replace("\n\n</section>", "\n</section>") == DECISION_REPORT
    assert _kind(host, "risks", "decision-report.html")[0]["data-generation-ai-sha256"] == "none"
    assert VALIDATOR._validate_ai_block(text, host, "decision") == []
    assert _cli("host-section", str(host), "--decision")[1]["state"] == "unchanged"
    assert (host / "decision-report.html").read_text(encoding="utf-8") == text


@pytest.mark.parametrize("case", ["no_report", "no_handoff", "no_section"])
def test_decision_names_a_missing_report_and_writes_nothing_without_an_ai_track_or_a_risk_section(tmp_path: Path, case: str) -> None:
    host = _full(tmp_path)
    if case != "no_report":
        (host / "decision-report.html").write_text(DECISION_REPORT if case == "no_handoff" else "<main>\n</main>\n", encoding="utf-8")
    if case == "no_handoff":
        (host / "ai-handoff.json").unlink()
    before = _snapshot(host)
    rc, out = _cli("host-section", str(host), "--decision")
    if case == "no_report":
        assert rc == 1 and out["error"] == "report_not_found" and "decision-report.html" in out["detail"], out
    elif case == "no_handoff":
        assert (rc, out) == (0, {"ok": True, "state": "no_ai_track", "report": "decision-report.html"})
    else:
        assert rc == 0 and out["state"] == "unchanged" and out["blocks"] == {"risks": {"state": "no_section"}}, out
    assert _snapshot(host) == before


@pytest.mark.parametrize("command", ["plan", "write", "check"])
def test_decision_is_refused_for_every_other_command(tmp_path: Path, command: str) -> None:
    proc = subprocess.run([sys.executable, str(SCRIPT), command, str(tmp_path), "--decision"], capture_output=True, text=True)
    assert proc.returncode == 2 and "--decision applies to host-section only" in proc.stderr and not proc.stdout


def test_decision_leaves_a_block_of_another_kind_exactly_where_it_is(tmp_path: Path) -> None:
    """Removal is per kind: --decision replaces the risks group and never touches an appendix or glossary block it does not write."""
    host = _full(tmp_path, generation=False)
    foreign = ('<div class="bma-ai-sections" data-block-sha256="0">\n<p>Tables.</p>\n</div>\n'
               '<div class="bma-ai-glossary" data-block-sha256="0">\n<p>Terms.</p>\n</div>\n')
    report = DECISION_REPORT.replace("</main>", foreign + "</main>")
    (host / "decision-report.html").write_text(report, encoding="utf-8")
    for state in ("inserted", "unchanged"):
        assert REPORT.host_section(host, decision=True)["state"] == state
    text = (host / "decision-report.html").read_text(encoding="utf-8")
    assert text.count(foreign) == 1 and KIND_BLOCKS["risks"].sub("", text).replace("\n\n</section>", "\n</section>") == report


# --------------------------------------------------------------------------- host-section: the added blocks in rendered markup only
HIDDEN = [("<!-- ", " -->"), ("<template>", "</template>")]
KINDS = {"risks": "bma-ai-risks", "glossary": "bma-ai-glossary"}
FOUND_NONE = {"risks": "exactly one AI migration risks block written by bedrock-migration-assessment, found 0",
              "glossary": "exactly one AI glossary block written by bedrock-migration-assessment, found 0"}


def _settled(host: Path, mode: str = "full") -> None:
    """The report as host-section left it passes the validator, and another run leaves it byte for byte the same."""
    report = "decision-report.html" if mode == "decision" else "migration-report.html"
    data = (host / report).read_bytes()
    assert VALIDATOR._validate_ai_block(data.decode("utf-8"), host, mode) == []
    assert REPORT.host_section(host, decision=mode == "decision")["state"] == "unchanged" and (host / report).read_bytes() == data


@pytest.mark.parametrize("kind", ["risks", "glossary"])
@pytest.mark.parametrize(("before", "after"), HIDDEN)
def test_host_section_replaces_a_new_block_the_browser_does_not_render(tmp_path: Path, kind: str, before: str, after: str) -> None:
    host = _full(tmp_path)
    REPORT.host_section(host)
    text = _html(host)
    (found,) = KIND_BLOCKS[kind].finditer(text)
    hidden = text.replace(found.group(0), before + found.group(0) + after)
    (host / "migration-report.html").write_text(hidden, encoding="utf-8")
    errors = VALIDATOR._validate_ai_block(hidden, host, "full")
    assert any(FOUND_NONE[kind] in line for line in errors) and not any("found 1" in line or "found 2" in line for line in errors), errors
    assert REPORT.host_section(host)["state"] == "replaced"
    assert len(KIND_BLOCKS[kind].findall(_html(host))) == 1 and len(VALIDATOR._live_matches(VALIDATOR.AI_ADDED_BLOCK[KINDS[kind]], _html(host))) == 1
    _settled(host)


@pytest.mark.parametrize("kind", ["risks", "glossary"])
@pytest.mark.parametrize(("before", "after"), HIDDEN)
def test_a_hidden_old_copy_beside_a_new_block_is_not_a_second_block_and_a_rerun_removes_it(tmp_path: Path, kind: str, before: str, after: str) -> None:
    host = _full(tmp_path)
    REPORT.host_section(host)
    text = _html(host)
    (found,) = KIND_BLOCKS[kind].finditer(text)
    beside = text.replace(found.group(0), before + found.group(0) + after + "\n" + found.group(0))
    (host / "migration-report.html").write_text(beside, encoding="utf-8")
    # The copy changed the report, so the glossary block is out of date; no line counts the copy as a second block.
    errors = VALIDATOR._validate_ai_block(beside, host, "full")
    assert len(errors) == 1 and "the AI glossary block was written for another version of this report" in errors[0], errors
    assert REPORT.host_section(host)["state"] == "replaced" and len(KIND_BLOCKS[kind].findall(_html(host))) == 1
    _settled(host)


@pytest.mark.parametrize(("before", "after"), HIDDEN)
def test_decision_replaces_a_risks_group_the_browser_does_not_render(tmp_path: Path, before: str, after: str) -> None:
    host = _full(tmp_path, generation=False)
    (host / "decision-report.html").write_text(DECISION_REPORT, encoding="utf-8")
    REPORT.host_section(host, decision=True)
    text = (host / "decision-report.html").read_text(encoding="utf-8")
    (found,) = KIND_BLOCKS["risks"].finditer(text)
    for changed, expected in ((before + found.group(0) + after, [FOUND_NONE["risks"]]), (before + found.group(0) + after + "\n" + found.group(0), [])):
        (host / "decision-report.html").write_text(text.replace(found.group(0), changed), encoding="utf-8")
        errors = VALIDATOR._validate_ai_block(text.replace(found.group(0), changed), host, "decision")
        assert len(errors) == len(expected) and all(cause in line for cause, line in zip(expected, errors)), errors
        assert REPORT.host_section(host, decision=True)["state"] == "replaced"
        assert len(KIND_BLOCKS["risks"].findall((host / "decision-report.html").read_text(encoding="utf-8"))) == 1
        _settled(host, "decision")


@pytest.mark.parametrize("unrendered", ["<!-- </section> -->", "<template></section></template>"])
def test_a_closing_tag_the_browser_does_not_render_does_not_end_the_section_a_new_block_goes_into(tmp_path: Path, unrendered: str) -> None:
    old = "\n</section>"
    report = FULL_REPORT.replace(RISK_TABLE + old, f"{RISK_TABLE}\n{unrendered}{old}").replace(HOST_GLOSSARY + old, f"{HOST_GLOSSARY}\n{unrendered}{old}")
    host = _full(tmp_path, report)
    out = REPORT.host_section(host)
    assert [out["blocks"][k]["state"] for k in ("risks", "glossary")] == ["written", "written"]
    text = _html(host)
    for kind in ("risks", "glossary"):
        (found,) = KIND_BLOCKS[kind].finditer(text)
        assert text[:found.start()].endswith(unrendered + "\n") and text[found.end():].startswith("\n</section>")
    _settled(host)
    decision = DECISION_REPORT.replace(RISK_TABLE + old, f"{RISK_TABLE}\n{unrendered}{old}")
    (host / "decision-report.html").write_text(decision, encoding="utf-8")
    REPORT.host_section(host, decision=True)
    (found,) = KIND_BLOCKS["risks"].finditer((host / "decision-report.html").read_text(encoding="utf-8"))
    assert KIND_BLOCKS["risks"].sub("", (host / "decision-report.html").read_text(encoding="utf-8")).replace("\n\n</section>", "\n</section>") == decision
    _settled(host, "decision")


@pytest.mark.parametrize(("before", "after"), HIDDEN)
def test_a_glossary_row_the_browser_does_not_render_does_not_define_a_term(tmp_path: Path, monkeypatch, before: str, after: str) -> None:
    _quiet(monkeypatch)
    row = "<tr><td>Converse API</td><td>The host's own meaning.</td></tr>"
    report = FULL_REPORT.replace(HOST_NOTE, HOST_NOTE + "\n<p>Requests go through the Converse API.</p>")
    shown = _full(tmp_path / "shown", report.replace("<tr><td>RDS</td>", row + "<tr><td>RDS</td>"))
    assert REPORT.host_section(shown)["blocks"]["glossary"]["terms"] == []
    hidden = _full(tmp_path / "hidden", report.replace("<tr><td>RDS</td>", before + row + after + "<tr><td>RDS</td>"))
    assert REPORT.host_section(hidden)["blocks"]["glossary"]["terms"] == ["Converse"]
    _settled(hidden)


@pytest.mark.parametrize(("kind", "label"), [("risks", "AI migration risks"), ("glossary", "AI glossary")])
def test_a_hidden_open_tag_with_no_closing_tag_is_refused_by_host_section_and_named_by_the_validator(tmp_path: Path, kind: str, label: str) -> None:
    host = _full(tmp_path)
    REPORT.host_section(host)
    remains = _html(host).replace(HOST_NOTE, f'{HOST_NOTE}\n<!-- <div class="{KINDS[kind]}"> -->')
    (host / "migration-report.html").write_text(remains, encoding="utf-8")
    assert any(f"the {label} block has no closing tag inside its section" in line for line in VALIDATOR._validate_ai_block(remains, host, "full"))
    before = _snapshot(host)
    rc, out = _cli("host-section", str(host))
    assert rc == 1 and out["error"] == "report_block_malformed" and _snapshot(host) == before, out


def test_the_report_does_not_list_answers_no_phase_reads_any_more() -> None:
    row = {"chosen_by": "user", "design_consequence": "x"}
    prefs = {"ai_constraints": {**{k: dict(row, value=f"old-{k}", prompt=k) for k in REPORT.REMOVED_PREFERENCES},
                                "ai_vision": dict(row, value="vision", prompt="Input types")}}
    html = REPORT.render_config({"data": {"preferences.json": prefs}})
    assert ">vision<" in html and "old-" not in html
    assert REPORT.REMOVED_PREFERENCES == ("ai_priority", "cross_cloud", "ai_latency", "ai_complexity", "ai_critical_feature")


@pytest.mark.parametrize(("basis", "phrase"), [("same_vendor_tier", "the same vendor's nearest tier"), ("guide_nearest_price", "the nearest-priced match"),
                                               ("user_named", None), ("capability", None), (None, None)])
def test_the_report_says_when_a_changed_model_was_chosen_by_rule(basis, phrase) -> None:
    row = {"source_model_id": "gpt-4o", "aws_model_id": "us.openai.gpt-5.6-terra", "model_change": True, "capability_gaps": [], "quota_risk": "low"}
    if basis:
        row["selection_basis"] = basis
    html = REPORT.render_risks({"data": {"aws-design-ai.json": {"ai_architecture": {"bedrock_models": [row]}}, "generation-ai.json": None}})
    assert "is a model change: compare outputs before you move traffic." in html
    assert ("was not tested on your workload" in html) is bool(phrase)
    assert phrase is None or phrase.replace("'", "&#x27;") in html or phrase in html
