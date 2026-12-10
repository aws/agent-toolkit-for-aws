"""Synthetic Estimate evidence tests; these are not real prices or IDE runs."""
import copy
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parent.parent
WRITER = PLUGIN / "scripts/emit-plan-json.py"
RUN_ID = "00000000-0000-4000-8000-000000000001"


def writer():
    spec = importlib.util.spec_from_file_location("cost_export_writer", WRITER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def save(run, name, data):
    path = run / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")


def read(run, name):
    return json.loads((run / name).read_text())


def seed(run):
    """Price two explicitly bound synthetic resources with a duplicated label."""
    run.mkdir(parents=True, exist_ok=True)
    save(run, ".phase-status.json", {"run_id": RUN_ID, "owning_skill": "GCP_TO_AWS"})
    save(run, "preferences.json", {"design_constraints": {"target_region": {"value": "us-east-1"}}})
    save(run, "aws-design.json", {"services": [
        {"source_resource_id": "run:web", "aws_config": {"cpu": 0.25, "memory": 0.5, "region": "us-east-1"}},
        {"source_resource_id": "run:worker", "aws_config": {"cpu": 0.5, "memory": 1, "region": "us-east-1"}},
    ]})
    module = writer()
    snapshot = module.capture_inputs(run, "estimation-infra.json")
    costs = {"projected_costs": {"aws_monthly_balanced": 30.3, "breakdown": {
        "web/service~1": {"service": "ECS Fargate", "monthly": 10.1, "mid": 1},
        "total": 30.3,
        "excluded": {"monthly": 99, "excluded_from_total": True},
        "worker": {"service": "ECS Fargate", "mid": 20.2},
    }}, "accuracy_confidence": "+/-5-10%", "export_inputs": {"snapshot": snapshot, "rows": {}}}
    for index, (pointer, amount, identifier) in enumerate([
        ("/projected_costs/breakdown/web~1service~01/monthly", 10.1, "run:web"),
        ("/projected_costs/breakdown/worker/mid", 20.2, "run:worker"),
    ]):
        costs["export_inputs"]["rows"][pointer] = {
            "monthlyCost": amount,
            "estimateInput": {
                "regionCode": "us-east-1", "upfrontCost": "0.00",
                "pricingBasis": "Synthetic explicitly recorded on-demand price; no prepaid commitment.",
                "configurationSummary": (
                    f"Synthetic {identifier}: {0.25 if index == 0 else 0.5} vCPU, "
                    f"{0.5 if index == 0 else 1} GiB memory, 100 task-hours/month."
                ),
                "source": {"resourceIds": [identifier]},
            },
            "resourceIdPointers": [f"/services/{index}/source_resource_id"],
            "configurationPointers": [f"/services/{index}/aws_config"],
        }
    save(run, "estimation-infra.json", costs)
    return run


def plan(run, version=2):
    return writer().build_plan(run, PLUGIN / ".claude-plugin/plugin.json", version)[0]


def first_entry(data):
    return next(iter(data["export_inputs"]["rows"].values()))


def add_ai(run, amount=0.2):
    save(run, "aws-design-ai.json", {"models": [{"name": "synthetic-model"}]})
    save(run, "ai-workload-profile.json", {"monthly_input_tokens": 1000, "monthly_output_tokens": 200})
    data = {
        "cost_comparison": {"projected_bedrock_monthly": amount},
        "accuracy_confidence": "+/-20-30%",
        "export_inputs": {
            "snapshot": writer().capture_inputs(run, "estimation-ai.json"),
            "rows": {"/cost_comparison/projected_bedrock_monthly": {
                "monthlyCost": amount,
                "estimateInput": {"regionCode": "us-east-1", "upfrontCost": "0",
                                  "pricingBasis": "Synthetic explicit on-demand inference with no prepaid charge.",
                                  "configurationSummary": "Synthetic complete aggregate: synthetic-model, 1000 input and 200 output tokens."},
            }},
        },
    }
    save(run, "estimation-ai.json", data)


def test_default_v1_ignores_retention_and_v2_copies_selected_rows(tmp_path):
    run = seed(tmp_path / "run")
    legacy = plan(run, 1)
    upgraded = plan(run)
    assert legacy["schemaVersion"] == 1
    assert upgraded["schemaVersion"] == 2
    assert upgraded["cost"]["awsMonthlyBasis"] == "BALANCED"
    assert upgraded["cost"]["awsMonthly"] == 30.3
    rows = upgraded["cost"]["awsServiceItems"]
    assert [row["monthlyCost"] for row in rows] == [10.1, 20.2]
    # Each row gets the entry retained under its own pointer; the pointer, the resource
    # ids and the pricing basis are checked locally and are not exported.
    assert ["run:web" in rows[0]["estimateInput"]["configurationSummary"],
            "run:worker" in rows[1]["estimateInput"]["configurationSummary"]] == [True, True]
    assert rows[0]["estimateInput"] == {
        "regionCode": "us-east-1", "upfrontCost": "0",
        "configurationSummary": "Synthetic run:web: 0.25 vCPU, 0.5 GiB memory, 100 task-hours/month."}
    assert all(set(row["estimateInput"]) == {"regionCode", "upfrontCost", "configurationSummary"} for row in rows)
    for row in rows:
        del row["estimateInput"]
    upgraded["schemaVersion"] = 1
    assert upgraded == legacy
    estimate = read(run, "estimation-infra.json")
    del estimate["export_inputs"]
    save(run, "estimation-infra.json", estimate)
    assert plan(run, 1) == legacy


@pytest.mark.parametrize("change", ["design", "preferences", "usage_added", "run", "skill"])
def test_changed_pricing_input_or_run_omits_stale_context(tmp_path, change):
    run = seed(tmp_path / "run")
    if change == "design":
        data = read(run, "aws-design.json")
        data["services"][0]["aws_config"]["cpu"] = 8
        save(run, "aws-design.json", data)
    elif change == "preferences":
        save(run, "preferences.json", {"design_constraints": {"target_region": {"value": "eu-west-1"}}})
    elif change == "usage_added":
        save(run, "billing-profile.json", {"services": [{"monthly_cost": 100}]})
    else:
        status = read(run, ".phase-status.json")
        status["run_id" if change == "run" else "owning_skill"] = (
            "00000000-0000-4000-8000-000000000002" if change == "run" else "HEROKU_TO_AWS")
        save(run, ".phase-status.json", status)
    result = plan(run)
    assert result["schemaVersion"] == 2
    assert all("estimateInput" not in row for row in result["cost"]["awsServiceItems"])


@pytest.mark.parametrize("change", ["amount", "id", "cross_resource_config", "source", "source_shape", "pricing_basis",
                                    "null", "unknown_field"])
def test_invalid_retained_row_does_not_reject_other_rows(tmp_path, change):
    run = seed(tmp_path / "run")
    data = read(run, "estimation-infra.json")
    entry = first_entry(data)
    if change == "amount":
        entry["monthlyCost"] = 99
    elif change == "id":
        entry["resourceIdPointers"] = ["/services/1/source_resource_id"]
    elif change == "cross_resource_config":
        entry["configurationPointers"] = ["/services/1/aws_config"]
    elif change == "source":
        entry["estimateInput"]["source"]["estimateFile"] = "estimation-ai.json"
    elif change == "source_shape":
        entry["estimateInput"]["source"]["resourceIds"] = []
    elif change == "pricing_basis":
        entry["estimateInput"]["pricingBasis"] = " "
    elif change == "null":
        entry["estimateInput"]["upfrontCost"] = None
    else:
        entry["estimateInput"]["newField"] = "unrecognized"
    save(run, "estimation-infra.json", data)
    rows = plan(run)["cost"]["awsServiceItems"]
    assert "estimateInput" not in rows[0]
    assert "run:worker" in rows[1]["estimateInput"]["configurationSummary"]


def test_missing_upfront_is_not_zero_and_text_normalizes(tmp_path):
    run = seed(tmp_path / "run")
    data = read(run, "estimation-infra.json")
    context = first_entry(data)["estimateInput"]
    del context["upfrontCost"]
    context["description"] = "First\r\nSecond\rThird"
    save(run, "estimation-infra.json", data)
    context = plan(run)["cost"]["awsServiceItems"][0]["estimateInput"]
    assert "upfrontCost" not in context
    assert context["description"] == "First\nSecond\nThird"


def test_exported_inputs_leave_out_the_pricing_basis_and_the_source(tmp_path):
    run = seed(tmp_path / "run")
    data = read(run, "estimation-infra.json")
    first_entry(data)["estimateInput"]["description"] = "Synthetic rationale."
    save(run, "estimation-infra.json", data)
    assert all(key in entry["estimateInput"] for entry in data["export_inputs"]["rows"].values()
               for key in ("pricingBasis", "source"))
    rows = plan(run)["cost"]["awsServiceItems"]
    assert [sorted(row["estimateInput"]) for row in rows] == [
        ["configurationSummary", "description", "regionCode", "upfrontCost"],
        ["configurationSummary", "regionCode", "upfrontCost"]]
    assert rows[0]["estimateInput"]["description"] == "Synthetic rationale."
    text = json.dumps(plan(run))
    assert all(word not in text for word in ("pricingBasis", "costPointer", "estimateFile", "resourceIds", "scenarioId"))


@pytest.mark.parametrize("field", ["regionCode", "pricingBasis", "configurationSummary"])
def test_nonblank_checks_match_javascript_trim(field):
    module = writer()
    assert not module._valid_context({field: "\ufeff"})
    assert module._valid_context({field: "\u0085"})


def test_zero_cost_and_infra_precedence_are_preserved(tmp_path):
    run = seed(tmp_path / "run")
    data = read(run, "estimation-infra.json")
    data["projected_costs"]["aws_monthly_balanced"] = 20.2
    data["projected_costs"]["breakdown"]["web/service~1"]["monthly"] = 0
    first_entry(data)["monthlyCost"] = 0
    save(run, "estimation-infra.json", data)
    save(run, "estimation-billing.json", {"cost_comparison": {"aws_monthly_mid": 999}})
    rows = plan(run)["cost"]["awsServiceItems"]
    assert [row["monthlyCost"] for row in rows] == [0, 20.2]
    assert rows[0]["estimateInput"]["upfrontCost"] == "0"
    assert plan(run)["cost"]["awsMonthlyBasis"] == "BALANCED"


@pytest.mark.parametrize("value", ["-1", "1e2", "0\n", "00", "100000000.0001", "1" * 129])
def test_malformed_upfront_never_reaches_wire(tmp_path, value):
    run = seed(tmp_path / "run")
    data = read(run, "estimation-infra.json")
    first_entry(data)["estimateInput"]["upfrontCost"] = value
    save(run, "estimation-infra.json", data)
    assert "estimateInput" not in plan(run)["cost"]["awsServiceItems"][0]


def test_selected_scenario_requires_matching_snapshots(tmp_path):
    run = seed(tmp_path / "run")
    preferences = read(run, "preferences.json")
    preferences["workshop"] = {"active": True, "active_scenario_id": "scenario-002", "last_sheet_at": "synthetic"}
    save(run, "preferences.json", preferences)
    save(run, "scenarios/index.json", {"active_scenario_id": "scenario-002"})
    for name in ("preferences.json", "aws-design.json", "estimation-infra.json"):
        shutil.copyfile(run / name, run / "scenarios" / f"scenario-002.{name}")
    rows = plan(run)["cost"]["awsServiceItems"]
    assert all("estimateInput" in row for row in rows)
    saved = read(run, "scenarios/scenario-002.aws-design.json")
    saved["services"][0]["aws_config"]["cpu"] = 4
    save(run, "scenarios/scenario-002.aws-design.json", saved)
    assert all("estimateInput" not in row for row in plan(run)["cost"]["awsServiceItems"])


def test_workshop_cpu_choice_is_not_ignored_as_bookkeeping(tmp_path):
    run = seed(tmp_path / "run")
    preferences = read(run, "preferences.json")
    preferences["workshop"] = {"cpu_architecture": "arm64"}
    save(run, "preferences.json", preferences)
    assert all("estimateInput" not in row for row in plan(run)["cost"]["awsServiceItems"])


def test_mixed_workshop_needs_ai_snapshots_too(tmp_path):
    run = seed(tmp_path / "run")
    add_ai(run)
    preferences = read(run, "preferences.json")
    preferences["workshop"] = {"active": True, "active_scenario_id": "scenario-002"}
    save(run, "preferences.json", preferences)
    save(run, "scenarios/index.json", {"active_scenario_id": "scenario-002"})
    for name in ("preferences.json", "aws-design.json", "estimation-infra.json"):
        shutil.copyfile(run / name, run / "scenarios" / f"scenario-002.{name}")
    rows = plan(run)["cost"]["awsServiceItems"]
    assert all("estimateInput" in row for row in rows[:2])
    assert "estimateInput" not in rows[2]
    for name in ("aws-design-ai.json", "estimation-ai.json"):
        shutil.copyfile(run / name, run / "scenarios" / f"scenario-002.{name}")
    assert "estimateInput" in plan(run)["cost"]["awsServiceItems"][2]


def test_full_decimal_sum_preserves_v1_and_omits_stale_ai_context(tmp_path):
    run = seed(tmp_path / "run")
    data = read(run, "estimation-infra.json")
    data["projected_costs"]["aws_monthly_balanced"] = 0.1
    data["projected_costs"]["breakdown"] = {"aggregate": 0.1}
    data.pop("export_inputs")
    save(run, "estimation-infra.json", data)
    add_ai(run)
    assert plan(run, 1)["cost"]["awsMonthly"] == 0.30000000000000004
    result = plan(run)
    assert result["cost"]["awsMonthly"] == 0.3
    assert result["cost"]["awsMonthlyBasis"] == "INFRA_PLUS_AI_SUM"
    assert len(result["cost"]["awsServiceItems"]) == 2
    assert result["cost"]["awsServiceItems"][1]["estimateInput"]["configurationSummary"].startswith(
        "Synthetic complete aggregate")
    save(run, "ai-workload-profile.json", {"monthly_input_tokens": 2000})
    assert "estimateInput" not in plan(run)["cost"]["awsServiceItems"][1]


def test_unrepresentable_full_sum_returns_unchanged_v1(tmp_path):
    run = seed(tmp_path / "run")
    data = read(run, "estimation-infra.json")
    data["projected_costs"]["aws_monthly_balanced"] = 10000000
    save(run, "estimation-infra.json", data)
    add_ai(run, 1e-10)
    assert plan(run) == plan(run, 1)


def test_billing_context_follows_original_index_without_configuration_guess(tmp_path):
    run = seed(tmp_path / "run")
    (run / "estimation-infra.json").unlink()
    save(run, "aws-design-billing.json", {"services": [{"aws_target": "Amazon S3"}]})
    data = {"cost_comparison": {"aws_monthly_mid": 10.1},
            "aws_projection": {"services": [{"aws_target": "Total", "aws_mid": 10.1},
                                           {"aws_target": "Amazon S3", "aws_mid": 10.1}]},
            "export_inputs": {"snapshot": writer().capture_inputs(run, "estimation-billing.json"), "rows": {
                "/aws_projection/services/1/aws_mid": {
                    "monthlyCost": 10.1, "estimateInput": {"description": "Synthetic billing row."}},
            }}}
    save(run, "estimation-billing.json", data)
    result = plan(run)
    assert result["cost"]["awsMonthlyBasis"] == "BILLING_MID"
    assert result["cost"]["awsServiceItems"][0]["estimateInput"] == {"description": "Synthetic billing row."}
    # An entry that retains none of the exported members leaves its row without inputs.
    data["export_inputs"]["rows"]["/aws_projection/services/1/aws_mid"]["estimateInput"] = {
        "pricingBasis": "Synthetic basis only.", "source": {"costPointer": "/aws_projection/services/1/aws_mid"}}
    save(run, "estimation-billing.json", data)
    assert "estimateInput" not in plan(run)["cost"]["awsServiceItems"][0]


def test_cli_capture_does_not_touch_plan_and_export_is_opt_in(tmp_path):
    run = seed(tmp_path / "run")
    old = b'{"existing":true}\n'
    (run / "plan.json").write_bytes(old)
    result = subprocess.run([sys.executable, str(WRITER), "--migration-dir", str(run),
                             "--capture-inputs", "estimation-infra.json"], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout)["runId"] == RUN_ID
    assert (run / "plan.json").read_bytes() == old
    for options, expected_version in (([], 1), (["--schema-version", "2"], 2)):
        subprocess.run([sys.executable, str(WRITER), "--migration-dir", str(run), *options], check=True, capture_output=True)
        assert read(run, "plan.json")["schemaVersion"] == expected_version
        assert (run / "plan.json").stat().st_mode & 0o777 == 0o600


def test_oversized_context_returns_v1_instead_of_unimportable_file(tmp_path):
    run = seed(tmp_path / "run")
    data = read(run, "estimation-infra.json")
    # ASCII escaping makes valid UTF-16-bounded text exceed the file budget.
    context = {"configurationSummary": "\u4e00" * 4096, "description": "\u4e00" * 1024,
               "pricingBasis": "\u4e00" * 1024}
    data["projected_costs"]["breakdown"] = {str(i): 0 for i in range(100)}
    data["projected_costs"]["aws_monthly_balanced"] = 0
    data["export_inputs"]["rows"] = {f"/projected_costs/breakdown/{i}": {
        "monthlyCost": 0, "estimateInput": copy.deepcopy(context),
    } for i in range(100)}
    save(run, "estimation-infra.json", data)
    assert plan(run) == plan(run, 1)


def cli(run, *options):
    result = subprocess.run([sys.executable, str(WRITER), "--migration-dir", str(run), *options],
                            capture_output=True, text=True, check=True)
    return result.stdout.strip()


def test_status_line_reports_written_version_and_rows_with_inputs(tmp_path):
    run = seed(tmp_path / "run")
    assert cli(run).endswith("| schema=1 | inputs=0/2")
    assert cli(run, "--schema-version", "2").endswith("| schema=2 | inputs=2/2")
    # One stale row keeps the export at version 2 but drops that row's inputs.
    estimate = read(run, "estimation-infra.json")
    first_entry(estimate)["monthlyCost"] = 999
    save(run, "estimation-infra.json", estimate)
    assert cli(run, "--schema-version", "2").endswith("| schema=2 | inputs=1/2")


@pytest.mark.parametrize("field", ["regionCode", "upfrontCost", "configurationSummary"])
def test_status_line_counts_only_rows_with_every_input_the_import_needs(tmp_path, field):
    run = seed(tmp_path / "run")
    estimate = read(run, "estimation-infra.json")
    del first_entry(estimate)["estimateInput"][field]
    save(run, "estimation-infra.json", estimate)
    # The row keeps the inputs it has; it is not counted, so the line shows the gap.
    assert field not in plan(run)["cost"]["awsServiceItems"][0]["estimateInput"]
    assert cli(run, "--schema-version", "2").endswith("| schema=2 | inputs=1/2")


def test_status_line_names_a_fallback_to_version_one(tmp_path):
    run = seed(tmp_path / "run")
    estimate = read(run, "estimation-infra.json")
    first_entry(estimate)["estimateInput"]["configurationSummary"] = "x" * 4096
    estimate["projected_costs"]["breakdown"].update(
        {f"filler-{index}": {"service": "S" * 128, "monthly": 0} for index in range(97)})
    for index in range(97):
        estimate["export_inputs"]["rows"][f"/projected_costs/breakdown/filler-{index}/monthly"] = {
            "monthlyCost": 0, "estimateInput": {"configurationSummary": "y" * 4096, "pricingBasis": "z" * 1024,
                                                "description": "d" * 1024}}
    save(run, "estimation-infra.json", estimate)
    status = cli(run, "--schema-version", "2")
    assert read(run, "plan.json")["schemaVersion"] == 1
    assert status.endswith("| schema=1 | inputs=0/99 | fallback=requested-2")


def test_azure_run_retains_inputs_and_tracks_its_inventory(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    save(run, "azure-resource-inventory.json", {"resources": [{"id": "run:web"}, {"id": "run:worker"}]})
    seed(run)
    save(run, ".phase-status.json", {"run_id": RUN_ID, "owning_skill": "AZURE_TO_AWS"})
    estimate = read(run, "estimation-infra.json")
    estimate["export_inputs"]["snapshot"] = writer().capture_inputs(run, "estimation-infra.json")
    save(run, "estimation-infra.json", estimate)
    assert estimate["export_inputs"]["snapshot"]["files"]["azure-resource-inventory.json"] is not None
    exported = plan(run)
    assert exported["sourcePlatform"] == "AZURE"
    assert [("estimateInput" in row) for row in exported["cost"]["awsServiceItems"]] == [True, True]
    # A changed inventory makes the retained inputs stale; the plan itself still exports.
    save(run, "azure-resource-inventory.json", {"resources": [{"id": "run:web"}]})
    stale = plan(run)
    assert stale["schemaVersion"] == 2
    assert all("estimateInput" not in row for row in stale["cost"]["awsServiceItems"])


def add_supporting(run):
    """Add the documented `supporting` group: a bare number and an object child."""
    estimate = read(run, "estimation-infra.json")
    costs = estimate["projected_costs"]
    costs["aws_monthly_balanced"] = 31.25
    costs["breakdown"]["supporting"] = {
        "secrets_manager": 0.45,
        "ecr": {"monthly": 0.5, "components": {"storage": 0.5}},
        "note": "not a price",
    }
    for pointer, amount in [("/projected_costs/breakdown/supporting/secrets_manager", 0.45),
                            ("/projected_costs/breakdown/supporting/ecr/monthly", 0.5)]:
        estimate["export_inputs"]["rows"][pointer] = {
            "monthlyCost": amount,
            "estimateInput": {
                "regionCode": "us-east-1", "upfrontCost": "0",
                "pricingBasis": "Synthetic explicitly recorded on-demand price; no prepaid commitment.",
                "configurationSummary": "Synthetic supporting service with an explicit monthly quantity.",
            },
        }
    save(run, "estimation-infra.json", estimate)


def test_supporting_services_are_rows_so_the_rows_add_up_to_the_total(tmp_path):
    run = seed(tmp_path / "run")
    add_supporting(run)
    for version in (1, 2):
        cost = plan(run, version)["cost"]
        rows = cost["awsServiceItems"]
        assert [(row["serviceName"], row["monthlyCost"]) for row in rows] == [
            ("ECS Fargate", 10.1), ("ECS Fargate", 20.2), ("secrets_manager", 0.45), ("ecr", 0.5)]
        assert round(sum(row["monthlyCost"] for row in rows), 2) == cost["awsMonthly"] == 31.25
    rows = plan(run)["cost"]["awsServiceItems"]
    assert all(row["estimateInput"]["configurationSummary"].startswith("Synthetic supporting") for row in rows[2:])
    assert cli(run, "--schema-version", "2").endswith("| schema=2 | inputs=4/4")


def test_retention_guidance_names_the_supporting_child_pointers():
    # Estimate retains inputs by pointer; a supporting row without one has no CSV.
    text = (PLUGIN / "skills/shared/estimate/cost-export-inputs.md").read_text(encoding="utf-8")
    assert "`/projected_costs/breakdown/supporting/<child>`" in text
    assert "`/projected_costs/breakdown/supporting/<child>/<field>`" in text


def test_supporting_with_its_own_figure_stays_one_row(tmp_path):
    run = seed(tmp_path / "run")
    estimate = read(run, "estimation-infra.json")
    estimate["projected_costs"]["breakdown"]["supporting"] = {"monthly": 0.95, "secrets_manager": 0.45}
    save(run, "estimation-infra.json", estimate)
    rows = plan(run, 1)["cost"]["awsServiceItems"]
    assert [(row["serviceName"], row["monthlyCost"]) for row in rows][2:] == [("supporting", 0.95)]


def test_supporting_with_an_unusable_figure_of_its_own_is_read_per_child(tmp_path):
    run = seed(tmp_path / "run")
    estimate = read(run, "estimation-infra.json")
    estimate["projected_costs"]["aws_monthly_balanced"] = 30.75
    estimate["projected_costs"]["breakdown"]["supporting"] = {"monthly": None, "secrets_manager": 0.45}
    save(run, "estimation-infra.json", estimate)
    rows = plan(run, 1)["cost"]["awsServiceItems"]
    assert [(row["serviceName"], row["monthlyCost"]) for row in rows][2:] == [("secrets_manager", 0.45)]
    assert "rows_sum" not in cli(run, "--schema-version", "2")


@pytest.mark.parametrize("mark", [{"excluded_from_total": True}, {"exclusion_reason": "no_rate"}])
def test_excluded_supporting_group_has_no_rows(tmp_path, mark):
    run = seed(tmp_path / "run")
    estimate = read(run, "estimation-infra.json")
    estimate["projected_costs"]["breakdown"]["supporting"] = {**mark, "secrets_manager": 0.45}
    save(run, "estimation-infra.json", estimate)
    assert len(plan(run, 1)["cost"]["awsServiceItems"]) == 2
    assert "rows_sum" not in cli(run, "--schema-version", "2")


def test_other_nested_groups_are_still_ignored(tmp_path):
    run = seed(tmp_path / "run")
    estimate = read(run, "estimation-infra.json")
    estimate["projected_costs"]["breakdown"]["extras"] = {"secrets_manager": 0.45}
    save(run, "estimation-infra.json", estimate)
    assert len(plan(run, 1)["cost"]["awsServiceItems"]) == 2


def test_status_line_names_rows_that_do_not_add_up_to_the_total(tmp_path):
    run = seed(tmp_path / "run")
    assert "rows_sum" not in cli(run, "--schema-version", "2")
    estimate = read(run, "estimation-infra.json")
    estimate["projected_costs"]["aws_monthly_balanced"] = 30.75
    estimate["projected_costs"]["breakdown"]["extras"] = {"secrets_manager": 0.45}
    save(run, "estimation-infra.json", estimate)
    assert cli(run, "--schema-version", "2").endswith("| inputs=2/2 | rows_sum=30.3!=aws_monthly=30.75")


def heroku_gate(preferences):
    """Confirm execution choices: the defaults are confirmed, so no answer changes."""
    preferences["metadata"]["timestamp"] = "synthetic-after"
    preferences["metadata"]["questions_asked"] += preferences["metadata"]["questions_deferred_to_generate"]
    preferences["metadata"]["questions_deferred_to_generate"] = []
    preferences["sources"].update({"Q4": "user", "Q6c": "user", "Q12d": "user"})
    preferences["design_constraints"]["eb_deploy_method"]["chosen_by"] = "user"


def heroku_gate_other_answers(preferences):
    """The same step, and a late credits answer, with every answer changed."""
    heroku_gate(preferences)
    preferences["global"]["maintenance_window"] = {"day": "sunday", "hour_utc": 4}
    preferences["data"]["migration_method"] = "dms"
    preferences["design_constraints"]["eb_deploy_method"]["value"] = "manual"
    preferences["global"]["startup_program_status"] = "has_credits"
    preferences["sources"]["Q17"] = "user"


def heroku_late_credits_answer(preferences):
    """Decision gate, late answer to the credits question: no reprice."""
    preferences["global"]["startup_program_status"] = "eligible_founders"
    preferences["sources"]["Q17"] = "user"
    preferences["metadata"]["questions_defaulted"].remove("Q17")
    preferences["metadata"]["questions_asked"].append("Q17")
    preferences["metadata"]["timestamp"] = "synthetic-after"


def heroku_gate_trims_defaults_applied(preferences):
    """The same step by a model that also drops the answered questions from the defaults list."""
    heroku_gate(preferences)
    preferences["defaults_applied"] = ["Q1", "Q17"]


def azure_gate(preferences):
    """Step 3b: the deferred database cutover default is confirmed unchanged."""
    preferences["metadata"]["deferred_to_generate"] = []
    preferences["data"]["db_cutover"].update({"deferred_to_generate": False, "source": "user_confirmed_at_generate"})


def azure_gate_other_answer(preferences):
    """Step 3b with a stated database size and the other cutover method."""
    azure_gate(preferences)
    preferences["data"]["db_cutover"].update({"value": "dump_restore", "user_stated_size_gib": 80})


def azure_gate_trims_defaulted_list(preferences):
    """Step 3b on a file whose defaulted list still names the deferred row."""
    azure_gate(preferences)
    preferences["metadata"]["questions_defaulted"] = []


def gcp_gate(preferences):
    preferences["metadata"]["timestamp"] = "synthetic-after"
    preferences["metadata"]["questions_asked"].append("Q7")


HEROKU_SHAPE = {
    "metadata": {"timestamp": "synthetic-before", "questions_asked": ["Q2"], "questions_defaulted": ["Q1", "Q17"],
                 "questions_skipped_extracted": ["Q7"], "questions_deferred_to_generate": ["Q4", "Q6c", "Q12d"]},
    "global": {"target_region": "us-east-1", "maintenance_window": "flexible", "startup_program_status": "unknown"},
    "data": {"migration_method": "pg_dump_restore", "estimated_db_size_gb": 64},
    "design_constraints": {"compute_target": {"default": "elastic_beanstalk", "chosen_by": "system_recommended"},
                           "eb_deploy_method": {"value": "github_actions", "chosen_by": "default"}},
    "sources": {"Q1": "default", "Q2": "user", "Q4": "default", "Q6c": "default", "Q12d": "default", "Q17": "default"},
    "defaults_applied": ["Q1", "Q4", "Q6c", "Q12d", "Q17"],
}
HEROKU_COVERED = [
    ("global", "target_region"), ("data", "estimated_db_size_gb"), ("design_constraints", "compute_target", "default"),
    ("design_constraints", "compute_target", "chosen_by"), ("metadata", "questions_skipped_extracted"),
    ("data", "defaults_applied"),
]
AZURE_SHAPE = {
    "metadata": {"questions_defaulted": ["data.availability"], "deferred_to_generate": ["data.db_cutover"]},
    "global": {"target_region": {"disposition": "DETECTED", "value": "us-east-1", "source": "synthetic"}},
    "data": {"availability": {"disposition": "PROPOSED", "value": "single-az"},
             "db_cutover": {"disposition": "PROPOSED", "value": "dms", "default": "dms", "deferred_to_generate": True,
                            "largest_relational_db_gib": 128, "size_coverage": "complete"}},
}
AZURE_COVERED = [
    ("data", "availability", "value"), ("global", "target_region", "value"), ("global", "target_region", "source"),
    ("data", "availability", "deferred_to_generate"), ("data", "availability", "user_stated_size_gib"),
    ("data", "db_cutover", "largest_relational_db_gib"), ("data", "db_cutover", "default"),
]
GCP_SHAPE = {
    "metadata": {"timestamp": "synthetic-before", "questions_asked": ["Q2"], "questions_defaulted": ["Q7"]},
    "design_constraints": {"target_region": {"value": "us-east-1", "chosen_by": "extracted"},
                           "cutover_strategy": {"value": "flexible", "chosen_by": "default"}},
}
GCP_COVERED = [
    ("design_constraints", "target_region", "value"), ("design_constraints", "cutover_strategy", "value"),
    ("design_constraints", "cutover_strategy", "chosen_by"),
]
GATE_CASES = {
    "heroku-defaults-confirmed": ("HEROKU_TO_AWS", HEROKU_SHAPE, heroku_gate, HEROKU_COVERED),
    "heroku-other-answers": ("HEROKU_TO_AWS", HEROKU_SHAPE, heroku_gate_other_answers, HEROKU_COVERED),
    "heroku-late-credits-answer": ("HEROKU_TO_AWS", HEROKU_SHAPE, heroku_late_credits_answer, HEROKU_COVERED),
    "heroku-defaults-applied-trimmed": ("HEROKU_TO_AWS", HEROKU_SHAPE, heroku_gate_trims_defaults_applied, HEROKU_COVERED),
    "azure-default-confirmed": ("AZURE_TO_AWS", AZURE_SHAPE, azure_gate, AZURE_COVERED),
    "azure-other-answer": ("AZURE_TO_AWS", AZURE_SHAPE, azure_gate_other_answer, AZURE_COVERED),
    "azure-defaulted-list-trimmed": ("AZURE_TO_AWS", AZURE_SHAPE, azure_gate_trims_defaulted_list, AZURE_COVERED),
    "gcp-bookkeeping": ("GCP_TO_AWS", GCP_SHAPE, gcp_gate, GCP_COVERED),
}


@pytest.mark.parametrize("case", list(GATE_CASES))
def test_gate_writes_after_pricing_keep_inputs_and_any_other_change_drops_them(tmp_path, case):
    skill, preferences, gate, covered = GATE_CASES[case]
    run = seed(tmp_path / "run")
    save(run, ".phase-status.json", {"run_id": RUN_ID, "owning_skill": skill})
    save(run, "preferences.json", preferences)
    estimate = read(run, "estimation-infra.json")
    estimate["export_inputs"]["snapshot"] = writer().capture_inputs(run, "estimation-infra.json")
    save(run, "estimation-infra.json", estimate)
    after_gate = copy.deepcopy(preferences)
    gate(after_gate)
    save(run, "preferences.json", after_gate)
    assert cli(run, "--schema-version", "2").endswith("| schema=2 | inputs=2/2")
    # Every other key stays covered: a priced answer, or the same key name at another path.
    for *parents, key in covered:
        changed = copy.deepcopy(after_gate)
        holder = changed
        for parent in parents:
            holder = holder[parent]
        holder[key] = "synthetic-change"
        save(run, "preferences.json", changed)
        assert cli(run, "--schema-version", "2").endswith("| schema=2 | inputs=0/2"), (*parents, key)


def test_snapshot_from_an_earlier_emitter_is_checked_by_its_own_rule(tmp_path):
    run = seed(tmp_path / "run")
    save(run, ".phase-status.json", {"run_id": RUN_ID, "owning_skill": "HEROKU_TO_AWS"})
    save(run, "preferences.json", HEROKU_SHAPE)
    module = writer()
    estimate = read(run, "estimation-infra.json")
    estimate["export_inputs"]["snapshot"] = module.capture_inputs(
        run, "estimation-infra.json", module.WORKSHOP_SCENARIO_STATE)
    save(run, "estimation-infra.json", estimate)
    assert estimate["export_inputs"]["snapshot"] != module.capture_inputs(run, "estimation-infra.json")
    assert cli(run, "--schema-version", "2").endswith("| schema=2 | inputs=2/2")
    # That snapshot covered the whole file, so the gate's writes still make it stale.
    after_gate = copy.deepcopy(HEROKU_SHAPE)
    heroku_gate(after_gate)
    save(run, "preferences.json", after_gate)
    assert cli(run, "--schema-version", "2").endswith("| schema=2 | inputs=0/2")


def test_retention_guidance_names_every_excluded_preference_key():
    text = (PLUGIN / "skills/shared/estimate/cost-export-inputs.md").read_text(encoding="utf-8")
    for path in writer().PREFERENCE_EXCLUSIONS:
        assert f"`{'.'.join(path)}`" in text
