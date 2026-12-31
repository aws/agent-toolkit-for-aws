"""Text contract: Azure Durable Functions map to AWS Lambda durable functions.

Azure Durable Functions and Lambda durable functions share one model (orchestration as code,
checkpoint and replay). The Azure compute rubric used to say Durable Functions had "no Lambda
equivalent" and sent them to Step Functions, a state-machine rewrite. This pins the mapping
through Design, Estimate, and Generate, and the architect references that state it.
"""
from __future__ import annotations

import json
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN / "skills"
AZURE = SKILLS / "azure-to-aws" / "references"
ARCHITECT = SKILLS / "architect-for-startups" / "references"
LABEL = "AWS Lambda durable functions"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _flat(path: Path) -> str:
    return " ".join(_read(path).split())


def test_compute_rubric_routes_durable_functions_to_lambda_durable() -> None:
    text = _read(AZURE / "design-refs" / "compute.md")
    assert "no Lambda equivalent" not in text
    assert "maps to Step Functions plus Lambda" not in text
    lines = text.splitlines()
    durable = [i for i, ln in enumerate(lines) if "any of them uses **Durable Functions**" in ln]
    plain = [i for i, ln in enumerate(lines) if ln.startswith("| `Microsoft.Web/serverfarms` whose hosted sites are all functions on a **consumption** plan")]
    assert len(durable) == 1 and f"**{LABEL}**" in lines[durable[0]], durable
    assert len(plain) == 1 and durable[0] < plain[0], "the durable row must be checked before the plain consumption row"
    timeout = next(ln for ln in text.splitlines() if ln.startswith("| Lambda (plain and durable) | the workload runs longer than"))
    assert "applies to each step" in timeout
    assert "**30 minutes**" in timeout and "15 minutes" not in timeout, timeout
    eliminator = next(ln for ln in text.splitlines() if ln.startswith("| Lambda (plain)"))
    assert "eliminates plain Lambda only" in eliminator and LABEL in eliminator


def test_compute_rubric_section_8_detection_and_output() -> None:
    text = _read(AZURE / "design-refs" / "compute.md")
    start = text.index("## 8. Durable Functions")
    section = " ".join(text[start : text.index("\n## ", start + 1)].split())
    for signal in ("orchestrationTrigger", "activityTrigger", "entityTrigger", "host.json", "durable-functions", "azure-functions-durable", "Microsoft.Azure.Functions.Worker.Extensions.DurableTask"):
        assert signal in section, signal
    for key in (f'aws_service: "{LABEL}"', "durable_app_azure_ids", "durable_config", "execution_timeout_seconds", "retention_period_days", "31,622,400"):
        assert key in section, key
    for code in ("durable_entity_no_equivalent", "durable_execution_limit", "durable_activity_over_timeout", "durable_runtime_unsupported"):
        assert code in section, code
        assert f"| `{code}`" in _read(AZURE / "phases" / "design" / "design-infra.md"), code
    for gap in ("durableClient", "A `compute_target` preference (§ 2.3) of `lambda` keeps durable apps", "`unverified`", "Durable entities", "ContinueAsNew", "30,000 durable operations", "longer than 30 minutes", "PowerShell"):
        assert gap in section, gap


def test_candidate_sets_include_lambda_durable() -> None:
    index_row = next(ln for ln in _read(AZURE / "design-refs" / "index.md").splitlines() if "every hosted site has `kind` containing `functionapp`" in ln)
    assert LABEL in index_row
    assert f"{{Lambda, {LABEL}, Fargate}}" in _flat(AZURE / "phases" / "design" / "design-infra.md")
    for path in (AZURE / "design-refs" / "fast-path.md", AZURE / "phases" / "design" / "design-infra.md"):
        flat = _flat(path)
        assert "a durable or long-running function hits" not in flat, path.name
        assert "a durable function routes to Lambda durable functions" in flat, path.name


def test_estimate_prices_durable_from_shared_rows() -> None:
    text = _read(AZURE / "phases" / "estimate" / "estimate-infra.md")
    row = next(ln for ln in text.splitlines() if ln.startswith(f"| **{LABEL}**"))
    pricing = json.loads(_read(SKILLS / "shared" / "pricing" / "aws-infra-pricing.json"))["lambda_durable_functions"]
    for key in ("per_durable_operation", "data_written_per_gb", "retained_data_per_gb_month"):
        assert f"lambda_durable_functions.{key}" in row, key
        assert isinstance(pricing[key], (int, float)), key
    assert "no_quantity" in row
    assert "does read the `lambda_durable_functions` rows" in " ".join(text.split())
    compute = _flat(AZURE / "design-refs" / "compute.md")
    assert "states no rate" not in compute, "compute.md must not contradict the shared rate fields"
    assert "prices this line from its three rate fields" in compute


def test_generate_emits_durable_config_alias_policy_and_pin() -> None:
    text = _read(AZURE / "phases" / "generate" / "generate-artifacts-infra.md")
    manifest_row = next(ln for ln in text.splitlines() if ln.startswith("| Elastic Beanstalk, ECS, Fargate, EKS, EC2, Lambda"))
    assert LABEL in manifest_row and "`compute.tf`" in manifest_row
    start = text.index("## Lambda durable functions")
    section = " ".join(text[start:].split("\n## ", 1)[0].split())
    for runtime in ("nodejs22.x", "nodejs24.x", "python3.13", "python3.14", "java17", "java21", "java25", "dotnet8", "dotnet10"):
        assert f"`{runtime}`" in section, runtime
    docs = _flat(AZURE / "phases" / "generate" / "generate-artifacts-docs.md")
    assert "### Durable Functions apps" in docs and "AWS Durable Execution SDK" in docs and "alias ARN" in docs
    for need in ("durable_config", "execution_timeout", "retention_period", "AWSLambdaBasicDurableExecutionRolePolicy", "aws_lambda_alias", "publish = true", "qualified ARN", "6.25.0", "~> 6.71", "durable_execution_timeout_seconds"):
        assert need in section, need
    pin = next(ln for ln in text.splitlines() if ln.startswith("- `terraform` block:"))
    assert f"any entry is `{LABEL}`" in pin
    scripts = _flat(AZURE / "phases" / "generate" / "generate-artifacts-scripts.md")
    assert f'**Lambda** (also "{LABEL}")' in scripts


def test_architect_references_name_durable_functions() -> None:
    azure = _flat(ARCHITECT / "migration-azure-to-aws.md")
    assert "**Durable Functions** → Step Functions" not in azure
    assert "**Durable Functions** → [Lambda durable functions]" in azure
    sfn = _flat(ARCHITECT / "step-functions.md")
    assert "## Step Functions or Lambda durable functions?" in sfn
    assert "https://docs.aws.amazon.com/lambda/latest/dg/durable-step-functions.html" in sfn
    assert "Do not move working Step Functions workflows" in sfn
    lam = next(ln for ln in _read(ARCHITECT / "lambda.md").splitlines() if "exceeding the 30-min execution timeout" in ln)
    assert "Lambda durable functions" in lam
    challenger = [ln for ln in _read(ARCHITECT / "challenger.md").splitlines() if ln.startswith("| Step Functions")]
    assert any("Lambda durable functions" in ln for ln in challenger), challenger
    for path in sorted(ARCHITECT.glob("*.md")):
        flat = _flat(path)
        for stale in ("Lambda constraints (15 min", "stateless, <15 min", "15-min execution timeout", "15-minute Lambda"):
            assert stale not in flat, f"{path.name}: stale Lambda timeout {stale!r}"
