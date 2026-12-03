"""Contract: a design's target Region is checked for service availability and the evidence is recorded.

gcp-to-aws and azure-to-aws told Design to call `aws___get_regional_availability` and treated a
missing tool as "informational, not blocking"; heroku-to-aws only listed the tool and render-to-aws
did not mention it. Nothing recorded what was checked. The lookup also answers at three
granularities that disagree (see the catalog's `_why_two_granularities`), so a bare "available"
is false assurance. `region-availability.json` records the raw signals per service and the rules
in `tools/region_availability.py` derive a status that never says `available` without a product
signal. These tests recompute every fixture from its own signals, pin the catalog to the names
that appear in the repo's designs, and pin the wiring in all four skills.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import re
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"
FIXTURES = PLUGIN_ROOT / "fixtures" / "region-availability"
CATALOG = SKILLS / "shared" / "region" / "region-availability-catalog.json"
PROCEDURE = SKILLS / "shared" / "region" / "region-availability.md"
SCHEMA = PLUGIN_ROOT / "scripts" / "contracts" / "region-availability.schema.json"


def _module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


ra = _module("region_availability", PLUGIN_ROOT / "tools" / "region_availability.py")
va = _module("validate_artifacts_for_region", PLUGIN_ROOT / "scripts" / "validate-artifacts.py")
CASES = sorted(p.name for p in FIXTURES.iterdir() if p.is_dir())


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / name / "region-availability.json").read_text(encoding="utf-8"))


def _contract_errors(artifact: dict) -> list[str]:
    import tempfile

    manifest = va.load_manifest(va.DEFAULT_MANIFEST)
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "region-availability.json").write_text(json.dumps(artifact), encoding="utf-8")
        findings: list = []
        va.validate_run_dir(Path(tmp), None, manifest, findings)
    return [f"{f.code} {f.path}" for f in findings if f.severity == "error"]


def _svc(artifact: dict, name: str) -> dict:
    return next(s for s in artifact["services"] if s["aws_service"] == name)


# --------------------------------------------------------------------------- fixtures


def test_the_four_cases_cover_ok_unverified_blocked_and_no_lookup() -> None:
    assert CASES == ["mcp-unavailable", "new-zealand-blocked", "singapore-fargate-unverified", "singapore-ok"]
    assert {c: _fixture(c)["region_verdict"] for c in CASES} == {
        "singapore-ok": "ok",
        "singapore-fargate-unverified": "unverified",
        "new-zealand-blocked": "blocked",
        "mcp-unavailable": "unverified",
    }


@pytest.mark.parametrize("case", CASES)
def test_every_fixture_passes_the_contract_and_recomputes_from_its_own_signals(case: str) -> None:
    artifact = _fixture(case)
    assert _contract_errors(artifact) == []
    assert ra.recompute(artifact) == []


def test_a_fargate_design_in_singapore_is_not_ok() -> None:
    """The case that motivates the whole rule: Fargate returns Not Found at product level."""
    fargate = _svc(_fixture("singapore-fargate-unverified"), "Fargate")
    assert (fargate["status"], fargate["reason"]) == ("unverified", "no_answer" if not fargate["weak_available"] else "only_weak_signals")
    assert fargate["product_available"] == 0 and fargate["weak_available"] >= 1
    assert any(s["granularity"] == "product" and s["raw_status"] == "Not Found" for s in fargate["signals"])
    assert _fixture("singapore-fargate-unverified")["region_verdict"] == "unverified"


def test_a_cfn_signal_alone_never_makes_a_service_available() -> None:
    vpc = _svc(_fixture("singapore-fargate-unverified"), "VPC")
    assert vpc["status"] == "unverified" and vpc["reason"] == "only_weak_signals"
    assert {s["granularity"] for s in vpc["signals"]} == {"cfn"}


def test_a_planned_product_blocks_even_when_the_cfn_type_exists() -> None:
    fsx = _svc(_fixture("new-zealand-blocked"), "FSx for Windows File Server")
    assert fsx["status"] == "blocked" and fsx["reason"] == "product_negative"
    assert any(s["granularity"] == "cfn" and s["raw_status"] == "isAvailableIn" for s in fsx["signals"])
    assert _fixture("new-zealand-blocked")["blocked_services"] == ["FSx for Windows File Server"]


def test_disagreeing_product_names_are_unverified_not_blocked_and_not_available() -> None:
    doc = _svc(_fixture("new-zealand-blocked"), "DocumentDB")
    assert (doc["status"], doc["reason"]) == ("unverified", "conflicting_signals")
    assert doc["product_available"] >= 1 and doc["product_negative"] >= 1


def test_no_lookup_never_yields_ok() -> None:
    artifact = _fixture("mcp-unavailable")
    assert artifact["source"] == "unavailable" and artifact["region_verdict"] == "unverified"
    looked_up = [s for s in artifact["services"] if s["status"] != "not_applicable"]
    assert looked_up and all((s["status"], s["reason"]) == ("unverified", "mcp_unavailable") for s in looked_up)


def test_a_service_with_no_catalog_row_is_unverified_and_never_guessed() -> None:
    textract = _svc(_fixture("new-zealand-blocked"), "Amazon Textract")
    assert (textract["status"], textract["reason"]) == ("unverified", "no_catalog_row") and textract["signals"] == []


# --------------------------------------------------------------------------- the two enforcement layers


def test_the_recompute_catches_a_count_and_status_edited_together() -> None:
    """The schema checks counts against status; only the recompute checks counts against signals."""
    base = _fixture("singapore-fargate-unverified")
    forged = copy.deepcopy(base)
    fargate = _svc(forged, "Fargate")
    fargate.update(status="available", reason="product_available", product_available=1)
    forged["region_verdict"] = "unverified"
    # Counts and status now agree with each other, so the schema layer cannot object ...
    assert not any("services[0]" in e for e in _contract_errors(forged))
    # ... but the signals still say Not Found, so the recompute does.
    problems = ra.recompute(forged)
    assert any("Fargate" in p and "counts" in p for p in problems), problems
    assert any("Fargate" in p and "derived" in p for p in problems), problems


@pytest.mark.parametrize(
    "mutation, expected",
    [
        (lambda a: _svc(a, "Elastic Beanstalk").update(status="unverified", reason="no_answer"), "derived"),
        (lambda a: a.update(region_verdict="unverified", unverified_services=["Elastic Beanstalk"]), "verdict"),
        (lambda a: _svc(a, "RDS PostgreSQL")["signals"][0].update(name="Amazon Aurora"), "not a catalog name"),
        (lambda a: _svc(a, "Route 53").update(signals=[{"granularity": "cfn", "name": "AWS::S3::Bucket", "raw_status": "isAvailableIn"}]), "no catalog row"),
    ],
)
def test_the_recompute_rejects_each_kind_of_edit(mutation, expected: str) -> None:
    artifact = copy.deepcopy(_fixture("singapore-ok"))
    mutation(artifact)
    assert any(expected in p for p in ra.recompute(artifact)), ra.recompute(artifact)


def test_the_schema_rejects_the_false_assurance_cases() -> None:
    fg = _fixture("singapore-fargate-unverified")
    nz = _fixture("new-zealand-blocked")
    cases = {
        "available on a Not Found product signal": (fg, lambda a: _svc(a, "Fargate").update(status="available", reason="product_available")),
        "available on cfn signals alone": (fg, lambda a: _svc(a, "VPC").update(status="available", reason="product_available")),
        "blocked service hidden by verdict ok": (nz, lambda a: a.update(region_verdict="ok")),
        "blocked service hidden by verdict unverified": (nz, lambda a: a.update(region_verdict="unverified")),
        "ok verdict with an unverified service": (fg, lambda a: a.update(region_verdict="ok", unverified_services=[])),
        "conflicting signals reported as blocked": (nz, lambda a: _svc(a, "DocumentDB").update(status="blocked", reason="product_negative")),
        "conflicting signals reported as available": (nz, lambda a: _svc(a, "DocumentDB").update(status="available", reason="product_available")),
    }
    for name, (base, mutate) in cases.items():
        artifact = copy.deepcopy(base)
        mutate(artifact)
        assert _contract_errors(artifact), name


def test_the_contract_is_registered_and_uses_only_keywords_the_validator_enforces() -> None:
    manifest = json.loads((PLUGIN_ROOT / "scripts" / "artifact-contracts.json").read_text(encoding="utf-8"))
    assert manifest["shared"]["region-availability.json"]["json_schema"] == "scripts/contracts/region-availability.schema.json"
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    assert va.unsupported_keywords(schema) == []


# --------------------------------------------------------------------------- the catalog


def test_aliases_resolve_to_exactly_one_place() -> None:
    cat = ra.load_catalog()
    seen: dict[str, str] = {}
    for key, row in cat["services"].items():
        for alias in row["aliases"]:
            assert alias not in seen, (alias, key, seen.get(alias))
            seen[alias] = key
    for group in ("regionless", "excluded"):
        for alias in cat[group]["aliases"]:
            assert alias not in seen, (alias, group, seen.get(alias))
            seen[alias] = group


def test_every_catalog_row_has_a_name_to_look_up_and_names_are_unique_per_granularity() -> None:
    cat = ra.load_catalog()
    for key, row in cat["services"].items():
        assert row["product"] or row["cfn"], key
        assert len(set(row["product"])) == len(row["product"]) and len(set(row["cfn"])) == len(row["cfn"]), key
        assert all(n.startswith("AWS::") for n in row["cfn"]), key


def test_only_one_regionless_entry_is_a_judgment_and_it_is_named() -> None:
    cat = ra.load_catalog()
    assert "Systems Manager Session Manager" in cat["regionless"]["aliases"]
    assert "the one entry here that is a judgment" in cat["regionless"]["note"]


def test_every_aws_service_spelling_in_the_repo_resolves_or_is_reported_as_unknown() -> None:
    """The gate is only as complete as the spellings it knows. Every `aws_service` value a
    design fixture or a phase doc uses must resolve to a row, a regionless entry, an excluded
    entry, or fail this test, so a new spelling is a visible catalog gap and not a silent skip."""
    cat = ra.load_catalog()
    found: set[str] = set()
    for path in (PLUGIN_ROOT / "fixtures").glob("**/aws-design*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))

        def walk(node) -> None:
            if isinstance(node, dict):
                svc = node.get("aws_service")
                if isinstance(svc, str):
                    found.add(svc)
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)

        walk(data)
    pattern = re.compile(r"aws_service`? ?(?:==|=) ?[`\"']([A-Z][A-Za-z0-9 .+/()-]{2,40})[`\"']")
    for md in SKILLS.glob("*/references/phases/**/*.md"):
        if "/vendored/" in str(md):
            continue
        found.update(m.group(1) for m in pattern.finditer(md.read_text(encoding="utf-8")))
    assert len(found) >= 25, f"expected the repo to use many aws_service spellings, found {len(found)}"
    unresolved = sorted(s for s in found if ra.resolve(s, cat)[0] == "unknown")
    assert unresolved == [], f"aws_service spellings with no catalog entry (add an alias, regionless or excluded entry): {unresolved}"


def test_the_catalog_says_when_and_where_its_names_were_verified() -> None:
    cat = ra.load_catalog()
    assert "2026-12-03" in cat["_verified"] and "ap-southeast-6" in cat["_verified"]
    for key in ("_status_vocabulary", "_why_two_granularities", "_conflicts"):
        assert cat[key].strip(), key
    assert "AWS Fargate" in cat["_status_vocabulary"] and "Not Found" in cat["_status_vocabulary"]


# --------------------------------------------------------------------------- wiring in the four skills

SKILL_NAMES = ("gcp-to-aws", "azure-to-aws", "heroku-to-aws", "render-to-aws")
DSL_SKILLS = ("heroku-to-aws", "azure-to-aws", "render-to-aws")


def _text(rel: str) -> str:
    return (SKILLS / rel).read_text(encoding="utf-8")


def _frontmatter(rel: str) -> str:
    return _text(rel).split("---\n")[1]


def test_the_procedure_and_catalog_are_vendored_byte_identically_into_all_four_skills() -> None:
    for skill in SKILL_NAMES:
        base = SKILLS / skill / "references" / "vendored" / "region"
        assert (base / "region-availability.md").read_bytes() == PROCEDURE.read_bytes(), skill
        assert (base / "region-availability-catalog.json").read_bytes() == CATALOG.read_bytes(), skill
        readme = (SKILLS / skill / "references" / "vendored" / "README.md").read_text(encoding="utf-8")
        assert "`region/region-availability.md`" in readme and "`region/region-availability-catalog.json`" in readme, skill


def test_every_skills_design_phase_runs_the_procedure() -> None:
    steps = {
        "gcp-to-aws": "references/phases/design/design-infra.md",
        "azure-to-aws": "references/phases/design/design-assemble.md",
        "heroku-to-aws": "references/phases/design/design-assemble.md",
        "render-to-aws": "references/phases/design/design-assemble.md",
    }
    for skill, rel in steps.items():
        text = _text(f"{skill}/{rel}")
        assert "references/vendored/region/region-availability.md" in text, skill
        assert "region-availability.json" in text, skill


def test_the_old_non_blocking_wording_is_gone_where_it_contradicted_the_gate() -> None:
    gcp = _text("gcp-to-aws/references/phases/design/design-infra.md")
    assert "If unavailable: add warning, suggest fallback region" not in gcp
    assert "validation is informational, not blocking" not in gcp or "regional-availability check still runs" in gcp
    azure = _text("azure-to-aws/references/phases/design/design-assemble.md")
    assert "This is non-blocking: a\n   failed check becomes a warning, not a gate failure." not in azure
    assert "Generate stops on it" in azure


def test_dsl_design_phases_declare_and_assert_the_artifact() -> None:
    for skill in DSL_SKILLS:
        front = _frontmatter(f"{skill}/references/phases/design/design.md")
        assert "region-availability.json" in front.split("_advances_to")[0], skill
        assert "derived from its raw signals" in front, skill
        assembler = _frontmatter(f"{skill}/references/phases/design/design-assemble.md")
        assert "region-availability.json" in assembler, skill


def test_generate_stops_on_a_blocked_verdict_in_every_skill_and_not_on_unverified() -> None:
    for skill in DSL_SKILLS:
        front = _frontmatter(f"{skill}/references/phases/generate/generate.md")
        pre = front.split("_preconditions:")[1].split("_postconditions:")[0]
        assert "A blocked verdict stops Generate" in pre, skill
        assert "region_verdict ok or unverified" in pre, skill
        assert "An absent file means Design ran before the check existed" in pre, skill
    gcp = _text("gcp-to-aws/references/phases/generate/generate.md")
    assert "`region_verdict` is `blocked`" in gcp and "does not stop Generate" in gcp


def test_the_procedure_states_every_rule_the_derivation_code_implements() -> None:
    text = PROCEDURE.read_text(encoding="utf-8")
    for phrase in (
        "means the name was accepted and this level has no row for it",
        "AWS Fargate returns",
        "`conflicting_signals`",
        "`only_weak_signals`",
        "`mcp_unavailable`",
        "`no_catalog_row`",
        "Never guess a name",
        "at most 8 names",
        "Generate does not run while the verdict is `blocked`",
        "Do not pick a different Region for the user",
    ):
        assert phrase in text, phrase
    # the status table in the procedure has the same five derivation rows the code has
    rows = re.findall(r"^\| .*`(available|blocked|unverified)` \| `(\w+)` \|$", text, re.M)
    assert {(s, r) for s, r in rows} == {
        ("unverified", "conflicting_signals"), ("available", "product_available"), ("blocked", "product_negative"),
        ("unverified", "only_weak_signals"), ("unverified", "no_answer"),
    }
    sample = {
        "conflicting_signals": [("product", "isAvailableIn"), ("product", "isBeingPlannedIn")],
        "product_available": [("product", "isAvailableIn"), ("cfn", "isAvailableIn")],
        "product_negative": [("product", "isPlannedIn"), ("cfn", "isAvailableIn")],
        "only_weak_signals": [("product", "Not Found"), ("cfn", "isAvailableIn")],
        "no_answer": [("product", "Not Found")],
    }
    for reason, pairs in sample.items():
        signals = [{"granularity": g, "name": "x", "raw_status": raw} for g, raw in pairs]
        assert ra.derive_service(signals)[1] == reason, reason


def test_a_design_with_no_services_is_not_asked_for_an_artifact_the_contract_cannot_hold() -> None:
    schema = json.loads(SCHEMA.read_text())
    assert schema["properties"]["services"]["minItems"] == 1
    assert "no services" in PROCEDURE.read_text()
    for skill in DSL_SKILLS:
        front = _frontmatter(f"{skill}/references/phases/design/design.md")
        assert "services[] is non-empty" in front.split("_advances_to")[0], skill
        assert "services[] is non-empty: region-availability.json exists" in front, skill
