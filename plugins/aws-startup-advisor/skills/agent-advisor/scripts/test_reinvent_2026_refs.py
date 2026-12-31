"""Lock in the re:Invent 2026 runtime facts the agent-advisor decision refs state.

Each test reads a reference file and checks the current fact is present and the superseded one
is gone, so a later edit cannot quietly bring back the old limit.
"""
import pathlib
import re

REFS = pathlib.Path(__file__).parent.parent / "references"
DECISION = REFS / "decision-refs"


def _read(path):
    return path.read_text()


def test_lambda_card_states_30_minute_timeout():
    text = _read(DECISION / "lambda.md")
    assert "30 minutes" in text
    assert "15-minute hard cap" not in text
    assert "Execution timeout: 15 minutes" not in text


def test_lambda_card_has_managed_instances_variant_without_prices():
    text = _read(DECISION / "lambda.md")
    section = text.split("## Lambda Managed Instances", 1)[1].split("\n## ", 1)[0]
    assert "90 minutes" in section
    assert "MinExecutionEnvironments" in section
    assert "not scored" in text
    assert not re.search(r"\$\d", section), "LMI note must not quote prices"


def test_no_15_minute_lambda_limit_left_in_agent_advisor_refs():
    # Temporal Serverless Workers keep their own Temporal-side Activity limit; everything else
    # that states the Lambda limit must say 30 minutes.
    pattern = re.compile(r"(15[- ]min|≤ 15 min|> 15 min|<15 min|>15 min)", re.IGNORECASE)
    allowed = {"lambda.md": {"raised from 15 minutes"},
               "temporal.md": {"all Activities < 15 min", "Activities hard-capped at 15 min",
                               ">15-min Activities"}}
    for path in REFS.rglob("*.md"):
        if "vendored" in path.parts:
            continue
        for line in _read(path).splitlines():
            if not pattern.search(line):
                continue
            if any(ok in line for ok in allowed.get(path.name, ())):
                continue
            raise AssertionError(f"{path.relative_to(REFS)} still states a 15-minute limit: {line.strip()}")


def test_agentcore_card_states_v2_compute_and_x86():
    text = _read(DECISION / "agentcore.md")
    assert "8 vCPU / 32 GB" in text
    assert "x86_64 or ARM64" in text
    assert "platformVersion: V2" in text
    assert "microVMs compute cap: 2 vCPU / 8 GB" not in text


def test_compute_tier_question_uses_v2_cutoff():
    text = _read(REFS / "phases" / "clarify" / "clarify-technical.md")
    assert "light (≤6 vCPU/10 GB)" in text
    assert "medium (up to 8 vCPU/32 GB)" in text
    assert "heavy non-GPU (>8 vCPU or >32 GB)" in text
    assert "up to 30 minutes / more than 30" in text


def test_claude_managed_agents_described_as_running_in_aws():
    text = _read(DECISION / "managed-alternatives.md")
    section = text.split("## Claude Managed Agents", 1)[1].split("\n## ", 1)[0]
    assert "Amazon Bedrock" in section
    assert "preview" in section.lower()
    assert "IAM" in section and "CloudTrail" in section
    assert "not in AWS compliance boundary" not in section
    assert "AgentCore wins" in section
    assert "Multi-provider or undecided → AgentCore" in text


def test_bedrock_gateway_is_awareness_only_and_never_priced():
    text = _read(REFS / "output-templates" / "recommendation-doc.md")
    line = next(l for l in text.splitlines() if "Bedrock Gateway" in l)
    assert "gated preview" in line
    assert "Never recommend" in line
    assert "never put a saving or price" in line
    estimate = _read(REFS / "phases" / "estimate" / "estimate.md")
    assert "Bedrock Gateway" not in estimate
