"""The #969 compliance-posture gate (`validate-terraform-policy.py --compliance`) is inert
until a generator forwards the user's declared regimes. This suite pins that wiring.

Three skills apply the `tf-best-practices` authoring posture through its black box (they pass
`compliance` into the pre-generation context, so they emit the four gate-checked controls —
VPC flow logs, S3 access logging, customer-managed KMS on secrets, secret rotation — by
construction) AND validate through its post-writing protocol: gcp-to-aws, azure-to-aws, and
heroku-to-aws. Each must pass its declared regime set into the validation context so the shared
protocol forwards it as `--compliance <tokens>`.

The invariant that matters most: when NO regime is declared the gate invocation stays
byte-identical to its pre-signal self (no flag, no behavior change). The positive case proves
the regimes reach the gate; the negative case proves non-compliance migrations are untouched.

render-to-aws invokes the gate DIRECTLY (not through the tf-best-practices black box). It now
emits the four gate-checked controls and forwards its declared regimes to its own gate call
(PR #982), so its direct invocation is pinned here too: the positive `--compliance` wiring read
from `global.compliance`, and the byte-identical no-regime path (no flag). The dedicated
render suite `test_render_compliance_gate_enforcement.py` proves the emitted controls pass the
gate end-to-end.
"""
from __future__ import annotations

import re
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"

PROTOCOL = SKILLS / "tf-best-practices/references/terraform-validation.md"
SKILL_MD = SKILLS / "tf-best-practices/SKILL.md"
GCP = SKILLS / "gcp-to-aws/references/phases/generate/generate.md"
AZURE = SKILLS / "azure-to-aws/references/phases/generate/generate.md"
HEROKU = SKILLS / "heroku-to-aws/references/phases/generate/generate-assemble.md"
RENDER = SKILLS / "render-to-aws/references/phases/generate/generate-assemble.md"

# The three baseline specs that must emit S3 access logging for the account-baseline buckets
# under a gating regime (pci/hipaa/fedramp), to a dedicated SSE-S3 sink. The
# good-compliance-baseline-buckets gate fixture mirrors this shape; these pins tie the specs to
# it, so deleting the sink/logging bullets fails a wiring assertion, not only a line-count pin.
BASELINE_SPECS = {
    "gcp-to-aws": SKILLS / "gcp-to-aws/references/phases/generate/generate-artifacts-infra.md",
    "azure-to-aws": SKILLS / "azure-to-aws/references/phases/generate/generate-artifacts-infra.md",
    "heroku-to-aws": SKILLS / "heroku-to-aws/references/phases/generate/generate-terraform.md",
}
# Every baseline bucket the stack creates is logged — the posture row's "every bucket the stack
# creates". The set is per-skill because the baseline buckets differ: gcp and azure emit a
# remote-state bucket (gcp Step 1a, azure's Remote State section), so they also log it; heroku
# uses local state (no backend block, no state-bucket generate step), so it has no
# `aws_s3_bucket.tfstate` — requiring `aws_s3_bucket_logging.tfstate` there would pin a bullet
# that makes the generated baseline.tf reference an undeclared resource and fail `terraform validate`.
_STATE_BUCKET_LOGGING = ("aws_s3_bucket_logging.tfstate",)
_BASELINE_LOGGING_TOKENS = {
    "gcp-to-aws": (
        "aws_s3_bucket.s3_access_logs",
        "aws_s3_bucket_logging.cloudtrail_logs",
        "aws_s3_bucket_logging.config_logs",
        *_STATE_BUCKET_LOGGING,
    ),
    "azure-to-aws": (
        "aws_s3_bucket.s3_access_logs",
        "aws_s3_bucket_logging.cloudtrail_logs",
        "aws_s3_bucket_logging.config_logs",
        *_STATE_BUCKET_LOGGING,
    ),
    "heroku-to-aws": (
        "aws_s3_bucket.s3_access_logs",
        "aws_s3_bucket_logging.cloudtrail_logs",
        "aws_s3_bucket_logging.config_logs",
    ),
}

# Each wired caller: its doc, the authoritative persisted regime source it must name, and the
# exact byte-identical no-regime clause. The clause is pinned verbatim (not a bare "unchanged"
# substring, which already occurs elsewhere in gcp's generate.md) so deleting the wiring fails.
WIRED = {
    "gcp-to-aws": (
        GCP,
        "design_constraints.compliance.value",
        "When that set is empty, pass nothing: the gate invocation is then unchanged.",
    ),
    "azure-to-aws": (
        AZURE,
        "design_constraints.compliance.value",
        "when the set is empty, pass nothing and the gate invocation is unchanged",
    ),
    "heroku-to-aws": (
        HEROKU,
        "global.compliance",
        "when the set is empty, pass nothing and the checker invocation is unchanged",
    ),
}


def _norm_str(text: str) -> str:
    """Collapse runs of whitespace to a single space."""
    return re.sub(r"\s+", " ", text)


def _norm(path: Path) -> str:
    """Whitespace-collapsed file text, so assertions survive line wrapping."""
    return _norm_str(path.read_text(encoding="utf-8"))


def test_shared_protocol_forwards_compliance_as_a_caller_signal() -> None:
    """terraform-validation.md Stage F is the single forwarding point for the black-box path."""
    text = _norm(PROTOCOL)
    assert "Compliance signal (caller-supplied)" in text
    # The concrete forwarded invocation is present.
    assert (
        'validate-terraform-policy.py" "$TERRAFORM_DIR" --json "$VERDICT_PATH" --compliance <tokens>'
        in text
    )
    # It forwards, never derives, the signal (preserves the black-box boundary).
    assert "never reads a source-cloud artifact to derive it" in text


def test_shared_protocol_no_regime_path_is_byte_identical() -> None:
    """Empty/absent regime set => the flag is omitted and the command is unchanged."""
    text = _norm(PROTOCOL)
    assert "empty/absent" in text
    assert "omit the flag entirely" in text
    assert "byte-identical" in text
    # The unchanged (no-flag) command still appears as the no-signal form.
    assert 'validate-terraform-policy.py" "$TERRAFORM_DIR" --json "$VERDICT_PATH"' in text


def test_each_wired_skill_passes_the_compliance_signal_to_the_gate() -> None:
    """Positive case: gcp/azure/heroku each forward their declared regimes. `--compliance
    <tokens>` exists only in this wiring, so its absence means the wiring was removed."""
    for skill, (doc, _source, _clause) in WIRED.items():
        text = _norm(doc)
        assert "validation-context `compliance` signal" in text, skill
        assert "--compliance <tokens>" in text, skill
        # It ties forwarding to the posture that emitted the controls, so the gate is never
        # stricter than the generator.
        assert "compliance-conditional controls" in text, skill


def test_each_wired_skill_names_its_authoritative_regime_source() -> None:
    """Each caller reads the regimes from the exact artifact field its own clarify flow wrote.

    Match the backtick-quoted token, not a bare substring: a bare `source in text` still passes
    after a field rename (`design_constraints.compliance.value` → `.values`,
    `global.compliance` → `global.compliance_x`), and azure's `design_constraints.compliance`
    is a prefix of gcp's `.value` form. The closing backtick anchors the token so a rename
    breaks the assertion."""
    for skill, (doc, source, _clause) in WIRED.items():
        text = _norm(doc)
        token = f"`{source}`"
        assert token in text, (
            f"{skill} must name its persisted regime source as the backtick-quoted token "
            f"{token!r} (a bare substring would survive a field rename)"
        )


def test_each_wired_skill_no_regime_path_is_byte_identical() -> None:
    """Negative case: empty regime set => pass nothing, invocation unchanged (fail-open). The
    clause is pinned verbatim so a bare pre-existing 'unchanged' elsewhere cannot mask a removal."""
    for skill, (doc, _source, clause) in WIRED.items():
        text = _norm(doc)
        assert _norm_str(clause) in text, f"{skill} lost its byte-identical no-regime clause"


def test_each_baseline_spec_emits_s3_access_logging_for_the_baseline_buckets() -> None:
    """The gate only checks that *some* S3 access logging exists, so nothing tied the three
    baseline specs to the good-compliance-baseline-buckets fixture — deleting the sink/logging
    bullets left the suites green but for line-count pins. Pin each spec to the sink + the
    per-baseline-bucket logging it must emit (CloudTrail, Config, remote state), matching the
    fixture and the posture row's "every bucket the stack creates"."""
    for skill, path in BASELINE_SPECS.items():
        text = _norm(path)
        for token in _BASELINE_LOGGING_TOKENS[skill]:
            assert f"`{token}`" in text, f"{skill} baseline spec must name `{token}`"
        # heroku has no remote-state bucket, so it must NOT name the state-bucket logging token —
        # that would pin a bullet whose generated HCL references an undeclared resource.
        if skill == "heroku-to-aws":
            for token in _STATE_BUCKET_LOGGING:
                assert f"`{token}`" not in text, (
                    f"{skill} has no remote-state bucket; `{token}` would fail terraform validate")
        # The sink must be SSE-S3 (AES256), not SSE-KMS — S3 access logging requires it.
        assert "AES256" in text, f"{skill} baseline sink must specify SSE-S3 (AES256)"


def test_render_direct_gate_is_wired() -> None:
    """render-to-aws invokes the gate directly and now forwards its declared regimes: it emits
    the four gate-checked controls (PR #982), so its direct gate call appends `--compliance`
    when a regime is declared and stays byte-identical to the bare call when none is."""
    text = RENDER.read_text(encoding="utf-8")
    assert "validate-terraform-policy.py" in text  # it still runs the gate
    assert "--compliance" in text, (
        "render-to-aws now forwards its declared regimes to its own gate call"
    )
    assert "global.compliance" in text, (
        "render reads its regimes from the persisted global.compliance"
    )
    # Fail-open: the no-regime invocation keeps no flag and stays byte-identical.
    assert "no `--compliance` flag" in text


def test_skill_part2_documents_the_backward_compatible_flag() -> None:
    """The gate's own contract still advertises the opt-in flag and its no-op default."""
    text = _norm(SKILL_MD)
    assert "--compliance" in text
    assert "When absent or empty the checker behaves exactly as before" in text
