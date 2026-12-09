#!/usr/bin/env python3
"""Write integration-validation.json for a combined infrastructure and AI run, and splice its report section."""
from __future__ import annotations

import argparse
import ast
import hashlib
import html
import importlib.util
import json
import os
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Any

OUT = "integration-validation.json"
REPORT = "migration-report.html"
SECTION_ID = "integration-validation"
# The Bedrock model-access go-live gate, spliced into a combined report so the host report inherits
# the assessment's access gate (PR 5 of #933). access-readiness.json is the Access check's optional
# output; its vocabulary and founder-facing copy are the shared SSOT in bedrock-migration-assessment's
# scripts/access_report.py, which report-ai.py renders too.
ACCESS_SECTION_ID = "exec-access"
ACCESS_READINESS = "access-readiness.json"
# Per host: the infrastructure files its Generate gate requires, and where Clarify stores the target Region.
HOSTS = {
    "gcp-to-aws": {"infra": ("aws-design.json", "estimation-infra.json", "generation-infra.json", "validation-report.json"),
                   "region": ("design_constraints", "target_region")},
    "azure-to-aws": {"infra": ("aws-design.json", "estimation-infra.json", "validation-report.json"), "region": ("global", "target_region")},
    "heroku-to-aws": {"infra": ("aws-design.json", "estimation-infra.json", "validation-report.json"), "region": ("global", "target_region")},
}
# bedrock-migration-assessment beside this script: under skills/ in the plugin, or a sibling skill when this file is copied into a skill.
ENGINE_DIRS = (Path(__file__).resolve().parent.parent / "skills" / "bedrock-migration-assessment",
               Path(__file__).resolve().parent.parent.parent / "bedrock-migration-assessment")
AI_FILES = ("ai-workload-profile.json", "aws-design-ai.json", "estimation-ai.json", "generation-ai.json")
AI_COPIES = ("aws-design-ai.json", "estimation-ai.json", "generation-ai.json")
NOT_HASHED = "preferences.json"
CHECKS = ("networking", "iam_and_secrets", "data_flow", "observability", "deployment_order", "cutover", "rollback", "cost_estimate",
          "validation_dependencies")
# The validation-report statuses every host's Generate gate accepts.
VALIDATION_OK = ("passed", "passed_degraded_offline", "skipped_user_continue")
RUN_ID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
REGION_RE = re.compile(r"^[a-z]{2}(?:-gov)?-[a-z]+-\d$")
SERVICE_RE = re.compile(r"^[a-z0-9-]+$")
ARN_RE = re.compile(r"^arn:([^:]+):([^:]+):([^:]*):([^:]*):(.+)$")
ACCESS_KEY_RE = re.compile(rb"(?<![A-Z0-9])(?:AKIA|ASIA|ABIA|ACCA)[A-Z0-9]{16}(?![A-Z0-9])")
SETUP_REGION_RE = re.compile(r"""^REGION=["']?([^"'\s]+)["']?\s*$""", re.M)
CLOUDTRAIL_RE = re.compile(r'^\s*resource\s+"aws_cloudtrail"\s+"', re.M)
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
# iam_policy.py grants these on Resource "*" because AWS supports no narrower resource for them.
STAR_RESOURCE_ACTIONS = {"bedrock-mantle:CallWithBearerToken"}
REGION_CONDITIONED_ACTIONS = {"bedrock-websearch:InvokeSearch", "bedrock-websearch:InvokeFetch", "bedrock-websearch:ExternalWebAccess"}
FIX = {
    "file_unreadable": "{file} is missing or is not readable JSON or UTF-8 text; run the {owner} step that writes it again",
    "infra_design_malformed": "aws-design.json has no services list; run {host} Design again",
    "infra_validation_not_passed": "validation-report.json does not record a passing status with POLICY_OK; fix the Terraform and run "
                                   "{host} Generate validation again",
    "handoff_incomplete": "ai-handoff.json is not a finished accept through generate; run the AI handoff accept for generate again "
                          "(references/shared/ai-handoff.md Step 4)",
    "copy_not_recorded": "ai-handoff.json does not record {file}; run the AI handoff accept for generate again",
    "copy_path_invalid": "ai-handoff.json records {file}, which is not a path inside the run; run the AI handoff accept for generate again",
    "copy_missing": "{file} is not on disk as a regular file; run the AI handoff accept for generate again to copy it",
    "copy_changed": "{file} changed after accept; run the AI handoff accept for generate again to copy the assessment's version",
    "profile_changed": "{file} is not the profile the assessment ran on; run the AI handoff again from convert",
    "target_region_missing": "preferences.json has no target Region; run {host} Clarify again",
    "region_mismatch": "{file} targets a Region other than the infrastructure target; run the AI handoff again from host-answers so "
                       "the assessment uses the current Region",
    "regional_warning": "aws-design-ai.json records a model the target Region does not serve; run bedrock-migration-assessment Design "
                        "again with a model the Region serves, or change the Region in {host} Clarify",
    "regional_validation_missing": "aws-design-ai.json records no regional_validation; run bedrock-migration-assessment Design again",
    "iam_unscoped": "{file} grants a wildcard action or resource; that file is bedrock-migration-assessment Generate output, so report it as a bug in that skill and do not edit the copy",
    "iam_region_mismatch": "{file} grants a resource outside the target Region; run the AI handoff again from host-answers so the "
                           "assessment uses the current Region",
    "iam_partition_mismatch": "{file} uses a partition that does not match the target Region; run the AI handoff again from host-answers",
    "access_key_literal": "{file} contains an AWS access key ID; rotate that key now" "; that file is bedrock-migration-assessment Generate output, so report it as a bug in that skill and do not edit the copy",
    "ai_source_dropped": "an AI model in the profile has no generated artifact or not-estimated design block, and bedrock-migration-assessment's capability catalog does not list it as unsupported" "; that file is bedrock-migration-assessment Generate output, so report it as a bug in that skill and do not edit the copy",
    "gateway_upstream_dropped": "a gateway upstream in the profile matches no AI source model; run {host} Discover again so the "
                                "profile lists the upstream as a source, then run the AI handoff again from convert",
    "route_path_missing": "a profile workload has no Bedrock route that serves only its own path (direct, or through one gateway)"
                          "; the routes are bedrock-migration-assessment Generate output, so report it as a bug in that skill and do not edit the copy",
    "ai_input_malformed": "{file} has a field of a type the step that writes it never produces; run the {owner} step that writes it again",
    "ai_monitoring_empty": "generation-ai.json has no dashboards or alerting rules; that file is bedrock-migration-assessment Generate output, so report it as a bug in that skill and do not edit the copy",
    "infra_audit_trail_missing": "terraform/baseline.tf has no aws_cloudtrail resource; run {host} Generate again",
    "ai_phase_order": "generation-ai.json migration_plan.phases sequences do not increase; run bedrock-migration-assessment Generate "
                      "again, which rewrites the phases",
    "ai_switch_default": "generation-ai.json rollback_plan.default_value is not source; that file is bedrock-migration-assessment Generate output, so report it as a bug in that skill and do not edit the copy",
    "guide_ai_switch_missing": "MIGRATION_GUIDE.md {section} section does not name {switch}; run {host} Generate documentation again",
    "bedrock_double_counted": "estimation-infra.json has a Bedrock line that estimation-ai.json already prices; run {host} Estimate again",
    "ai_estimate_malformed": "estimation-ai.json has no cost_comparison; run bedrock-migration-assessment Estimate again",
    "ai_harness_missing": "ai-handoff.json does not record ai-migration/test_comparison.py; run the AI handoff accept for generate again",
}


class UsageError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


class Part:
    """One track or check result being built: the files it read and the failures it found."""

    def __init__(self, name: str, references: list[str]) -> None:
        self.name, self.references, self.failures = name, list(dict.fromkeys(references)), []

    def fail(self, reason: str, file: str, detail: str = "", **fmt: str) -> None:
        self.failures.append({"part": self.name, "reason": reason, "file": file, "detail": detail,
                              "fix": FIX[reason].format(file=file, **fmt)})


class Run:
    """The run directory's files, read once each, with the reason any could not be read."""

    def __init__(self, run_dir: Path, host: str) -> None:
        self.dir, self.host, self._cache = run_dir, host, {}

    def json(self, name: str) -> Any:
        if name not in self._cache:
            self._cache[name] = _read_json(self.dir / name)
        return self._cache[name]

    def obj(self, name: str) -> dict | None:
        value = self.json(name)
        return value if isinstance(value, dict) else None

    def text(self, name: str) -> str | None:
        path = self.dir / name
        try:
            return path.read_text(encoding="utf-8") if path.is_file() else None
        except (OSError, UnicodeDecodeError):
            return None


def _d(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _l(value: Any) -> list:
    return value if isinstance(value, list) else []


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return None


def _sha(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


PROFILES = ("ai-workload-profile.json", "ai-workload-profile.neutral.json")


def _owner(host: str, name: str) -> str:
    if name in PROFILES:
        return f"{host} Discover, then AI handoff convert,"
    phase = {"aws-design.json": "Design", "estimation-infra.json": "Estimate"}.get(name, "Generate")
    return f"{host} {phase}" if name in HOSTS[host]["infra"] or name in ("terraform/baseline.tf", "MIGRATION_GUIDE.md") else \
        "bedrock-migration-assessment and AI handoff accept"


def _require(part: Part, run: Run, name: str) -> dict | None:
    data = run.obj(name)
    if data is None:
        part.fail("file_unreadable", name, owner=_owner(run.host, name))
    return data


def mode(run_dir: Path, host: str) -> str:
    if not (run_dir / "ai-workload-profile.json").exists():
        return "infra_only"
    handoff = _read_json(run_dir / "ai-handoff.json")
    if isinstance(handoff, dict) and handoff.get("status") == "deferred":
        return "infra_only"
    if host == "azure-to-aws":
        profile = _read_json(run_dir / "ai-workload-profile.json")
        summary = profile.get("summary") if isinstance(profile, dict) else None
        if isinstance(summary, dict) and summary.get("ai_source") == "other":
            return "traditional_ml"
    if host == "gcp-to-aws" and not (run_dir / "aws-design.json").exists() and (run_dir / "aws-design-billing.json").exists():
        return "billing_only"
    if not (run_dir / "aws-design.json").exists():
        return "ai_only"
    return "combined"


def _validation_passes(report: dict | None) -> bool:
    return isinstance(report, dict) and report.get("status") in VALIDATION_OK and report.get("policy_status") == "POLICY_OK"


def _infrastructure(run: Run) -> Part:
    files = HOSTS[run.host]["infra"]
    part = Part("infrastructure", list(files))
    for name in files:
        _require(part, run, name)
    design = run.obj("aws-design.json")
    if design is not None and not isinstance(design.get("services"), list):
        part.fail("infra_design_malformed", "aws-design.json", host=run.host)
    report = run.obj("validation-report.json")
    if report is not None and not _validation_passes(report):
        part.fail("infra_validation_not_passed", "validation-report.json", f"status={report.get('status')!r} "
                  f"policy_status={report.get('policy_status')!r}", host=run.host)
    return part


def _profile_name(run_dir: Path) -> str:
    return "ai-workload-profile.neutral.json" if (run_dir / "ai-workload-profile.neutral.json").is_file() else "ai-workload-profile.json"


def _real_file_inside(run_dir: Path, path: Path) -> bool:
    try:
        return path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(run_dir.resolve())
    except OSError:
        return False


def _copy_path(run_dir: Path, name: str) -> Path | None:
    rel = PurePosixPath(name)
    if not name or rel.is_absolute() or ".." in rel.parts or "\\" in name:
        return None
    return run_dir.joinpath(*rel.parts)


def _ai(run: Run) -> Part:
    part = Part("ai", [*AI_FILES, _profile_name(run.dir), "ai-handoff.json"])
    handoff = _require(part, run, "ai-handoff.json")
    for name in AI_FILES:
        _require(part, run, name)
    if handoff is None:
        return part
    artifacts = handoff.get("artifacts")
    if (handoff.get("status") != "assessment_completed" or handoff.get("through") != "generate" or "pending_artifacts" in handoff
            or not isinstance(artifacts, dict)):
        part.fail("handoff_incomplete", "ai-handoff.json", f"status={handoff.get('status')!r} through={handoff.get('through')!r}")
        return part
    for name in AI_COPIES:
        if name not in artifacts:
            part.fail("copy_not_recorded", name)
    for name, digest in sorted(artifacts.items()):
        if name == NOT_HASHED:
            continue
        path = _copy_path(run.dir, name) if isinstance(name, str) else None
        if path is None or not isinstance(digest, str):
            part.fail("copy_path_invalid", str(name))
        elif not _real_file_inside(run.dir, path):
            part.fail("copy_missing", name)
        elif _sha(path) != digest:
            part.fail("copy_changed", name)
    profile_name = _profile_name(run.dir)
    profile_path = run.dir / profile_name
    if profile_path.is_file() and f"sha256:{_sha(profile_path)}" != handoff.get("assessment_profile_digest"):
        part.fail("profile_changed", profile_name)
    return part


def _target_region(run: Run) -> str | None:
    section, field = HOSTS[run.host]["region"]
    value = _d(_d(run.obj("preferences.json")).get(section)).get(field)
    value = value.get("value") if isinstance(value, dict) else value
    return value if isinstance(value, str) and REGION_RE.match(value) else None


def _partition(region: str) -> str:
    return "aws-us-gov" if region.startswith("us-gov-") else "aws-cn" if region.startswith("cn-") else "aws"


def _as_list(value: Any) -> list:
    return value if isinstance(value, list) else [value]


def _networking(run: Run, region: str | None) -> Part:
    setup = "ai-migration/setup_bedrock.sh"
    part = Part("networking", ["preferences.json", "aws-design-ai.json", setup])
    if region is None:
        part.fail("target_region_missing", "preferences.json", host=run.host)
    text = run.text(setup)
    if text is None:
        part.fail("file_unreadable", setup, owner=_owner(run.host, setup))
    elif region is not None:
        found = SETUP_REGION_RE.findall(text)
        if found != [region]:
            part.fail("region_mismatch", setup, f"REGION={found} target={region}")
    design = _require(part, run, "aws-design-ai.json")
    if design is not None:
        if _d(design.get("metadata")).get("regional_validation") not in ("checked", "fallback_static"):
            part.fail("regional_validation_missing", "aws-design-ai.json")
        warnings = design.get("regional_warnings")
        if not isinstance(warnings, list) or warnings:
            part.fail("regional_warning", "aws-design-ai.json", json.dumps(warnings)[:200], host=run.host)
    return part


def _statement_errors(statement: Any, region: str) -> list[tuple[str, str]]:
    if not isinstance(statement, dict) or statement.get("Effect") != "Allow" or "NotAction" in statement or "NotResource" in statement:
        return [("iam_unscoped", "statement is not a plain Allow with Action and Resource")]
    actions, resources = _as_list(statement.get("Action")), _as_list(statement.get("Resource"))
    if not actions or not resources or not all(isinstance(a, str) and a for a in actions + resources):
        return [("iam_unscoped", "statement has an empty or non-string Action or Resource")]
    errors = [("iam_unscoped", f"action {a}") for a in actions if a == "*" or a.endswith(":*")]
    region_bound = _d(_d(statement.get("Condition")).get("StringEquals")).get("aws:RequestedRegion") == region
    for resource in resources:
        if resource == "*":
            if not (set(actions) <= STAR_RESOURCE_ACTIONS or (set(actions) <= REGION_CONDITIONED_ACTIONS and region_bound)):
                errors.append(("iam_unscoped", f"Resource * for {sorted(actions)}"))
            continue
        match = ARN_RE.match(resource)
        if match is None:
            errors.append(("iam_unscoped", f"resource {resource}"))
            continue
        partition, service, arn_region, account, name = match.groups()
        if not SERVICE_RE.match(service) or name == "*" or any(c in account for c in "*?"):
            errors.append(("iam_unscoped", f"resource {resource}"))
            continue
        if partition != _partition(region):
            errors.append(("iam_partition_mismatch", resource))
        any_region_model = arn_region == "*" and service == "bedrock" and name.startswith("foundation-model/")
        if arn_region != region and not any_region_model:
            errors.append(("iam_region_mismatch", resource))
    return errors


def _iam_and_secrets(run: Run, region: str | None) -> Part:
    policy_name = "ai-migration/iam-policy.json"
    part = Part("iam_and_secrets", [policy_name, "ai-migration/", "preferences.json"])
    policy = _require(part, run, policy_name)
    statements = _as_list(policy.get("Statement")) if policy is not None else []
    if policy is not None and (not statements or policy.get("Statement") is None):
        part.fail("iam_unscoped", policy_name, "no statements")
    for statement in statements if region is not None else []:
        for reason, detail in _statement_errors(statement, region):
            part.fail(reason, policy_name, detail)
    if region is None:
        part.fail("target_region_missing", "preferences.json", host=run.host)
    root = run.dir / "ai-migration"
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        part.fail("file_unreadable", "ai-migration/", "ai-migration is a symlink or not a directory", owner=_owner(run.host, "ai-migration/"))
        return part
    for path in sorted(root.rglob("*")) if root.is_dir() else []:
        name = path.relative_to(run.dir).as_posix()
        if path.is_dir() and not path.is_symlink():
            continue
        try:
            found = None if path.is_symlink() else ACCESS_KEY_RE.search(path.read_bytes())
        except OSError:
            found = None
            part.fail("file_unreadable", name, owner=_owner(run.host, name))
        if path.is_symlink():
            part.fail("file_unreadable", name, "a symlink is not scanned", owner=_owner(run.host, name))
        elif found:
            part.fail("access_key_literal", name)
    return part


def _workload_id(service: str, model: str) -> str:
    # Same id bedrock-migration-assessment design-ai.py _rows builds for a profile without workloads.
    return f"{service}.{''.join({'_': '_5f', ':': '_3a', '/': '_2f'}.get(ch, ch) for ch in model)}".lower()


def _str_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and v for v in value)


def _rows_of(value: Any, keys: tuple[str, ...]) -> bool:
    return isinstance(value, list) and all(isinstance(r, dict) and all(isinstance(r.get(k), str) for k in keys) for r in value)


def _profile_ok(profile: dict) -> bool:
    if "workloads" in profile and not _rows_of(profile["workloads"], ("workload_id", "provider", "source_service", "model")):
        return False
    if any(not isinstance(w.get("gateway", ""), str) for w in profile.get("workloads", [])):
        return False
    sources, gateways = profile.get("ai_sources"), profile.get("gateways", [])
    if not _rows_of(sources, ("provider", "source_service")) or not all(_str_list(s.get("models")) for s in sources):
        return False
    if not _rows_of(gateways, ()) or not all(_rows_of(g.get("upstreams"), ("provider",)) for g in gateways):
        return False
    families = [f for g in gateways for u in g["upstreams"] for f in _l(u.get("model_families"))]
    return (all(isinstance(u.get("model_families"), list) for g in gateways for u in g["upstreams"])
            and _rows_of(families, ()) and all(_str_list(f.get("models", [])) for f in families))


def _plan_reached(plan: dict) -> set[tuple[str, str, str]] | None:
    entries = plan.get("artifacts_by_source")
    if not _rows_of(entries, ("provider", "source_service")) or not all(_rows_of(e.get("models"), ("model",)) for e in entries):
        return None
    return {(e["provider"], e["source_service"], m["model"]) for e in entries for m in e["models"] if _str_list(m.get("generated_files"))
            and m["generated_files"]}


def _expected_models(profile: dict) -> list[tuple[str, str, str, str]]:
    if profile.get("workloads"):
        rows = [(w["provider"], w["source_service"], w["model"], w["workload_id"]) for w in profile["workloads"]]
    else:
        rows = [(s["provider"], s["source_service"], m, _workload_id(s["source_service"], m)) for s in profile["ai_sources"] for m in s["models"]]
    return list(dict.fromkeys(rows))


def _capability_gap_models(profile: dict) -> set[tuple[str, str, str]]:
    """The models bedrock-migration-assessment Design leaves undesigned as capability gaps, read from its own catalog.

    Empty when the skill or its catalog cannot be read, so an undesigned model then stays ai_source_dropped.
    """
    for engine in ENGINE_DIRS:
        reader = engine / "scripts" / "capability_catalog.py"
        if not reader.is_file():
            continue
        try:
            spec = importlib.util.spec_from_file_location("integration_capability_catalog", reader)
            module = importlib.util.module_from_spec(spec)
            before = sys.dont_write_bytecode
            sys.dont_write_bytecode = True  # leave no __pycache__ inside the other skill
            try:
                spec.loader.exec_module(module)
            finally:
                sys.dont_write_bytecode = before
            found = module.undesigned({**profile, "gateways": profile.get("gateways", [])}, module.load())
            return {g for g in found if isinstance(g, tuple) and len(g) == 3}
        except (Exception, SystemExit):  # noqa: BLE001 - any failure to read the sibling skill means no model is excused
            return set()
    return set()


def _route_workloads(run_dir: Path) -> tuple[dict[str, list[str]], list[str]]:
    routes: dict[str, list[str]] = {}
    unreadable = []
    root = run_dir / "ai-migration" / "routes"
    if root.exists() and (not root.is_dir() or root.resolve() != run_dir.resolve() / "ai-migration" / "routes"):
        return routes, ["ai-migration/routes/"]
    for path in sorted(root.glob("*.py")) if root.is_dir() else []:
        name = path.relative_to(run_dir).as_posix()
        try:
            tree = None if path.is_symlink() or not path.is_file() else ast.parse(path.read_text(encoding="utf-8"))
            values = [ast.literal_eval(node.value) for node in (tree.body if tree else []) if isinstance(node, ast.Assign)
                      and [getattr(target, "id", None) for target in node.targets] == ["WORKLOAD_IDS"]]
        except (OSError, UnicodeDecodeError, SyntaxError, ValueError, TypeError, RecursionError, MemoryError):
            values = []
        if len(values) == 1 and isinstance(values[0], tuple) and all(isinstance(v, str) for v in values[0]):
            routes[name] = list(values[0])
        else:
            unreadable.append(name)
    return routes, unreadable


def _route_paths(run: Run, profile: dict, reached: set, elsewhere: set, part: Part) -> None:
    routes, unreadable = _route_workloads(run.dir)
    for name in unreadable:
        part.fail("ai_input_malformed", name, owner="bedrock-migration-assessment Generate, then AI handoff accept,")
    gateway_of = {w["workload_id"]: w.get("gateway") for w in profile.get("workloads", [])}
    model_of = {w["workload_id"]: (w["provider"], w["source_service"], w["model"]) for w in profile.get("workloads", [])}
    for workload_id, gateway in gateway_of.items():
        if workload_id in elsewhere or model_of[workload_id] not in reached:
            continue
        serving = [ids for ids in routes.values() if workload_id in ids]
        if not serving or any({gateway_of[w] for w in ids if w in gateway_of} != {gateway} for ids in serving):
            part.fail("route_path_missing", "ai-migration/routes/", f"{workload_id} through {gateway}" if gateway else f"{workload_id} direct")


def _data_flow(run: Run) -> Part:
    profile_name = _profile_name(run.dir)
    part = Part("data_flow", [profile_name, "aws-design-ai.json", "estimation-ai.json", "generation-ai.json", "aws-design.json",
                              "ai-migration/routes/"])
    design = _require(part, run, "aws-design.json")
    if design is not None and not isinstance(design.get("services"), list):
        part.fail("infra_design_malformed", "aws-design.json", host=run.host)
    profile = _require(part, run, profile_name)
    plan, design_ai, estimate = (_require(part, run, n) for n in ("generation-ai.json", "aws-design-ai.json", "estimation-ai.json"))
    if None in (profile, plan, design_ai, estimate):
        return part
    if not _profile_ok(profile):
        part.fail("ai_input_malformed", profile_name, owner=_owner(run.host, profile_name))
        return part
    reached = _plan_reached(plan)
    if reached is None:
        part.fail("ai_input_malformed", "generation-ai.json", owner="bedrock-migration-assessment Generate, then AI handoff accept,")
        return part
    other_service = {r.get("workload_id") for r in _l(estimate.get("services_not_estimated")) if isinstance(r, dict)}
    designed = {b["workload_id"] for b in _l(design_ai.get("design_blocks")) if isinstance(b, dict) and isinstance(b.get("workload_id"), str)}
    elsewhere = designed & other_service
    expected = _expected_models(profile)
    missing = [(p, s, m) for p, s, m, workload_id in expected if (p, s, m) not in reached and workload_id not in elsewhere]
    gaps = _capability_gap_models(profile) if missing else set()
    for provider, service, model in dict.fromkeys(missing):
        if (provider, service, model) not in gaps:
            part.fail("ai_source_dropped", "generation-ai.json", f"{provider}/{service}/{model}")
    for gateway in profile.get("gateways", []):
        for upstream in gateway["upstreams"]:
            matches = [r for r in expected if r[0] == upstream["provider"] and r[1] == upstream.get("source_service", r[1])]
            models = [m for f in upstream["model_families"] for m in f.get("models", [])]
            label = f"{gateway.get('product')}->{upstream.get('provider')}/{upstream.get('source_service')}"
            if not matches or any(m not in {r[2] for r in matches} for m in models):
                part.fail("gateway_upstream_dropped", profile_name, label, host=run.host)
    if profile.get("schema_version") == "1.2":
        _route_paths(run, profile, reached, elsewhere, part)
    return part


def _observability(run: Run) -> Part:
    part = Part("observability", ["generation-ai.json", "terraform/baseline.tf"])
    plan = _require(part, run, "generation-ai.json")
    if plan is not None:
        monitoring = _d(plan.get("monitoring"))
        rules = monitoring.get("alerting_rules")
        if not (_str_list(monitoring.get("dashboards")) and monitoring["dashboards"] and _rows_of(rules, ("severity", "condition", "action"))
                and rules):
            part.fail("ai_monitoring_empty", "generation-ai.json")
    baseline = run.text("terraform/baseline.tf")
    if baseline is None:
        part.fail("file_unreadable", "terraform/baseline.tf", owner=_owner(run.host, "terraform/baseline.tf"))
    elif not CLOUDTRAIL_RE.search(baseline):
        part.fail("infra_audit_trail_missing", "terraform/baseline.tf", host=run.host)
    return part


def _rollback_plan(plan: dict | None) -> dict:
    value = plan.get("rollback_plan") if isinstance(plan, dict) else None
    return value if isinstance(value, dict) else {}


def _deployment_order(run: Run) -> Part:
    part = Part("deployment_order", ["generation-ai.json"])
    plan = _require(part, run, "generation-ai.json")
    if plan is None:
        return part
    phases = _d(plan.get("migration_plan")).get("phases")
    sequence = [p.get("sequence") for p in phases] if isinstance(phases, list) and all(isinstance(p, dict) for p in phases) else []
    if not sequence or not all(type(s) is int for s in sequence) or any(b <= a for a, b in zip(sequence, sequence[1:])):
        part.fail("ai_phase_order", "generation-ai.json", f"sequence={sequence}")
    if _rollback_plan(plan).get("default_value") != "source":
        part.fail("ai_switch_default", "generation-ai.json", f"default_value={_rollback_plan(plan).get('default_value')!r}")
    return part


def _sections(text: str, word: str) -> str:
    # A line belongs to its innermost Cutover or Rollback heading; a heading naming both is Rollback.
    stack: list[tuple[int, str | None]] = []
    out = []
    for line in text.splitlines():
        match = HEADING_RE.match(line)
        if match:
            level, title = len(match.group(1)), match.group(2).lower()
            stack = [s for s in stack if s[0] < level]
            stack.append((level, "rollback" if "rollback" in title else "cutover" if "cutover" in title else None))
        owner = next((kind for _, kind in reversed(stack) if kind), None)
        if owner == word:
            out.append(line)
    return "\n".join(out)


def _guide(run: Run, name: str, word: str) -> Part:
    part = Part(name, ["MIGRATION_GUIDE.md", "generation-ai.json"])
    plan = _require(part, run, "generation-ai.json")
    text = run.text("MIGRATION_GUIDE.md")
    if text is None:
        part.fail("file_unreadable", "MIGRATION_GUIDE.md", owner=_owner(run.host, "MIGRATION_GUIDE.md"))
    if plan is None or text is None:
        return part
    rollback = _rollback_plan(plan)
    switch = f"{rollback.get('flag_name')}={rollback.get('default_value')}"
    if switch not in _sections(text, word):
        part.fail("guide_ai_switch_missing", "MIGRATION_GUIDE.md", switch, section=word.capitalize(), switch=switch, host=run.host)
    return part


def _breakdown_names(breakdown: Any) -> list[str]:
    if isinstance(breakdown, dict):
        names = list(breakdown)
        names += [v.get(k) for v in breakdown.values() if isinstance(v, dict) for k in ("service", "name", "label")]
    elif isinstance(breakdown, list):
        names = [v.get(k) for v in breakdown if isinstance(v, dict) for k in ("service", "name", "label")]
    else:
        names = []
    return [n for n in names if isinstance(n, str)]


def _cost_estimate(run: Run) -> Part:
    part = Part("cost_estimate", ["estimation-infra.json", "estimation-ai.json"])
    infra, ai = _require(part, run, "estimation-infra.json"), _require(part, run, "estimation-ai.json")
    if infra is not None:
        costs = _d(infra.get("projected_costs"))
        lines = [n for n in _breakdown_names(costs.get("breakdown")) if "bedrock" in n.lower()]
        if lines:
            part.fail("bedrock_double_counted", "estimation-infra.json", ", ".join(lines), host=run.host)
    if ai is not None and not isinstance(ai.get("cost_comparison"), dict):
        part.fail("ai_estimate_malformed", "estimation-ai.json")
    return part


def _validation_dependencies(run: Run) -> Part:
    harness = "ai-migration/test_comparison.py"
    part = Part("validation_dependencies", ["validation-report.json", "ai-handoff.json", harness])
    report = _require(part, run, "validation-report.json")
    if report is not None and not _validation_passes(report):
        part.fail("infra_validation_not_passed", "validation-report.json", host=run.host)
    artifacts = _d(_d(run.obj("ai-handoff.json")).get("artifacts"))
    path = run.dir / "ai-migration" / "test_comparison.py"
    if harness not in artifacts or not _real_file_inside(run.dir, path) or _sha(path) != artifacts[harness]:
        part.fail("ai_harness_missing", "ai-handoff.json")
    return part


def evaluate(run_dir: Path, host: str) -> tuple[dict, list[dict]]:
    status = _read_json(run_dir / ".phase-status.json")
    run_id = status.get("run_id") if isinstance(status, dict) else None
    if not isinstance(run_id, str) or not RUN_ID_RE.match(run_id):
        raise UsageError("run_id_invalid", ".phase-status.json has no run_id UUID; this run predates run ids, so start a new run")
    run = Run(run_dir, host)
    region = _target_region(run)
    tracks = {"infrastructure": _infrastructure(run), "ai": _ai(run)}
    checks = {"networking": _networking(run, region), "iam_and_secrets": _iam_and_secrets(run, region), "data_flow": _data_flow(run),
              "observability": _observability(run), "deployment_order": _deployment_order(run),
              "cutover": _guide(run, "cutover", "cutover"), "rollback": _guide(run, "rollback", "rollback"),
              "cost_estimate": _cost_estimate(run), "validation_dependencies": _validation_dependencies(run)}
    parts = [*tracks.values(), *checks.values()]

    def result(part: Part) -> dict:
        return {"verdict": "failed" if part.failures else "passed", "references": part.references}

    doc = {"schema_version": "1.0", "run_id": run_id, "verdict": "failed" if any(p.failures for p in parts) else "passed",
           "track_results": {k: result(v) for k, v in tracks.items()}, "checks": {k: result(checks[k]) for k in CHECKS}}
    return doc, [f for p in parts for f in p.failures]


def _refuse_non_regular(path: Path, code: str) -> None:
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise UsageError(code, f"{path.name} is a symlink or not a regular file; remove it and run again")


def _atomic_write(path: Path, data: bytes, code: str) -> None:
    _refuse_non_regular(path, code)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise UsageError("filesystem_error", f"could not write {path.name}: {exc.strerror or exc}") from None


def write(run_dir: Path, host: str) -> tuple[int, dict]:
    if not run_dir.is_dir():
        raise UsageError("run_dir_missing", f"{run_dir} is not a directory")
    out = run_dir / OUT
    run_mode = mode(run_dir, host)
    if run_mode != "combined":
        _refuse_non_regular(out, "output_not_regular")
        removed = out.exists()
        if removed:
            try:
                out.unlink()
            except OSError as exc:
                raise UsageError("filesystem_error", f"could not remove {OUT}: {exc.strerror or exc}") from None
        return 0, {"mode": run_mode, "written": None, "removed": removed, "verdict": None, "failures": []}
    _refuse_non_regular(out, "output_not_regular")
    try:
        out.unlink(missing_ok=True)
    except OSError as exc:
        raise UsageError("filesystem_error", f"could not remove {OUT}: {exc.strerror or exc}") from None
    doc, failures = evaluate(run_dir, host)
    _atomic_write(out, (json.dumps(doc, indent=2) + "\n").encode("utf-8"), "output_not_regular")
    return (0 if doc["verdict"] == "passed" else 1), {"mode": run_mode, "written": OUT, "removed": False, "verdict": doc["verdict"],
                                                       "failures": failures}


LABELS = {"infrastructure": "Infrastructure track", "ai": "AI track", "networking": "Networking and Region",
          "iam_and_secrets": "IAM and secrets", "data_flow": "Data flow", "observability": "Observability",
          "deployment_order": "Deployment order", "cutover": "Cutover", "rollback": "Rollback", "cost_estimate": "Cost estimate",
          "validation_dependencies": "Validation dependencies"}
SECTION_RE = re.compile(r'<section id="integration-validation"[^>]*>.*?</section>\n?', re.S)
TOC_RE = re.compile(r'[ \t]*<li><a href="#integration-validation">[^<]*</a></li>\n?')
ACCESS_SECTION_RE = re.compile(r'<section id="exec-access"[^>]*>.*?</section>\n?', re.S)
ACCESS_TOC_RE = re.compile(r'[ \t]*<li><a href="#exec-access">[^<]*</a></li>\n?')


def _load_access_report():
    """Load bedrock-migration-assessment's scripts/access_report.py — the shared source of the
    model-access vocabulary and copy. Returns the module, or None when the sibling skill cannot be
    read (a combined run always has it installed; None simply leaves the section unspliced)."""
    for engine in ENGINE_DIRS:
        module_file = engine / "scripts" / "access_report.py"
        if not module_file.is_file():
            continue
        try:
            spec = importlib.util.spec_from_file_location("integration_access_report", module_file)
            module = importlib.util.module_from_spec(spec)
            before = sys.dont_write_bytecode
            sys.dont_write_bytecode = True  # leave no __pycache__ inside the other skill
            try:
                spec.loader.exec_module(module)
            finally:
                sys.dont_write_bytecode = before
            return module
        except (Exception, SystemExit):  # noqa: BLE001 - any failure to read the sibling means no section
            return None
    return None


def _access_table(access_mod: Any, targets: list[dict]) -> str:
    rows = []
    for t in targets:
        cells = [f"<code>{html.escape(str(t.get('source_model_id') or ''))}</code>",
                 f"<code>{html.escape(str(t.get('aws_model_id') or ''))}</code>",
                 html.escape(access_mod.status_label(t.get("status"))),
                 html.escape(str(t.get("detail") or ""))]
        rows.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    head = "".join(f'<th scope="col">{html.escape(h)}</th>'
                   for h in ("Source model", "Bedrock model", "Access status", "What to do"))
    return ("<table>\n  <caption>Model access readiness</caption>\n"
            f'  <thead><tr>{head}</tr></thead>\n  <tbody>\n' + "".join(f"    {r}\n" for r in rows) + "  </tbody>\n</table>\n")


def _access_section(run_dir: Path, access_mod: Any) -> str | None:
    """The Bedrock model-access go-live section for a combined report, or None when the shared copy
    cannot be loaded. Renders the gate (access not read, or no targets) or the per-model table — the
    same two states the assessment's own report renders — deciding which via access_report."""
    if access_mod is None:
        return None
    state, data, digest = access_mod.section_state(run_dir / ACCESS_READINESS)
    heading = html.escape(access_mod.SECTION_HEADING)
    if state != "table":
        return (f'<section id="{ACCESS_SECTION_ID}" data-access-read="false">\n'
                f"<h2>{heading}</h2>\n{access_mod.GATE_BODY}\n</section>\n")
    targets = access_mod.target_rows(data)
    region = data.get("availability_region") or data.get("design_region")
    top = access_mod.status_label(data.get("status"))
    body = access_mod.intro(region, top) + _access_table(access_mod, targets)
    status = html.escape(str(data.get("status") or ""))
    return (f'<section id="{ACCESS_SECTION_ID}" data-access-read="true" data-access-status="{status}" '
            f'data-source-sha256="{digest}">\n<h2>{heading}</h2>\n{body}</section>\n')


def _insert_access_toc(text: str) -> str:
    # Before the exec-assumptions TOC entry, which puts it just after the integration-validation
    # entry, matching the section order the two _insert_section calls produce.
    match = re.search(r'^([ \t]*)<li><a href="#exec-assumptions">', text, re.M)
    if match is None:
        match = re.search(r'^([ \t]*)<li><a href="#integration-validation">', text, re.M)
    if match is None:
        return text
    line = f'{match.group(1)}<li><a href="#{ACCESS_SECTION_ID}">Bedrock model access</a></li>\n'
    return text[:match.start()] + line + text[match.start():]


def _section(doc: dict, digest: str) -> str:
    verdict = doc["verdict"]
    rows = []
    for group in ("track_results", "checks"):
        for key, part in doc[group].items():
            files = ", ".join(f"<code>{html.escape(r)}</code>" for r in part["references"])
            rows.append(f"<tr><td>{LABELS[key]}</td><td>{part['verdict'].capitalize()}</td><td>{files}</td></tr>")
    summary = ("The infrastructure plan and the AI migration plan agree on every check below."
               if verdict == "passed" else "At least one check below failed; Generate is not complete until it passes.")
    return (f'<section id="{SECTION_ID}" data-integration-verdict="{verdict}" data-source-sha256="{digest}">\n'
            "<h2>Infrastructure and AI Integration Check</h2>\n"
            f"<p>Result: {verdict}. {summary}</p>\n<table>\n"
            "  <caption>Checks between the infrastructure and AI migration plans, and the files each one compared</caption>\n"
            '  <thead><tr><th scope="col">Check</th><th scope="col">Result</th><th scope="col">Files compared</th></tr></thead>\n'
            "  <tbody>\n" + "".join(f"    {r}\n" for r in rows) + "  </tbody>\n</table>\n</section>\n")


def _insert_toc(text: str) -> str:
    match = re.search(r'^([ \t]*)<li><a href="#exec-assumptions">', text, re.M)
    if match is None:
        return text
    line = f'{match.group(1)}<li><a href="#{SECTION_ID}">Integration check</a></li>\n'
    return text[:match.start()] + line + text[match.start():]


def _insert_section(text: str, section: str) -> str:
    for anchor in (r'<section id="exec-assumptions"', r'<section id="appendix-', r"</main>", r"</body>"):
        match = re.search(anchor, text)
        if match:
            return text[:match.start()] + section + text[match.start():]
    return text + section


def _read_doc(path: Path) -> tuple[dict, str]:
    try:
        raw = path.read_bytes()
        doc = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        doc = None
    groups = {"track_results": ("infrastructure", "ai"), "checks": CHECKS}
    ok = isinstance(doc, dict) and all(isinstance(doc.get(g), dict) and set(doc[g]) == set(keys) for g, keys in groups.items())
    parts = [doc[g][k] for g in groups for k in doc[g]] if ok else []
    ok = ok and all(isinstance(p, dict) and p.get("verdict") in ("passed", "failed") and _str_list(p.get("references"))
                    and p["references"] for p in parts)
    ok = ok and doc.get("verdict") == ("failed" if any(p["verdict"] == "failed" for p in parts) else "passed")
    if not ok:
        raise UsageError("integration_file_unreadable", f"{OUT} is not a readable integration result; run write again")
    return doc, hashlib.sha256(raw).hexdigest()


def report(run_dir: Path) -> tuple[int, dict]:
    source, target = run_dir / OUT, run_dir / REPORT
    _refuse_non_regular(source, "integration_file_not_regular")
    _refuse_non_regular(target, "report_not_regular")
    has_file = source.exists()
    if not target.exists():
        if has_file:
            raise UsageError("report_missing", f"{REPORT} does not exist; render the report first")
        return 0, {"report": "absent"}
    try:
        text = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise UsageError("report_unreadable", f"{REPORT} is not readable UTF-8") from None
    stripped = ACCESS_TOC_RE.sub("", ACCESS_SECTION_RE.sub("", TOC_RE.sub("", SECTION_RE.sub("", text))))
    if has_file:
        doc, digest = _read_doc(source)
        updated = _insert_toc(_insert_section(stripped, _section(doc, digest)))
        access_section = _access_section(run_dir, _load_access_report())
        if access_section is not None:
            updated = _insert_access_toc(_insert_section(updated, access_section))
        state = "spliced"
    else:
        updated, state = stripped, "removed" if stripped != text else "unchanged"
    if updated != text:
        _atomic_write(target, updated.encode("utf-8"), "report_not_regular")
    return 0, {"report": state}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    w = sub.add_parser("write", help=f"write or remove {OUT} for this run")
    w.add_argument("run_dir", type=Path)
    w.add_argument("--host", required=True, choices=sorted(HOSTS))
    r = sub.add_parser("report", help=f"insert, replace or remove the {SECTION_ID} section of {REPORT}")
    r.add_argument("run_dir", type=Path)
    args = parser.parse_args(argv)
    try:
        code, out = write(args.run_dir, args.host) if args.command == "write" else report(args.run_dir)
    except UsageError as exc:
        code, out = 2, {"error": exc.code, "message": exc.message}
    except Exception as exc:  # noqa: BLE001 - exit 1 means verdict failed, so an unexpected crash must not exit 1
        code, out = 2, {"error": "internal_error", "message": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(out, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
