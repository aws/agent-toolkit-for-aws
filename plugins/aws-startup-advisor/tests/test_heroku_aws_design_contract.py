"""Contract: heroku-to-aws aws-design.json is machine-checked by validate-artifacts.py.

design.md's _postconditions asserted the shape in prose only, so a design fragment could emit
an invented key (or drop a required one) and nothing fired until Generate. The schema encodes
those assertions plus the service/deferred/vpc shapes from design-mapping.md and the EKS
cluster block from design-eks.md. Every committed heroku fixture must pass it, and each
documented violation must fail it.
"""
from __future__ import annotations

import copy
import json
import subprocess  # nosec B404 — test-only, fixed argv
import sys
import tempfile
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SCHEMA = PLUGIN_ROOT / "skills" / "heroku-to-aws" / "references" / "shared" / "schema-heroku-aws-design.json"
VALIDATOR = PLUGIN_ROOT / "scripts" / "validate-artifacts.py"
FIXTURES = sorted(PLUGIN_ROOT.glob("fixtures/heroku-*/**/*aws-design.json"))


def _run(run_dir: Path) -> tuple[int, str]:
    proc = subprocess.run([sys.executable, str(VALIDATOR), "--run-dir", str(run_dir), "--skill", "heroku-to-aws"],
                          capture_output=True, text=True)
    return proc.returncode, proc.stdout + proc.stderr


def _validate(design: dict) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "aws-design.json").write_text(json.dumps(design), encoding="utf-8")
        return _run(Path(tmp))


def test_contract_is_wired_for_both_paths() -> None:
    contracts = json.loads((PLUGIN_ROOT / "scripts" / "artifact-contracts.json").read_text(encoding="utf-8"))
    heroku = contracts["skills"]["heroku-to-aws"]
    rel = str(SCHEMA.relative_to(PLUGIN_ROOT))
    assert heroku["aws-design.json"]["json_schema"] == rel
    assert heroku["scenarios/scenario-NNN.aws-design.json"]["json_schema"] == rel


@pytest.mark.parametrize("fixture", FIXTURES, ids=lambda p: str(p.relative_to(PLUGIN_ROOT)))
def test_every_committed_heroku_design_fixture_passes(fixture: Path) -> None:
    assert FIXTURES, "no heroku aws-design fixtures found"
    design = json.loads(fixture.read_text(encoding="utf-8"))
    code, out = _validate(design)
    assert code == 0, out


BASE = json.loads((PLUGIN_ROOT / "fixtures/heroku-generate/after-generate/aws-design.json").read_text(encoding="utf-8"))


def _mut(fn):
    d = copy.deepcopy(BASE)
    fn(d)
    return d


@pytest.mark.parametrize("name,mutate", [
    ("drop vpc_design.mode", lambda d: d["vpc_design"].pop("mode")),
    ("invented services[] key", lambda d: d["services"][0].__setitem__("trusted_ip_ranges", [])),
    ("aws_config without region", lambda d: d["services"][0]["aws_config"].pop("region")),
    ("deferred missing recommendation", lambda d: d["deferred"].append({"addon_name": "x", "addon_plan": "y", "provider": "z", "reason": "r"})),
    ("confidence out of enum", lambda d: d["services"][0].__setitem__("confidence", "guessed")),
    ("new_vpc with one subnet", lambda d: d["vpc_design"].__setitem__("subnets", d["vpc_design"]["subnets"][:1])),
    ("existing_vpc without id", lambda d: d.__setitem__("vpc_design", {"mode": "existing_vpc"})),
    ("warnings as objects", lambda d: d["warnings"].append({"msg": "x"})),
    ("eks_cluster bad node_group_type", lambda d: d.__setitem__("eks_cluster", {"cluster_name": "c", "node_group_type": "fargate"})),
    ("pre-contract stub", lambda d: (d.clear(), d.update({"services": [{"aws_service": "EKS"}]}))),
    ("invented vpc_design key", lambda d: d["vpc_design"].__setitem__("create_new_vpc", True)),
    ("invented eks_cluster key", lambda d: d.__setitem__("eks_cluster", {"cluster_name": "c", "node_group_type": "managed", "extra": 1})),
    ("invented metadata key", lambda d: d["metadata"].__setitem__("total_dynos", 3)),
    ("follower collapsed as a bare string", lambda d: d["metadata"].__setitem__("postgres_followers_collapsed", ["addon:acme:pg-follower"])),
    ("follower collapsed without resource_id", lambda d: d["metadata"].__setitem__("postgres_followers_collapsed", [{"leader_resource_id": "addon:acme:pg"}])),
    ("follower served_by out of enum", lambda d: d["metadata"].__setitem__("postgres_followers_collapsed", [{"resource_id": "addon:acme:pg-follower", "served_by": "dynamodb"}])),
])
def test_documented_violations_fail(name: str, mutate) -> None:
    code, out = _validate(_mut(mutate))
    assert code == 1, (name, out)


def test_unmutated_base_passes() -> None:
    code, out = _validate(copy.deepcopy(BASE))
    assert code == 0, out


def test_eks_cluster_block_from_design_eks_passes() -> None:
    d = copy.deepcopy(BASE)
    d["eks_cluster"] = {"cluster_name": "heroku-migration-cluster", "kubernetes_version": "1.33", "node_group_type": "managed",
                        "node_groups": [{"name": "general", "instance_types": ["m7g.large"], "min_size": 2, "max_size": 6, "desired_size": 2}],
                        "addons": ["vpc-cni", "coredns"]}
    code, out = _validate(d)
    assert code == 0, out


def test_collapsed_follower_object_from_design_mapping_passes() -> None:
    """design-mapping.md 2B-F step 2 records this object; emit-estate-workbook.py reads resource_id from it."""
    d = copy.deepcopy(BASE)
    d["metadata"]["postgres_followers_collapsed"] = [{
        "resource_id": "addon:acme:pg-follower", "leader_resource_id": "addon:acme:pg",
        "plan": "standard-0", "served_by": "rds_read_replica"}]
    code, out = _validate(d)
    assert code == 0, out
