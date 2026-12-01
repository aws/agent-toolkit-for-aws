"""Text contract: agent-advisor's Build-path outputs carry three startup guardrails.

- The POC `deploy.sh` template creates a notification-only monthly cost budget before the
  first billable call when BUDGET_EMAIL is set, and warns when it is not. The budget JSON in
  the template must be valid for `aws budgets create-budget`.
- The recommendation document's AgentCore services section states the Memory/Gateway
  encryption key choice (AWS-owned by default, customer-managed KMS when compliance is
  declared; Security Hub BedrockAgentCore.3).
- The Cost magnitude section ends with the AWS Activate credits pointer for Build paths,
  without a dollar figure and without a row in the estimate.
"""
from __future__ import annotations

import json
import re
import subprocess  # nosec B404 — test-only, fixed argv
from pathlib import Path

AGENT = Path(__file__).resolve().parent.parent / "skills" / "agent-advisor" / "references"
POC = AGENT / "phases" / "poc" / "poc.md"
DOC = AGENT / "output-templates" / "recommendation-doc.md"


def _deploy_template() -> str:
    text = POC.read_text(encoding="utf-8")
    start = text.index("Use this template:")
    block = re.search(r"```bash\n(.*?)```", text[start:], re.S)
    assert block, "deploy.sh template missing"
    return block.group(1)


def test_deploy_template_has_budget_guard_before_agentcore_calls() -> None:
    script = _deploy_template()
    assert script.index("# Budget guard") < script.index("agentcore configure")
    assert 'if [ -n "${BUDGET_EMAIL:-}" ]' in script
    assert "aws budgets create-budget" in script and "DuplicateRecordException" in script
    assert "WARNING: BUDGET_EMAIL is not set" in script
    assert "/tmp/" not in script and 'BUDGET_ERR="$(mktemp)"' in script, "no predictable temp paths in a user-run script"
    # Shell syntax of the whole template.
    proc = subprocess.run(["bash", "-n"], input=script, text=True, capture_output=True)
    assert proc.returncode == 0, proc.stderr


def test_deploy_template_budget_payloads_are_valid_json() -> None:
    script = _deploy_template()
    budget = re.search(r'--budget "(.*?)" \\', script).group(1).replace('\\"', '"')
    budget = budget.replace("$BUDGET_NAME", "n").replace("$BUDGET_LIMIT", "50")
    b = json.loads(budget)
    assert b["BudgetType"] == "COST" and b["TimeUnit"] == "MONTHLY" and b["BudgetLimit"]["Unit"] == "USD"
    notif = re.search(r'--notifications-with-subscribers "(.*?)" 2>"\$BUDGET_ERR"', script).group(1).replace('\\"', '"')
    n = json.loads(notif.replace("$BUDGET_EMAIL", "a@b.c"))
    assert n[0]["Notification"]["Threshold"] == 80 and n[0]["Notification"]["NotificationType"] == "ACTUAL"
    assert n[0]["Subscribers"][0]["SubscriptionType"] == "EMAIL"


def test_poc_rules_and_readme_name_the_budget_variables() -> None:
    text = POC.read_text(encoding="utf-8")
    assert "**Budget guard before the first billable call**" in text
    assert "aws.amazon.com/aws-cost-management/aws-budgets/pricing/" in text
    readme = text[text.index("### 3e. `README.md`"):text.index("## Step 4 — Mode B")]
    assert "`BUDGET_EMAIL` / `BUDGET_LIMIT`" in readme
    # The guard is scoped to the 3d script and its 3-F reuse; every other contract must say so.
    assert "Only when this POC's `deploy.sh` is the 3d" in readme
    assert "names neither variable, because its script creates no budget" in readme
    assert "(this 3d script and its 3-F reuse only; no\n  other runtime shape emits it)" in text
    assert "The budget guard is **not** part of that shared set" in text
    assert "no budget guard, so the Harness README must not name `BUDGET_EMAIL`" in text


def test_recommendation_doc_states_kms_choice_and_credits_pointer() -> None:
    text = DOC.read_text(encoding="utf-8")
    services = text[text.index("## 8. AgentCore services"):text.index("## 9. Bedrock model")]
    assert "customer-managed KMS key" in services and "BedrockAgentCore.3" in services
    assert "AWS-owned key by default" in services
    # Per-service lifecycle: Memory is creation-only, Gateway can also be updated.
    assert "`UpdateMemory` has no key field" in services
    assert "`UpdateGateway`" in services and "BedrockAgentCore.4" in services
    assert "no customer-managed key is\nconfigured" in services
    assert "the choice is made at creation" not in services
    cost = text[text.index("## 10. Cost magnitude"):text.index("## 11. Next steps")]
    assert "AWS Activate credits" in cost and "`prefill-aws-activate-credits-application`" in cost
    assert "never a row in the estimate" in cost and re.search(r"Never a dollar\s+figure for the credits", cost)
