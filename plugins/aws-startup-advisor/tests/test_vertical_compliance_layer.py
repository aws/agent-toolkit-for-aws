"""Contract: the vertical-industry compliance layer (CQ0 + Part 2b/3b + WORM + evidence).

The horizontal regime model (soc2/pci/hipaa/fedramp/gdpr/ccpa) already exists. This layer adds
an orthogonal INDUSTRY dimension:

- CQ0 (`clarify-compliance.md`) asks the vertical before Q2 and pre-highlights a regime, never
  auto-confirming it; it records `design_constraints.vertical` (default `general`).
- compliance-core Part 2b biases a skipped CQ1-CQ4 per vertical (strongest-wins).
- compliance-core Part 3b adds the vertical framework -> control matrix, split EMITTABLE vs
  HUMAN-REQUIRED, with a LIVE, irreversible WORM retention preset.
- compliance-core Part 8 serializes the emitted posture to `compliance-evidence.json` (+ CSV).
- gcp-to-aws wires all of it end-to-end; the shared cores are vendored byte-identical.

These are text/contract tests (the phases are agent-driven markdown, like #954's tests). They
pin the wording downstream relies on, so a silent reword fails here.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"
SHARED_CLARIFY = SKILLS / "shared" / "clarify" / "clarify-compliance.md"
SHARED_CORE = SKILLS / "shared" / "compliance" / "compliance-core.md"
GCP = SKILLS / "gcp-to-aws"
GCP_CLARIFY_GLOBAL = GCP / "references" / "phases" / "clarify" / "clarify-global.md"
GCP_GEN_INFRA = GCP / "references" / "phases" / "generate" / "generate-artifacts-infra.md"
GCP_GEN_REPORT = GCP / "references" / "phases" / "generate" / "generate-artifacts-report.md"
GCP_ESTIMATE = GCP / "references" / "phases" / "estimate" / "estimate-infra.md"
GCP_SCHEMA_PREFS = GCP / "references" / "shared" / "schema-preferences.md"
GCP_PRICING = GCP / "references" / "shared" / "pricing-cache.md"
GCP_PRICING_COMPLIANCE = GCP / "references" / "shared" / "pricing-cache-compliance.md"
CLARIFY_VENDORS = ("azure-to-aws", "gcp-to-aws", "render-to-aws")

VERTICALS = ("general", "fintech", "healthcare", "govtech", "edtech")


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _flat(p: Path) -> str:
    return " ".join(_read(p).split())


# --- A1: CQ0 vertical question (canonical clarify-compliance.md) ---

def test_cq0_is_asked_before_q2_with_six_options_and_defaults_general() -> None:
    text = _read(SHARED_CLARIFY)
    assert "## CQ0 — Vertical / industry sector (asked **before** Q2)" in text
    # CQ0 precedes "## The question" (Q2) in the file.
    assert text.index("## CQ0") < text.index("## The question")
    for opt in ("General SaaS / consumer / developer tools", "Financial services / fintech",
                "Healthcare / life sciences", "Government / public sector / defense",
                "Education / children's services", "Other / prefer not to say"):
        assert opt in text, opt
    assert 'Write to `preferences.json`** under `design_constraints.vertical`' in text
    assert 'value/chosen_by/prompt/design_consequence'.replace("/", "`/`") in text or \
        "(`value`/`chosen_by`/`prompt`/`design_consequence`)" in text
    assert '**Default:** `vertical: "general"`' in text


def test_cq0_interpret_maps_each_option_to_a_vertical() -> None:
    text = _read(SHARED_CLARIFY)
    for val in VERTICALS:
        assert f'vertical: "{val}"' in text, val
    # Option 1 and 6 both resolve to general; 2-5 are the real verticals.
    interp = text[text.index("### Interpret"):text.index("**Regime-suggestion discipline")]
    for n, val in ((1, "general"), (2, "fintech"), (3, "healthcare"), (4, "govtech"), (5, "edtech"), (6, "general")):
        assert re.search(rf'{n} -> vertical: "{val}"', interp), (n, val)


def test_cq0_suggests_regimes_but_never_auto_confirms_q2() -> None:
    flat = _flat(SHARED_CLARIFY)
    # Per-vertical regime hints.
    assert "PCI DSS** if the workload handles cardholder data, plus a **SOX / GLBA" in flat
    assert "healthcare` | **HIPAA**" in flat or "→ **HIPAA**" in flat or "**HIPAA**" in flat
    assert "**FedRAMP**" in flat and "**FERPA / COPPA**" in flat
    # Discipline: suggestion only, never auto-confirm; Q2 still answered explicitly.
    assert "pre-highlight" in flat
    assert "never** auto-selects or auto-confirms Q2" in flat
    assert "The highlight is a prompt, not a decision." in flat
    assert "never infer a vertical from discovery" in flat.lower()


def test_cq0_is_in_every_clarify_vendored_copy_byte_identical() -> None:
    canon = SHARED_CLARIFY.read_bytes()
    for skill in CLARIFY_VENDORS:
        vend = SKILLS / skill / "references" / "vendored" / "clarify" / "clarify-compliance.md"
        assert vend.read_bytes() == canon, skill


# --- A2b: Part 2b per-vertical default bias ---

def test_part2b_biases_each_vertical_with_strongest_wins() -> None:
    text = _read(SHARED_CORE)
    assert "## Part 2b — Per-vertical default bias (fires when `vertical ≠ general`)" in text
    part2b = text[text.index("## Part 2b"):text.index("## Part 3 — Service matrix")]
    # The three brief-named biases + the healthcare CMK bias Part 3b requires.
    assert "CQ3 `audit_log_retention_years`" in part2b and "**`6`**" in part2b
    assert "CQ2 `key_management`" in part2b and "**`cmk`**" in part2b
    assert "CQ4 `network_isolation`" in part2b and "**`no_public`**" in part2b
    assert "CQ1 `data_classification`" in part2b and '**`"pii"`**' in part2b
    # Merge discipline.
    assert "strongest" in part2b
    assert "A CQ answer the **user gave** always wins" in part2b
    assert "default:vertical-" in part2b


# --- A2: Part 3b matrix, EMITTABLE vs HUMAN-REQUIRED, framework coverage ---

def test_part3b_exists_and_is_additive_to_part3() -> None:
    text = _read(SHARED_CORE)
    assert "## Part 3b — Vertical → framework → control matrix (fires when `vertical ≠ general`)" in text
    assert text.index("## Part 3 — Service matrix") < text.index("## Part 3b") < text.index("## Part 4 — Terraform emission")
    part3b = text[text.index("## Part 3b"):text.index("## Part 4 — Terraform emission")]
    assert "**EMITTABLE**" in part3b and "**HUMAN-REQUIRED**" in part3b
    # Emission gate: vertical Terraform rides on compliance.tf (regime-gated).
    flat = " ".join(part3b.split())
    assert "ride on the existing `compliance.tf`, which the Generate phase emits **only when a real regime (Q2) is present**" in flat


@pytest.mark.parametrize("frameworks", [
    ("Fintech", ("SEC 17a-4", "FINRA 4511", "SOX", "GLBA", "DORA")),
    ("Healthcare", ("HITRUST CSF", "42 CFR Part 2", "FDA 21 CFR Part 11")),
    ("Government", ("CJIS", "ITAR", "StateRAMP", "DoD Impact Levels")),
    ("Education", ("FERPA", "COPPA")),
])
def test_part3b_names_each_verticals_frameworks(frameworks) -> None:
    _, names = frameworks
    part3b = _read(SHARED_CORE)
    part3b = part3b[part3b.index("## Part 3b"):part3b.index("## Part 4 — Terraform emission")]
    for fw in names:
        assert fw in part3b, fw


def test_part3b_govtech_flags_iam_scopes_what_not_who() -> None:
    flat = _flat(SHARED_CORE)
    # The explicit ITAR/CJIS caveat: IAM scopes WHAT, not WHO-is-a-US-person.
    assert "IAM scopes **WHAT** a principal may do; it has **no notion of WHO is a U.S. person**" in flat
    assert "use_fips_endpoint = true" in flat


def test_part3b_edtech_references_ai_security_row2_without_modifying_it() -> None:
    flat = _flat(SHARED_CORE)
    assert "row 2" in flat and "sensitive-information\n    (PII) block".replace("\n    ", " ") in flat.replace("  ", " ") or \
        "sensitive-information (PII) block" in flat
    assert "do **not** modify `ai-security-core.md`" in flat


def test_ai_security_core_is_not_modified_by_this_layer() -> None:
    """The edtech control REFERENCES ai-security-core.md row 2 — it must not edit it. Assert the
    canonical file and its gcp vendored copy are byte-identical (the layer only points at it)."""
    canon = SKILLS / "shared" / "ai" / "ai-security-core.md"
    vend = GCP / "references" / "vendored" / "ai" / "ai-security-core.md"
    assert canon.is_file() and vend.is_file()
    assert canon.read_bytes() == vend.read_bytes()


# --- A3: WORM retention preset ---

def test_worm_preset_is_live_time_bounded_and_irreversible() -> None:
    text = _read(SHARED_CORE)
    assert "### WORM retention preset (SEC 17a-4 / 21 CFR Part 11)" in text
    worm = text[text.index("### WORM retention preset"):text.index("## Part 4 — Terraform emission")]
    # COMPLIANCE-mode Object Lock, years from CQ3 (never hard-coded), on records buckets not log buckets.
    assert "object_lock_enabled = true" in worm
    assert 'mode  = "COMPLIANCE"' in worm
    assert "years = var.records_retention_years" in worm
    assert "never hard-code it" in worm
    # Emitted LIVE (not commented-out), with the loud irreversibility caution.
    flat = " ".join(worm.split())
    assert "Emit it **LIVE** (not commented-out" in flat
    assert "IRREVERSIBLE" in worm
    assert "CANNOT be shortened or removed by # anyone — including the AWS account root" in flat
    # A runbook gate confirms the value before locking.
    assert "runbook gate" in flat


def test_worm_block_declares_its_variables_so_terraform_validates() -> None:
    # The WORM HCL references var.records_bucket_name and var.records_retention_years; both must be
    # declared in the template or `terraform validate` fails "Reference to undeclared input variable".
    worm = _read(SHARED_CORE)
    worm = worm[worm.index("### WORM retention preset"):worm.index("## Part 4 — Terraform emission")]
    assert 'variable "records_bucket_name"' in worm
    assert 'variable "records_retention_years"' in worm
    # records_retention_years carries NO Terraform default attribute (irreversible lock → explicit opt-in).
    rr = worm[worm.index('variable "records_retention_years"'):]
    rr = rr[:rr.index("```", rr.index('variable "records_retention_years"'))]
    assert re.search(r"(?m)^\s*default\s*=", rr) is None, "records_retention_years must NOT carry a Terraform default"
    # The emitter must tell the generator to declare both and seed the floor into tfvars.example.
    emitter = _flat(GCP_GEN_INFRA)
    assert "Declare both WORM variables" in emitter
    assert "`records_retention_years` with **no default**" in emitter
    assert "terraform.tfvars.example" in emitter


def test_worm_floor_is_per_vertical_and_validation_is_not_a_hard_six() -> None:
    # The WORM preset is shared by fintech AND healthcare. Fintech carries the SEC 17a-4 6-year
    # floor; healthcare's window is the resolved CQ3 (which can be 1 or 3). A hard `>= 6` in the
    # shared validation would reject a valid healthcare run at `terraform plan`, so the HCL must
    # validate only `>= 1` and apply the per-vertical floor in the computed tfvars value.
    worm = _read(SHARED_CORE)
    worm = worm[worm.index("### WORM retention preset"):worm.index("## Part 4 — Terraform emission")]
    rr = worm[worm.index('variable "records_retention_years"'):]
    rr = rr[:rr.index("```", 0)]
    assert re.search(r"condition\s*=\s*var\.records_retention_years\s*>=\s*1\b", rr), \
        "records_retention_years validation must be >= 1 (a hard >= 6 breaks healthcare)"
    assert ">= 6" not in rr, "the shared WORM validation must not hard-code a 6-year floor"
    # Both verticals are spelled out: fintech max(CQ3, 6), healthcare resolved CQ3.
    flat = " ".join(worm.split())
    assert "fintech: max(resolved CQ3, 6)" in flat or "fintech = max(resolved CQ3, 6)" in flat
    assert "healthcare: resolved CQ3" in flat or "healthcare = the resolved CQ3" in flat
    # The gcp emitter writes the per-vertical floor (fintech 6 / healthcare resolved CQ3) into tfvars.
    emitter = _flat(GCP_GEN_INFRA)
    assert "`max(CQ3, 6)` for fintech / the resolved CQ3 for healthcare" in emitter


def test_worm_runbook_gate_is_ordered_before_apply() -> None:
    flat = _flat(SHARED_CORE)
    assert "WORM gate (only when the WORM retention preset is emitted" in flat
    assert "Before the first `apply`**, confirm `records_retention_years`" in flat


# --- A4: evidence / attestation artifact (Part 8) ---

def test_part8_evidence_artifact_shape_and_example_parse() -> None:
    text = _read(SHARED_CORE)
    assert "## Part 8 — Evidence / attestation artifact" in text
    part8 = text[text.index("## Part 8"):]
    assert "compliance-evidence.json" in part8 and "compliance-evidence.csv" in part8
    # One embedded JSON example that parses and carries the row shape.
    block = re.search(r"```json\n(.*?)```", part8, re.S).group(1)
    data = json.loads(block)
    assert data["schema"] == "compliance-evidence/v1"
    assert set(data["generated_for"]) == {"compliance", "vertical"}
    ctrl = data["controls"][0]
    assert set(ctrl) == {"control", "layer", "framework_clause", "driven_by", "terraform_resource", "emitted", "reason"}
    assert ctrl["layer"] in ("regime", "vertical")
    assert ctrl["emitted"] is True and ctrl["terraform_resource"] and ctrl["reason"] is None
    hr = data["human_required"][0]
    assert hr["emitted"] is False and hr["owner"] == "customer"
    # The environmental-skip controls[] row (govtech FIPS in a non-FIPS Region): emitted:false,
    # terraform_resource:null, non-null reason — the Part 8 shape, distinct from human_required[].
    skips = [c for c in data["controls"] if c["emitted"] is False]
    assert skips, "Part 8 example must show an environmental-skip controls[] row"
    skip = skips[0]
    assert skip["terraform_resource"] is None and isinstance(skip["reason"], str) and skip["reason"]
    assert "FIPS" in skip["control"]
    # CSV column contract (now carries reason) + the no-phantom-control rule.
    flat = " ".join(part8.split())
    assert "layer,control,framework_clause,driven_by,terraform_resource,emitted,reason" in flat
    assert "never claims a control that was not emitted" in flat
    assert "every `emitted: false` `controls[]` row has `terraform_resource: null`" in flat


# --- Part 7: human-required caveats per vertical ---

def test_part7_lists_human_required_per_vertical() -> None:
    text = _read(SHARED_CORE)
    part7 = text[text.index("## Part 7 — Caveats"):text.index("## Part 8")]
    for needle in ("segregation-of-duties", "DORA ICT third-party register", "HITRUST assessor",
                   "e-signature workflow", "nationality-gated", "authorizing official",
                   "verifiable parental-consent", "directory-information"):
        assert needle in " ".join(part7.split()), needle
    assert "The tool emits infrastructure; it cannot perform a vertical" in " ".join(part7.split())


# --- Wiring: gcp-to-aws end-to-end ---

def test_schema_preferences_carries_the_vertical_row() -> None:
    text = _read(GCP_SCHEMA_PREFS)
    row = next((ln for ln in text.splitlines() if ln.strip().startswith("| `vertical`")), None)
    assert row is not None, "schema-preferences catalog has no vertical row"
    assert "CQ0" in row
    for v in ("fintech", "healthcare", "govtech", "edtech"):
        assert v in row, v
    assert "Part 2b" in row and "Part 3b" in row
    assert "Never inferred from discovery" in row


def test_clarify_global_wires_cq0_before_q2() -> None:
    flat = _flat(GCP_CLARIFY_GLOBAL)
    assert "**Vertical question (CQ0, asked before Q2).**" in flat
    assert "pre-highlight" in flat and "never** auto-confirms Q2" in flat
    assert '"vertical": { "disposition": "ESSENTIAL", "value": null, "default": "general" }' in flat
    # The consumers table names vertical.
    assert "| `vertical` | CQ0 pre-highlights a Q2 regime" in flat


def test_generate_infra_emits_worm_evidence_and_vertical_controls() -> None:
    text = _read(GCP_GEN_INFRA)
    flat = " ".join(text.split())
    # Output table rows.
    assert "`compliance-evidence.json` (+ `.csv`)" in flat
    # Step 1.6 vertical emission.
    assert "WORM retention preset** (fintech, healthcare)" in flat
    assert "Emit it\n    **LIVE**".replace("\n    ", " ") in flat or "Emit it **LIVE**" in flat
    # CloudTrail data events ride a SEPARATE data-events-only trail (not selectors on the baseline
    # trail), so compliance.tf stays deletable without breaking `terraform validate`.
    assert "CloudTrail data events** (fintech, healthcare)" in flat
    assert "**separate, data-events-only** `aws_cloudtrail` in `compliance.tf`" in flat
    assert "include_management_events = false" in flat
    # FIPS is a conditional edit to the single provider in main.tf, not a second provider block.
    assert "use_fips_endpoint = true`" in flat
    assert "the single `provider \"aws\"` block in `main.tf`" in flat
    assert "Data-minimization lifecycle** (edtech)" in flat
    # The destructive minors'-data lifecycle is emitted commented-out, not live.
    assert "emitted **commented-out**" in flat
    # Evidence artifact emission, both files, Part 8.
    assert "compliance-evidence.json`" in flat and "compliance-evidence.csv`" in flat
    assert "compliance-core.md **Part 8**" in flat
    assert "ignored by `terraform apply`" in flat


def test_report_renders_vertical_posture_and_human_required() -> None:
    flat = _flat(GCP_GEN_REPORT)
    # Rendered for any non-general vertical, NOT gated on compliance.tf — so edtech-without-regime
    # (CQ0's common edtech outcome) still surfaces FERPA/COPPA guidance.
    assert "Vertical posture (only when `design_constraints.vertical` ≠ `general`):" in flat
    assert '**"Vertical: `<vertical>`"**' in flat
    assert '**"The tool cannot do these — your team must"**' in flat
    assert "IAM scopes what a principal may do, not who is a U.S. person or screened" in flat
    assert "`terraform/compliance-evidence.json`** (+ `.csv`)" in flat
    # The no-regime branch is spelled out (advisory prose decoupled from the regime-gated Terraform).
    assert "no Terraform compliance posture was emitted because no regime was confirmed" in flat


def test_estimate_prices_cloudtrail_data_events_with_usage_assumption() -> None:
    flat = _flat(GCP_ESTIMATE)
    assert "CloudTrail data events" in flat
    assert '`line: "cloudtrail_data_events"`' in flat
    assert '`metric: "data_events"`' in flat and '`unit: "events/month"`' in flat
    # The group's inputs now include vertical.
    assert "`design_constraints.{vertical,compliance,data_classification,key_management,audit_log_retention_years,network_isolation}`" in flat


def test_pricing_cache_has_the_cloudtrail_data_events_row() -> None:
    text = _read(GCP_PRICING_COMPLIANCE)
    posture = text[text.index("## Compliance & Security Posture"):]
    assert "### CloudTrail data events (vertical: fintech / healthcare" in posture
    ct = posture[posture.index("### CloudTrail data events"):posture.index("### AWS Config conformance pack")]
    assert "$0.10 per 100K events" in ct
    assert '`line: "cloudtrail_data_events"`' in ct
    assert "priced at us-east-1 (unmultiplied)" in ct


def test_compliance_core_is_vendored_byte_identical_into_gcp() -> None:
    canon = SHARED_CORE.read_bytes()
    vend = GCP / "references" / "vendored" / "compliance" / "compliance-core.md"
    assert vend.read_bytes() == canon


def test_compliance_core_part4_item6_cloudtrail_is_a_separate_trail() -> None:
    """Part 4 item 6 is the HCL method every skill builds `compliance.tf` from. Its CloudTrail
    bullet must emit a SEPARATE data-events-only trail with its own bucket in `compliance.tf` —
    never selectors on the baseline trail, which would make `compliance.tf` depend on `baseline.tf`
    and break its deletability. (Parity guarantees the four vendored copies match this canonical.)"""
    core = _flat(SHARED_CORE)
    assert "**separate, data-events-only** `aws_cloudtrail` in `compliance.tf`" in core
    assert "include_management_events = false" in core
    assert "own dedicated log bucket" in core
    # The old pattern is gone: no selectors on the baseline trail, no "do not emit a second trail".
    assert "data-event selectors to the trail `baseline.tf` already defines" not in core
    assert "do not emit a second trail" not in core
    # FIPS rides the single main.tf provider, not a second provider block in compliance.tf.
    assert 'the single `provider "aws"` block in `main.tf`' in core
    # Part 8 names the compliance.tf trail, not the baseline trail.
    assert "the vertical data-events trail is its own `aws_cloudtrail` in `compliance.tf`, not the baseline trail" in core


# --- Wiring: render-to-aws end-to-end (PR C) ---
#
# render diverges from gcp: it stores constraints under `global.*` (not `design_constraints`),
# wires the compliance sub-flow in clarify-governance.md (not clarify-global.md), prices the
# posture from the shared `aws-infra-pricing.json` `compliance_posture` bands (not a markdown
# pricing-cache-compliance.md), and its schema-preferences is a prose contract (not a catalog
# table). So render's vertical column is `global.vertical`, and these assertions mirror the gcp
# slice adapted to those conventions.

RENDER = SKILLS / "render-to-aws"
RENDER_CLARIFY_GOV = RENDER / "references" / "phases" / "clarify" / "clarify-governance.md"
RENDER_SCHEMA_MD = RENDER / "references" / "shared" / "schema-preferences.md"
RENDER_SCHEMA_JSON = RENDER / "references" / "shared" / "schema-render-preferences.json"
RENDER_GEN_BASELINE = RENDER / "references" / "phases" / "generate" / "generate-artifacts-baseline.md"
RENDER_GEN_INFRA = RENDER / "references" / "phases" / "generate" / "generate-artifacts-infra.md"
RENDER_GEN_DOCS = RENDER / "references" / "phases" / "generate" / "generate-artifacts-docs.md"
RENDER_GEN_REPORT = RENDER / "references" / "phases" / "generate" / "generate-artifacts-report.md"
RENDER_ESTIMATE = RENDER / "references" / "phases" / "estimate" / "estimate-infra.md"
RENDER_RATE_MAP = RENDER / "knowledge" / "estimate" / "render-service-rate-map.json"
RENDER_PRICING = RENDER / "references" / "vendored" / "pricing" / "aws-infra-pricing.json"


def test_render_clarify_governance_wires_cq0_to_global_vertical() -> None:
    text = _read(RENDER_CLARIFY_GOV)
    assert "## Vertical / industry sector (CQ0, asked before Q2)" in text
    flat = _flat(RENDER_CLARIFY_GOV)
    assert "never** auto-selects or auto-confirms Q2" in flat
    assert "pre-highlight" in flat
    assert "surface its resolved value in `global.vertical`" in flat
    for v in ("general", "fintech", "healthcare", "govtech", "edtech"):
        assert v in flat, v
    assert "never inferred from discovery" in flat.lower()
    # general is a no-op across Part 2b and Part 3b.
    assert '`global.vertical: "general"` fires neither Part 2b nor Part 3b' in flat
    # A persisted question row for the vertical.
    assert "| `global.vertical` |" in text


def test_render_schema_declares_the_vertical_constraint() -> None:
    schema = json.loads(_read(RENDER_SCHEMA_JSON))
    vertical = schema["properties"]["global"]["properties"]["vertical"]
    assert set(vertical["enum"]) == set(VERTICALS)
    # Prose contract names it too.
    flat = _flat(RENDER_SCHEMA_MD)
    assert "`global.vertical`" in flat and "CQ0" in flat
    for v in ("fintech", "healthcare", "govtech", "edtech"):
        assert v in flat, v
    assert "never inferred from discovery" in flat.lower()
    assert "Part 2b" in flat and "Part 3b" in flat


def test_render_baseline_emits_worm_dataevents_and_evidence() -> None:
    text = _read(RENDER_GEN_BASELINE)
    flat = " ".join(text.split())
    assert "### Vertical controls (`global.vertical` ≠ `general`)" in text
    # Rides the regime-gated compliance.tf — never emits a control on its own.
    assert "only when a real regime (Q2) is present" in flat
    # WORM preset, emitted LIVE, years never hard-coded.
    assert "WORM retention preset" in flat and "Emit it **LIVE**" in flat
    assert "var.records_retention_years" in flat and "never hard-coded" in flat
    # CloudTrail data events ride a SEPARATE data-events-only trail in compliance.tf.
    assert "**separate, data-events-only** `aws_cloudtrail` in `compliance.tf`" in flat
    assert "include_management_events = false" in flat
    # FIPS edits the single main.tf provider, not compliance.tf.
    assert "use_fips_endpoint = true" in flat and 'the single `provider "aws"` block in `main.tf`' in flat
    # Data-minimization lifecycle emitted commented-out (it deletes objects).
    assert "emitted **commented-out**" in flat
    # Thread 2 (PR #997): the edtech expiration-days variable ships commented-out beside the
    # lifecycle in compliance.tf — never live in variables.tf — so a disabled control does not
    # break `terraform plan`.
    assert "commented-out in `compliance.tf` directly beside the lifecycle block" in flat
    assert "not live in `variables.tf`" in flat
    assert 'terraform plan -input=false` fail' in flat
    # Evidence artifact, both files, Part 8, ignored by apply.
    assert "compliance-evidence.json" in flat and "compliance-evidence.csv" in flat
    assert "**Part 8**" in flat
    assert "ignored by `terraform apply`" in flat
    assert "never claims a control that was not emitted" in flat


def test_render_infra_declares_fips_and_worm_variables() -> None:
    flat = _flat(RENDER_GEN_INFRA)
    assert 'use_fips_endpoint = true' in flat and 'the **single** `provider "aws"` block' in flat
    assert "`records_bucket_name`" in flat and "`records_retention_years`" in flat
    assert "**no default**" in flat
    # The shared WORM validation is >= 1, never a hard >= 6 (breaks healthcare).
    assert "var.records_retention_years >= 1" in flat
    assert "terraform.tfvars.example" in flat
    # Per-vertical floor: fintech max(CQ3, 6), healthcare resolved CQ3.
    assert "max(CQ3, 6)" in flat
    # Thread 2 (PR #997): the edtech expiration-days variable is NOT declared live here — it ships
    # commented-out beside its lifecycle, so a disabled control never breaks `terraform plan`.
    assert "do **not** declare the data-minimization expiration-days variable live in `variables.tf`" in flat
    assert "commented-out beside the lifecycle block" in flat


def test_render_report_renders_vertical_posture_and_human_required() -> None:
    flat = _flat(RENDER_GEN_REPORT)
    assert "Vertical posture (only when `global.vertical` ≠ `general`)" in flat
    # Renders independently of the regime gate (edtech-without-regime still gets guidance).
    assert "independently of the regime gate" in flat
    assert "no Terraform compliance posture was emitted because no regime was confirmed" in flat
    assert "The tool cannot do these — your team must" in flat
    assert "IAM scopes what a principal may do, not who is a U.S. person or screened" in flat
    assert "compliance-evidence.json" in flat


def test_render_estimate_prices_cloudtrail_data_events() -> None:
    flat = _flat(RENDER_ESTIMATE)
    assert "CloudTrail data events" in flat
    assert "compliance_posture.cloudtrail_data_events" in flat
    # The group's inputs now include vertical.
    assert "global.{vertical,compliance,data_classification,key_management,audit_log_retention_years,network_isolation}" in flat
    # The WORM preset adds S3 storage only (no new estimate line).
    assert "adds **S3 storage only**" in flat
    # Thread 3 (PR #997): render records exactly ONE usage_assumptions shape for this row — the
    # USD/month posture convention, with metric = the compliance_posture key so the report finds
    # it — and that shape REPLACES the Part 5 / shared-note events/month assumption.
    assert '`metric: "cloudtrail_data_events"`' in flat
    assert '`unit: "USD/month"`' in flat
    assert "**replaces** the generic event-count assumption" in flat
    assert "the key must be the `metric`" in flat


def test_render_docs_carry_vertical_compliance_activation() -> None:
    """Thread 1 (PR #997): render's MIGRATION_GUIDE.md producer must carry the Part 6 vertical
    activation gates (items 6–8), gated on compliance.tf — the WORM preset is emitted LIVE, so its
    confirm-before-lock gate is its only confirmation step and must reach the user."""
    text = _read(RENDER_GEN_DOCS)
    flat = " ".join(text.split())
    assert "### Compliance posture activation" in text
    assert "only when `terraform/compliance.tf` was generated" in flat
    assert "Part 6 runbook" in flat
    # Item 6 — WORM confirm-before-lock (the LIVE control's only gate).
    assert "WORM records-retention gate" in flat
    assert "before the first `apply`" in flat and "irreversible" in flat
    assert "This LIVE control's only confirmation gate is this runbook step." in flat
    # Item 7 — FIPS stays on after deleting compliance.tf.
    assert "FIPS endpoints note" in flat
    assert "Deleting `compliance.tf` does **not** turn FIPS off" in flat
    # Item 8 — edtech lifecycle + its variable uncomment together.
    assert "Data-minimization lifecycle confirm" in flat
    assert "uncomment the lifecycle block and its variable together" in flat
    # HUMAN-REQUIRED heading + evidence pointer carried in the runbook.
    assert "the tool cannot do these — your team must" in flat
    assert "compliance-evidence.json" in flat


def test_render_rate_map_and_pricing_carry_cloudtrail_data_events() -> None:
    rate_map = json.loads(_read(RENDER_RATE_MAP))
    assert rate_map["components"]["Amazon CloudTrail data events"]["pricing"] == "compliance_posture.cloudtrail_data_events"
    pricing = json.loads(_read(RENDER_PRICING))
    row = pricing["compliance_posture"]["cloudtrail_data_events"]
    assert row["per_100k_events"] == 0.10
    assert row["typical_monthly_low"] >= 1


def test_render_generate_applies_the_fips_region_gate() -> None:
    """Render's merged FIPS generate path must gate `use_fips_endpoint` on the target Region having
    FIPS endpoints (US / Canada / GovCloud), deferring to the canonical gate in compliance-core.md
    Part 4 item 6; in any other Region it emits nothing and records a `fips_region_unavailable`
    warning, so a plan/apply against a non-existent `*-fips` hostname cannot occur."""
    infra = _flat(RENDER_GEN_INFRA)
    assert "only when `var.aws_region` is a Region that offers FIPS endpoints" in infra
    # Region IDs are stated inline as render's own policy, so the fragment is accurate
    # standalone and does not depend on vendored compliance-core content being present.
    for region in ("us-east-1", "us-east-2", "us-west-1", "us-west-2",
                   "ca-central-1", "ca-west-1", "us-gov-east-1", "us-gov-west-1"):
        assert region in infra, f"infra must name the FIPS Region {region} inline"
    assert "This is render's FIPS Region gate" in infra
    assert "consistent with the shared FIPS Region rule in" in infra
    assert "compliance-core.md` Part 4 item 6" in infra
    assert "emit **nothing** for FIPS" in infra
    assert "`generation-warnings.json` entry (code `fips_region_unavailable`)" in infra
    assert "`*-fips` hostname" in infra
    # The new warning code is a member of render's generation-warnings enum.
    schema = json.loads(_read(RENDER / "references" / "shared" / "schema-generation-warnings.json"))
    codes = schema["$defs"]["warning"]["properties"]["code"]["enum"]
    assert "fips_region_unavailable" in codes


def test_render_fips_region_skip_mirrored_on_report_and_evidence() -> None:
    """A govtech FIPS control skipped because the target Region has no FIPS endpoints must be
    reported as NOT emitted (with reason), recorded `emitted: false` in the evidence file, and
    carry a matching `fips_region_unavailable` ledger warning — so the report never presents FIPS
    as active when the provider line was not written."""
    report = _flat(RENDER_GEN_REPORT)
    assert "FIPS endpoints are a conditional emission" in report
    assert "skipped because the target Region has no FIPS endpoints" in report
    assert "`emitted: false`" in report
    # The report's Step 3.9 ledger emits the new warning for the Region-skip case.
    assert "`fips_region_unavailable`" in report
    # Evidence (baseline fragment) records the skip as emitted:false with a reason, agreeing with it.
    baseline = _flat(RENDER_GEN_BASELINE)
    assert "skipped because the target Region has no FIPS endpoints" in baseline
    assert "recorded `emitted: false` with a `reason` naming the non-FIPS Region" in baseline
    assert "the evidence file and the report agree it was not applied" in baseline
    # The baseline FIPS *bullet* itself (not only the evidence paragraph) carries the Region gate,
    # so it cannot contradict the emitted:false row by still implying govtech+regime alone emits FIPS.
    assert "and on the target Region offering FIPS endpoints" in baseline
    assert "`fips_region_unavailable` warning" in baseline
    for region in ("us-east-1", "ca-central-1", "us-gov-west-1"):
        assert region in baseline, f"baseline FIPS bullet must name the FIPS Region {region}"
    # The runbook note states the Region gate and the warning.
    docs = _flat(RENDER_GEN_DOCS)
    assert "FIPS is emitted only when the target Region offers FIPS endpoints" in docs
    assert "`fips_region_unavailable`" in docs


def test_compliance_core_is_vendored_byte_identical_into_render() -> None:
    canon = SHARED_CORE.read_bytes()
    vend = RENDER / "references" / "vendored" / "compliance" / "compliance-core.md"
    assert vend.read_bytes() == canon


# --- Wiring: heroku-to-aws end-to-end (mirrors the gcp slice; Heroku's file layout differs) ---

HEROKU = SKILLS / "heroku-to-aws"
HEROKU_CLARIFY = HEROKU / "references" / "phases" / "clarify" / "clarify-interview.md"
HEROKU_GEN_TF = HEROKU / "references" / "phases" / "generate" / "generate-terraform.md"
HEROKU_GEN_REPORT = HEROKU / "references" / "phases" / "generate" / "generate-report.md"
HEROKU_GEN_ASSEMBLE = HEROKU / "references" / "phases" / "generate" / "generate-assemble.md"
HEROKU_ESTIMATE_COMPLIANCE = HEROKU / "references" / "phases" / "estimate" / "estimate-cost-engine-compliance.md"
HEROKU_ESTIMATE_ENGINE = HEROKU / "references" / "phases" / "estimate" / "estimate-cost-engine.md"
HEROKU_PRICING = HEROKU / "references" / "shared" / "heroku-pricing-cache.md"


def test_heroku_clarify_interview_wires_cq0_before_q2() -> None:
    text = _read(HEROKU_CLARIFY)
    # CQ0 is a section before the Q2 compliance question.
    assert "#### CQ0 — Vertical / Industry Sector (asked **before** Q2)" in text
    assert text.index("#### CQ0") < text.index("#### Q2 — Compliance Requirements")
    flat = _flat(HEROKU_CLARIFY)
    # Pre-highlight, never auto-confirm; the six options and the five verticals.
    assert "pre-highlight" in flat
    assert "never** auto-selects or auto-confirms Q2" in flat
    assert "The highlight is a prompt, not a decision." in flat
    for opt in ("General SaaS / consumer / developer tools", "Financial services / fintech",
                "Healthcare / life sciences", "Government / public sector / defense",
                "Education / children's services", "Other / prefer not to say"):
        assert opt in text, opt
    for val in VERTICALS:
        assert f'vertical: "{val}"' in text, val
    assert '**Default:** `vertical: "general"`' in text
    assert "Never infer a vertical from discovery" in flat
    assert "design_constraints.vertical" in flat
    # CQ0 actually fires: it is on the fast path (before Q2) and in the full-flow Global batch.
    assert "**CQ0** — vertical / industry sector" in text
    assert "Q1, CQ0, Q2, Q3, Q5, Q5c, Q12c" in text


def test_heroku_schema_catalog_carries_the_vertical_row() -> None:
    # Heroku has no schema-preferences.md; CQ0 in clarify-interview.md is its vertical schema
    # declaration, and the report row catalog renders it in the preferences table.
    flat = _flat(HEROKU_CLARIFY)
    assert "under `design_constraints.vertical` as one wrapper object" in flat
    for v in ("fintech", "healthcare", "govtech", "edtech"):
        assert v in flat, v
    report = _flat(HEROKU_GEN_REPORT)
    assert "`design_constraints.vertical` · CQ0 ·" in report
    assert "Part 2b" in report and "Part 3b" in report


def test_heroku_generate_emits_worm_evidence_and_vertical_controls() -> None:
    flat = _flat(HEROKU_GEN_TF)
    # Output table rows.
    assert "`compliance-evidence.json` (+ `.csv`)" in flat
    # Step 1.6 vertical emission.
    assert "WORM retention preset** (fintech, healthcare)" in flat
    assert "Emit it **LIVE**" in flat
    # CloudTrail data events ride a SEPARATE data-events-only trail in compliance.tf.
    assert "CloudTrail data events** (fintech, healthcare)" in flat
    assert "**separate, data-events-only** `aws_cloudtrail` in `compliance.tf`" in flat
    assert "include_management_events = false" in flat
    # FIPS is a conditional edit to the single provider in main.tf, not a second provider block.
    assert "use_fips_endpoint = true`" in flat
    assert "the single `provider \"aws\"` block in `main.tf`" in flat
    # The destructive minors'-data lifecycle is emitted commented-out, not live.
    assert "Data-minimization lifecycle** (edtech)" in flat
    assert "emitted **commented-out**" in flat
    # WORM variables + per-vertical floor into tfvars.example (no Terraform default).
    assert "Declare both WORM variables" in flat
    assert "`records_retention_years` with **no default**" in flat
    assert "terraform.tfvars.example" in flat
    assert "`max(CQ3, 6)` for fintech / the resolved CQ3 for healthcare" in flat
    # Evidence artifact emission, both files, Part 8.
    assert "compliance-evidence.json`" in flat and "compliance-evidence.csv`" in flat
    assert "compliance-core.md **Part 8**" in flat
    assert "ignored by `terraform apply`" in flat


def test_heroku_generate_assemble_validates_the_evidence_artifact() -> None:
    flat = _flat(HEROKU_GEN_ASSEMBLE)
    assert "compliance-evidence.json" in flat and "compliance-evidence.csv" in flat


def test_heroku_report_renders_vertical_posture_and_human_required() -> None:
    flat = _flat(HEROKU_GEN_REPORT)
    assert "Vertical posture (only when `design_constraints.vertical` ≠ `general`):" in flat
    assert '**"Vertical: `<vertical>`"**' in flat
    assert '**"The tool cannot do these — your team must"**' in flat
    assert "IAM scopes what a principal may do, not who is a U.S. person or screened" in flat
    assert "`terraform/compliance-evidence.json`** (+ `.csv`)" in flat
    # The no-regime branch is spelled out (advisory prose decoupled from the regime-gated Terraform).
    assert "no Terraform compliance posture was emitted because no regime was confirmed" in flat


def test_heroku_estimate_prices_cloudtrail_data_events_with_usage_assumption() -> None:
    flat = _flat(HEROKU_ESTIMATE_COMPLIANCE)
    assert "CloudTrail data events" in flat
    assert '`line: "cloudtrail_data_events"`' in flat
    assert '`metric: "data_events"`' in flat and '`unit: "events/month"`' in flat
    # The compliance entry now keys off the vertical too.
    assert "design_constraints.vertical" in flat
    # The cost engine loads the entry and names the vertical line.
    engine = _flat(HEROKU_ESTIMATE_ENGINE)
    assert "CloudTrail data events" in engine and "vertical" in engine


def test_heroku_pricing_cache_has_the_cloudtrail_data_events_row() -> None:
    text = _read(HEROKU_PRICING)
    assert "### CloudTrail data events (vertical: fintech / healthcare" in text
    ct = text[text.index("### CloudTrail data events"):]
    assert "$0.10 per 100K events" in ct
    assert '`line: "cloudtrail_data_events"`' in ct
    assert "priced at us-east-1 (unmultiplied)" in ct


# --- Review-feedback fixes on the heroku slice (PR #996 threads) ---

HEROKU_GEN_DOCS = HEROKU / "references" / "phases" / "generate" / "generate-docs.md"
HEROKU_GEN_FINISH = HEROKU / "references" / "phases" / "generate" / "generate-terraform-finish.md"


def test_heroku_clarify_applies_part2b_vertical_bias_on_skipped_cq() -> None:
    # Heroku's clarify window does not load compliance-core, so the Part 2b bias is inlined.
    flat = _flat(HEROKU_CLARIFY)
    assert "Vertical bias on a skipped CQ" in flat
    assert "strongest of" in flat
    # The biased skip stays inside the sources enum and records attribution separately
    # (sources.<CQ> is never widened to a "default:vertical-*" value).
    assert "default:vertical-" not in flat
    assert '`sources.<CQ>: "default"`' in flat
    assert "metadata.vertical_biased_defaults" in flat
    assert "CQ3 `audit_log_retention_years`" in flat and "**`6`**" in flat
    assert "CQ2 `key_management`" in flat and "**`cmk`**" in flat
    assert "CQ4 `network_isolation`" in flat and "**`no_public`**" in flat
    assert "CQ1 `data_classification`" in flat and '**`\"pii\"`**' in flat
    # CQ0 now has a Defaults Table row.
    assert "CQ0 — Vertical / industry" in flat


def test_heroku_vertical_biased_defaults_stays_in_sources_enum() -> None:
    # clarify-assemble documents the metadata field + keeps the sources enum at user/extracted/default.
    assemble = _read(HEROKU / "references" / "phases" / "clarify" / "clarify-assemble.md")
    assert "metadata.vertical_biased_defaults" in assemble
    assert '`"user"`, `"extracted"`, or `"default"`' in assemble
    # Both consumers named in the rule actually read the field: the report AND the evidence artifact.
    assert "metadata.vertical_biased_defaults" in _read(HEROKU_GEN_REPORT)
    tf = _read(HEROKU_GEN_TF)
    assert "metadata.vertical_biased_defaults" in tf
    # The evidence artifact's driven_by attribution matches the Part 8 example shape.
    assert "vertical:fintech default" in tf


def test_heroku_runbook_carries_worm_fips_and_edtech_steps() -> None:
    flat = _flat(HEROKU_GEN_DOCS)
    # WORM confirm-before-lock gate, ordered BEFORE the first apply.
    assert "because it is irreversible" in flat
    assert "before the first `apply`" in flat
    # FIPS persists in main.tf after deleting compliance.tf; FIPS is Region-gated.
    assert "FIPS endpoints" in flat and "does **not** turn FIPS off" in flat
    assert "US, Canada and GovCloud" in flat
    # edtech data-minimization confirm step.
    assert "Data-minimization lifecycle" in flat and "deletes objects" in flat.lower()


def test_heroku_fips_is_region_gated() -> None:
    flat = _flat(HEROKU_GEN_TF)
    assert "Region gate (required)" in flat
    # US / Canada / GovCloud region ids are named so a non-FIPS region emits nothing.
    for r in ("us-east-1", "ca-central-1", "us-gov-west-1"):
        assert r in flat, r
    assert "do not emit the setting" in flat.lower() or "do **not** emit the setting" in flat
    assert "generation-warnings.json" in flat


def test_heroku_worm_vars_are_wired_end_to_end() -> None:
    # The Step 11 tfvars.example template carries the records_* block.
    finish = _read(HEROKU_GEN_FINISH)
    assert "records_bucket_name" in finish and "records_retention_years" in finish
    # The opt-out of deleting compliance.tf is documented as two-step (vars have no default).
    tf = _flat(HEROKU_GEN_TF)
    assert "also\n  removing these two variables".replace("\n  ", " ") in tf or "also removing these two variables" in tf
    docs = _flat(HEROKU_GEN_DOCS)
    assert "two-step" in docs and "records_bucket_name" in docs


def test_heroku_worm_tfvars_sample_lines_are_uncommented() -> None:
    # Both WORM vars are REQUIRED (no default), so the terraform.tfvars.example sample MUST show
    # them uncommented — a commented sample fails `terraform plan` with "No value for required
    # variable". Fail if either assignment line is commented out or missing.
    finish = _read(HEROKU_GEN_FINISH)
    for var, pat in (
        ("records_bucket_name", re.compile(r"(?m)^records_bucket_name\s*=")),
        ("records_retention_years", re.compile(r"(?m)^records_retention_years\s*=")),
    ):
        assert pat.search(finish), f"{var} must appear as an uncommented assignment"
        assert not re.search(rf"(?m)^#\s*{var}\s*=", finish), f"{var} sample must not be commented out"


def test_heroku_cloudtrail_data_events_has_a_default_count() -> None:
    cache = _read(HEROKU_PRICING)
    assert "1,000,000 events/month" in cache
    assert "Default event count" in cache
    est = _read(HEROKU_ESTIMATE_COMPLIANCE)
    assert "1,000,000 events/month" in est
    assert '`value: 1000000`' in est


def test_vertical_general_adds_nothing_downstream() -> None:
    """The default general vertical must be documented as a no-op across every surface, so a run that
    never answers CQ0 behaves exactly like today."""
    for p in (SHARED_CLARIFY, SHARED_CORE):
        flat = _flat(p)
        assert "general" in flat
    assert "adds no vertical controls" in _flat(SHARED_CLARIFY)
    assert "`vertical: \"general\"` fires neither" in _flat(SHARED_CLARIFY)
    core = _flat(SHARED_CORE)
    assert "Part 2b — Per-vertical default bias (fires when `vertical ≠ general`)" in core
    assert "Part 3b — Vertical → framework → control matrix (fires when `vertical ≠ general`)" in core


# --- Wiring: azure-to-aws end-to-end (PR A) ---
#
# azure's compliance question is Q-A1c (not Q2); it prices the compliance posture from the vendored
# aws-infra-pricing.json (not a markdown cache); its compliance pricing method file is
# estimate-infra-compliance.md. The shared cores / gcp touchpoints / render wiring are on main; these
# assertions cover only the azure-specific wiring this PR adds.

AZURE = SKILLS / "azure-to-aws"
AZ_CLARIFY_GLOBAL = AZURE / "references" / "phases" / "clarify" / "clarify-global.md"
AZ_CLARIFY_ASSEMBLE = AZURE / "references" / "phases" / "clarify" / "clarify-assemble.md"
AZ_CLARIFY = AZURE / "references" / "phases" / "clarify" / "clarify.md"
AZ_GEN_INFRA = AZURE / "references" / "phases" / "generate" / "generate-artifacts-infra.md"
AZ_GEN_REPORT = AZURE / "references" / "phases" / "generate" / "generate-artifacts-report.md"
AZ_GEN_DOCS = AZURE / "references" / "phases" / "generate" / "generate-artifacts-docs.md"
AZ_GEN_ASSEMBLE = AZURE / "references" / "phases" / "generate" / "generate-assemble.md"
AZ_ESTIMATE = AZURE / "references" / "phases" / "estimate" / "estimate-infra.md"
AZ_ESTIMATE_COMPLIANCE = AZURE / "references" / "phases" / "estimate" / "estimate-infra-compliance.md"
AZ_SCHEMA_PREFS = AZURE / "references" / "shared" / "schema-preferences.md"
AZ_PRICING_JSON = AZURE / "references" / "vendored" / "pricing" / "aws-infra-pricing.json"


def test_azure_schema_preferences_carries_the_vertical_row() -> None:
    text = _read(AZ_SCHEMA_PREFS)
    row = next((ln for ln in text.splitlines() if ln.strip().startswith('"vertical"')), None)
    assert row is not None, "azure schema-preferences has no vertical row"
    assert "CQ0" in row
    for v in ("fintech", "healthcare", "govtech", "edtech"):
        assert v in row, v
    assert "Part 2b" in row and "Part 3b" in row
    assert "Never inferred from discovery" in row
    flat = _flat(AZ_SCHEMA_PREFS)
    assert "`design_constraints.vertical` is ESSENTIAL-when-asked but defaults to `general`" in flat


def test_azure_clarify_wires_cq0_before_the_regime_question() -> None:
    flat = _flat(AZ_CLARIFY_GLOBAL)
    assert "**Vertical question (CQ0, asked before Q-A1c).**" in flat
    assert "pre-highlight" in flat and "never** auto-confirms Q-A1c" in flat
    assert '"vertical": { "disposition": "ESSENTIAL", "value": null, "default": "general" }' in flat
    assert "| `vertical` | CQ0 pre-highlights a Q-A1c regime" in flat
    assemble = _flat(AZ_CLARIFY_ASSEMBLE)
    assert "**Vertical question (CQ0, presented before Q-A1c).**" in assemble
    assert 'defaults to `vertical: "general"`' in assemble
    assert '"default:CQ0"' in assemble


def test_azure_cq0_is_on_the_fast_path_and_in_the_count() -> None:
    # Fast path asks CQ0 before Q-A1c; the [N] count includes it.
    assemble = _flat(AZ_CLARIFY_ASSEMBLE)
    assert "`design_constraints.vertical` (**CQ0**, always, asked **before**" in assemble
    clarify = _flat(AZ_CLARIFY)
    assert "two or three answers (CQ0 vertical and compliance" in clarify
    assert "It is 2 or 3 for an eligible estate" in clarify


def test_azure_cq0_skip_is_recorded_on_the_row_not_in_questions_defaulted() -> None:
    # The CQ0 exception: a null vertical resolves to general on the ROW (chosen_by/source),
    # is kept OUT of questions_defaulted[] (whose keys must be PROPOSED + no source), and keeps
    # clarify_status COMPLETE — so the documented skip path does not fail the Validation Checklist.
    assemble = _flat(AZ_CLARIFY_ASSEMBLE)
    assert "`vertical` (CQ0) is the one documented exception." in assemble
    assert "keep `clarify_status: COMPLETE`" in assemble
    assert "Do **not** add `vertical` to `metadata.questions_defaulted[]`" in assemble
    # The Validation Checklist invariant it must not violate is still intact for PROPOSED rows.
    checklist = _read(AZ_CLARIFY_ASSEMBLE)
    assert "resolves to a PROPOSED row whose `value` equals its `default` and carries no `source`" in checklist
    schema = _flat(AZ_SCHEMA_PREFS)
    assert "not** in `metadata.questions_defaulted[]`" in schema
    assert "never rewrite `vertical`'s disposition" in schema


def test_azure_generate_infra_emits_worm_evidence_and_vertical_controls() -> None:
    flat = _flat(AZ_GEN_INFRA)
    assert "`compliance-evidence.json` (+ `.csv`)" in flat
    assert "WORM retention preset** (fintech, healthcare)" in flat
    assert "Emit it **LIVE** (not commented-out)" in flat
    assert "CloudTrail data events** (fintech, healthcare)" in flat
    assert "**separate, data-events-only** `aws_cloudtrail` in `compliance.tf`" in flat
    assert "include_management_events = false" in flat
    assert "use_fips_endpoint = true`" in flat
    assert 'the single `provider "aws"` block in `main.tf`' in flat
    assert "Data-minimization lifecycle** (edtech)" in flat
    assert "emitted **commented-out**" in flat
    assert "compliance-evidence.json`" in flat and "compliance-evidence.csv`" in flat
    assert "compliance-core.md **Part 8**" in flat
    assert "ignored by `terraform apply`" in flat
    assert "`records_retention_years` with **no default**" in flat
    assert "terraform.tfvars.example" in flat
    assert "`max(CQ3, 6)` for fintech / the resolved CQ3 for healthcare" in flat


def test_azure_report_renders_vertical_posture_and_human_required() -> None:
    flat = _flat(AZ_GEN_REPORT)
    assert "Vertical posture (only when `design_constraints.vertical` ≠ `general`):" in flat
    assert '**"Vertical: `<vertical>`"**' in flat
    assert '**"The tool cannot do these — your team must"**' in flat
    assert "IAM scopes what a principal may do, not who is a U.S. person or screened" in flat
    assert "`terraform/compliance-evidence.json`** (+ `.csv`)" in flat
    assert "no Terraform compliance posture was emitted because no regime was confirmed" in flat


def test_azure_runbook_carries_the_worm_fips_edtech_gates() -> None:
    flat = _flat(AZ_GEN_DOCS)
    assert "when `design_constraints.vertical` ≠ `general`" in flat
    assert "WORM confirm-before-lock (fintech, healthcare" in flat
    assert "before the first `terraform apply`**, confirm `records_retention_years`" in flat
    assert "FIPS stays on (govtech, only when FIPS was emitted)" in flat
    assert "Data-minimization expiration (edtech)" in flat


def test_azure_generate_applies_the_fips_region_gate() -> None:
    """Azure's merged FIPS generate path must gate `use_fips_endpoint` on the target Region having
    FIPS endpoints (US / Canada / GovCloud), deferring to the canonical gate in compliance-core.md
    Part 4 item 6; in any other Region it emits nothing and records a `fips_region_unavailable`
    warning, so a plan/apply against a non-existent `*-fips` hostname cannot occur."""
    infra = _flat(AZ_GEN_INFRA)
    assert "only when `var.aws_region` is a Region that offers FIPS endpoints" in infra
    # Region IDs are stated inline as azure's own policy, so the fragment is accurate standalone
    # and does not depend on vendored compliance-core content being present (not yet on main).
    for region in ("us-east-1", "us-east-2", "us-west-1", "us-west-2",
                   "ca-central-1", "ca-west-1", "us-gov-east-1", "us-gov-west-1"):
        assert region in infra, f"infra must name the FIPS Region {region} inline"
    assert "This is azure's FIPS Region gate" in infra
    assert "consistent with the shared FIPS Region rule in" in infra
    assert "compliance-core.md` Part 4 item 6" in infra
    assert "emit **nothing** for FIPS" in infra
    assert "`*-fips` hostname" in infra
    # The infra fragment cannot write generation-warnings.json (the assembler is its single
    # creator); it reports the warning as a warnings[] entry handed to the assembler, like
    # the scripts fragment does for ENGINE_NOT_SUPPORTED.
    assert '`{ code: "fips_region_unavailable", subject: <target Region>, detail }`' in infra
    assert "report a `warnings[]` entry" in infra
    assert "does **not** write `generation-warnings.json` itself" in infra
    assembler = _flat(AZ_GEN_ASSEMBLE)
    assert '`{ code: "fips_region_unavailable", subject: <target Region>, detail }`' in assembler
    assert "Write it as given" in assembler
    assert "the infra fragment does not write `generation-warnings.json` itself" in assembler


def test_azure_fips_region_skip_mirrored_on_report_and_evidence() -> None:
    """A govtech FIPS control skipped because the target Region has no FIPS endpoints must be
    reported as NOT emitted (with reason), recorded `emitted: false` in the evidence file, and
    carry a matching `fips_region_unavailable` ledger warning — so the report never presents FIPS
    as active when the provider line was not written."""
    report = _flat(AZ_GEN_REPORT)
    assert "FIPS endpoints are a conditional emission" in report
    assert "skipped because the target Region has no FIPS endpoints" in report
    assert "`emitted: false`" in report
    assert "`fips_region_unavailable`" in report
    # Evidence (infra fragment) records the skip as the environmental-skip controls[] row that the
    # vendored compliance-core Part 8 defines (reason field + 7-column CSV, landed via #998), so the
    # fragment and the Part 8 it cites agree on one shape.
    infra = _flat(AZ_GEN_INFRA)
    assert "skipped because the target Region has no FIPS endpoints" in infra
    assert "environmental-skip `controls[]` row" in infra
    assert '`layer: "vertical"`' in infra
    assert "`terraform_resource: null`" in infra
    assert "non-null `reason` naming the non-FIPS Region" in infra
    assert "that compliance-core.md Part 8 defines" in infra
    assert "layer,control,framework_clause,driven_by,terraform_resource,emitted,reason" in infra
    assert "the evidence file and the report agree it was not applied" in infra
    # The runbook bullet is scoped to the emitted case and states the Region-skip on its own.
    docs = _flat(AZ_GEN_DOCS)
    assert "FIPS stays on (govtech, only when FIPS was emitted)" in docs
    assert "FIPS is emitted **only when the target Region offers FIPS endpoints**" in docs
    assert "`fips_region_unavailable`" in docs


def test_azure_estimate_prices_cloudtrail_data_events_with_usage_assumption() -> None:
    flat = _flat(AZ_ESTIMATE)
    assert "CloudTrail data events" in flat
    # usage_assumptions schema: `line` is the breakdown line (compliance-posture), data-events is a
    # `metric` COMPONENT of it (estimation-infra.schema.json), with a numeric value.
    assert '`line: "compliance-posture"`' in flat
    assert '`metric: "cloudtrail_data_events"`' in flat
    # Event count aligns to the shared compliance-core Part 5 default (1,000,000), so an azure
    # run reads the same number from its estimate files and from the vendored compliance-core.
    assert "`value: 1000000`" in flat
    assert "`value: 5000000`" not in flat
    assert '`unit: "events/month"`' in flat
    # The old (schema-wrong) form must be gone.
    assert '`line: "cloudtrail_data_events"`' not in flat
    assert '`metric: "data_events"`' not in flat
    assert "`design_constraints.{vertical,compliance,data_classification,key_management,audit_log_retention_years,network_isolation}`" in flat
    comp = _flat(AZ_ESTIMATE_COMPLIANCE)
    assert "**Vertical data-events row (`design_constraints.vertical` ∈ {`fintech`, `healthcare`}).**" in comp
    assert "`compliance_posture.cloudtrail_data_events`" in comp
    assert '`line: "compliance-posture"`' in comp
    assert '`metric: "cloudtrail_data_events"`' in comp
    assert "`1000000`" in comp
    assert "`5000000`" not in comp


def test_azure_vendored_pricing_json_matches_canonical_and_has_the_row() -> None:
    canon = (SKILLS / "shared" / "pricing" / "aws-infra-pricing.json").read_bytes()
    assert AZ_PRICING_JSON.read_bytes() == canon
    data = json.loads(_read(AZ_PRICING_JSON))
    row = data["compliance_posture"]["cloudtrail_data_events"]
    assert row["per_100k_events"] == 0.10
    assert "fintech/healthcare" in row["_note"]
    assert "compliance_posture" in data["region_multipliers"]["unmultiplied"]
    assert "cloudtrail_data_events" not in data["region_multipliers"].get("lines", {})


# --- Shared compliance-fix PR: three shared vertical-compliance fixes + gcp WORM opt-out ---


def test_cq0_condition_is_keyed_on_phase_wiring_not_names() -> None:
    """Fix 1 (round 2): the CQ0 trigger is stated structurally — it fires for exactly those skills
    whose own Clarify+Generate phases wire it, with no hard-coded skill list (azure/heroku do not
    wire it until #995/#996 merge, so the doc must not assert they do). Vendoring the reference is
    not itself the trigger."""
    flat = _flat(SHARED_CLARIFY)
    assert "wires the vertical layer" in flat
    assert "keyed on the skill's **own phase wiring**" in flat
    assert "CQ0 fires for exactly those skills whose Clarify and Generate phases wire it" in flat
    assert "vendoring the reference is not itself the trigger" in flat
    # The negative branch: vendoring the reference is NOT enough — the phase files must wire it.
    assert "vendors `compliance-core.md` but does **not** wire those phase files" in flat
    assert "vendors `compliance-core.md` but does not wire those phase files omits CQ0" in flat
    # The doc must NOT over-assert that azure/heroku already wire CQ0 (they do not at this head).
    assert "(`gcp-to-aws`, `azure-to-aws`, `heroku-to-aws`, `render-to-aws`) wires it" not in flat


def test_cq1_cq4_follow_up_stays_keyed_on_vendoring_not_cq0_wiring() -> None:
    """Fix 1 (round 2): the CQ1–CQ4 data-handling follow-up pre-dates the vertical layer and must
    stay keyed on vendoring compliance-core.md + a real regime — NOT on CQ0 wiring. Otherwise azure,
    which runs CQ1–CQ4 on a regime without wiring CQ0, would be told to omit them."""
    flat = _flat(SHARED_CLARIFY)
    assert "This follow-up pre-dates the vertical layer and is **independent of CQ0**" in flat
    assert "it fires for any regime-bearing run that vendors `compliance-core.md`, whether or not the skill wires CQ0" in flat


def test_fips_region_gate_is_defined_once_in_shared_core() -> None:
    """Fix 2: the FIPS-endpoint Region gate lives once in the shared compliance-core (Part 4 item 6):
    the canonical US/Canada/GovCloud Region list, the non-FIPS-Region warning, and FIPS staying in
    main.tf. It is the authoritative rule a skill applies wherever it emits FIPS; gcp's generate ref
    defers to it. The wording must not over-assert universal inheritance (render's merged path has
    not adopted it yet)."""
    core = _flat(SHARED_CORE)
    assert "canonical FIPS Region gate" in core
    assert "every skill inherits" not in core
    # Honest about the known per-skill gaps rather than claiming all skills already apply it,
    # and accurate about which skills currently lack it: azure-to-aws AND render-to-aws (both merged).
    assert "known per-skill gap to close against this rule" in core
    assert "merged generate path predates this gate" in core
    assert "`azure-to-aws` and `render-to-aws`" in core
    for region in ("us-east-1", "us-east-2", "us-west-1", "us-west-2",
                   "ca-central-1", "ca-west-1", "us-gov-east-1", "us-gov-west-1"):
        assert region in core, f"FIPS Region gate must list {region}"
    assert "`*-fips` hostname that does not exist" in core
    assert "generation-warnings.json" in core
    # Part 6 runbook step restates the gate and keeps FIPS in main.tf.
    assert "It is emitted\n   only when the target Region offers FIPS endpoints" in _read(SHARED_CORE)
    # gcp's generate ref inherits the gate by reference, not by restating the Region list.
    gen = _flat(GCP_GEN_INFRA)
    assert "canonical FIPS Region gate in" in gen
    assert "compliance-core.md` Part 4 item 6" in gen
    assert "generation-warnings.json" in gen


def test_cloudtrail_data_events_default_is_deterministic_one_million() -> None:
    """Fix 3: the CloudTrail data-events line carries a single deterministic default event count —
    1,000,000 events/month (~=$1.00/mo at $0.10/100K) — defined once in compliance-core Part 5 and
    matched by gcp's cache and estimate, so two runs on the same estate price this line identically."""
    for p in (SHARED_CORE, GCP_PRICING_COMPLIANCE, GCP_ESTIMATE):
        flat = _flat(p)
        assert "`value: 1000000`" in flat, f"{p.name} must state value: 1000000 in the usage assumption"
        assert "1,000,000 events/month" in flat, f"{p.name} must state the 1,000,000 events/month default"
    # The shared source-of-truth frames it as the shared low-band default so runs are identical.
    assert "shared default is **1,000,000 events/month" in _read(SHARED_CORE)
    assert "price this line identically" in _flat(SHARED_CORE)


def test_worm_two_step_opt_out_is_documented_on_gcp() -> None:
    """P3 (folded in, adjacent to the CloudTrail fix): because the WORM variables carry no default,
    deleting compliance.tf (the documented opt-out) also requires removing records_bucket_name /
    records_retention_years from variables.tf, or `terraform plan -input=false` fails with
    "No value for required variable". gcp documents this two-step opt-out in both producer files."""
    for p in (GCP_GEN_INFRA, GCP / "references" / "phases" / "generate" / "generate-artifacts-docs.md"):
        flat = _flat(p)
        assert "two-step opt-out" in flat, f"{p.name} must document the two-step WORM opt-out"
        assert "records_bucket_name" in flat and "records_retention_years" in flat
        assert "No value for required variable" in flat


def test_fips_region_skip_is_mirrored_on_report_and_evidence() -> None:
    """Fix 2 (round 2, P3): a govtech FIPS control skipped because the target Region has no FIPS
    endpoints must be reported as NOT emitted (with reason) and recorded emitted:false in the
    evidence file, so the report never presents FIPS as active when the provider line was not
    written."""
    report = _flat(GCP_GEN_REPORT)
    assert "FIPS endpoints are a conditional emission" in report
    assert "skipped because `target_region` has no FIPS endpoints" in report
    assert "`emitted: false`" in report
    infra = _flat(GCP_GEN_INFRA)
    # The skip is recorded in the Part 8 shape: an environmental-skip controls[] row, not human_required[].
    assert "environmental-skip `controls[]` row" in infra
    assert "`emitted: false`, `terraform_resource: null`, and a `reason` naming the non-FIPS Region" in infra
    assert "the evidence file and the report agree it was not applied" in infra
    assert "not** a\n  `human_required[]` item" in _read(GCP_GEN_INFRA)
