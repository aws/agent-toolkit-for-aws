#!/usr/bin/env python3
"""Plan and check aws-design-ai.json for bedrock-migration-assessment, and check preferences.json before Clarify completes."""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

spec = importlib.util.spec_from_file_location("bma_design_validator", Path(__file__).with_name("validate-ai-profile.py"))
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)
spec = importlib.util.spec_from_file_location("bma_design_catalog", Path(__file__).with_name("capability_catalog.py"))
catalog_reader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(catalog_reader)

SKILL_ROOT = Path(__file__).resolve().parent.parent
DESIGN_SCHEMA_PATH = SKILL_ROOT / "references" / "contracts" / "aws-design-ai.schema.json"

BEDROCK_CAPABILITIES = ("text_generation", "structured_output", "image_generation", "embedding", "speech_to_text", "text_to_speech", "unknown")
# Policy-table order, schema-design-aws-ai.md § mantle_requirement and endpoint_assumption.
SELECTOR_ORDER = ("background_inference", "server_side_tools", "web_search", "projects", "workspaces", "in_region_processing")
MANTLE_SELECTORS = SELECTOR_ORDER[:5] + ("mantle_only_model_or_api", "in_region_processing")
# Source APIs each selector can run on, bedrock-endpoint-policy.md (read 2026-11-09).
SELECTOR_APIS = {
    "background_inference": {"responses"},
    "web_search": {"responses"},
    "server_side_tools": {"responses"},
    "projects": {"responses", "chat_completions"},
    "workspaces": {"messages"},
    "in_region_processing": {"responses", "chat_completions", "messages"},
}
SELECTOR_PROVIDER = {"projects": "openai", "workspaces": "anthropic"}
MANTLE_PATH = {"responses": "mantle_openai_responses", "chat_completions": "mantle_openai_chat", "messages": "mantle_messages"}
PROVIDER_APIS = {"openai": {"responses", "chat_completions"}, "anthropic": {"messages"}}
PATH_CLIENT_APIS = {
    "mantle_openai_responses": {"responses"},
    "mantle_openai_chat": {"chat_completions"},
    "mantle_messages": {"messages"},
    "runtime_messages": {"messages"},
    "runtime_openai_cris": {"responses", "chat_completions", "converse"},
    "converse": {"converse"},
    "gpt-oss": {"converse", "invoke", "responses", "chat_completions"},
    "direct": {"converse", "invoke"},
}
CLIENT_APIS = {"responses", "chat_completions", "converse", "invoke", "messages"}
ASSESSMENTS = ("strong_migrate", "moderate_migrate", "weak_migrate", "recommend_stay")
QUOTA_RISKS = {"low", "medium", "high"}
WARNING_TYPES = {"embeddings_reindex", "cascade_pair", "multi_model_tiered", "image_separate", "speech_separate"}
AGENTIC_APPROACHES = {"retarget", "harness", "strands", "undecided"}
# design-ai.md Step 4 price grammar; estimate-ai.py parses the numbers.
PRICE_RE = re.compile(r"^(?:unverified\b.*|\$?\d+(?:\.\d+)?(?:/\$?\d+(?:\.\d+)?)? per (?:1M tokens|image)\b.*)$", re.S)
ROW_STRING_KEYS = ("source_model_id", "aws_model_id", "honest_assessment", "source_provider_price", "bedrock_price",
                   "price_comparison", "migration_complexity", "migration_path", "quota_risk", "required_client_api",
                   "mantle_selector", "endpoint_assumption")
ROW_KEYS = ("source_model_id", "aws_model_id", "capabilities_matched", "capability_gaps", "honest_assessment",
            "source_provider_price", "bedrock_price", "price_comparison", "migration_complexity", "model_change",
            "migration_path", "quota_risk", "required_client_api")
CRIS_PREFIX = re.compile(r"^(us|us-gov|eu|apac|jp|au|ca|in|global)\.")
GDPR_FORBIDDEN_PREFIX = re.compile(r"^(us|us-gov|apac|jp|au|ca|in|global)\.")
# EU AI Act risk tiers (clarify-ai-only.md AQ1 -> design_constraints.ai_regime).
AI_ACT_TIERS = ("high_risk", "limited", "minimal", "none")
# clarify-ai-only.md AQ2 -> design_constraints.data_retention_mode: the ZDR eligibility gate.
DATA_RETENTION_MODES = ("none", "default", "aws_review", "unknown")
# Per-row (and rolled-up) retention posture. design-ai.md Step 1; schema-design-aws-ai.md.
RETENTION_POSTURES = ("zdr_enforced", "aws_review_required", "excluded_retention_required", "trusted_program_exception")
# Retention-requiring model ids the ZDR filter enforces, mirroring ai-model-lifecycle.md
# § Data-retention eligibility (allowed_modes), verified 2026-12-15: these are NOT none-capable, so a
# data_retention_mode=none design must never mark them zdr_enforced. Match on the CRIS-stripped id.
# UPDATE these when that section's retention-requiring list changes.
# Covered Models (Anthropic human-review / no-ZDR): usable under none only via EFS/EDC
# (trusted_program_exception); GPT-6 Cyber never (excluded_retention_required).
COVERED_MODEL_IDS = frozenset({
    "anthropic.claude-fable-5", "anthropic.claude-fable-5-1", "anthropic.claude-fable-5-2",
    "openai.gpt-6-cyber",
})
COVERED_MODEL_PREFIXES = ("anthropic.claude-mythos",)  # gated-preview Covered Model family
# Models for which ZDR is NEVER available — not even via a trusted-access program. Under mode none
# such a model can ONLY be excluded_retention_required (abuse-detection.html; ai-model-lifecycle.md
# § Data-retention eligibility). GPT-6 Cyber is the one such model today.
NEVER_ZDR_MODEL_IDS = frozenset({"openai.gpt-6-cyber"})


def _is_covered_model(aws_model_id: Any) -> bool:
    base = CRIS_PREFIX.sub("", str(aws_model_id or ""))
    return base in COVERED_MODEL_IDS or base.startswith(COVERED_MODEL_PREFIXES)


def _never_zdr(aws_model_id: Any) -> bool:
    """ZDR is never available for this model, not even under a trusted-access program — so under
    mode none it can only ever be excluded_retention_required."""
    return CRIS_PREFIX.sub("", str(aws_model_id or "")) in NEVER_ZDR_MODEL_IDS


def _needs_zdr_optin(aws_model_id: Any) -> bool:
    """A general OpenAI model: retains by default, none-capable ONLY after the OpenAI ZDR opt-in
    (abuse-detection.html). The gpt-oss open-weight models are excluded from retention entirely."""
    base = CRIS_PREFIX.sub("", str(aws_model_id or ""))
    return base.startswith("openai.") and "gpt-oss" not in base


def _requires_retention(aws_model_id: Any) -> bool:
    """True when the target is not none-capable on its own: a Covered Model, or a general OpenAI
    model that needs the ZDR opt-in. Such a row can never be a plain zdr_enforced under mode none —
    it is trusted_program_exception (named program) or excluded_retention_required."""
    return _is_covered_model(aws_model_id) or _needs_zdr_optin(aws_model_id)
# A regional_warnings entry counts as the B3 residency flag only when its text names data
# residency or an in-/single-Region recommendation — the words design-ai.md tells the model to
# use. "cross-region" alone is not enough: an unrelated note ("the us. cross-region profile was
# chosen for quota headroom") must not satisfy the gate.
RESIDENCY_RE = re.compile(r"residency|single[- ]region", re.I)
HIGH_VOLUMES = {"high", "very_high"}
SPEECH_SERVICES = {"speech_to_text": "transcribe", "text_to_speech": "polly"}
DEFAULTS = {"ai_token_volume": "medium", "ai_vision": "text-only"}
# Written by Clarify before Q2, Q4, Q8, Q9 and Q10 were removed. Accepted in an older preferences.json and never read.
REMOVED_PREFERENCES = ("ai_priority", "cross_cloud", "ai_latency", "ai_complexity", "ai_critical_feature")
# design-ai.md Step 2: how a row's target was chosen. Every value but same_model means the choice was not tested.
SELECTION_BASES = ("same_model", "same_vendor_tier", "guide_nearest_price", "capability", "user_named")
TIERS_PATH = SKILL_ROOT / "references" / "vendored" / "ai" / "token-volume-tiers.json"
# The values clarify-ai-only.md Q6 and Q7 write; Q7's come from token-volume-tiers.json.
PREFERENCE_VALUES = {
    "ai_token_volume": tuple(t["value"] for t in json.loads(TIERS_PATH.read_text(encoding="utf-8"))["tiers"]),
    "ai_vision": ("text-only", "vision", "audio"),
}
ASSUMPTION_PREFIX = "No Mantle-only requirement was recorded for "
ASSUMPTION = ("No Mantle-only requirement was recorded for {ids}; bedrock-runtime selected. If this workload needs "
              "background inference, server-side tools, Projects/Workspaces, or single-Region processing, re-run Clarify.")
GUIDE_DIR = "references/vendored/ai"
# ai-anthropic-to-bedrock.md carries the Claude target contracts every cross-family choice needs.
ALWAYS_GUIDES = ("bedrock-endpoint-policy.md", "ai-model-lifecycle.md", "bedrock-pricing-cache.md", "bedrock-quotas.md",
                 "ai-migration-guardrails.md", "schema-design-aws-ai.md", "ai-anthropic-to-bedrock.md", "source-provider-pricing.md")
PROVIDER_GUIDES = {"openai": ("ai-openai-to-bedrock.md",), "google": ("ai-gemini-to-bedrock.md",)}


class DesignInputError(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def _escape_model(model: str) -> str:
    return "".join({"_": "_5f", ":": "_3a", "/": "_2f"}.get(ch, ch) for ch in model)


def source_api(sdk_method: str | None) -> str | None:
    if not sdk_method:
        return None
    package, _, call = sdk_method.partition(".")
    if package == "openai":
        call = call.removeprefix("beta.")
        for prefix, api in (("responses.", "responses"), ("chat.completions.", "chat_completions"), ("embeddings.", "embeddings"),
                            ("images.", "images"), ("audio.", "audio")):
            if call.startswith(prefix):
                return api
    if package == "anthropic" and (call.startswith("messages.") or call.startswith("beta.messages.")):
        return "messages"
    if package in ("genai", "vertexai", "google"):
        return "gemini"
    return "framework"


def _constraint(prefs: dict, section: str, key: str, default: Any = None) -> dict:
    entry = (prefs.get(section) or {}).get(key)
    if isinstance(entry, dict) and "value" in entry:
        return {"value": entry["value"], "chosen_by": entry.get("chosen_by")}
    return {"value": default, "chosen_by": "absent"}


def _check_preferences(prefs: dict) -> None:
    def bad(where: str) -> None:
        raise DesignInputError("preferences_invalid", f"preferences.json {where}; re-run Clarify")
    if not isinstance(prefs.get("metadata"), dict):
        bad("metadata must be an object")
    for section in ("design_constraints", "ai_constraints", "startup_constraints"):
        if section in prefs and not isinstance(prefs[section], dict):
            bad(f"{section} must be an object")
        for key, entry in (prefs.get(section) or {}).items():
            if not isinstance(entry, dict) or "value" not in entry:
                bad(f"{section}.{key} must be an object with a value")
    ai, design = prefs.get("ai_constraints") or {}, prefs.get("design_constraints") or {}
    for key, values in PREFERENCE_VALUES.items():
        if key in ai and not (isinstance(ai[key]["value"], str) and ai[key]["value"] in values):
            bad(f"ai_constraints.{key}.value {ai[key]['value']!r} must be one of {', '.join(values)}")
    for key in DEFAULTS:
        if key in ai and not isinstance(ai[key]["value"], (str, list)):
            bad(f"ai_constraints.{key}.value must be a string or a list")
    if "target_region" in design and not isinstance(design["target_region"]["value"], str):
        bad("design_constraints.target_region.value must be a string")
    if "compliance" in design and not (isinstance(design["compliance"]["value"], list)
                                       and all(isinstance(v, str) for v in design["compliance"]["value"])):
        bad("design_constraints.compliance.value must be a list of strings")
    if "mantle_requirements" in ai and not (isinstance(ai["mantle_requirements"]["value"], list)
                                            and all(isinstance(v, dict) for v in ai["mantle_requirements"]["value"])):
        bad("ai_constraints.mantle_requirements.value must be a list of objects")
    if "ai_regime" in design:
        regime = design["ai_regime"]["value"]
        if not (isinstance(regime, dict) and regime.get("eu_ai_act_tier") in AI_ACT_TIERS and isinstance(regime.get("applies"), bool)):
            bad("design_constraints.ai_regime.value must be {eu_ai_act_tier: high_risk|limited|minimal|none, applies: boolean}")
        # applies must track scope (schema-preferences.md): high_risk and limited are in-scope
        # tiers (applies: true); none is out of scope (applies: false); minimal may be either (a
        # minimal-risk system deployed in the EU, or not). Reject a contradictory pair here so the
        # residency gate below, Generate and the report all read one consistent value — otherwise
        # {high_risk, applies: false} would pass and still trip the gate, and {none, applies: true}
        # would render a "minimal-risk" appendix for an out-of-scope workload.
        tier, applies = regime["eu_ai_act_tier"], regime["applies"]
        if (tier in ("high_risk", "limited") and not applies) or (tier == "none" and applies):
            bad(f"design_constraints.ai_regime.value: eu_ai_act_tier {tier!r} contradicts applies {applies!r} "
                "(high_risk and limited need applies: true, none needs applies: false)")
    if "data_retention_mode" in design:
        mode = design["data_retention_mode"]["value"]
        if mode not in DATA_RETENTION_MODES:
            bad(f"design_constraints.data_retention_mode.value {mode!r} must be one of {', '.join(DATA_RETENTION_MODES)}")


def _requests_for(row: dict, prefs: dict, profile: dict) -> list[dict]:
    entries = _constraint(prefs, "ai_constraints", "mantle_requirements", [])["value"] or []
    signals = profile.get("mantle_signals", [])
    matched = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("selector") not in SELECTOR_ORDER or entry.get("source") not in ("detected", "user"):
            continue
        if entry.get("workload_id") == row["workload_id"]:
            matched.append(entry)
        elif entry.get("workload_id") == "*":
            if entry["source"] == "user":
                matched.append(entry)
                continue
            # A detected "*" entry belongs only to the model its signal was found on.
            if any(s["selector"] == entry["selector"] and s["provider"] == row["provider"] and s["source_service"] == row["source_service"]
                   and s["model"] == row["model_id"] and (s["evidence"][0].get("detail") == entry.get("evidence")) for s in signals):
                matched.append(entry)
    return sorted(matched, key=lambda e: SELECTOR_ORDER.index(e["selector"]))


def _lane(row: dict, requests: list[dict]) -> dict:
    if not requests:
        return {"lane": "runtime"}
    api = row["source_api"]
    if row["provider"] not in PROVIDER_APIS or api in ("gemini", "embeddings", "images", "audio"):
        return {"lane": "no_mantle_path"}
    if api in (None, "framework"):
        return {"lane": "api_unknown"}
    conflicts = []
    for entry in requests:
        provider = SELECTOR_PROVIDER.get(entry["selector"])
        if provider and provider != row["provider"]:
            conflicts.append("provider_mismatch")
        elif api not in SELECTOR_APIS[entry["selector"]]:
            conflicts.append("api_conflict" if SELECTOR_APIS[entry["selector"]] & PROVIDER_APIS[row["provider"]] else "no_mantle_path")
        else:
            lane = "in_region_check" if entry["selector"] == "in_region_processing" else "mantle"
            return {"lane": lane, "selector": entry["selector"], "mantle_path": MANTLE_PATH[api], "requirement": entry,
                    "also_requested": [e["selector"] for e in requests if e is not entry]}
    for lane in ("api_conflict", "provider_mismatch"):
        if lane in conflicts:
            return {"lane": lane}
    return {"lane": "no_mantle_path"}


def _catalog() -> dict:
    try:
        return catalog_reader.load()
    except catalog_reader.CatalogInvalid as exc:
        raise DesignInputError(exc.code, exc.detail)


def _fronting(profile: dict) -> dict[tuple[str, str, str], set[str]]:
    fronted: dict[tuple[str, str, str], set[str]] = {}
    for gateway in profile["gateways"]:
        for upstream in gateway["upstreams"]:
            source = next(s for s in profile["ai_sources"] if s["provider"] == upstream["provider"]
                          and s["source_service"] == upstream.get("source_service", s["source_service"]))
            for family in upstream["model_families"]:
                for model in family["models"]:
                    fronted.setdefault((source["provider"], source["source_service"], model), set()).add(gateway["product"])
    return fronted


def _candidate_rows(profile: dict) -> list[dict]:
    rows = []
    if profile.get("workloads"):
        for w in profile["workloads"]:
            capability = w["capability"] if w["capability"] in BEDROCK_CAPABILITIES else "unknown"
            rows.append({"workload_id": w["workload_id"], "model_id": w["model"], "provider": w["provider"],
                         "source_service": w["source_service"], "sdk_method": w["sdk_method"], "capability": capability,
                         "capability_confidence": w["capability_confidence"] if capability == w["capability"] else "low",
                         "source_api": source_api(w["sdk_method"]), "call_sites": w["call_sites"]})
    else:
        shared = [(s["source_service"], m) for s in profile["ai_sources"] for m in s["models"]]
        for s in profile["ai_sources"]:
            for model in s["models"]:
                suffix = f".{s['provider']}" if shared.count((s["source_service"], model)) > 1 else ""
                rows.append({"workload_id": f"{s['source_service']}.{_escape_model(model)}{suffix}".lower(), "model_id": model,
                             "provider": s["provider"], "source_service": s["source_service"], "sdk_method": None,
                             "capability": "unknown", "capability_confidence": "low", "source_api": None, "call_sites": []})
    fronted = _fronting(profile)
    gateway_of = {w["workload_id"]: w.get("gateway") for w in profile.get("workloads", [])}
    per_workload = profile["schema_version"] == "1.2" and bool(gateway_of)
    for row in rows:
        if per_workload:
            row["fronted_by"] = [gateway_of[row["workload_id"]]] if gateway_of[row["workload_id"]] else []
        else:
            row["fronted_by"] = sorted(fronted.get((row["provider"], row["source_service"], row["model_id"]), set()))
        row["confidence_warning"] = (
            f"{row['workload_id']}: the capability was not established from code; review the target manually before cutover."
            if row["capability_confidence"] == "low" else None)
    return rows


def _rows(profile: dict, catalog: dict | None = None) -> list[dict]:
    blocked = catalog_reader.undesigned(profile, catalog if catalog is not None else _catalog())
    return [r for r in _candidate_rows(profile) if (r["provider"], r["source_service"], r["model_id"]) not in blocked]


def _affected(gap: dict, row: dict) -> bool:
    if gap["gateway"]:
        return gap["gateway"] in row["fronted_by"] and gap["provider"] in (None, row["provider"]) \
            and gap["source_service"] in (None, row["source_service"])
    return (row["provider"], row["source_service"]) == (gap["provider"], gap["source_service"]) and row["model_id"] in gap["models"]


def _gaps(profile: dict, catalog: dict) -> list[dict]:
    candidates = _candidate_rows(profile)
    kept = {r["workload_id"] for r in _rows(profile, catalog)}
    found = catalog_reader.gaps(profile, catalog)
    for gap in found:
        gap["workload_ids"] = [r["workload_id"] for r in candidates if _affected(gap, r) and (gap["gateway"] is None or r["workload_id"] in kept)]
    return found


def check_preferences(prefs: dict) -> dict:
    _check_preferences(prefs)
    if prefs["metadata"].get("migration_type") != "ai-only":
        raise DesignInputError("preferences_not_ai_only", "preferences.json metadata.migration_type must be \"ai-only\"")
    return {"ok": True}


def build_plan(profile: dict, prefs: dict) -> dict:
    check_preferences(prefs)
    catalog = _catalog()
    rows = _rows(profile, catalog)
    capability_gaps = _gaps(profile, catalog)
    gapped = {(g["provider"], g["source_service"]) for g in capability_gaps if not g["gateway"] and not g["models"]}
    for row in rows:
        requests = _requests_for(row, prefs, profile)
        row["mantle_requests"] = requests
        row["mantle"] = _lane(row, requests)
    providers = {s["provider"] for s in profile["ai_sources"]}
    guides = [f"{GUIDE_DIR}/{g}" for g in ALWAYS_GUIDES]
    for provider in ("openai", "google"):
        if provider in providers:
            guides += [f"{GUIDE_DIR}/{g}" for g in PROVIDER_GUIDES[provider]]
    if "openai" in providers:
        guides.append(f"{GUIDE_DIR}/openai-on-bedrock.md")
    if any(g["product"] == "openrouter" for g in profile["gateways"]):
        guides.append(f"{GUIDE_DIR}/ai-openrouter-to-bedrock.md")
    constraints = {key: _constraint(prefs, "ai_constraints", key, default) for key, default in DEFAULTS.items()}
    constraints["compliance"] = _constraint(prefs, "design_constraints", "compliance", ["unknown"])
    constraints["target_region"] = _constraint(prefs, "design_constraints", "target_region", "us-east-1")
    constraints["data_classification"] = _constraint(prefs, "design_constraints", "data_classification", [])
    constraints["ai_regime"] = _constraint(prefs, "design_constraints", "ai_regime", {"eu_ai_act_tier": "none", "applies": False})
    constraints["data_retention_mode"] = _constraint(prefs, "design_constraints", "data_retention_mode", "unknown")
    volume = constraints["ai_token_volume"]["value"]
    return {
        "ok": True,
        "projection": {"ai_sources": profile["ai_sources"], "gateways": profile["gateways"]},
        "integration": profile.get("integration"),
        "agentic": "agentic_profile" in profile,
        "guides": guides,
        "constraints": constraints,
        "tiered_strategy_required": volume in HIGH_VOLUMES,
        "quota_risk_floor": "high" if volume in HIGH_VOLUMES else None,
        "rows": rows,
        "not_designed": [{"provider": s["provider"], "source_service": s["source_service"], "reason": "model not observed"}
                         for s in profile["ai_sources"] if s["model_evidence"] == "not_observed"
                         and (s["provider"], s["source_service"]) not in gapped],
        "capability_gaps": capability_gaps,
    }


def _err(errors: list, code: str, detail: str) -> None:
    errors.append({"code": code, "detail": detail})


def _row_shape_errors(rows: list) -> list[dict]:
    errors: list[dict] = []
    for index, row in enumerate(rows):
        label = f"bedrock_models[{index}]"
        if not isinstance(row, dict):
            _err(errors, "row_not_object", f"{label} must be an object")
            continue
        for key in ROW_STRING_KEYS:
            if key in row and not isinstance(row[key], str):
                _err(errors, "row_bad_type", f"{label}.{key} must be a string")
        for key in ("bedrock_price", "source_provider_price"):
            if isinstance(row.get(key), str) and not PRICE_RE.match(row[key]):
                _err(errors, "row_bad_price", f"{label}.{key} {row[key]!r} must read '<input>/<output> per 1M tokens', "
                     "'<rate> per 1M tokens', '<rate> per image', or 'unverified'")
        for key in ("capabilities_matched", "capability_gaps"):
            if key in row and not (isinstance(row[key], list) and all(isinstance(v, str) for v in row[key])):
                _err(errors, "row_bad_list", f"{label}.{key} must be a list of strings")
        if "mantle_requirement" in row and not isinstance(row["mantle_requirement"], dict):
            _err(errors, "row_bad_type", f"{label}.mantle_requirement must be an object")
        if "model_change" in row and not isinstance(row["model_change"], bool):
            _err(errors, "row_bad_model_change", f"{label}.model_change must be a boolean")
        basis = row.get("selection_basis")
        if "selection_basis" in row and not (isinstance(basis, str) and basis in SELECTION_BASES):
            _err(errors, "row_bad_selection_basis", f"{label}.selection_basis {basis!r} must be one of {', '.join(SELECTION_BASES)}")
        elif row.get("model_change") is True and "selection_basis" not in row:
            _err(errors, "row_missing_selection_basis", f"{label}: a row that changes the model must say how the target was chosen "
                 f"(selection_basis: {', '.join(b for b in SELECTION_BASES if b != 'same_model')})")
        elif isinstance(row.get("model_change"), bool) and "selection_basis" in row and (basis == "same_model") == row["model_change"]:
            _err(errors, "row_selection_basis_mismatch", f"{label}: selection_basis {basis!r} contradicts model_change {row['model_change']}")
        if "retention_posture" in row and row.get("retention_posture") not in RETENTION_POSTURES:
            _err(errors, "row_bad_retention_posture", f"{label}.retention_posture {row.get('retention_posture')!r} must be one of {', '.join(RETENTION_POSTURES)}")
    return errors


def _check_row_shape(row: dict, label: str, errors: list) -> None:
    for key in ROW_KEYS:
        if key not in row:
            _err(errors, "row_missing_field", f"{label}: missing {key}")
    if row.get("honest_assessment") not in ASSESSMENTS:
        _err(errors, "row_bad_assessment", f"{label}: honest_assessment {row.get('honest_assessment')!r}")
    if row.get("quota_risk") not in QUOTA_RISKS:
        _err(errors, "row_bad_quota_risk", f"{label}: quota_risk {row.get('quota_risk')!r}")
    if not isinstance(row.get("model_change"), bool):
        _err(errors, "row_bad_model_change", f"{label}: model_change must be a boolean")
    for key in ("capabilities_matched", "capability_gaps"):
        if not isinstance(row.get(key), list):
            _err(errors, "row_bad_list", f"{label}: {key} must be a list")
    path, api = row.get("migration_path"), row.get("required_client_api")
    if path not in PATH_CLIENT_APIS:
        _err(errors, "row_bad_migration_path", f"{label}: migration_path {path!r}")
    elif api not in PATH_CLIENT_APIS[path] or api not in CLIENT_APIS:
        _err(errors, "row_client_api_mismatch", f"{label}: {path} cannot use required_client_api {api!r}")
    model = str(row.get("aws_model_id", ""))
    if path and not str(path).startswith("mantle_") and re.match(r"^openai\.gpt-(?!oss)", model):
        _err(errors, "bare_gpt_id_on_runtime", f"{label}: a bare {model} id is a Mantle id; bedrock-runtime needs a CRIS profile id")


def check_design(design: Any, profile: dict, prefs: dict, schema: dict | None = None) -> dict:
    errors: list[dict] = []
    schema = schema if schema is not None else json.loads(DESIGN_SCHEMA_PATH.read_text(encoding="utf-8"))
    if not isinstance(design, dict):
        return {"ok": False, "errors": [{"code": "not_an_object", "detail": "aws-design-ai.json must be a JSON object"}]}
    for message in validator._schema_errors(schema, design, schema):
        _err(errors, "schema_violation", message)
    if errors:
        return {"ok": False, "errors": errors}
    if "halt" in design:
        return {"ok": False, "errors": [{"code": "halted", "detail": json.dumps(design["halt"])}]}
    plan = build_plan(profile, prefs)
    rows = plan["rows"]
    if not rows:
        _err(errors, "nothing_to_design", "no observed model; write halt instead of an empty design")
    meta = design["metadata"]
    if meta["ai_sources"] != profile["ai_sources"] or meta["gateways"] != profile["gateways"]:
        _err(errors, "projection_mismatch", "metadata.ai_sources and metadata.gateways must equal the profile's verbatim")

    blocks = design["design_blocks"]
    kept = {r["workload_id"] for r in rows}
    refused = {w: g for g in plan["capability_gaps"] if not g["gateway"] for w in g["workload_ids"] if w not in kept}
    designed = [b["workload_id"] for b in blocks if b["workload_id"] in refused]
    if designed:
        for workload_id in designed:
            _err(errors, "unsupported_source_designed", f"{workload_id}: {refused[workload_id]['detail']} ({refused[workload_id]['kind']}); "
                 "remove its design block and bedrock_models row, and name it in the summary as a capability gap")
        return {"ok": False, "errors": errors}
    if [b["workload_id"] for b in blocks] != [r["workload_id"] for r in rows]:
        _err(errors, "design_blocks_mismatch", f"design_blocks must list {[r['workload_id'] for r in rows]} in that order")
        return {"ok": False, "errors": errors}
    for block, row in zip(blocks, rows):
        label = block["workload_id"]
        for key in ("model_id", "capability", "capability_confidence"):
            if block[key] != row[key]:
                _err(errors, "design_block_field", f"{label}: {key} is {block[key]!r}, expected {row[key]!r}")
        if (block["confidence_warning"] is None) != (row["capability_confidence"] != "low"):
            _err(errors, "confidence_warning", f"{label}: confidence_warning must be set iff capability_confidence is low")
        service = SPEECH_SERVICES.get(row["capability"])
        if block["target_aws_service"] is not None and block["target_aws_service"] != service:
            _err(errors, "target_aws_service", f"{label}: {row['capability']} targets a Bedrock model"
                 + (f" or {service}" if service else ""))

    targets = [b["target_bedrock_model"] for b in blocks if b["target_bedrock_model"]]
    if sorted(set(meta["bedrock_models_selected"])) != sorted(set(targets)) or len(set(meta["bedrock_models_selected"])) != len(meta["bedrock_models_selected"]):
        _err(errors, "models_selected_mismatch", "metadata.bedrock_models_selected must list each design_blocks target once")

    arch = design["ai_architecture"]
    bedrock_rows = arch.get("bedrock_models")
    if not isinstance(bedrock_rows, list) or (targets and not bedrock_rows):
        _err(errors, "no_bedrock_models", "ai_architecture.bedrock_models must list one row per source model and target")
        return {"ok": False, "errors": errors}
    shape = _row_shape_errors(bedrock_rows)
    if shape:
        return {"ok": False, "errors": errors + shape}
    by_key: dict[tuple[str, str], list[dict]] = {}
    seen: set[str] = set()
    for row in bedrock_rows:
        label = f"{row.get('source_model_id')}->{row.get('aws_model_id')}"
        _check_row_shape(row, label, errors)
        identity = json.dumps([row.get(k) for k in ("source_model_id", "aws_model_id", "migration_path", "required_client_api", "mantle_requirement")],
                              sort_keys=True)
        if identity in seen:
            _err(errors, "duplicate_row", f"{label}: two rows share the same path, client API and mantle_requirement")
        seen.add(identity)
        by_key.setdefault((row.get("source_model_id"), row.get("aws_model_id")), []).append(row)
    if any(e["code"] == "duplicate_row" for e in errors):
        return {"ok": False, "errors": errors}
    assigned: dict[int, list[str]] = {}
    pairs = []
    for block, plan_row in zip(blocks, rows):
        if block["target_bedrock_model"] is None:
            continue
        row = _row_for(block["workload_id"], plan_row, by_key.get((block["model_id"], block["target_bedrock_model"]), []))
        if row is None:
            _err(errors, "block_without_row", f"{block['workload_id']}: no bedrock_models row for {block['model_id']} -> {block['target_bedrock_model']} "
                 "that carries this workload's mantle_requirement or names it in endpoint_assumption")
            continue
        assigned.setdefault(id(row), []).append(block["workload_id"])
        pairs.append((block, plan_row, row))
    for block, plan_row, row in pairs:
        _check_endpoint(block, plan_row, row, assigned[id(row)], design, errors)
        _check_gateway_disclosed(block, row, plan["capability_gaps"], errors)
    for row in bedrock_rows:
        if id(row) not in assigned:
            _err(errors, "row_without_block", f"{row.get('source_model_id')}->{row.get('aws_model_id')}: no design_blocks row uses this row")

    order = [ASSESSMENTS.index(r["honest_assessment"]) for r in bedrock_rows if r.get("honest_assessment") in ASSESSMENTS]
    overall = arch.get("honest_assessment")
    if order and overall != ASSESSMENTS[max(order)]:
        _err(errors, "overall_assessment", f"honest_assessment must be the weakest row value, {ASSESSMENTS[max(order)]}")
    reason = arch.get("honest_assessment_reason")
    if (overall == "recommend_stay") != isinstance(reason, str) or (isinstance(reason, str) and not reason.strip()):
        _err(errors, "assessment_reason", "honest_assessment_reason is a non-cost blocker for recommend_stay and null otherwise")
    tiered = arch.get("tiered_strategy")
    if not (isinstance(tiered, dict) if plan["tiered_strategy_required"] else tiered is None):
        _err(errors, "tiered_strategy", f"tiered_strategy must be {'an object' if plan['tiered_strategy_required'] else 'null'} for this token volume")
    if plan["quota_risk_floor"]:
        for row in bedrock_rows:
            if row.get("quota_risk") != "high":
                _err(errors, "quota_risk_floor", f"{row.get('aws_model_id')}: a high monthly token volume sets quota_risk high")

    integration = profile.get("integration")
    mapping = arch.get("capability_mapping")
    if not isinstance(mapping, dict):
        _err(errors, "capability_mapping", "capability_mapping must be an object")
    elif integration:
        for cap, used_flag in integration["capabilities_summary"].items():
            entry = mapping.get(cap)
            if used_flag and (not isinstance(entry, dict) or entry.get("parity") not in ("full", "partial", "none")
                              or not isinstance(entry.get("notes"), str)):
                _err(errors, "capability_mapping", f"{cap}: needs {{parity: full|partial|none, notes}}")
    migration = arch.get("code_migration")
    if not isinstance(migration, dict) or not isinstance(migration.get("files_to_modify"), list):
        _err(errors, "code_migration", "code_migration needs primary_pattern, framework, files_to_modify[], dependency_changes")
    elif integration and migration.get("primary_pattern") != integration["pattern"]:
        _err(errors, "code_migration", f"primary_pattern must equal integration.pattern {integration['pattern']!r}")
    for key in ("infrastructure", "services_to_migrate"):
        if not isinstance(arch.get(key), list):
            _err(errors, "architecture_list", f"ai_architecture.{key} must be a list")

    for item in design["regional_warnings"]:
        if not isinstance(item, dict) or any(not isinstance(item.get(k), str) for k in ("service", "target_region", "nearest_available", "impact")):
            _err(errors, "regional_warning_shape", "each regional_warnings entry needs service, target_region, nearest_available, impact")
    types = set()
    for item in design["multi_model_warnings"]:
        if not isinstance(item, dict) or not isinstance(item.get("type"), str) or item["type"] not in WARNING_TYPES \
                or not isinstance(item.get("message"), str):
            _err(errors, "multi_model_warning_shape", f"multi_model_warnings entry {item!r}")
        else:
            types.add(item["type"])
    caps = {r["capability"] for r in rows}
    generative = caps & {"text_generation", "structured_output", "unknown"}
    required = set()
    if "embedding" in caps and generative:
        required.add("embeddings_reindex")
    if "image_generation" in caps and generative:
        required.add("image_separate")
    if caps & {"speech_to_text", "text_to_speech"}:
        required.add("speech_separate")
    if len({r["model_id"] for r in rows}) > 3:
        required.add("multi_model_tiered")
    for missing in sorted(required - types):
        _err(errors, "multi_model_warning_missing", f"multi_model_warnings needs a {missing} entry")

    agentic = design.get("agentic_design")
    if plan["agentic"]:
        if not isinstance(agentic, dict) or agentic.get("migration_approach") not in AGENTIC_APPROACHES:
            _err(errors, "agentic_design", "agents were detected: agentic_design needs migration_approach")
    elif agentic is not None:
        _err(errors, "agentic_design", "no agents were detected: agentic_design must be null or absent")

    if "gdpr" in (plan["constraints"]["compliance"]["value"] or []):
        for row in bedrock_rows:
            if GDPR_FORBIDDEN_PREFIX.match(str(row.get("aws_model_id", ""))):
                _err(errors, "gdpr_profile", f"{row.get('aws_model_id')}: GDPR allows only eu. profiles or in-Region ids")
    compliance_vals = plan["constraints"]["compliance"]["value"] or []
    regime_value = plan["constraints"]["ai_regime"]["value"]
    ai_act_tier = regime_value.get("eu_ai_act_tier") if isinstance(regime_value, dict) else None
    if ai_act_tier == "high_risk" or any(r in ("gdpr", "fedramp") for r in compliance_vals):
        # A geo (CRIS) profile already inside the regime's residency boundary needs no "move
        # in-Region" warning: `eu.` under an EU regime (GDPR or EU AI Act high-risk), `us-gov.`
        # under FedRAMP (GovCloud). Only an out-of-boundary profile (`global.`, `us.`, `apac.`, …)
        # routes data out of the boundary and must be flagged. This is why a GDPR run on `eu.`
        # profiles — the only cross-Region form the gdpr_profile rule above allows — does not
        # also need a residency warning.
        #
        # Each active residency regime constrains the data to its OWN boundary, so a profile is
        # exempt only when its prefix sits inside EVERY active regime's boundary (the intersection,
        # not the union). An `eu.` profile satisfies an EU regime but is still out-of-boundary for
        # FedRAMP (GovCloud), so `fedramp` + an EU AI Act high-risk tier (or `fedramp` + `gdpr`)
        # flags `eu.` — the two boundaries do not overlap, so nothing cross-Region is exempt.
        boundaries = []
        if ai_act_tier == "high_risk" or "gdpr" in compliance_vals:
            boundaries.append({"eu"})
        if "fedramp" in compliance_vals:
            boundaries.append({"us-gov"})
        in_boundary = set.intersection(*boundaries) if boundaries else set()
        cross_region = sorted({mid for r in bedrock_rows
                               if (m := CRIS_PREFIX.match(mid := str(r.get("aws_model_id", ""))))
                               and m.group(1) not in in_boundary})
        flagged = any(isinstance(w, dict) and RESIDENCY_RE.search(f"{w.get('service', '')} {w.get('impact', '')}")
                      for w in design["regional_warnings"])
        if cross_region and not flagged:
            _err(errors, "residency_warning_missing", f"{cross_region}: an EU AI Act high-risk tier or a residency regime "
                 "(gdpr/fedramp) with an out-of-boundary cross-region (global or another geography's) inference profile needs a "
                 "regional_warnings entry that flags data residency and recommends an in-Region / single-Region profile")
    retention_mode = plan["constraints"]["data_retention_mode"]["value"]
    _check_retention(design, bedrock_rows, retention_mode if retention_mode in DATA_RETENTION_MODES else "unknown", errors)
    if "App Runner" in json.dumps(design):
        _err(errors, "app_runner", "\"App Runner\" must not appear in the design")
    return {"ok": not errors, "errors": errors} if errors else {"ok": True, "bedrock_models": len(bedrock_rows), "design_blocks": len(blocks)}


def _mantle_paths(provider: str, api: str | None, selector: str) -> set[str]:
    usable = SELECTOR_APIS.get(selector, set()) & PROVIDER_APIS.get(provider, set())
    return {MANTLE_PATH[api]} if api in usable else {MANTLE_PATH[a] for a in usable}


def _names(row: dict, workload_id: str) -> bool:
    text = str(row.get("endpoint_assumption", ""))
    if not text.startswith(ASSUMPTION_PREFIX):
        return False
    return workload_id in [w.strip() for w in text[len(ASSUMPTION_PREFIX):].split(";", 1)[0].split(",")]


def _same_family(provider: str, aws_model_id: str) -> bool:
    model = CRIS_PREFIX.sub("", aws_model_id)
    return (provider == "openai" and model.startswith("openai.gpt-") and not model.startswith("openai.gpt-oss")) \
        or (provider == "anthropic" and model.startswith("anthropic.claude"))


def _row_for(workload_id: str, plan_row: dict, candidates: list[dict]) -> dict | None:
    if len(candidates) == 1:
        return candidates[0]
    mantle = [r for r in candidates if str(r.get("migration_path", "")).startswith("mantle_")]
    runtime = [r for r in candidates if r not in mantle]
    chosen = [r for r in mantle if r.get("mantle_requirement") in plan_row["mantle_requests"]
              or (isinstance(r.get("mantle_requirement"), dict) and r["mantle_requirement"].get("source") == "catalog"
                  and r["mantle_requirement"].get("workload_id") == workload_id)]
    if len(chosen) > 1:
        chosen = [r for r in chosen if r.get("migration_path") in
                  _mantle_paths(plan_row["provider"], plan_row["source_api"], str(r.get("mantle_selector")))]
    chosen = chosen or [r for r in runtime if _names(r, workload_id)]
    return chosen[0] if len(chosen) == 1 else None


def _check_endpoint(block: dict, plan_row: dict, row: dict, row_workloads: list[str], design: dict, errors: list) -> None:
    label = block["workload_id"]
    requests = plan_row["mantle_requests"]
    path = str(row.get("migration_path", ""))
    if path.startswith("mantle_"):
        selector, req = row.get("mantle_selector"), row.get("mantle_requirement")
        if "endpoint_assumption" in row:
            _err(errors, "mantle_row_assumption", f"{label}: a Mantle row carries no endpoint_assumption")
        if selector not in MANTLE_SELECTORS or not isinstance(req, dict) or req.get("selector") != selector:
            _err(errors, "mantle_selector", f"{label}: a Mantle row needs mantle_selector and a mantle_requirement with the same selector")
            return
        if set(req) - {"workload_id", "selector", "source", "evidence", "region"}:
            _err(errors, "mantle_requirement_keys", f"{label}: unknown mantle_requirement keys {sorted(set(req) - {'workload_id', 'selector', 'source', 'evidence', 'region'})}")
        if ("region" in req) != (selector == "in_region_processing"):
            _err(errors, "mantle_requirement_region", f"{label}: region is present iff the selector is in_region_processing")
        if (req.get("source") == "catalog") != (selector == "mantle_only_model_or_api"):
            _err(errors, "mantle_requirement_source", f"{label}: source catalog iff the selector is mantle_only_model_or_api")
        if req.get("source") == "catalog":
            if not req.get("evidence"):
                _err(errors, "mantle_requirement_evidence", f"{label}: a catalog requirement names the catalog row as evidence")
        elif req not in requests:
            _err(errors, "mantle_requirement_unrecorded", f"{label}: mantle_requirement must copy a Clarify mantle_requirements entry for this workload")
        elif path not in _mantle_paths(plan_row["provider"], plan_row["source_api"], selector):
            _err(errors, "mantle_path_api", f"{label}: {path} does not keep the source API {plan_row['source_api']!r} or serve {selector} for a {plan_row['provider']} model")
        return
    if "mantle_selector" in row or "mantle_requirement" in row:
        _err(errors, "runtime_row_selector", f"{label}: a non-Mantle row carries no mantle_selector or mantle_requirement")
    lane = plan_row["mantle"]
    if lane["lane"] == "mantle" and _same_family(plan_row["provider"], str(row.get("aws_model_id", ""))):
        _err(errors, "mantle_requirement_unhonored", f"{label}: the recorded {lane['selector']} requirement has a Mantle path for this "
             f"same-protocol target; write {lane['mantle_path']} with that mantle_requirement instead of disclosing it")
    api = row.get("required_client_api")
    if path == "runtime_openai_cris" and plan_row["source_api"] in ("responses", "chat_completions") and api not in (plan_row["source_api"], "converse"):
        _err(errors, "client_api_changed", f"{label}: the source calls {plan_row['source_api']}; required_client_api {api!r} changes it without a Converse-only need")
    if path == "runtime_messages" and plan_row["source_api"] not in (None, "messages", "framework"):
        _err(errors, "client_api_changed", f"{label}: runtime_messages is for an Anthropic Messages source, not {plan_row['source_api']!r}")
    expected = ASSUMPTION.format(ids=", ".join(row_workloads))
    if row.get("endpoint_assumption") != expected:
        _err(errors, "endpoint_assumption", f"{label}: endpoint_assumption must be exactly: {expected}")
    gaps = " ".join(str(g) for g in row.get("capability_gaps") or [])
    for req in requests:
        if req["selector"] == "in_region_processing":
            if CRIS_PREFIX.match(str(row.get("aws_model_id", ""))) and not design["regional_warnings"]:
                _err(errors, "in_region_unhonored", f"{label}: in_region_processing on a CRIS id needs a regional_warnings entry")
        elif req["selector"] not in gaps:
            _err(errors, "selector_not_disclosed", f"{label}: the recorded {req['selector']} requirement stays on bedrock-runtime; name it in capability_gaps")


def _check_gateway_disclosed(block: dict, row: dict, capability_gaps: list[dict], errors: list) -> None:
    gaps = " ".join(str(g) for g in row.get("capability_gaps") or [])
    for gap in capability_gaps:
        if gap["gateway"] and block["workload_id"] in gap["workload_ids"] and gap["gateway"] not in gaps:
            _err(errors, "gateway_not_disclosed", f"{block['workload_id']}: {gap['detail']} ({gap['kind']}); name {gap['gateway']} in capability_gaps")


def _check_retention(design: dict, bedrock_rows: list[dict], mode: str, errors: list) -> None:
    """Enforce the ZDR eligibility gate (ai-model-lifecycle.md § Data-retention eligibility).
    FAIL CLOSED: an unread or `unknown` mode is never ZDR, so no row or rollup may assert it. Under
    mode `none`, a retention-requiring target (a Covered Model, or a general OpenAI model that is
    none-capable only after the OpenAI ZDR opt-in — `_requires_retention`) can never be a plain
    zdr_enforced: it is trusted_program_exception (naming the program) or excluded_retention_required
    (recommend_stay + a named retention gap). Only a genuinely none-capable target (gpt-oss, a
    pre-Fable Claude model, Nova/Titan, …) is zdr_enforced."""
    top = design["ai_architecture"].get("retention_posture")
    zdr_values = ("zdr_enforced", "trusted_program_exception", "excluded_retention_required")
    # A trusted_program_exception must name a real program, not merely "retention".
    program_tokens = ("zdr", "psp", "efs", "edc", "trusted access", "trusted-access")
    if mode == "none":
        for row in bedrock_rows:
            label = f"{row.get('source_model_id')}->{row.get('aws_model_id')}"
            posture = row.get("retention_posture")
            if posture not in zdr_values:
                _err(errors, "retention_posture_required", f"{label}: data_retention_mode is none, so retention_posture must be "
                     "zdr_enforced, trusted_program_exception, or excluded_retention_required")
                continue
            if _never_zdr(row.get("aws_model_id")) and posture != "excluded_retention_required":
                _err(errors, "retention_never_zdr", f"{label}: ZDR is never available for this model, not even via a trusted "
                     f"program; under mode none it can only be excluded_retention_required (recommend_stay), never {posture}")
                continue
            if posture == "zdr_enforced" and _requires_retention(row.get("aws_model_id")):
                _err(errors, "retention_zdr_on_covered", f"{label}: this target is not none-capable on its own (a Covered Model, or a "
                     "general OpenAI model that reaches none only via the OpenAI ZDR opt-in); mark it trusted_program_exception "
                     "(name the program) or excluded_retention_required (recommend_stay), never zdr_enforced")
            gaps = " ".join(str(g) for g in row.get("capability_gaps") or []).lower()
            if posture == "excluded_retention_required":
                if row.get("honest_assessment") != "recommend_stay":
                    _err(errors, "retention_excluded_assessment", f"{label}: an excluded_retention_required row is recommend_stay "
                         "(its only viable model cannot meet the required mode none)")
                if "retention" not in gaps:
                    _err(errors, "retention_gap_undisclosed", f"{label}: name the retention block in capability_gaps")
            if posture == "trusted_program_exception" and not any(k in gaps for k in program_tokens):
                _err(errors, "retention_exception_undisclosed", f"{label}: name the trusted program (OpenAI ZDR / PSP / EFS / EDC) "
                     "in capability_gaps — the word 'retention' alone is not a program")
        order = ("excluded_retention_required", "trusted_program_exception", "zdr_enforced")
        expected = next((p for p in order if any(r.get("retention_posture") == p for r in bedrock_rows)), None)
        if top != expected:
            _err(errors, "retention_rollup", f"ai_architecture.retention_posture must be {expected!r} (the strongest row posture under mode none)")
    else:
        for row in bedrock_rows:
            posture = row.get("retention_posture")
            if posture in zdr_values:
                _err(errors, "retention_posture_unrequested", f"{row.get('source_model_id')}->{row.get('aws_model_id')}: "
                     f"data_retention_mode is {mode!r}, not none, so retention_posture cannot be {posture!r} "
                     "(ZDR is never asserted on an unread or non-none mode)")
        if top in zdr_values:
            _err(errors, "retention_rollup", f"ai_architecture.retention_posture {top!r} asserts ZDR, but data_retention_mode is {mode!r}, not none")
        elif any(r.get("retention_posture") == "aws_review_required" for r in bedrock_rows) and top != "aws_review_required":
            _err(errors, "retention_rollup", "ai_architecture.retention_posture must be aws_review_required when a row discloses it")


def _read_json(path: Path, code: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise DesignInputError(f"{code}_not_found", str(path))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
        raise DesignInputError(f"{code}_unreadable", f"{path}: {exc}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "check", "preferences"))
    parser.add_argument("run_dir", type=Path, help="the $MIGRATION_DIR holding ai-workload-profile.json and preferences.json")
    args = parser.parse_args(argv)
    try:
        if args.command != "preferences":
            profile = _read_json(args.run_dir / "ai-workload-profile.json", "profile")
            validator.validate_profile(profile)
        prefs = _read_json(args.run_dir / "preferences.json", "preferences")
        if not isinstance(prefs, dict):
            raise DesignInputError("preferences_unreadable", "preferences.json must be a JSON object")
        if args.command == "preferences":
            result = check_preferences(prefs)
        elif args.command == "plan":
            result = build_plan(profile, prefs)
        else:
            result = check_design(_read_json(args.run_dir / "aws-design-ai.json", "design"), profile, prefs)
    except validator.ProfileRejected as exc:
        result = {"ok": False, "error": f"profile_{exc.code}", "detail": exc.detail}
    except DesignInputError as exc:
        result = {"ok": False, "error": exc.code, "detail": exc.detail}
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
