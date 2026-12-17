"""Tests for validate-terraform-policy.py (tf-best-practices, read-only verdict)."""

from __future__ import annotations

import importlib.util
import json
import subprocess  # nosec B404 — test-only, inputs are hardcoded literals
import sys
import tempfile
from pathlib import Path

PLUGIN_SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = PLUGIN_SKILL_ROOT / "scripts" / "validate-terraform-policy.py"
FIXTURES = PLUGIN_SKILL_ROOT / "fixtures" / "terraform-policy"
# Compliance-conditional fixtures live in their OWN directory, NOT in
# terraform-policy/: the baseline good/bad-prefix invariant test runs every
# terraform-policy/ fixture WITHOUT --compliance, under which the compliance rules
# must not fire — so a "bad because a compliance control is missing" fixture would
# (correctly) read POLICY_OK there and break that test. These are exercised only
# with an explicit --compliance signal, via the dedicated tests below.
COMPLIANCE_FIXTURES = PLUGIN_SKILL_ROOT / "fixtures" / "terraform-policy-compliance"
GOOD_FIXTURE = FIXTURES / "good-https-redirect"
BAD_HTTP_FORWARD = FIXTURES / "bad-http-forward"
INTERNAL_ALB = FIXTURES / "internal-alb-only"
BAD_RDS_PUBLIC_UNENCRYPTED = FIXTURES / "bad-rds-public-unencrypted"
GOOD_RDS_PRIVATE_ENCRYPTED = FIXTURES / "good-rds-private-encrypted"
BAD_DB_SG_PUBLIC = FIXTURES / "bad-db-sg-public"
GOOD_DB_SG_SCOPED = FIXTURES / "good-db-sg-scoped"
BAD_WILDCARD_IAM = FIXTURES / "bad-wildcard-iam"
GOOD_SCOPED_IAM = FIXTURES / "good-scoped-iam"
BAD_WILDCARD_IAM_LISTFORM = FIXTURES / "bad-wildcard-iam-listform"
GOOD_IAM_SCOPED_LIST = FIXTURES / "good-iam-scoped-list"
GOOD_INTERNET_NLB = FIXTURES / "good-internet-nlb"
BAD_SG_PUBLIC_SSH = FIXTURES / "bad-sg-public-ssh"
GOOD_SG_PUBLIC_WEBAPP = FIXTURES / "good-sg-public-webapp"
BAD_SG_PUBLIC_IPV6 = FIXTURES / "bad-sg-public-ipv6"
GOOD_SG_IPV6_SCOPED = FIXTURES / "good-sg-ipv6-scoped"
BAD_ELASTICACHE_UNENCRYPTED = FIXTURES / "bad-elasticache-unencrypted"
GOOD_ELASTICACHE_ENCRYPTED = FIXTURES / "good-elasticache-encrypted"
BAD_ELASTICACHE_CLUSTER_REDIS_UNENCRYPTED = (
    FIXTURES / "bad-elasticache-cluster-redis-unencrypted"
)
GOOD_ELASTICACHE_CLUSTER_REDIS_ENCRYPTED = (
    FIXTURES / "good-elasticache-cluster-redis-encrypted"
)
GOOD_ELASTICACHE_CLUSTER_MEMCACHED = FIXTURES / "good-elasticache-cluster-memcached"
GOOD_QUOTED_PORT_HTTPS = FIXTURES / "good-quoted-port-https"
BAD_DB_SG_PUBLIC_QUOTED_PORT = FIXTURES / "bad-db-sg-public-quoted-port"
GOOD_HEROKU_EB_LB = FIXTURES / "good-heroku-eb-loadbalanced"
GOOD_HEROKU_EB_ONLY = FIXTURES / "good-heroku-eb-only"
GOOD_HEROKU_EB_SINGLEINSTANCE = FIXTURES / "good-heroku-eb-singleinstance"
GOOD_HEROKU_EB_CODEPIPELINE = FIXTURES / "good-heroku-eb-codepipeline"
BAD_HEROKU_EB_ELASTICACHE = FIXTURES / "bad-heroku-eb-elasticache"


def _load_validator_module():
    """Import the validator for unit-level tests (its filename is hyphenated, so
    it is not importable as a normal module name)."""
    spec = importlib.util.spec_from_file_location("validate_terraform_policy", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Register before exec: @dataclass resolves annotations via sys.modules.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


VALIDATOR = _load_validator_module()


def run_policy_validator(
    terraform_dir: Path,
    json_out: Path | None = None,
    compliance: str | None = None,
) -> tuple[int, str]:
    cmd = [sys.executable, str(SCRIPT), str(terraform_dir)]
    if json_out is not None:
        cmd += ["--json", str(json_out)]
    if compliance is not None:
        cmd += ["--compliance", compliance]
    result = subprocess.run(cmd, capture_output=True, text=True)  # nosec B603
    return result.returncode, result.stdout + result.stderr


def _rules_for(terraform_dir: Path, compliance: str | None = None) -> set[str]:
    """Run the checker and return the set of rule ids in the JSON verdict."""
    with tempfile.TemporaryDirectory() as tmp:
        out_path = Path(tmp) / "verdict.json"
        run_policy_validator(terraform_dir, json_out=out_path, compliance=compliance)
        report = json.loads(out_path.read_text())
    return {v["rule"] for v in report["violations"]}


def test_good_https_redirect_passes() -> None:
    code, out = run_policy_validator(GOOD_FIXTURE)
    assert code == 0, out
    assert "POLICY_OK" in out


def test_bad_http_forward_fails() -> None:
    code, out = run_policy_validator(BAD_HTTP_FORWARD)
    assert code == 1, out
    assert "POLICY_FAIL" in out
    assert "redirect" in out.lower()


def test_heroku_eb_loadbalanced_passes() -> None:
    # EB compute fronted by a STANDALONE ALB (aws_lb_listener present) + RDS. Web
    # 80/443 open to 0.0.0.0/0 on the ALB is a legitimate web pattern and must NOT
    # be flagged; only admin/datastore ports are.
    code, out = run_policy_validator(GOOD_HEROKU_EB_LB)
    assert code == 0, out
    assert "POLICY_OK" in out


def test_heroku_eb_only_passes_vacuously() -> None:
    # Pure EB LoadBalanced env, no standalone aws_lb — EB provisions the ALB from
    # setting blocks the static checker cannot read, so the ALB rules pass with no
    # listener to inspect. Documents that EB-managed ALB posture is authoring-only.
    code, out = run_policy_validator(GOOD_HEROKU_EB_ONLY)
    assert code == 0, out
    assert "POLICY_OK" in out


def test_heroku_eb_singleinstance_passes() -> None:
    # EB SingleInstance: public-subnet instance, 80/443 open to the world, no ALB.
    # Web ports are not flagged (only admin/datastore ports are) → POLICY_OK.
    code, out = run_policy_validator(GOOD_HEROKU_EB_SINGLEINSTANCE)
    assert code == 0, out
    assert "POLICY_OK" in out


def test_heroku_eb_codepipeline_required_wildcard_passes() -> None:
    # AWS does not support resource-level permissions for CreateStorageLocation;
    # its isolated Resource "*" statement is required, not an over-broad grant.
    code, out = run_policy_validator(GOOD_HEROKU_EB_CODEPIPELINE)
    assert code == 0, out
    assert "POLICY_OK" in out


def test_required_wildcard_action_cannot_hide_other_actions() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        terraform_dir = Path(tmp)
        (terraform_dir / "policy.tf").write_text(
            '''
resource "aws_iam_role_policy" "mixed" {
  role = "example-role"
  policy = jsonencode({
    Statement = [{
      Effect   = "Allow"
      Action   = ["elasticbeanstalk:CreateStorageLocation", "s3:*"]
      Resource = "*"
    }]
  })
}
'''
        )
        code, out = run_policy_validator(terraform_dir)
    assert code == 1, out
    assert "no_wildcard_iam" in out


def _heroku_ecs_exec_policy_block() -> str:
    """The ECS Exec task-role statement exactly as generate-terraform.md emits it."""
    fragment = (
        PLUGIN_SKILL_ROOT.parent
        / "heroku-to-aws"
        / "references"
        / "phases"
        / "generate"
        / "generate-terraform.md"
    ).read_text()
    start = fragment.index('resource "aws_iam_role_policy" "ecs_task_exec"')
    end = fragment.index("\n}\n", start) + 3
    return fragment[start:end]


def test_heroku_ecs_exec_emitted_statement_passes() -> None:
    # Three of the four ssmmessages channel actions have no resource type in AWS; the
    # emitted statement lists only those four actions, so it is exempted as one shape.
    block = _heroku_ecs_exec_policy_block()
    for action in (
        "ssmmessages:CreateControlChannel",
        "ssmmessages:CreateDataChannel",
        "ssmmessages:OpenControlChannel",
        "ssmmessages:OpenDataChannel",
    ):
        assert action in block
    with tempfile.TemporaryDirectory() as tmp:
        terraform_dir = Path(tmp)
        (terraform_dir / "ecs-exec.tf").write_text(block)
        code, out = run_policy_validator(terraform_dir)
    assert code == 0, out
    assert "POLICY_OK" in out


def test_ssmmessages_exception_cannot_hide_other_actions() -> None:
    # The exception is statement-shaped: adding any non-channel action (here the
    # service wildcard and an unrelated service) to the list must still fail.
    for extra in ('"ssmmessages:*"', '"ssm:StartSession"', '"s3:*"'):
        with tempfile.TemporaryDirectory() as tmp:
            terraform_dir = Path(tmp)
            (terraform_dir / "policy.tf").write_text(
                f'''
resource "aws_iam_role_policy" "mixed" {{
  role = "example-role"
  policy = jsonencode({{
    Statement = [{{
      Effect   = "Allow"
      Action   = [
        "ssmmessages:CreateControlChannel",
        "ssmmessages:CreateDataChannel",
        "ssmmessages:OpenControlChannel",
        "ssmmessages:OpenDataChannel",
        {extra}
      ]
      Resource = "*"
    }}]
  }})
}}
'''
            )
            code, out = run_policy_validator(terraform_dir)
        assert code == 1, (extra, out)
        assert "no_wildcard_iam" in out, (extra, out)


def test_ssmmessages_exception_requires_every_member_to_be_a_literal() -> None:
    # A non-literal list member (local/var/function) may resolve to anything —
    # here `local.extra_action = "s3:*"` — so the statement must keep failing
    # no_wildcard_iam even though every quoted literal in the list is allowlisted.
    for extra in ("local.extra_action", "var.extra_action", 'format("%s", "s3:*")'):
        with tempfile.TemporaryDirectory() as tmp:
            terraform_dir = Path(tmp)
            (terraform_dir / "policy.tf").write_text(
                f'''
locals {{ extra_action = "s3:*" }}
resource "aws_iam_role_policy" "mixed_expression" {{
  role = "example-role"
  policy = jsonencode({{
    Statement = [{{
      Effect   = "Allow"
      Action   = ["ssmmessages:CreateControlChannel", {extra}]
      Resource = "*"
    }}]
  }})
}}
'''
            )
            code, out = run_policy_validator(terraform_dir)
        assert code == 1, (extra, out)
        assert "no_wildcard_iam" in out, (extra, out)


def test_unrelated_wildcard_list_still_fails_alongside_ecs_exec() -> None:
    # A second, over-broad statement in the same policy is still flagged even
    # when the approved ECS Exec statement sits next to it.
    with tempfile.TemporaryDirectory() as tmp:
        terraform_dir = Path(tmp)
        (terraform_dir / "policy.tf").write_text(
            '''
resource "aws_iam_role_policy" "two_statements" {
  role = "example-role"
  policy = jsonencode({
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["ssmmessages:CreateControlChannel", "ssmmessages:OpenControlChannel"]
        Resource = "*"
      },
      {
        Effect   = "Allow"
        Action   = ["sqs:SendMessage"]
        Resource = "*"
      }
    ]
  })
}
'''
        )
        code, out = run_policy_validator(terraform_dir)
    assert code == 1, out
    assert "no_wildcard_iam" in out


def test_heroku_policy_check_runs_after_eks_fragment() -> None:
    phase_dir = (
        PLUGIN_SKILL_ROOT.parent
        / "heroku-to-aws"
        / "references"
        / "phases"
        / "generate"
    )
    phase = (phase_dir / "generate.md").read_text()
    terraform_fragment = (phase_dir / "generate-terraform-finish.md").read_text()
    assembler = (phase_dir / "generate-assemble.md").read_text()

    assert phase.index("_id: eks-generate") < phase.index("_assemble:")
    assert "Defer the authoritative Terraform policy check to the assembler" in terraform_fragment
    assert "Authoritative Terraform policy check (after all Terraform producers)" in assembler
    assert "after `eks-generate`" in assembler


def test_heroku_eb_bad_elasticache_and_http_forward_fails() -> None:
    # BOTH the unencrypted-ElastiCache and the HTTP-forward violations must fire —
    # assert both rule IDs from --json so an alb_http_redirect regression can't hide
    # behind the elasticache failure.
    with tempfile.TemporaryDirectory() as tmp:
        out_path = Path(tmp) / "verdict.json"
        code, _ = run_policy_validator(BAD_HEROKU_EB_ELASTICACHE, json_out=out_path)
        report = json.loads(out_path.read_text())
    assert code == 1
    assert report["policy_status"] == "POLICY_FAIL"
    rules = {v["rule"] for v in report["violations"]}
    assert "elasticache_encryption_at_rest" in rules, rules
    assert "alb_http_redirect" in rules, rules


def test_internal_alb_skips_https_requirement() -> None:
    code, out = run_policy_validator(INTERNAL_ALB)
    assert code == 0, out
    assert "POLICY_OK" in out


def test_json_report_written_on_pass() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out_path = Path(tmp) / "verdict.json"
        code, _ = run_policy_validator(GOOD_FIXTURE, json_out=out_path)
        assert code == 0
        report = json.loads(out_path.read_text())
        assert report["policy_status"] == "POLICY_OK"
        assert report["violations"] == []


def test_json_report_written_on_fail() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out_path = Path(tmp) / "verdict.json"
        code, _ = run_policy_validator(BAD_HTTP_FORWARD, json_out=out_path)
        assert code == 1
        report = json.loads(out_path.read_text())
        assert report["policy_status"] == "POLICY_FAIL"
        rules = {v["rule"] for v in report["violations"]}
        assert "alb_http_redirect" in rules


def test_missing_directory_is_usage_error() -> None:
    code, out = run_policy_validator(Path("/nonexistent/terraform/dir"))
    assert code == 2, out
    assert "not_a_directory" in out


def test_no_tf_files_flagged() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        code, out = run_policy_validator(Path(tmp))
        assert code == 1, out
        assert "No .tf files" in out


def test_rds_public_and_unencrypted_fails() -> None:
    code, out = run_policy_validator(BAD_RDS_PUBLIC_UNENCRYPTED)
    assert code == 1, out
    assert "POLICY_FAIL" in out


def test_rds_public_unencrypted_reports_both_rules() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out_path = Path(tmp) / "verdict.json"
        run_policy_validator(BAD_RDS_PUBLIC_UNENCRYPTED, json_out=out_path)
        rules = {v["rule"] for v in json.loads(out_path.read_text())["violations"]}
        assert "rds_not_public" in rules
        assert "rds_encryption_at_rest" in rules


def test_rds_private_encrypted_passes() -> None:
    # Also proves variable-driven storage_encrypted fails open (not flagged).
    code, out = run_policy_validator(GOOD_RDS_PRIVATE_ENCRYPTED)
    assert code == 0, out
    assert "POLICY_OK" in out


def test_db_sg_public_ingress_fails() -> None:
    code, out = run_policy_validator(BAD_DB_SG_PUBLIC)
    assert code == 1, out
    assert "db_sg_no_public_ingress" in out


def test_db_sg_scoped_passes() -> None:
    # Proves: app-SG-scoped DB ingress OK; public 443 not flagged as a DB port;
    # separate aws_vpc_security_group_ingress_rule fails open (not correlated).
    code, out = run_policy_validator(GOOD_DB_SG_SCOPED)
    assert code == 0, out
    assert "POLICY_OK" in out


def test_wildcard_iam_fails() -> None:
    code, out = run_policy_validator(BAD_WILDCARD_IAM)
    assert code == 1, out
    assert "no_wildcard_iam" in out


def test_scoped_iam_passes() -> None:
    # Proves scoped policy OK and assume-role trust policy is not a wildcard hit.
    code, out = run_policy_validator(GOOD_SCOPED_IAM)
    assert code == 0, out
    assert "POLICY_OK" in out


def test_wildcard_iam_listform_fails() -> None:
    # Regression: Resource = ["*"] (single-element list) must fail, like "*".
    code, out = run_policy_validator(BAD_WILDCARD_IAM_LISTFORM)
    assert code == 1, out
    assert "no_wildcard_iam" in out


def test_iam_scoped_list_passes() -> None:
    # A list of scoped actions / resource ARNs is not a wildcard — must pass.
    code, out = run_policy_validator(GOOD_IAM_SCOPED_LIST)
    assert code == 0, out
    assert "POLICY_OK" in out


def test_internet_facing_nlb_not_flagged() -> None:
    # Regression: an internet-facing Network LB (L4) has no HTTPS:443 listener
    # by design and must NOT trip the ALB HTTPS rule.
    code, out = run_policy_validator(GOOD_INTERNET_NLB)
    assert code == 0, out
    assert "POLICY_OK" in out


def test_sg_public_admin_ingress_fails() -> None:
    code, out = run_policy_validator(BAD_SG_PUBLIC_SSH)
    assert code == 1, out
    assert "sg_no_public_admin_ingress" in out


def test_sg_public_admin_ingress_reports_ssh_and_redis() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out_path = Path(tmp) / "verdict.json"
        run_policy_validator(BAD_SG_PUBLIC_SSH, json_out=out_path)
        summaries = " ".join(
            v["summary"] for v in json.loads(out_path.read_text())["violations"]
        )
        assert "22 (SSH)" in summaries
        assert "6379 (Redis)" in summaries


def test_sg_public_webapp_passes() -> None:
    # Public web ports (80/443), a high game-port range, and a privately-scoped
    # SSH rule must all pass — no false positive from the sensitive-port rule.
    code, out = run_policy_validator(GOOD_SG_PUBLIC_WEBAPP)
    assert code == 0, out
    assert "POLICY_OK" in out


def test_sg_public_ipv6_ingress_fails() -> None:
    """Regression: ipv6_cidr_blocks = ["::/0"] is public exposure and must fail.

    The old checker searched r'cidr_blocks\\s*=\\s*\\[' which also matches the tail
    of `ipv6_cidr_blocks`, and never looked for ::/0 at all — so an SG opening
    SSH/Postgres to the entire IPv6 internet was reported POLICY_OK.
    """
    code, out = run_policy_validator(BAD_SG_PUBLIC_IPV6)
    assert code == 1, out
    assert "sg_no_public_admin_ingress" in out
    assert "db_sg_no_public_ingress" in out


def test_sg_public_ipv6_ingress_names_the_ipv6_cidr() -> None:
    # The report must say ::/0, not 0.0.0.0/0 — the IPv4 list here is benign.
    with tempfile.TemporaryDirectory() as tmp:
        out_path = Path(tmp) / "verdict.json"
        run_policy_validator(BAD_SG_PUBLIC_IPV6, json_out=out_path)
        summaries = " ".join(
            v["summary"] for v in json.loads(out_path.read_text())["violations"]
        )
        assert "::/0" in summaries
        assert "22 (SSH)" in summaries
        assert "0.0.0.0/0" not in summaries


def test_ipv4_public_ingress_caught_when_ipv6_list_declared_first() -> None:
    """Regression: the pre-fix regex made the IPv4 check ORDER-DEPENDENT.

    r'cidr_blocks\\s*=\\s*\\[' matched the tail of `ipv6_cidr_blocks`, so when the
    IPv6 attribute came first the checker read the IPv6 list and never looked at
    cidr_blocks at all. A plain `0.0.0.0/0` on port 22 — the exact case this rule
    exists to catch, with no IPv6 exposure involved — silently returned
    POLICY_OK. Flipping the two lines was enough to make it fail correctly.
    """
    sg = """
resource "aws_security_group" "ipv4_ssh_open" {
  name   = "test-sg"
  vpc_id = "vpc-123"

  ingress {
    from_port        = 22
    to_port          = 22
    protocol         = "tcp"
    %s
  }
}
"""
    ipv6_first = 'ipv6_cidr_blocks = ["2001:db8:1234::/48"]\n    cidr_blocks      = ["0.0.0.0/0"]'
    ipv4_first = 'cidr_blocks      = ["0.0.0.0/0"]\n    ipv6_cidr_blocks = ["2001:db8:1234::/48"]'
    for label, attrs in (("ipv6-first", ipv6_first), ("ipv4-first", ipv4_first)):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "vpc.tf").write_text(sg % attrs, encoding="utf-8")
            code, out = run_policy_validator(Path(tmp))
            assert code == 1, f"{label}: 0.0.0.0/0 on SSH must fail, got: {out}"
            assert "22 (SSH)" in out, f"{label}: {out}"
            assert "0.0.0.0/0" in out, f"{label}: must name the IPv4 range, got: {out}"


def test_sg_ipv6_scoped_passes() -> None:
    # Public web over ::/0 is fine; SSH/Postgres over a scoped IPv6 prefix must
    # not fire. Guards against over-matching any ipv6_cidr_blocks value.
    code, out = run_policy_validator(GOOD_SG_IPV6_SCOPED)
    assert code == 0, out
    assert "POLICY_OK" in out


def _sg_fixture(attrs: str, port: int = 22) -> str:
    return f"""
resource "aws_security_group" "under_test" {{
  name   = "sg"
  vpc_id = "vpc-123"

  ingress {{
    from_port = {port}
    to_port   = {port}
    protocol  = "tcp"
    {attrs}
  }}
}}
"""


def _verdict(tf_body: str) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "vpc.tf").write_text(tf_body, encoding="utf-8")
        return run_policy_validator(Path(tmp))


def test_cidr_attribute_sharing_line_with_opening_brace_is_read() -> None:
    """Regression: a line-anchored pattern alone hides an attribute that shares
    its block's opening line, which is valid HCL:

        ingress { cidr_blocks = ["0.0.0.0/0"]

    An earlier revision of this fix used a bare `^\\s*` anchor and traded the
    ipv6 tail-match bug for this false negative (main: POLICY_FAIL -> POLICY_OK).
    The `(?:^|\\{)` alternation keeps both properties.
    """
    body = """
resource "aws_security_group" "brace_same_line" {
  name   = "sg"
  vpc_id = "vpc-123"

  ingress { cidr_blocks = ["0.0.0.0/0"]
    from_port = 22
    to_port   = 22
    protocol  = "tcp"
  }
}
"""
    code, out = _verdict(body)
    assert code == 1, f"0.0.0.0/0 on the brace line must fail, got: {out}"
    assert "22 (SSH)" in out, out


def test_noncanonical_ipv6_zero_prefix_spellings_fire() -> None:
    """`::/0` has many legal spellings and Terraform normalises none of them, so
    the check canonicalises via ipaddress rather than substring-matching text."""
    for spelling in ("::/0", "::0/0", "0:0:0:0:0:0:0:0/0", "0000:0000:0000:0000:0000:0000:0000:0000/0"):
        code, out = _verdict(_sg_fixture(f'ipv6_cidr_blocks = ["{spelling}"]'))
        assert code == 1, f"{spelling} is the whole IPv6 internet, must fail: {out}"
        assert "sg_no_public_admin_ingress" in out, f"{spelling}: {out}"


def test_scoped_and_nonliteral_cidrs_still_fail_open() -> None:
    """The canonicalising check must not widen what counts as public: scoped
    prefixes and non-literal values stay unflagged (documented fail-open)."""
    for spelling in ("10.0.0.0/8", "2001:db8:1234::/48", "0.0.0.0/1", "128.0.0.0/1"):
        attr = "ipv6_cidr_blocks" if ":" in spelling else "cidr_blocks"
        code, out = _verdict(_sg_fixture(f'{attr} = ["{spelling}"]'))
        assert code == 0, f"{spelling} is not the whole internet, must pass: {out}"
    for nonliteral in ("var.admin_cidrs", "[var.cidr]", "local.allowed"):
        inner = nonliteral if nonliteral.startswith("[") else f"[{nonliteral}]"
        code, out = _verdict(_sg_fixture(f"cidr_blocks = {inner}"))
        assert code == 0, f"non-literal {nonliteral} must fail open: {out}"


def test_cidr_named_only_in_a_comment_is_not_an_allowed_range() -> None:
    """False positive: a correctly-scoped SG that merely MENTIONS 0.0.0.0/0 in a
    comment inside the list was reported POLICY_FAIL, blocking a valid migration.

    Also pins the opposite direction — stripping comments must not swallow a real
    entry that follows one, which a naive split-on-comma would have done.
    """
    scoped_with_comment = """
    cidr_blocks = [
      # TODO: was 0.0.0.0/0
      "10.0.0.0/8",
    ]"""
    code, out = _verdict(_sg_fixture(scoped_with_comment, port=3389))
    assert code == 0, f"a commented CIDR is not an allowed range: {out}"

    comment_then_real = """
    cidr_blocks = [
      # temporary, remove before prod
      "0.0.0.0/0",
    ]"""
    code, out = _verdict(_sg_fixture(comment_then_real, port=3389))
    assert code == 1, f"a real 0.0.0.0/0 after a comment must still fire: {out}"
    assert "3389 (RDP)" in out, out


def test_commented_out_cidr_attribute_is_not_read() -> None:
    # A commented-out attribute must not be read as set; the live value here is
    # an SG reference, so this SG is correctly scoped and must pass.
    body = _sg_fixture('# cidr_blocks = ["0.0.0.0/0"]\n    security_groups = ["sg-abc123"]')
    code, out = _verdict(body)
    assert code == 0, f"commented-out cidr_blocks must not fire: {out}"


def test_comment_marker_inside_string_does_not_swallow_real_cidr() -> None:
    """False negative: comment stripping must share the lexer, not re-scan with a
    regex. A regex sees the `/*` inside the description STRING as a comment
    opener and deletes everything up to the `*/` in the later line comment —
    including the live `cidr_blocks = ["0.0.0.0/0"]` between them, reporting a
    public SSH ingress as POLICY_OK. The lexer knows string interiors are not
    comment openers, so the public range survives stripping and fires.
    """
    body = _sg_fixture(
        'description = "temp /* migration window"\n'
        '    cidr_blocks = ["0.0.0.0/0"]\n'
        "    # closes */ in runbook"
    )
    code, out = _verdict(body)
    assert code == 1, f"0.0.0.0/0 after a string containing /* must still fire: {out}"
    assert "22 (SSH)" in out, out


def test_elasticache_unencrypted_fails() -> None:
    code, out = run_policy_validator(BAD_ELASTICACHE_UNENCRYPTED)
    assert code == 1, out
    assert "elasticache_encryption_at_rest" in out


def test_elasticache_encrypted_passes() -> None:
    # Encrypted RG passes; variable-driven RG fails open (not flagged).
    code, out = run_policy_validator(GOOD_ELASTICACHE_ENCRYPTED)
    assert code == 0, out
    assert "POLICY_OK" in out


def test_elasticache_cluster_redis_unencrypted_fails() -> None:
    # Single-node Redis aws_elasticache_cluster with no encryption must fail.
    code, out = run_policy_validator(BAD_ELASTICACHE_CLUSTER_REDIS_UNENCRYPTED)
    assert code == 1, out
    assert "elasticache_encryption_at_rest" in out


def test_elasticache_cluster_redis_encrypted_passes() -> None:
    # Redis aws_elasticache_cluster with transit_encryption_enabled on must pass
    # (at_rest_encryption_enabled is not valid on this resource).
    code, out = run_policy_validator(GOOD_ELASTICACHE_CLUSTER_REDIS_ENCRYPTED)
    assert code == 0, out
    assert "POLICY_OK" in out


def test_elasticache_cluster_memcached_exempt_passes() -> None:
    # A Memcached cluster stays exempt (fail open) and must not be flagged.
    code, out = run_policy_validator(GOOD_ELASTICACHE_CLUSTER_MEMCACHED)
    assert code == 0, out
    assert "POLICY_OK" in out


def test_block_form_forward_https_listener_does_not_false_fail() -> None:
    """Regression: a valid HTTPS listener whose default_action uses a NESTED
    forward { ... } block before `type` must NOT be misparsed as missing/wrong.

    The old r'default_action{[^}]*?type' regex stopped at the first '}' (the end
    of the nested block) and failed to read `type`, producing a false POLICY_FAIL.
    """
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "compute.tf").write_text(
            """
resource "aws_lb" "app" {
  name     = "app-alb"
  internal = false
}

resource "aws_lb_listener" "https" {
  load_balancer_arn = aws_lb.app.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  # Placeholder — the checker only tests for the presence of `certificate_arn`,
  # not its value (see has_certificate_arn). A literal ACM ARN here trips secret
  # scanners for no benefit, so use a variable reference.
  certificate_arn   = var.acm_certificate_arn

  default_action {
    forward {
      target_group {
        arn = aws_lb_target_group.app.arn
      }
    }
    type = "forward"
  }
}

resource "aws_lb_listener" "http_redirect" {
  load_balancer_arn = aws_lb.app.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type = "redirect"
    redirect {
      port        = "443"
      protocol    = "HTTPS"
      status_code = "HTTP_301"
    }
  }
}
""",
            encoding="utf-8",
        )
        code, out = run_policy_validator(Path(tmp))
        assert code == 0, f"block-form forward should pass, got: {out}"
        assert "POLICY_OK" in out


def test_quoted_port_https_listener_passes() -> None:
    """Regression: Terraform accepts a quoted integer for number arguments, so a
    correct HTTPS listener written as port = "443" must NOT be falsely flagged.

    Reading only bare integers left port=None, so https_ok was empty and a valid
    stack failed with rule=alb_https_listener.
    """
    code, out = run_policy_validator(GOOD_QUOTED_PORT_HTTPS)
    assert code == 0, out
    assert "POLICY_OK" in out


def test_quoted_port_db_sg_public_ingress_fails() -> None:
    """Regression: from_port / to_port = "5432" with cidr_blocks = ["0.0.0.0/0"]
    is a world-open database and must fire, not silently pass."""
    code, out = run_policy_validator(BAD_DB_SG_PUBLIC_QUOTED_PORT)
    assert code == 1, out
    assert "db_sg_no_public_ingress" in out


def test_quoted_port_sg_public_admin_ingress_fails() -> None:
    """Same quoted-port regression for the sensitive-port rule (SSH on 22)."""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "vpc.tf").write_text(
            """
resource "aws_security_group" "bad" {
  name = "bad-ssh-sg"

  ingress {
    from_port   = "22"
    to_port     = "22"
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
}
""",
            encoding="utf-8",
        )
        code, out = run_policy_validator(Path(tmp))
        assert code == 1, out
        assert "sg_no_public_admin_ingress" in out
        assert "22 (SSH)" in out


def test_attr_int_reads_bare_and_quoted_integers() -> None:
    assert VALIDATOR._attr_int("  port = 443\n", "port") == 443
    assert VALIDATOR._attr_int('  port = "443"\n', "port") == 443
    assert VALIDATOR._attr_int('  from_port = "0"\n', "from_port") == 0


def test_attr_int_rejects_non_literal_quoted_values() -> None:
    """Precision guard: a quoted value must be ENTIRELY digits. Anything else is
    non-literal and must return None so the rules keep failing open."""
    for body in (
        '  port = "443x"\n',
        '  port = "x443"\n',
        '  port = "443-444"\n',
        '  port = "${var.port}"\n',
        '  port = " 443"\n',
        '  port = ""\n',
        "  port = var.port\n",
        "  port = local.ports[0]\n",
    ):
        assert VALIDATOR._attr_int(body, "port") is None, body


def test_attr_int_absent_attribute_is_none() -> None:
    assert VALIDATOR._attr_int('  protocol = "HTTPS"\n', "port") is None


# A listener whose own `port`/`protocol` are written AFTER its default_action.
# Valid HCL — `terraform fmt` does not reorder attributes relative to blocks — and
# the nested redirect carries both a `port` and a `protocol`, so a whole-body read
# returns the redirect's 443/HTTPS instead of the listener's own 80/HTTP.
_LISTENER_ATTRS_AFTER_NESTED_BLOCK = """{
  load_balancer_arn = aws_lb.app.arn

  default_action {
    type = "redirect"
    redirect {
      port     = "443"
      protocol = "HTTPS"
    }
  }

  port     = 80
  protocol = "HTTP"
}"""


def test_attrs_read_from_own_block_not_nested_block() -> None:
    """Accepting quoted integers makes a nested `port = "443"` a match candidate
    where a bare-only pattern could never match one, so reads are scoped to the
    block's own attributes. Pinned for both readers: _attr_string had the same
    whole-body weakness before this change and shares the scoping now."""
    assert VALIDATOR._attr_int(_LISTENER_ATTRS_AFTER_NESTED_BLOCK, "port") == 80
    assert (
        VALIDATOR._attr_string(_LISTENER_ATTRS_AFTER_NESTED_BLOCK, "protocol") == "HTTP"
    )


def test_attr_nested_only_value_is_not_promoted() -> None:
    """An attribute that exists ONLY inside a nested block is absent from the
    enclosing block — returning the nested value would invent an attribute.

    Written as `terraform fmt` emits it (one attribute per line), which is the form
    that actually reaches the line-anchored pattern; a collapsed one-line
    `redirect { port = "443" }` never matches and so would not exercise scoping."""
    body = '{\n  default_action {\n    redirect {\n      port = "443"\n    }\n  }\n}'
    assert VALIDATOR._attr_int(body, "port") is None


def test_attr_interpolation_does_not_hide_later_attributes() -> None:
    """`${...}` braces are balanced, so an interpolated value earlier in the body
    must not make a following top-level attribute unreadable."""
    body = '{\n  identifier        = "${var.project}-db"\n  storage_encrypted = true\n}'
    assert VALIDATOR._attr_string(body, "storage_encrypted") == "true"


def test_quote_nested_in_interpolation_does_not_end_the_string() -> None:
    """A `"` inside `${...}` opens a NESTED string; it must not end the outer one.

    Regression guard: the first lexer set `state = "code"` on any `"` seen in a
    string, so an inner string's closing quote ended the outer string and the rest
    of the line was scanned as code — putting textual braces back into the depth
    count. That is the exact failure class the lexer was added to close, reached by
    a different route, and it is reachable from ordinary HCL (`replace(v, "{", "")`,
    `templatefile("t.tpl", {"a"="{"})`).

    Both directions matter: an opening brace skews depth (the attribute is judged
    nested and skipped), a closing brace truncates the body outright.
    """
    for label, body in (
        ("open brace in nested quote", '{\n  identifier = "${lookup(var.m, "a{b")}"\n  port = 80\n}'),
        ("close brace in nested quote", '{\n  n = "${replace(v, "}", "")}"\n  port = 80\n}'),
        ("both braces in nested quote", '{\n  n = "${replace(v, "{}", "")}"\n  port = 80\n}'),
        ("nested quote, no brace", '{\n  a = "${lookup(var.tags, "Name")}"\n  port = 80\n}'),
        ("two interpolations", '{\n  a = "${f("x{")}-${g("y}")}"\n  port = 80\n}'),
    ):
        assert VALIDATOR._attr_int(body, "port") == 80, label


def test_lexically_irrelevant_braces_do_not_hide_attributes() -> None:
    """A brace in a comment, string, or heredoc is not a block delimiter, so it must
    not shift a real top-level attribute out of scope.

    Regression guard: an earlier revision counted raw `{`/`}` and DID hide the
    attribute here. For these rules a hidden attribute means a MISSED violation
    (`publicly_accessible = true` read as absent, hence compliant), so "fail open"
    is the wrong default — the value is a plain top-level literal, not ambiguous."""
    for label, body in (
        ("hash comment", '{\n  # primary { instance\n  port = 80\n}'),
        ("slash comment", '{\n  // primary { instance\n  port = 80\n}'),
        ("block comment", '{\n  /* primary { instance */\n  port = 80\n}'),
        ("string", '{\n  identifier = "primary { db"\n  port = 80\n}'),
        ("unbalanced string", '{\n  name = "a { b"\n  port = 80\n}'),
        ("heredoc", '{\n  policy = <<EOT\n  { not code }\nEOT\n  port = 80\n}'),
    ):
        assert VALIDATOR._attr_int(body, "port") == 80, label


def test_extraction_not_truncated_by_lexically_irrelevant_closing_brace() -> None:
    """A `}` in a comment, string, or heredoc body is not a delimiter, so it must
    not end the resource body early.

    Regression guard: raw brace counting in `_extract_braced_block` truncated the
    body before `publicly_accessible = true`, so the resource reached the rules
    with the offending attribute already discarded — zero violations."""
    for label, filler in (
        ("hash comment", "  # capacity review } pending"),
        ("slash comment", "  // capacity review } pending"),
        ("block comment", "  /* capacity review } pending */"),
        ("string", '  identifier = "primary } db"'),
        ("heredoc", "  description = <<EOT\n  a closing } brace\nEOT"),
        ("closing brace in a quote nested in an interpolation", '  n = "${replace(v, "}", "")}"'),
    ):
        content = (
            'resource "aws_db_instance" "pg" {\n'
            f"{filler}\n"
            "  publicly_accessible = true\n"
            "}\n"
        )
        blocks = VALIDATOR._extract_blocks(content, "aws_db_instance")
        assert len(blocks) == 1, label
        assert (
            VALIDATOR._attr_string(blocks[0][1], "publicly_accessible") == "true"
        ), label


def test_regular_heredoc_terminator_must_be_unindented() -> None:
    """`<<TAG` requires the terminator at column 0; only `<<-TAG` tolerates
    indentation. Treating both as tolerant exits a regular heredoc early, so its
    body text is read as real code — here an in-heredoc `port = 443` was returned
    instead of the listener's own `port = 80`."""
    regular = '{\n  policy = <<EOT\n  EOT\n  port = 443\nEOT\n  port = 80\n}'
    assert VALIDATOR._attr_int(regular, "port") == 80
    indented = '{\n  policy = <<-EOT\n  { not code }\n  EOT\n  port = 80\n}'
    assert VALIDATOR._attr_int(indented, "port") == 80


def test_attribute_presence_probe_matches_value_scoping() -> None:
    """`_has_own_attr` must agree with `_attr_string` about what counts as set.

    The encryption rules read "attribute present but unreadable" as
    variable-driven and skip. If presence counted a commented-out assignment the
    reader ignores, a resource whose attribute is genuinely ABSENT — hence
    unencrypted by default — would be skipped instead of flagged."""
    only_commented = '{\n  identifier = "pg"\n  /*\n  storage_encrypted = false\n  */\n}'
    assert VALIDATOR._has_own_attr(only_commented, "storage_encrypted") is False
    assert VALIDATOR._attr_string(only_commented, "storage_encrypted") is None
    real = '{\n  storage_encrypted = var.encrypt\n}'
    assert VALIDATOR._has_own_attr(real, "storage_encrypted") is True
    assert VALIDATOR._attr_string(real, "storage_encrypted") is None


def test_commented_out_resource_is_not_extracted() -> None:
    """A commented-out resource declaration is not a resource."""
    content = (
        '# resource "aws_db_instance" "ghost" {\n'
        "#   publicly_accessible = true\n"
        "# }\n"
    )
    assert VALIDATOR._extract_blocks(content, "aws_db_instance") == []


def test_commented_out_attribute_is_not_read() -> None:
    """An attribute that only appears inside a comment is not set."""
    assert VALIDATOR._attr_int("{\n  # port = 443\n}", "port") is None
    assert VALIDATOR._attr_int("{\n  // port = 443\n}", "port") is None
    assert VALIDATOR._attr_int("{\n  /*\n  port = 443\n  */\n}", "port") is None
    assert (
        VALIDATOR._attr_string('{\n  /*\n  protocol = "HTTPS"\n  */\n}', "protocol")
        is None
    )


def test_every_fixture_matches_its_good_bad_prefix() -> None:
    """Enforce the naming invariant the fixture set relies on: `good-*` (and the
    internal-ALB case) must be POLICY_OK, `bad-*` must be POLICY_FAIL. Without
    this, each fixture is wired up by hand and a new one added without its own
    test would silently get no coverage."""
    fixture_dirs = sorted(d for d in FIXTURES.iterdir() if d.is_dir())
    # Exact, not `>=`: a floor cannot detect fixtures being deleted down to it,
    # which is the removal this assertion exists to catch. Update deliberately
    # when adding or removing a fixture.
    assert len(fixture_dirs) == 36, f"fixture count changed: {[d.name for d in fixture_dirs]}"
    for fixture in fixture_dirs:
        code, out = run_policy_validator(fixture)
        if fixture.name.startswith("bad-"):
            assert code == 1, f"{fixture.name} must FAIL: {out}"
            assert "POLICY_FAIL" in out, f"{fixture.name}: {out}"
        else:
            assert code == 0, f"{fixture.name} must pass: {out}"
            assert "POLICY_OK" in out, f"{fixture.name}: {out}"


def test_bedrock_scoped_invoke_passes() -> None:
    code, out = run_policy_validator(FIXTURES / "good-bedrock-scoped-invoke")
    assert code == 0, out
    assert "POLICY_OK" in out


def test_bedrock_mantle_bearer_token_isolated_statement_passes() -> None:
    # bedrock-mantle:CallWithBearerToken has no resource type in the service
    # authorization reference, so Resource "*" in its own statement is the only
    # writable shape; CreateInference next to it is scoped to the project ARN.
    code, out = run_policy_validator(FIXTURES / "good-bedrock-mantle-bearer")
    assert code == 0, out
    assert "POLICY_OK" in out


def test_bedrock_invoke_wildcard_resource_fails() -> None:
    code, out = run_policy_validator(FIXTURES / "bad-bedrock-wildcard-resource")
    assert code == 1, out
    assert "no_wildcard_iam" in out


def test_bedrock_mantle_exception_cannot_hide_other_actions() -> None:
    # The exemption is literal and single-action: adding any other member to the
    # statement (even another bedrock-mantle action) puts it back under the rule.
    for action_list in (
        '["bedrock-mantle:CallWithBearerToken", "bedrock-mantle:CreateInference"]',
        '["bedrock-mantle:CallWithBearerToken", "bedrock:InvokeModel"]',
        '"bedrock-mantle:*"',
    ):
        hcl = f"""
resource "aws_iam_role_policy" "mantle" {{
  name = "mantle"
  role = aws_iam_role.app.id
  policy = jsonencode({{
    Version = "2012-10-17"
    Statement = [{{
      Effect   = "Allow"
      Action   = {action_list}
      Resource = "*"
    }}]
  }})
}}
"""
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "iam.tf").write_text(hcl)
            code, out = run_policy_validator(Path(tmp))
        assert code == 1, (action_list, out)
        assert "no_wildcard_iam" in out, (action_list, out)



def test_bearer_token_exemption_accepts_sid_list_form_and_any_key_order() -> None:
    # The plugin's own generator (skills/shared/ai/iam_policy.py) emits Sid + a
    # one-element list; authors also write Resource before Action. All must pass.
    shapes = [
        """{ Effect = "Allow", Action = "bedrock-mantle:CallWithBearerToken", Resource = "*" }""",
        """{ Effect = "Allow", Action = ["bedrock-mantle:CallWithBearerToken"], Resource = "*" }""",
        """{ Sid = "BedrockMantleCallWithBearerToken", Effect = "Allow", Action = ["bedrock-mantle:CallWithBearerToken"], Resource = "*" }""",
        """{ Resource = "*", Action = "bedrock-mantle:CallWithBearerToken", Effect = "Allow" }""",
        """{ Effect = "Allow", Action = "bedrock:CallWithBearerToken", Resource = ["*"] }""",
        '''{ "Sid": "X", "Effect": "Allow", "Action": ["bedrock-mantle:CallWithBearerToken"], "Resource": "*" }''',
    ]
    for shape in shapes:
        hcl = f"""
resource "aws_iam_role_policy" "mantle" {{
  name   = "mantle"
  role   = aws_iam_role.app.id
  policy = jsonencode({{ Version = "2012-10-17", Statement = [{shape}] }})
}}
"""
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "iam.tf").write_text(hcl)
            code, out = run_policy_validator(Path(tmp))
        assert code == 0, (shape, out)


def test_bearer_token_exemption_accepts_trailing_comments() -> None:
    shapes = [
        '{ Effect = "Allow", Action = "bedrock:CallWithBearerToken", Resource = "*" } # bearer token',
        '{ Effect = "Allow", Action = "bedrock:CallWithBearerToken", Resource = "*" } // bearer token',
        '{ Effect = "Allow", Action = "bedrock:CallWithBearerToken", Resource = "*" /* bearer token */ }',
    ]
    for shape in shapes:
        hcl = f"""
resource "aws_iam_role_policy" "bearer" {{
  name   = "bearer"
  role   = aws_iam_role.app.id
  policy = jsonencode({{ Version = "2012-10-17", Statement = [{shape}] }})
}}
"""
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "iam.tf").write_text(hcl)
            code, out = run_policy_validator(Path(tmp))
        assert code == 0, (shape, out)


def test_bearer_token_exemption_rejects_condition_and_extra_keys() -> None:
    # Any key outside Sid/Effect/Action/Resource makes it a different statement.
    shape = """{ Effect = "Allow", Action = "bedrock-mantle:CallWithBearerToken", Resource = "*", Condition = { StringEquals = { "aws:RequestedRegion" = "us-east-1" } } }"""
    hcl = f"""
resource "aws_iam_role_policy" "mantle" {{
  name   = "mantle"
  role   = aws_iam_role.app.id
  policy = jsonencode({{ Version = "2012-10-17", Statement = [{shape}] }})
}}
"""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "iam.tf").write_text(hcl)
        code, out = run_policy_validator(Path(tmp))
    assert code == 1 and "no_wildcard_iam" in out, out


def test_heroku_eb_cnb_session_manager_policies_pass() -> None:
    # ecr:GetAuthorizationToken has no resource type in the Service Authorization
    # Reference, so its isolated Resource "*" statement is required. The Session
    # Manager heartbeat (ssm:UpdateInstanceInformation) is scoped to instance ARNs
    # and only the four ssmmessages channel actions stay on "*".
    code, out = run_policy_validator(FIXTURES / "good-heroku-eb-cnb-session-manager")
    assert code == 0, out
    assert "POLICY_OK" in out


def test_ecr_authorization_token_cannot_hide_other_actions() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        terraform_dir = Path(tmp)
        (terraform_dir / "policy.tf").write_text(
            '''
resource "aws_iam_role_policy" "mixed" {
  role = "example-role"
  policy = jsonencode({
    Statement = [{
      Effect   = "Allow"
      Action   = ["ecr:GetAuthorizationToken", "ecr:BatchGetImage"]
      Resource = "*"
    }]
  })
}
'''
        )
        code, out = run_policy_validator(terraform_dir)
    assert code == 1, out
    assert "no_wildcard_iam" in out


def test_session_manager_heartbeat_on_wildcard_resource_fails() -> None:
    # ssm:UpdateInstanceInformation has the instance resource type, so it is not
    # one of the exempted actions: joining it to the ssmmessages statement, or
    # isolating it on Resource "*", must both fail.
    for actions in (
        '["ssm:UpdateInstanceInformation", "ssmmessages:CreateControlChannel"]',
        '["ssm:UpdateInstanceInformation"]',
    ):
        with tempfile.TemporaryDirectory() as tmp:
            terraform_dir = Path(tmp)
            (terraform_dir / "policy.tf").write_text(
                f'''
resource "aws_iam_role_policy" "session_manager" {{
  role = "example-role"
  policy = jsonencode({{
    Statement = [{{
      Effect   = "Allow"
      Action   = {actions}
      Resource = "*"
    }}]
  }})
}}
'''
            )
            code, out = run_policy_validator(terraform_dir)
        assert code == 1, (actions, out)
        assert "no_wildcard_iam" in out


# ---------------------------------------------------------------------------
# Compliance-conditional gate rules (--compliance signal). The checker must
# behave EXACTLY as before when the signal is absent/empty (backward compat),
# and fire each rule only on unambiguous evidence that a required control is
# missing while a gating regime is declared.
# ---------------------------------------------------------------------------

GOOD_COMPLIANCE_CONTROLS = COMPLIANCE_FIXTURES / "good-compliance-controls-present"
GOOD_COMPLIANCE_BASELINE_BUCKETS = COMPLIANCE_FIXTURES / "good-compliance-baseline-buckets"
BAD_COMPLIANCE_MISSING_FLOW_LOG = COMPLIANCE_FIXTURES / "bad-compliance-missing-flow-log"
BAD_COMPLIANCE_MISSING_S3_LOGGING = COMPLIANCE_FIXTURES / "bad-compliance-missing-s3-logging"
BAD_COMPLIANCE_MISSING_KMS = COMPLIANCE_FIXTURES / "bad-compliance-missing-kms"
BAD_COMPLIANCE_MISSING_ROTATION = COMPLIANCE_FIXTURES / "bad-compliance-missing-rotation"

# Each bad compliance fixture is shaped so that, under any gating regime, EXACTLY
# one compliance rule fires (the others' triggering resources are absent or their
# control is present), so the rule id can be asserted precisely.
_BAD_COMPLIANCE_CASES = [
    (BAD_COMPLIANCE_MISSING_FLOW_LOG, "pci", "compliance_vpc_flow_logs"),
    (BAD_COMPLIANCE_MISSING_S3_LOGGING, "hipaa", "compliance_s3_access_logging"),
    (BAD_COMPLIANCE_MISSING_KMS, "fedramp", "compliance_customer_managed_kms"),
    (BAD_COMPLIANCE_MISSING_ROTATION, "soc2", "compliance_secret_rotation"),
]

_ALL_GATING_REGIMES = "soc2,pci,hipaa,fedramp"


def test_compliance_controls_present_passes() -> None:
    # Regime declared AND every statically-checkable control present -> POLICY_OK.
    code, out = run_policy_validator(
        GOOD_COMPLIANCE_CONTROLS, compliance=_ALL_GATING_REGIMES
    )
    assert code == 0, out
    assert "POLICY_OK" in out


def test_compliance_baseline_only_buckets_pass_under_every_regime() -> None:
    """Generator-shaped invariant (the real thing the doc wiring promises): the account-baseline
    buckets a gcp/azure/heroku run emits — with the S3 access logging the baseline specs now
    require — are POLICY_OK under every gating regime, including a regulated baseline-only
    migration with no application bucket. Before the baseline specs emitted
    `aws_s3_bucket_logging`, this stack false-failed `compliance_s3_access_logging` on output
    that followed every instruction."""
    # pci/hipaa/fedramp (the s3-logging gating set) and soc2 all pass — no violations.
    for regime in ("pci", "hipaa", "fedramp", "soc2", _ALL_GATING_REGIMES):
        code, out = run_policy_validator(
            GOOD_COMPLIANCE_BASELINE_BUCKETS, compliance=regime
        )
        assert code == 0, f"regime={regime}: {out}"
        assert "POLICY_OK" in out, f"regime={regime}: {out}"
        assert _rules_for(GOOD_COMPLIANCE_BASELINE_BUCKETS, regime) == set(), (
            f"regime={regime} must fire no compliance rule: {out}"
        )
    # No flag and non-gating frameworks are likewise clean.
    for regime in (None, "gdpr,ccpa"):
        code, out = run_policy_validator(
            GOOD_COMPLIANCE_BASELINE_BUCKETS, compliance=regime
        )
        assert code == 0, f"regime={regime}: {out}"
        assert "POLICY_OK" in out, f"regime={regime}: {out}"


def test_compliance_vpc_flow_logs_missing_fails() -> None:
    code, out = run_policy_validator(BAD_COMPLIANCE_MISSING_FLOW_LOG, compliance="pci")
    assert code == 1, out
    assert "compliance_vpc_flow_logs" in out
    assert _rules_for(BAD_COMPLIANCE_MISSING_FLOW_LOG, "pci") == {
        "compliance_vpc_flow_logs"
    }


def test_compliance_s3_access_logging_missing_fails() -> None:
    code, out = run_policy_validator(BAD_COMPLIANCE_MISSING_S3_LOGGING, compliance="hipaa")
    assert code == 1, out
    assert "compliance_s3_access_logging" in out
    assert _rules_for(BAD_COMPLIANCE_MISSING_S3_LOGGING, "hipaa") == {
        "compliance_s3_access_logging"
    }


def test_compliance_customer_managed_kms_missing_fails() -> None:
    code, out = run_policy_validator(BAD_COMPLIANCE_MISSING_KMS, compliance="fedramp")
    assert code == 1, out
    assert "compliance_customer_managed_kms" in out
    # A rotation companion IS present, so the rotation rule must NOT also fire.
    assert _rules_for(BAD_COMPLIANCE_MISSING_KMS, "fedramp") == {
        "compliance_customer_managed_kms"
    }


def test_compliance_secret_rotation_missing_fails() -> None:
    code, out = run_policy_validator(BAD_COMPLIANCE_MISSING_ROTATION, compliance="soc2")
    assert code == 1, out
    assert "compliance_secret_rotation" in out
    # The secret references a CMK, so the KMS rule must NOT also fire.
    assert _rules_for(BAD_COMPLIANCE_MISSING_ROTATION, "soc2") == {
        "compliance_secret_rotation"
    }


def test_compliance_no_signal_leaves_every_bad_fixture_passing() -> None:
    """Backward compatibility (hard requirement): with NO --compliance flag, a
    stack missing a compliance control is POLICY_OK — the checker behaves exactly
    as it did before this signal existed."""
    for fixture, _regime, _rule in _BAD_COMPLIANCE_CASES:
        code, out = run_policy_validator(fixture)  # no compliance signal
        assert code == 0, f"{fixture.name} must pass with no signal: {out}"
        assert "POLICY_OK" in out, f"{fixture.name}: {out}"
        # And the output line must not advertise the compliance checks.
        assert "compliance_vpc_flow_logs" not in out, f"{fixture.name}: {out}"


def test_compliance_empty_signal_values_are_a_no_op() -> None:
    """`--compliance ''`, `none`, `unknown` (and whitespace) normalize to the empty
    set — same as no flag — so no compliance rule fires."""
    for value in ("", "none", "unknown", "none,unknown", "  ,  "):
        code, out = run_policy_validator(BAD_COMPLIANCE_MISSING_FLOW_LOG, compliance=value)
        assert code == 0, f"value={value!r}: {out}"
        assert "POLICY_OK" in out, f"value={value!r}: {out}"


def test_compliance_non_gating_frameworks_fire_nothing() -> None:
    """gdpr / ccpa are accepted but intersect no trigger set, so no statically
    checkable control fires even when the triggering resources are present."""
    for fixture, _regime, _rule in _BAD_COMPLIANCE_CASES:
        code, out = run_policy_validator(fixture, compliance="gdpr,ccpa")
        assert code == 0, f"{fixture.name} gdpr,ccpa: {out}"
        assert "POLICY_OK" in out, f"{fixture.name}: {out}"


def test_soc2_alone_triggers_only_secret_rotation() -> None:
    """soc2 gates rotation only — the pci/hipaa/fedramp-only controls (flow logs,
    S3 logging, KMS) must NOT fire under a soc2-only declaration."""
    # A managed VPC with no flow log would fire under pci, but not under soc2.
    code, out = run_policy_validator(BAD_COMPLIANCE_MISSING_FLOW_LOG, compliance="soc2")
    assert code == 0, out
    assert "POLICY_OK" in out
    # S3 bucket with no logging: same — not a soc2 control.
    code, out = run_policy_validator(BAD_COMPLIANCE_MISSING_S3_LOGGING, compliance="soc2")
    assert code == 0, out
    assert "POLICY_OK" in out


def test_compliance_kms_fail_open_on_variable_or_external_cmk() -> None:
    """A secret whose kms_key_id references a variable / external ARN satisfies the
    KMS rule — the value is not inspected, so an out-of-stack CMK never false-fires.
    This is why the gate does not separately require an in-stack aws_kms_key."""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "secrets.tf").write_text(
            '''
resource "aws_secretsmanager_secret" "db" {
  name       = "x"
  kms_key_id = var.external_kms_arn
}
resource "aws_secretsmanager_secret_rotation" "db" {
  secret_id           = aws_secretsmanager_secret.db.id
  rotation_lambda_arn = "arn:aws:lambda:us-east-1:111122223333:function:rot"
  rotation_rules { automatically_after_days = 30 }
}
variable "external_kms_arn" { type = string }
'''
        )
        code, out = run_policy_validator(Path(tmp), compliance="pci")
    assert code == 0, out
    assert "POLICY_OK" in out


def test_compliance_flow_log_fail_open_on_external_vpc() -> None:
    """No managed aws_vpc (the VPC is an external data source / variable) means the
    flow-log rule cannot see a VPC it owns, so it fails open rather than demand a
    flow log for a VPC the stack did not create."""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "net.tf").write_text(
            '''
data "aws_vpc" "existing" {
  id = var.vpc_id
}
resource "aws_subnet" "s" {
  vpc_id     = data.aws_vpc.existing.id
  cidr_block = "10.0.1.0/24"
}
variable "vpc_id" { type = string }
'''
        )
        code, out = run_policy_validator(Path(tmp), compliance="hipaa")
    assert code == 0, out
    assert "POLICY_OK" in out


def test_compliance_s3_logging_fail_open_when_no_bucket() -> None:
    """A stack with no aws_s3_bucket has nothing to log — the rule fails open even
    under a gating regime."""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "main.tf").write_text(
            'resource "aws_vpc" "v" {\n  cidr_block = "10.0.0.0/16"\n}\n'
            'resource "aws_flow_log" "f" {\n  vpc_id = aws_vpc.v.id\n'
            '  traffic_type = "ALL"\n}\n'
        )
        code, out = run_policy_validator(Path(tmp), compliance="pci")
    assert code == 0, out
    assert "POLICY_OK" in out


def test_compliance_kms_fires_per_secret_missing_kms_key_id() -> None:
    """Two secrets, one with kms_key_id and one without: only the bare one fires,
    and it fires per-resource (not once for the whole stack)."""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "secrets.tf").write_text(
            '''
resource "aws_kms_key" "secrets" {
  description = "cmk"
}
resource "aws_secretsmanager_secret" "with_cmk" {
  name       = "a"
  kms_key_id = aws_kms_key.secrets.arn
}
resource "aws_secretsmanager_secret" "without_cmk" {
  name = "b"
}
resource "aws_secretsmanager_secret_rotation" "a" {
  secret_id           = aws_secretsmanager_secret.with_cmk.id
  rotation_lambda_arn = "arn:aws:lambda:us-east-1:111122223333:function:rot"
  rotation_rules { automatically_after_days = 30 }
}
'''
        )
        out_path = Path(tmp) / "verdict.json"
        code, _ = run_policy_validator(Path(tmp), json_out=out_path, compliance="pci")
        report = json.loads(out_path.read_text())
    assert code == 1
    kms = [v for v in report["violations"] if v["rule"] == "compliance_customer_managed_kms"]
    assert len(kms) == 1, report["violations"]
    assert "without_cmk" in kms[0]["summary"]


def test_compliance_commented_out_control_does_not_satisfy_rule() -> None:
    """A control that appears only inside a comment is not emitted, so the rule
    still fires (the lexer-backed resource reader ignores commented-out blocks)."""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "net.tf").write_text(
            '''
resource "aws_vpc" "v" {
  cidr_block = "10.0.0.0/16"
}
# resource "aws_flow_log" "f" {
#   vpc_id       = aws_vpc.v.id
#   traffic_type = "ALL"
# }
'''
        )
        code, out = run_policy_validator(Path(tmp), compliance="fedramp")
    assert code == 1, out
    assert "compliance_vpc_flow_logs" in out


def test_compliance_verdict_shape_matches_baseline_rules() -> None:
    """A compliance violation carries the same shape as every other violation:
    check/rule/file/line/severity/summary/fix_hint."""
    with tempfile.TemporaryDirectory() as tmp:
        out_path = Path(tmp) / "verdict.json"
        run_policy_validator(
            BAD_COMPLIANCE_MISSING_ROTATION, json_out=out_path, compliance="soc2"
        )
        report = json.loads(out_path.read_text())
    assert report["policy_status"] == "POLICY_FAIL"
    v = report["violations"][0]
    assert set(v) == {"check", "rule", "file", "line", "severity", "summary", "fix_hint"}
    assert v["check"] == "policy"
    assert v["severity"] == "error"
    assert v["fix_hint"]


def test_every_compliance_fixture_matches_its_good_bad_prefix() -> None:
    """Invariant for the compliance fixture set: under the full gating regime set,
    `good-*` must be POLICY_OK and `bad-*` must be POLICY_FAIL. Mirrors the
    baseline prefix invariant, but with the --compliance signal supplied (these
    fixtures are meaningless without it)."""
    fixture_dirs = sorted(d for d in COMPLIANCE_FIXTURES.iterdir() if d.is_dir())
    # Exact, not >=: catch deletions. Update deliberately when adding/removing one.
    assert len(fixture_dirs) == 6, (
        f"compliance fixture count changed: {[d.name for d in fixture_dirs]}"
    )
    for fixture in fixture_dirs:
        code, out = run_policy_validator(fixture, compliance=_ALL_GATING_REGIMES)
        if fixture.name.startswith("bad-"):
            assert code == 1, f"{fixture.name} must FAIL with a regime: {out}"
            assert "POLICY_FAIL" in out, f"{fixture.name}: {out}"
        else:
            assert code == 0, f"{fixture.name} must pass with a regime: {out}"
            assert "POLICY_OK" in out, f"{fixture.name}: {out}"


def test_normalize_compliance_unit() -> None:
    norm = VALIDATOR._normalize_compliance
    assert norm(None) == frozenset()
    assert norm("") == frozenset()
    assert norm("none") == frozenset()
    assert norm("none,unknown") == frozenset()
    assert norm("PCI, HIPAA ") == frozenset({"pci", "hipaa"})
    assert norm("soc2,none,fedramp") == frozenset({"soc2", "fedramp"})
    assert norm("gdpr,ccpa") == frozenset({"gdpr", "ccpa"})
    # An unrecognized token is kept (so main() can warn about it) but, being outside
    # every trigger set, it fires and advertises nothing.
    assert norm("pci-dss") == frozenset({"pci-dss"})
    assert norm("pci-dss") & VALIDATOR._RECOGNIZED_REGIMES == frozenset()


def test_unrecognized_compliance_token_warns_but_does_not_fail() -> None:
    """A regime token outside soc2/pci/hipaa/fedramp/gdpr/ccpa (a typo, or a value
    that was not comma-split like `soc2;pci` / `pci hipaa`) fires no rule, so the
    checker warns on stderr and leaves the exit code to the real verdict — it must
    not become stricter than the generator, which lowercases a user-specified Q2
    array without validating it. The checks= line advertises no compliance check."""
    for token in ("pci-dss", "soc2;pci", "pci hipaa"):
        code, out = run_policy_validator(BAD_COMPLIANCE_MISSING_FLOW_LOG, compliance=token)
        assert code == 0, f"token={token!r}: {out}"
        assert "POLICY_OK" in out, f"token={token!r}: {out}"
        assert "POLICY_WARN" in out, f"token={token!r}: {out}"
        assert "unrecognized compliance regime" in out, f"token={token!r}: {out}"
        # No compliance control ran, so none is advertised.
        assert "compliance_vpc_flow_logs" not in out, f"token={token!r}: {out}"
        assert "compliance_secret_rotation" not in out, f"token={token!r}: {out}"


def test_compliance_checks_line_advertises_only_intersecting_rules() -> None:
    """The checks= line names a compliance rule only when the declared regime
    intersects its trigger set, so it never claims a control that did not run."""
    # soc2 alone gates rotation only.
    code, out = run_policy_validator(GOOD_COMPLIANCE_CONTROLS, compliance="soc2")
    assert code == 0, out
    assert "compliance_secret_rotation" in out
    for rule in (
        "compliance_vpc_flow_logs",
        "compliance_s3_access_logging",
        "compliance_customer_managed_kms",
    ):
        assert rule not in out, out
    # pci gates all four.
    code, out = run_policy_validator(GOOD_COMPLIANCE_CONTROLS, compliance="pci")
    assert code == 0, out
    for rule in (
        "compliance_vpc_flow_logs",
        "compliance_s3_access_logging",
        "compliance_customer_managed_kms",
        "compliance_secret_rotation",
    ):
        assert rule in out, out
    # gdpr/ccpa gate nothing statically → no compliance rule advertised.
    code, out = run_policy_validator(GOOD_COMPLIANCE_CONTROLS, compliance="gdpr,ccpa")
    assert code == 0, out
    assert "compliance_" not in out, out


def test_compliance_s3_logging_inline_block_satisfies_rule() -> None:
    """A bucket that wires access logging through its own inline `logging {
    target_bucket = ... }` block (deprecated, but accepted by the pinned provider)
    satisfies the S3 access-logging rule just as a standalone aws_s3_bucket_logging
    does — failing it would contradict the fail-open-on-ambiguity contract."""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "storage.tf").write_text(
            '''
resource "aws_s3_bucket" "logs" {
  bucket = "example-access-logs"
}
resource "aws_s3_bucket" "app" {
  bucket = "example-app-bucket"
  logging {
    target_bucket = aws_s3_bucket.logs.id
    target_prefix = "app/"
  }
}
'''
        )
        code, out = run_policy_validator(Path(tmp), compliance="hipaa")
    assert code == 0, out
    assert "POLICY_OK" in out, out


def test_compliance_s3_logging_commented_inline_block_still_fails() -> None:
    """An inline logging block that appears only inside a comment is not real
    config, so the rule still fires — the lexer-backed block reader ignores it."""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "storage.tf").write_text(
            '''
resource "aws_s3_bucket" "app" {
  bucket = "example-app-bucket"
  # logging {
  #   target_bucket = "some-log-bucket"
  # }
}
'''
        )
        code, out = run_policy_validator(Path(tmp), compliance="hipaa")
    assert code == 1, out
    assert "compliance_s3_access_logging" in out, out
