#!/usr/bin/env python3
"""Read-only OpenRouter usage capture for bedrock-migration-assessment: the only code that touches the management key."""
from __future__ import annotations

import importlib.util
import json
import re
import sys
import types
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    written = sys.dont_write_bytecode
    sys.dont_write_bytecode = True  # no __pycache__ inside references/vendored/, which the parity gate scans
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = written
    return module


# Key reading, the allowlist, HTTP, key deletion, probe, capture, and summarize live in the shared capture module;
# this script adds only the merge into the neutral profile. Patch `opener` and `sleep` on `capture`, not here.
capture = _load(f"{__name__}_capture", SKILL_ROOT / "references" / "vendored" / "usage" / "openrouter_capture.py")
globals().update({k: v for k, v in vars(capture).items()
                  if not k.startswith("__") and k not in ("annotations", "opener", "sleep", "main") and not isinstance(v, types.ModuleType)})


def _sibling(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(file))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GOOGLE_SERVICE = {"google vertex": "vertex_ai", "google ai studio": "gemini_api"}
GEMINI_VERSION_SUFFIX = re.compile(r"-(?:latest|preview|exp)(?:-[0-9][0-9-]*)?$|-[0-9]+$")


def normalize_gemini(model: str) -> str:
    """discover-app-code.md Step 4: drop only version suffixes; -lite, -thinking, -image, -live, and -tts stay part of the model."""
    while True:
        shorter = GEMINI_VERSION_SUFFIX.sub("", model)
        if shorter == model or shorter in ("gemini", ""):
            return model
        model = shorter


def _source_of(row: dict) -> tuple[str, str, str] | None:
    """(provider, source_service, normalized model) by the scan's OpenRouter prefix rules, or None when the source is not established."""
    prefix, _, name = row["model"].partition("/")
    if not name:
        return None
    if prefix in ("openai", "anthropic"):
        return prefix, f"{prefix}_api", name.lower()
    if prefix == "google":
        service = GOOGLE_SERVICE.get((row.get("provider_name") or "").lower())
        name = name.lower()
        return ("google", service, normalize_gemini(name) if name.startswith("gemini-") else name) if service else None
    return None


def _references(upstream: dict, key: tuple[str, str], sources: list[dict]) -> bool:
    """Whether a gateway upstream resolves to this source, by the validator's rule for service-less upstreams."""
    if "source_service" in upstream:
        return (upstream["provider"], upstream["source_service"]) == key
    return upstream["provider"] == key[0] and sum(s["provider"] == key[0] for s in sources) == 1


def cmd_merge(args) -> int:
    usage = json.loads(args.usage.read_text())
    profile = json.loads(args.profile.read_text())
    gateway = next((g for g in profile["gateways"] if g["product"] == "openrouter"), None)
    if gateway is None or gateway["upstream_evidence"] != "observed":
        print("GATEWAY_NOT_OBSERVED: the profile has no OpenRouter gateway with observed upstreams; usage models were not merged")
        return 5
    resolved = [(row, _source_of(row)) for row in usage["usage_by_model"]]
    skipped = sorted(row["model"] for row, src in resolved if src is None)
    family_of = _sibling("bma_openai_usage_for_openrouter", "openai-usage.py").model_family
    days = usage["metadata"]["window_days"]
    touched: set[tuple[str, str]] = set()
    merged: list[str] = []
    for row, src in resolved:
        if src is None:
            continue
        provider, service, model = src
        key = (provider, service)
        source = next((s for s in profile["ai_sources"] if (s["provider"], s["source_service"]) == key), None)
        if source is None or not any(_references(u, key, profile["ai_sources"]) for u in gateway["upstreams"]):
            skipped.append(row["model"])
            continue
        entry = {"provenance": "usage_api", "confidence": "high",
                 "detail": f"OpenRouter usage API: {row['requests']} requests as {row['model']} in the last {days} days"}
        obs = next((o for o in source["model_observations"] if o["normalized_model"] == model), None)
        if obs is None:
            source["model_observations"].append({"normalized_model": model, "raw_model": row["model"], "model_family": family_of(model), "evidence": [entry]})
        elif entry not in obs["evidence"]:
            obs["evidence"].append(entry)
        source["model_evidence"] = "observed"
        source["models"] = sorted({o["normalized_model"] for o in source["model_observations"]})
        source["model_families"] = sorted({o["model_family"] for o in source["model_observations"]})
        touched.add(key)
        merged.append(row["model"])
    if not merged:
        print(f"SOURCE_NOT_ESTABLISHED: {', '.join(sorted(skipped))}; no usage model was merged")
        return 5
    for key in touched:
        source = next(s for s in profile["ai_sources"] if (s["provider"], s["source_service"]) == key)
        by_family: dict[str, list] = {}
        for o in source["model_observations"]:
            by_family.setdefault(o["model_family"], []).append(o["normalized_model"])
        families = [{"family": f, "model_evidence": source["model_evidence"], "models": sorted(ms)} for f, ms in sorted(by_family.items())]
        for gw in profile["gateways"]:
            for upstream in gw["upstreams"]:
                if _references(upstream, key, profile["ai_sources"]):
                    upstream["model_families"] = families
    validator = _sibling("bma_validator_for_openrouter", "validate-ai-profile.py")
    try:
        validator.validate_profile(profile)
    except validator.ProfileRejected as err:
        print(f"MERGE_INVALID: {err}")
        return 6
    args.profile.write_text(json.dumps(profile, indent=2) + "\n")
    print(json.dumps({"merged_models": sorted(merged), "not_merged": sorted(skipped)}))
    return 0



def main(argv: list[str] | None = None) -> int:
    ap, sub, commands = capture.build_parser(__doc__)
    p = sub.add_parser("merge")
    p.add_argument("--usage", type=Path, required=True)
    p.add_argument("--profile", type=Path, required=True)
    commands["merge"] = cmd_merge
    args = ap.parse_args(argv)
    return commands[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
