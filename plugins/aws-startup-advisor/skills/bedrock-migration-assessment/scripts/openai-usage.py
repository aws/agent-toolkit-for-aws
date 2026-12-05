#!/usr/bin/env python3
"""Read-only OpenAI Admin usage capture for bedrock-migration-assessment: the only code that touches the Admin key."""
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
capture = _load(f"{__name__}_capture", SKILL_ROOT / "references" / "vendored" / "usage" / "openai_capture.py")
globals().update({k: v for k, v in vars(capture).items()
                  if not k.startswith("__") and k not in ("annotations", "opener", "sleep", "main") and not isinstance(v, types.ModuleType)})


def model_family(model: str) -> str:
    """Step 4 family rule of discover-app-code.md."""
    base = model.split(":")[1] if model.startswith("ft:") and ":" in model[3:] else model
    for prefix, family in (("gpt-", "gpt"), ("o1", "o_series"), ("o3", "o_series"), ("o4", "o_series"), ("claude-", "claude"),
                           ("gemini-", "gemini"), ("text-embedding-", "embedding")):
        if base.startswith(prefix):
            return family
    return re.match(r"[a-z][a-z0-9]*", base).group(0) if re.match(r"[a-z]", base) else "other"


def cmd_merge(args) -> int:
    usage = json.loads(args.usage.read_text())
    profile = json.loads(args.profile.read_text())
    days = usage["metadata"]["window_days"]
    seen: dict[str, int] = {}
    raw: dict[str, str] = {}
    for row in usage["usage_by_model"]:
        model = row["model"].lower()
        if model != "unknown-model":
            seen[model] = seen.get(model, 0) + row["num_model_requests"]
            raw.setdefault(model, row["model"])
    if not seen:
        print("NOTHING_TO_MERGE")
        return 0
    for gateway in profile["gateways"]:
        for upstream in gateway["upstreams"]:
            if upstream["provider"] == "openai" and upstream.get("source_service", "openai_api") == "openai_api":
                print(f"GATEWAY_UPSTREAM_CONFLICT: openai/openai_api is an upstream of {gateway['product']}; usage models were not merged")
                return 5
    source = next((s for s in profile["ai_sources"] if (s["provider"], s["source_service"]) == ("openai", "openai_api")), None)
    if source is None:
        source = {"provider": "openai", "source_service": "openai_api", "model_families": [], "model_evidence": "observed", "models": [], "model_observations": []}
        profile["ai_sources"].append(source)
    for model, requests in sorted(seen.items()):
        entry = {"provenance": "usage_api", "confidence": "high", "detail": f"OpenAI usage API: {requests} requests in the last {days} days"}
        obs = next((o for o in source["model_observations"] if o["normalized_model"] == model), None)
        if obs is None:
            source["model_observations"].append({"normalized_model": model, "raw_model": raw[model], "model_family": model_family(model), "evidence": [entry]})
        elif entry not in obs["evidence"]:
            obs["evidence"].append(entry)
    source["model_evidence"] = "observed"
    source["models"] = sorted({o["normalized_model"] for o in source["model_observations"]})
    source["model_families"] = sorted({o["model_family"] for o in source["model_observations"]})
    spec = importlib.util.spec_from_file_location("bma_validator", Path(__file__).with_name("validate-ai-profile.py"))
    validator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(validator)
    try:
        validator.validate_profile(profile)
    except validator.ProfileRejected as err:
        print(f"MERGE_INVALID: {err}")
        return 6
    args.profile.write_text(json.dumps(profile, indent=2) + "\n")
    print(json.dumps({"merged_models": sorted(seen)}))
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
