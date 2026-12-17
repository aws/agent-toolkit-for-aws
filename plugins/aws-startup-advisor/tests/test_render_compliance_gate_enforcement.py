"""Gate-versus-emitter contract for render-to-aws compliance enforcement.

render-to-aws invokes the tf-best-practices Terraform policy gate DIRECTLY from
`generate-assemble.md` main-window stage 4 (not through the shared black-box path
the other skills use). Before this change render emitted none of the four
gate-checked compliance controls, so its gate call was left `--compliance`-free and
the four compliance rules were inert for render. This change wires the flag and makes
render's Generate emit the four controls when a regime is declared.

What this test pins:

  * **Fail-open / no-regime invariant** — the real render golden Terraform fixture
    passes the gate with NO `--compliance` flag (byte-identical to the pre-change
    call), and carries none of the four control resources. The no-regime path is
    unchanged.

  * **Gate is live under a regime** — the same golden fixture FAILS all four
    compliance rules under `--compliance 'pci,hipaa'`. This is exactly why render was
    left unwired, and it proves the gate is not a no-op once the flag is passed.

  * **Emitted controls pass the gate** — the golden fixture plus the four-control
    overlay documented in `generate-artifacts-baseline.md` (VPC flow logs + S3 access
    logging in `compliance.tf`) and `generate-artifacts-infra-network-storage-delivery.md`
    (customer-managed KMS + rotation on each secret in `delivery.tf`) returns
    POLICY_OK under `--compliance 'pci,hipaa'`.

  * **Each control is load-bearing** — dropping any one control reintroduces exactly
    that control's gate failure, so the overlay cannot drift into emitting a control
    the gate no longer requires, nor stop emitting one it does.

  * **The docs instruct the wiring and the controls**, so the overlay stays a
    faithful stand-in for what render's Generate is told to emit.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
POLICY_SCRIPT = (
    PLUGIN_ROOT / "skills" / "tf-best-practices" / "scripts" / "validate-terraform-policy.py"
)
RENDER = PLUGIN_ROOT / "skills" / "render-to-aws"
GOLDEN_TF = RENDER / "fixtures" / "expected" / "generated" / "terraform"
GENERATE = RENDER / "references" / "phases" / "generate"
ASSEMBLE = GENERATE / "generate-assemble.md"
BASELINE = GENERATE / "generate-artifacts-baseline.md"
NET_STORAGE_DELIVERY = GENERATE / "generate-artifacts-infra-network-storage-delivery.md"
REPORT = GENERATE / "generate-artifacts-report.md"
# The committed report fixture is a no-regime run (global.compliance == ["none"]).
REPORT_FIXTURE_NONE = RENDER / "fixtures" / "expected" / "generated" / "migration-report.html"

# The exact no-regime gate invocation render has always run. The wiring must keep this
# byte-identical and only APPEND `--compliance` when a regime is declared.
NO_REGIME_INVOCATION = (
    'python3 "$PLUGIN_ROOT/skills/tf-best-practices/scripts/validate-terraform-policy.py" '
    '"$MIGRATION_DIR/terraform" --json "$MIGRATION_DIR/.policy-verdict.tmp.json"'
)

# The four gate-checked controls. Each maps to the rule its presence must satisfy.
CONTROLS = ("flow_logs", "s3_logging", "cmk", "rotation")
RULE_FOR_CONTROL = {
    "flow_logs": "compliance_vpc_flow_logs",
    "s3_logging": "compliance_s3_access_logging",
    "cmk": "compliance_customer_managed_kms",
    "rotation": "compliance_secret_rotation",
}

# --- Overlay HCL (the shape the gate rules accept; mirrors the documented emission) ---

_SECRET_GOLDEN = (
    'resource "aws_secretsmanager_secret" "runtime" {\n'
    '  name = "${local.name_prefix}/runtime"\n'
    "}"
)
_SECRET_WITH_CMK = (
    'resource "aws_secretsmanager_secret" "runtime" {\n'
    '  name       = "${local.name_prefix}/runtime"\n'
    "  kms_key_id = aws_kms_key.stack.arn\n"
    "}"
)
_ROTATION = """
# Secret rotation — compliance_secret_rotation (soc2/pci/hipaa/fedramp). defense-in-depth
resource "aws_secretsmanager_secret_rotation" "runtime" {
  secret_id           = aws_secretsmanager_secret.runtime.id
  rotation_lambda_arn = var.secret_rotation_lambda_arn # TODO: supply the rotation function ARN
  rotation_rules {
    automatically_after_days = 30
  }
}
"""
_KMS = """
resource "aws_kms_key" "stack" {
  description             = "Customer-managed stack key"
  enable_key_rotation     = true
  deletion_window_in_days = 30
}
"""
_FLOW_LOGS = """
########## Compliance Posture ##########
# VPC Flow Logs: ~$0.50/GB ingested. Enabled for compliance. defense-in-depth
resource "aws_cloudwatch_log_group" "vpc_flow_logs" {
  name              = "/aws/vpc/${local.name_prefix}-flow-logs"
  retention_in_days = 2192 # hipaa: next CloudWatch-allowed value >= 2190 (2190 is invalid)
}

resource "aws_iam_role" "vpc_flow_logs" {
  name = "${local.name_prefix}-vpc-flow-logs"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "vpc-flow-logs.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "vpc_flow_logs" {
  name = "flow-logs-delivery"
  role = aws_iam_role.vpc_flow_logs.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
      Resource = "${aws_cloudwatch_log_group.vpc_flow_logs.arn}:*"
    }]
  })
}

resource "aws_flow_log" "vpc" {
  vpc_id          = aws_vpc.main.id
  traffic_type    = "ALL"
  log_destination = aws_cloudwatch_log_group.vpc_flow_logs.arn
  iam_role_arn    = aws_iam_role.vpc_flow_logs.arn
}
"""
_S3_LOGGING = """
# S3 access logging: ~$0.023/GB stored. Enabled for compliance. defense-in-depth
resource "aws_s3_bucket" "access_logs" {
  bucket_prefix = "${local.name_prefix}-s3-access-"
  force_destroy = false
}

# SSE-S3 (AES256) — a server-access-log destination must not use SSE-KMS.
resource "aws_s3_bucket_server_side_encryption_configuration" "access_logs" {
  bucket = aws_s3_bucket.access_logs.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_logging" "tfstate" {
  bucket        = aws_s3_bucket.tfstate.id
  target_bucket = aws_s3_bucket.access_logs.id
  target_prefix = "tfstate/"
}
########## End Compliance Posture ##########
"""


def _copy_golden(tmp_path: Path) -> Path:
    dest = tmp_path / "terraform"
    shutil.copytree(GOLDEN_TF, dest)
    return dest


def _apply_overlay(tf_dir: Path, *, skip: str | None = None) -> None:
    """Add the four documented controls to a copied golden stack, optionally omitting one."""
    # Customer-managed KMS: kms_key_id on every secret (delivery.tf), plus the stack key.
    delivery = tf_dir / "delivery.tf"
    text = delivery.read_text(encoding="utf-8")
    assert _SECRET_GOLDEN in text, "golden secret block changed; update this overlay"
    if skip != "cmk":
        text = text.replace(_SECRET_GOLDEN, _SECRET_WITH_CMK)
    if skip != "rotation":
        text += _ROTATION
    delivery.write_text(text, encoding="utf-8")

    # The stack key lives in kms.tf; emit it whenever any secret references it.
    if skip != "cmk":
        (tf_dir / "kms.tf").write_text(_KMS, encoding="utf-8")

    # Flow logs + S3 access logging live in compliance.tf.
    compliance = "\n".join(
        part
        for part, name in ((_FLOW_LOGS, "flow_logs"), (_S3_LOGGING, "s3_logging"))
        if skip != name
    )
    (tf_dir / "compliance.tf").write_text(compliance + "\n", encoding="utf-8")


def _run_gate(tf_dir: Path, compliance: str | None = None) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(POLICY_SCRIPT), str(tf_dir)]
    if compliance is not None:
        cmd += ["--compliance", compliance]
    return subprocess.run(cmd, capture_output=True, text=True)


# --------------------------------------------------------------------------- #
# No-regime invariant
# --------------------------------------------------------------------------- #

def test_no_regime_golden_passes_without_flag(tmp_path: Path) -> None:
    """The real golden stack passes the gate with no --compliance flag — unchanged."""
    result = _run_gate(_copy_golden(tmp_path), compliance=None)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "POLICY_OK" in result.stdout


def test_golden_emits_none_of_the_four_control_resources() -> None:
    """The no-regime golden emits none of the four controls, so the no-regime path
    forces no new resource — the fail-open invariant at the emitter."""
    blob = "\n".join(p.read_text(encoding="utf-8") for p in sorted(GOLDEN_TF.glob("*.tf")))
    assert 'resource "aws_flow_log"' not in blob
    assert 'resource "aws_s3_bucket_logging"' not in blob
    assert 'resource "aws_secretsmanager_secret_rotation"' not in blob
    assert "kms_key_id" not in blob  # no customer-managed KMS wired anywhere


# --------------------------------------------------------------------------- #
# Gate is live once the flag is passed
# --------------------------------------------------------------------------- #

def test_golden_fails_every_compliance_rule_under_a_regime(tmp_path: Path) -> None:
    """Under --compliance the un-hardened golden fails all four rules. This is why
    render was unwired and proves the gate is not inert once the flag is passed."""
    result = _run_gate(_copy_golden(tmp_path), compliance="pci,hipaa")
    assert result.returncode == 1
    for rule in RULE_FOR_CONTROL.values():
        assert rule in result.stderr, f"{rule} did not fire on the un-hardened golden"


# --------------------------------------------------------------------------- #
# Emitted controls pass the gate
# --------------------------------------------------------------------------- #

def test_overlay_passes_gate_under_regime(tmp_path: Path) -> None:
    """Golden + the four documented controls returns POLICY_OK under a gating regime."""
    tf = _copy_golden(tmp_path)
    _apply_overlay(tf)
    result = _run_gate(tf, compliance="pci,hipaa")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "POLICY_OK" in result.stdout
    # The compliance checks actually ran (the line advertises them).
    for rule in RULE_FOR_CONTROL.values():
        assert rule in result.stdout


def test_overlay_passes_for_soc2_rotation_only(tmp_path: Path) -> None:
    """soc2 triggers only secret rotation; the overlay passes with --compliance soc2."""
    tf = _copy_golden(tmp_path)
    _apply_overlay(tf)
    result = _run_gate(tf, compliance="soc2")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "compliance_secret_rotation" in result.stdout
    # The pci/hipaa/fedramp-only rules are not advertised for soc2.
    assert "compliance_vpc_flow_logs" not in result.stdout


@pytest.mark.parametrize("dropped", CONTROLS)
def test_each_control_is_load_bearing(tmp_path: Path, dropped: str) -> None:
    """Dropping any one control reintroduces exactly that control's gate failure."""
    tf = _copy_golden(tmp_path)
    _apply_overlay(tf, skip=dropped)
    result = _run_gate(tf, compliance="pci,hipaa")
    assert result.returncode == 1, f"dropping {dropped} should fail the gate"
    # Match the per-violation lines (`| rule=<name> |`), not the `checks=` advertisement
    # header which lists every rule that ran regardless of outcome.
    assert f"rule={RULE_FOR_CONTROL[dropped]}" in result.stderr
    # Only the dropped control's rule fires — the other three stay satisfied.
    for control, rule in RULE_FOR_CONTROL.items():
        if control != dropped:
            assert f"rule={rule}" not in result.stderr, (
                f"{rule} fired unexpectedly when dropping {dropped}"
            )


# --------------------------------------------------------------------------- #
# Docs instruct the wiring and the controls
# --------------------------------------------------------------------------- #

def test_generate_assemble_no_regime_invocation_is_byte_identical() -> None:
    """Step 4 keeps the exact no-flag command and appends --compliance only on a regime."""
    text = ASSEMBLE.read_text(encoding="utf-8")
    assert NO_REGIME_INVOCATION in text, "the byte-identical no-regime gate call must be preserved"
    assert "global.compliance" in text, "the regime source must be named"
    assert "--compliance" in text, "the conditional compliance flag must be wired"
    assert "no `--compliance` flag" in text, "the empty-set no-flag guarantee must be stated"


def test_baseline_doc_instructs_flow_logs_and_s3_logging() -> None:
    text = BASELINE.read_text(encoding="utf-8")
    for token in (
        "aws_flow_log",
        "aws_s3_bucket_logging",
        "compliance_vpc_flow_logs",
        "compliance_s3_access_logging",
    ):
        assert token in text, f"{token} missing from compliance.tf emission guidance"


# CloudWatch Logs accepts only these retention_in_days values (0 == never expire).
_CLOUDWATCH_RETENTION_ALLOWED = {
    0, 1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365, 400, 545, 731, 1096, 1827,
    2192, 2557, 2922, 3288, 3653,
}


def test_flow_log_retention_literals_are_cloudwatch_allowed() -> None:
    """The flow-logs log group must use CloudWatch-allowed retention literals (2190/1095 are
    NOT allowed and fail terraform validate); the doc names the rounded-up values per regime."""
    text = BASELINE.read_text(encoding="utf-8")
    # The three regimes that trigger flow logs get a valid literal, not the raw retention.
    assert "`365` for `pci`" in text
    assert "`2192` for `hipaa`" in text
    assert "`1096` for `fedramp`" in text
    for value in (365, 2192, 1096):
        assert value in _CLOUDWATCH_RETENTION_ALLOWED
    for invalid in (2190, 1095):
        assert invalid not in _CLOUDWATCH_RETENTION_ALLOWED  # the raw cloudtrail values
    # The overlay's log group uses an allowed value.
    retentions = [int(v) for v in re.findall(r"retention_in_days\s*=\s*(\d+)", _FLOW_LOGS)]
    assert retentions and all(v in _CLOUDWATCH_RETENTION_ALLOWED for v in retentions)


def test_s3_access_log_sink_is_sse_s3_not_kms() -> None:
    """A server-access-log destination must be SSE-S3 (AES256); SSE-KMS can make logs
    undeliverable. The doc pins AES256 and forbids the stack CMK on the sink."""
    text = BASELINE.read_text(encoding="utf-8")
    sink_clause = text[text.index("access-log sink"):text.index("access-log sink") + 500]
    assert "AES256" in sink_clause
    assert "never `aws:kms`" in sink_clause or 'never `aws:kms`/`aws_kms_key.stack`' in sink_clause
    # The overlay sink carries SSE-S3.
    assert 'sse_algorithm = "AES256"' in _S3_LOGGING


def test_kms_gate_fires_for_pci_hipaa_fedramp_regardless_of_key_management() -> None:
    """The owning kms.tf gate must emit the stack key for pci/hipaa/fedramp so the per-secret
    kms_key_id never references an undeclared aws_kms_key.stack when CQ2 is aws_managed."""
    text = BASELINE.read_text(encoding="utf-8")
    gate = text[text.index("## kms.tf"):text.index("## RDS backup")]
    assert "`global.compliance` contains `pci`, `hipaa` or `fedramp`" in gate
    assert "even when a user answered CQ2 `aws_managed`" in gate


def test_delivery_doc_instructs_cmk_and_rotation_on_secrets() -> None:
    text = NET_STORAGE_DELIVERY.read_text(encoding="utf-8")
    for token in (
        "kms_key_id = aws_kms_key.stack.arn",
        "aws_secretsmanager_secret_rotation",
        "compliance_customer_managed_kms",
        "compliance_secret_rotation",
        "automatically_after_days = 30",
    ):
        assert token in text, f"{token} missing from delivery.tf secret-hardening guidance"


# --------------------------------------------------------------------------- #
# Report: the compliance posture block covers the four controls + the Part 7 caveat
# --------------------------------------------------------------------------- #

def test_report_doc_posture_block_covers_the_four_gate_controls() -> None:
    """The report's Compliance posture block (shown only for a declared regime with a
    generated compliance.tf) now enumerates the four gate-enforced controls and closes
    with the non-certification caveat, for parity with gcp/azure/heroku."""
    text = REPORT.read_text(encoding="utf-8")
    # Gated on a real regime AND a generated compliance.tf (fail-open: omitted otherwise).
    assert "Compliance posture" in text
    assert "global.compliance" in text and "compliance.tf` was generated" in text
    # The four gate-enforced controls are named in the enumeration.
    assert "VPC flow logs and S3 access logging from `compliance.tf`" in text
    assert "`kms_key_id`" in text and "`aws_secretsmanager_secret_rotation` from `delivery.tf`" in text
    # Honest cost handling — no fabricated monthly figure for the gate controls.
    assert "usage-driven" in text and "never a fabricated fixed monthly number" in text
    # Available-not-enabled list + the Part 7 non-certification caveat.
    assert "Available, not enabled" in text
    assert "non-certification caveat" in text


def test_report_doc_none_or_unknown_caveat_points_back_to_clarify() -> None:
    """The always-on none/unknown-compliance caveat names the gate controls as absent and
    tells the reader to re-run Clarify if a regime applies (parity with the other skills)."""
    text = REPORT.read_text(encoding="utf-8")
    assert "none of the four gate-enforced controls" in text
    assert "re-run Clarify or add the controls manually" in text


def test_no_regime_report_fixture_has_no_posture_block() -> None:
    """The committed no-regime report renders none of the posture block — the fail-open
    invariant at the report surface (byte-identical report for non-compliance runs)."""
    html = REPORT_FIXTURE_NONE.read_text(encoding="utf-8")
    assert "compliance add-on" in html.lower() and "was not generated" in html.lower()
    assert "Compliance posture" not in html
    assert "non-certification" not in html.lower()
    # "certificate" (ACM) is fine; "certification" (the compliance caveat) must be absent.
    assert "certification" not in html.lower()
