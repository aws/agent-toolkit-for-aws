"""Gate-versus-emitter contract: the IAM policies in heroku-to-aws's Elastic Beanstalk
Terraform template must pass the `no_wildcard_iam` rule of the Terraform policy check
that Generate runs on them.

An end-to-end run of the skill found the two disagreeing: the template told the agent to
write `ecr:GetAuthorizationToken` and `ssm:UpdateInstanceInformation` on `Resource "*"`,
and `no_wildcard_iam` rejected both, so Generate could not reach `POLICY_OK` for any
buildpack app on Elastic Beanstalk. This test runs that rule over every HCL block
in the template, so a policy added to the template later cannot reintroduce that.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = (
    PLUGIN_ROOT
    / "skills"
    / "heroku-to-aws"
    / "references"
    / "phases"
    / "generate"
    / "generate-terraform-beanstalk.md"
)
POLICY_SCRIPT = (
    PLUGIN_ROOT / "skills" / "tf-best-practices" / "scripts" / "validate-terraform-policy.py"
)


def _load_policy_module():
    spec = importlib.util.spec_from_file_location("_heroku_eb_policy_gate", POLICY_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolves a class's module through sys.modules while it is defined.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _template_hcl() -> str:
    text = TEMPLATE.read_text(encoding="utf-8")
    blocks = re.findall(r"```hcl\n(.*?)\n```", text, flags=re.DOTALL)
    assert blocks, "the Beanstalk template must carry its Terraform in hcl fences"
    # Resource labels in the template carry placeholders; give them a concrete name so
    # the checker reads them as the resources an agent would write.
    return "\n".join(blocks).replace("<app_name>", "app")


def test_template_iam_policies_pass_the_policy_check() -> None:
    policy = _load_policy_module()
    hcl = _template_hcl()
    for name in ("eb_ecr_pull_app", "eb_ssm_app", "eb_read_secrets_app"):
        assert f'resource "aws_iam_role_policy" "{name}"' in hcl, (
            f"{name} is missing from the template, so this test no longer covers it"
        )
    violations = policy.check_no_wildcard_iam([("beanstalk.tf", hcl)])
    assert violations == [], [f"{v.rule}: {v.summary}" for v in violations]


def test_the_check_still_rejects_the_shape_the_template_used_before() -> None:
    # Negative control: the earlier template put the heartbeat action in the same
    # Resource "*" statement as the channel actions. That must keep failing, or the
    # test above could pass without the check reading the template at all.
    policy = _load_policy_module()
    old_shape = """
resource "aws_iam_role_policy" "eb_ssm_app" {
  role = "example"
  policy = jsonencode({
    Statement = [{
      Effect = "Allow"
      Action = [
        "ssm:UpdateInstanceInformation",
        "ssmmessages:CreateControlChannel",
        "ssmmessages:CreateDataChannel",
        "ssmmessages:OpenControlChannel",
        "ssmmessages:OpenDataChannel"
      ]
      Resource = "*"
    }]
  })
}
"""
    violations = policy.check_no_wildcard_iam([("beanstalk.tf", old_shape)])
    assert [v.rule for v in violations] == ["no_wildcard_iam"]


def test_session_manager_heartbeat_is_scoped_to_instances() -> None:
    hcl = _template_hcl()
    ssm = hcl[hcl.index('resource "aws_iam_role_policy" "eb_ssm_app"') :]
    ssm = ssm[: ssm.index("\n}\n")]
    statements = re.findall(r"Action\s*=\s*\[([^\]]*)\]\s*Resource\s*=\s*([^\n]+)", ssm)
    by_actions = {
        tuple(sorted(re.findall(r'"([a-z0-9]+:[A-Za-z]+)"', actions))): resource.strip()
        for actions, resource in statements
    }
    assert by_actions == {
        ("ssm:UpdateInstanceInformation",): (
            '"arn:aws:ec2:${var.aws_region}:'
            '${data.aws_caller_identity.current.account_id}:instance/*"'
        ),
        (
            "ssmmessages:CreateControlChannel",
            "ssmmessages:CreateDataChannel",
            "ssmmessages:OpenControlChannel",
            "ssmmessages:OpenDataChannel",
        ): '"*"',
    }
