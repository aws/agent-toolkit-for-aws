# preflight_bedrock.py
"""Bedrock fail-fast preflight: authorization, region/model availability, quota.

Usage:
  python preflight_bedrock.py --region <r> --target <id>=<api> [--target ...] [--dataset-size N]
  python preflight_bedrock.py --region <r> --models <id,id,...> [--runtime-api <api>] [--dataset-size N]
  python preflight_bedrock.py --check-lanes <aws-design-ai.json>
  python preflight_bedrock.py --resume-runtime-api <run-context.json> --design <aws-design-ai.json>
Prints a JSON verdict to stdout; exit 0 if all models pass, 1 otherwise.
Always prints JSON — including for missing credentials / bad region — so the
caller can parse the verdict instead of a traceback. On failure the top level
carries `reason`/`detail`/`failing_models` lifted from the first failing model.
Each model is probed on the API ITS OWN design row selected. `--target ID=API`
carries that per-row API (`bedrock_models[].required_client_api`): `converse`,
`responses` / `chat_completions` for the runtime OpenAI-compatible APIs,
`messages` for the runtime Anthropic Messages API, or `invoke` for an embedding
row. A row whose API is missing or unknown fails CLOSED (`reason:
unknown_runtime_api`) before any probe runs — a mixed plan (Claude Messages
primary + GPT Chat or Nova Converse secondary) must never send every target to
one endpoint. `--models` + `--runtime-api` is the legacy single-API form and
applies that one API to every listed id (`converse` when omitted).
`--check-lanes` reads the design's `bedrock_models[]` rows and stops with
`reason: unsupported_lane` when any row's `migration_path` is a deferred lane
(`mantle_messages`, the Workspaces selector's Anthropic-SDK-on-Mantle route);
run it before preflight or any Phase C dispatch.
`--resume-runtime-api` is B4's resume gate for a `runtime_openai_cris` plan that records
no API: the saved `resolved_runtime_api` is reused (exit 0) only when the saved
`assess_design_sha256` and `target_models` identity still match the current design;
otherwise (exit 1) the current row's API is resolved BEFORE any probe, so a cached
`messages` answer never sends a new GPT row to the Anthropic endpoint and a stale
`responses` answer never overrides a Chat Completions source.
Embedding models (which don't speak Converse) go via InvokeModel with their
family's request body. Bare OpenAI proprietary GPT ids are the bedrock-mantle
form and are probed via the OpenAI Responses API on that endpoint; GPT-6 Astra
(us./global.), GPT-5.6 Terra and Luna (us./in./global.) and GPT-5.6 Sol
(us./global.) CRIS ids are bedrock-runtime targets and take the selected
runtime API probe.
Probe output budgets and cost depend on the selected API.
"""
import argparse, json, sys


def _load_model_access_probe():
    """Import the sibling model_access_probe.py (the shared per-model access-probe),
    also when this file is loaded by path from another skill's tests (its directory
    is then not on sys.path). model_access_probe.py is the canonical shared module
    (skills/shared/ai/) vendored byte-identically next to this file; it carries all
    the per-model probe/classify/endpoint-selection logic this preflight orchestrates."""
    import importlib.util
    import sys as _sys
    from pathlib import Path as _Path
    if "model_access_probe" in _sys.modules:
        return _sys.modules["model_access_probe"]
    path = _Path(__file__).resolve().with_name("model_access_probe.py")
    spec = importlib.util.spec_from_file_location("model_access_probe", path)
    module = importlib.util.module_from_spec(spec)
    _sys.modules["model_access_probe"] = module
    spec.loader.exec_module(module)
    return module


model_access_probe = _load_model_access_probe()
# The shared model_catalog this preflight and the probe both read (same module object).
model_catalog = model_access_probe.model_catalog

# Re-export the shared per-model access-probe API into this module's namespace, so
# `preflight_bedrock.<name>` (used throughout the test suite) and the bare-name calls
# in probe_target/main below resolve to the single shared implementation. Behavior is
# unchanged: these names moved to model_access_probe.py verbatim.
classify_invoke_error = model_access_probe.classify_invoke_error
is_embedding_model = model_access_probe.is_embedding_model
_base_model_id = model_access_probe._base_model_id
is_image_model = model_access_probe.is_image_model
create_bedrock_control_client = model_access_probe.create_bedrock_control_client
probe_image_model = model_access_probe.probe_image_model
is_mantle_model = model_access_probe.is_mantle_model
normalize_api_path = model_access_probe.normalize_api_path
create_openai_client = model_access_probe.create_openai_client
probe_runtime_openai_model = model_access_probe.probe_runtime_openai_model
create_messages_client = model_access_probe.create_messages_client
probe_runtime_messages_model = model_access_probe.probe_runtime_messages_model
classify_mantle_error = model_access_probe.classify_mantle_error
probe_mantle_model = model_access_probe.probe_mantle_model
_embed_request_body = model_access_probe._embed_request_body
probe_model = model_access_probe.probe_model


RUNTIME_APIS = ("converse", "responses", "chat_completions", "messages", "invoke")

# Execution lanes Design may emit that this skill has no preflight, evaluation or
# rewrite route for. `mantle_messages` is the Anthropic SDK on the bedrock-mantle
# `/anthropic` endpoint, recorded only with the `workspaces` mantle selector; its
# bare Claude id must not be probed on runtime `/anthropic`, labelled Converse, or
# granted runtime IAM. The lane is deferred, not implemented here.
UNSUPPORTED_LANES = {
    "mantle_messages": {
        "lane": "Mantle Messages (Anthropic SDK on https://bedrock-mantle.{region}.api.aws/anthropic)",
        "selector": "workspaces",
    },
}


def unsupported_lane_stop(rows: list, migration_path: str | None = None) -> dict | None:
    """Pure: structured stop when any design row (or the plan-level path) selects a
    lane this skill does not execute. `rows` are `bedrock_models[]` dicts; each may
    carry `migration_path`, `mantle_selector` and `aws_model_id`. Returns None when
    every lane is supported."""
    hits = []
    for row in rows:
        path = row.get("migration_path") or migration_path
        if path in UNSUPPORTED_LANES:
            hits.append({"aws_model_id": row.get("aws_model_id"), "migration_path": path,
                         "mantle_selector": row.get("mantle_selector")
                         or UNSUPPORTED_LANES[path]["selector"]})
    if not hits and migration_path in UNSUPPORTED_LANES and not rows:
        hits.append({"aws_model_id": None, "migration_path": migration_path,
                     "mantle_selector": UNSUPPORTED_LANES[migration_path]["selector"]})
    if not hits:
        return None
    path = hits[0]["migration_path"]
    info = UNSUPPORTED_LANES[path]
    selectors = sorted({h["mantle_selector"] for h in hits if h["mantle_selector"]})
    return {
        "ok": False,
        "reason": "unsupported_lane",
        "lane": path,
        "lane_status": "deferred",
        "lane_description": info["lane"],
        "mantle_selector": selectors[0] if len(selectors) == 1 else selectors,
        "failing_models": [h["aws_model_id"] for h in hits],
        "rows": hits,
        "detail": (
            f"migration_path '{path}' selects the deferred {info['lane']} execution lane "
            f"(Design records it only for the '{info['selector']}' mantle selector; this plan's "
            f"selector: {', '.join(selectors) or 'absent'}). llm-to-bedrock has no preflight, "
            f"evaluation or rewrite route for that lane: do not run the B4 preflight, do not "
            f"dispatch Phase C, and do not generate runtime IAM for the bare Claude id. Stop "
            f"and tell the user the lane is not yet supported; re-run Design without the "
            f"Workspaces requirement to take the supported runtime_messages route."),
    }


def check_lanes(design_path: str) -> int:
    """CLI entry for the lane gate: read aws-design-ai.json, print JSON, exit 1 on stop."""
    try:
        with open(design_path, encoding="utf-8") as fh:
            design = json.load(fh)
    except (OSError, ValueError) as e:
        print(json.dumps({"ok": False, "reason": "design_unreadable",
                          "detail": f"{type(e).__name__}: {e}"}, indent=2))
        return 1
    arch = design.get("ai_architecture", {}) if isinstance(design, dict) else {}
    rows = arch.get("bedrock_models") or []
    plan_path = (arch.get("code_migration") or {}).get("migration_path")
    stop = unsupported_lane_stop(rows, plan_path)
    if stop is not None:
        print(json.dumps(stop, indent=2))
        return 1
    print(json.dumps({"ok": True, "reason": "lanes_supported",
                      "models": [r.get("aws_model_id") for r in rows],
                      "detail": "Every bedrock_models[] row is on an execution lane this skill supports."},
                     indent=2))
    return 0


def design_row_identity(rows: list) -> list[tuple[str, str]]:
    """Pure: the (source model, aws_model_id) identity of every design row, in row order.
    Accepts the design's `source_model_id` spelling and run-context's `source_model`."""
    return [(str(r.get("source_model") or r.get("source_model_id") or ""),
             str(r.get("aws_model_id") or "")) for r in rows]


def resume_runtime_api(saved_context: dict | None, design_sha256: str, rows: list) -> dict:
    """Pure: decide whether B4 may REUSE the saved `resolved_runtime_api` on a resume
    without asking again, or must resolve the current API before any probe.

    The saved answer belongs to the design it was given for. It is reused only when it
    exists AND the saved identity still matches the current inputs: `assess_design_sha256`
    equals the sha256 of the current `aws-design-ai.json`, and the saved `target_models`
    (source_model, aws_model_id) pairs equal the current `bedrock_models[]` rows. A changed
    design, a different source model, a different target id, or a saved context without
    the field all return `ok: false` — a cached `messages` answer must never send a new
    GPT row to the Anthropic endpoint, and a stale `responses` answer must never override
    a Chat Completions source. C0's own identity check runs later; this gate is what
    keeps B4's probes from dispatching on the previous design's answer first."""
    if not saved_context:
        return {"ok": False, "reason": "no_saved_context",
                "detail": "No saved run-context.json: resolve the current row's API before B4 probes."}
    saved_api = saved_context.get("resolved_runtime_api")
    if not saved_api:
        return {"ok": False, "reason": "no_saved_runtime_api",
                "detail": "Saved run-context records no resolved_runtime_api; resolve it now."}
    mismatches = []
    saved_sha = saved_context.get("assess_design_sha256")
    if saved_sha != design_sha256:
        mismatches.append(f"assess_design_sha256 saved={saved_sha!r} current={design_sha256!r}")
    saved_rows = design_row_identity(saved_context.get("target_models") or [])
    current_rows = design_row_identity(rows)
    if saved_rows != current_rows:
        mismatches.append(f"target_models saved={saved_rows!r} current={current_rows!r}")
    if mismatches:
        return {"ok": False, "reason": "saved_identity_mismatch", "mismatches": mismatches,
                "detail": ("Saved resolved_runtime_api belongs to a different design/source/target; "
                           "resolve the current row's API before B4 probes (C0 will archive per its table).")}
    return {"ok": True, "reason": "saved_identity_match", "resolved_runtime_api": saved_api,
            "detail": "Saved design, source and target identity match; reuse without asking."}


def check_resume_runtime_api(run_context_path: str, design_path: str) -> int:
    """CLI entry for the B4 resume gate: print JSON, exit 0 when the saved API may be
    reused, 1 when the current API must be resolved first."""
    import hashlib
    try:
        with open(design_path, "rb") as fh:
            design_bytes = fh.read()
        design = json.loads(design_bytes.decode("utf-8"))
    except (OSError, ValueError) as e:
        print(json.dumps({"ok": False, "reason": "design_unreadable",
                          "detail": f"{type(e).__name__}: {e}"}, indent=2))
        return 1
    saved = None
    try:
        with open(run_context_path, encoding="utf-8") as fh:
            saved = json.load(fh)
    except FileNotFoundError:
        saved = None
    except (OSError, ValueError) as e:
        print(json.dumps({"ok": False, "reason": "run_context_unreadable",
                          "detail": f"{type(e).__name__}: {e}"}, indent=2))
        return 1
    arch = design.get("ai_architecture", {}) if isinstance(design, dict) else {}
    rows = arch.get("bedrock_models") or []
    verdict = resume_runtime_api(saved if isinstance(saved, dict) else None,
                                 hashlib.sha256(design_bytes).hexdigest(), rows)
    print(json.dumps(verdict, indent=2))
    return 0 if verdict["ok"] else 1


def parse_targets(specs: list[str]) -> tuple[list[tuple[str, str]], dict | None]:
    """Pure: parse `--target ID=API` specs into (model_id, api) pairs.

    Fails CLOSED: a spec without `=API`, or with an API outside RUNTIME_APIS, returns a
    structured verdict and no pairs, so the caller probes nothing on a guessed endpoint.
    `invoke` is accepted only for embedding and image ids (the chat lanes never use raw Invoke)."""
    pairs: list[tuple[str, str]] = []
    bad: list[tuple[str, str]] = []
    for spec in specs:
        for item in spec.split(","):
            item = item.strip()
            if not item:
                continue
            model_id, sep, api = item.rpartition("=")
            if not sep or not model_id:
                bad.append((item, "<missing>"))
                continue
            api = api.strip()
            model_id = model_id.strip()
            if api not in RUNTIME_APIS or (api == "invoke" and not (is_embedding_model(model_id) or is_image_model(model_id))):
                bad.append((model_id, api))
                continue
            pairs.append((model_id, api))
    if bad:
        return [], {
            "ok": False, "reason": "unknown_runtime_api",
            "failing_models": [m for m, _ in bad],
            "detail": (
                "Every --target must be <aws_model_id>=<required_client_api> with the API from "
                "that row (converse | responses | chat_completions | messages; invoke only for an "
                "embedding or image id). Unknown or missing: "
                + ", ".join(f"{m}={a}" for m, a in bad)
                + ". Preflight fails closed rather than probing a guessed endpoint; resolve the "
                  "row's API in the saved plan first."),
        }
    return pairs, None


def aggregate_failure(results: list) -> dict:
    """Pure: lift the first failing model's reason/detail to the top level so the
    orchestrator can branch on a single top-level `reason` (its documented contract)."""
    failing = [r for r in results if not r["ok"]]
    if not failing:
        return {}
    return {"reason": failing[0]["reason"], "detail": failing[0]["detail"],
            "failing_models": [r["model_id"] for r in failing]}


def quota_rpm(quotas: list, model_id: str) -> int | None:
    """Best-effort on-demand requests-per-minute quota for this model from a
    pre-fetched quota list; None if no match. Quota names follow the form
    'On-demand model inference requests per minute for <Model Display Name>',
    so we match per-minute inference quotas whose name shares a token with the
    model id (e.g. 'claude', 'nova', 'titan')."""
    tokens = [t for t in model_id.lower().replace(":", ".").split(".") if t]
    name_tokens = set()
    for t in tokens:
        name_tokens.update(p for p in t.split("-") if p and not p.isdigit())
    lowest = None
    for q in quotas:
        name = q.get("QuotaName", "").lower()
        if "per minute" not in name or "request" not in name:
            continue
        if not any(tok in name for tok in name_tokens):
            continue
        v = int(q.get("Value", 0))
        lowest = v if lowest is None else min(lowest, v)
    return lowest


def fetch_bedrock_quotas(region: str) -> list:
    """Fetch all Bedrock service quotas once; empty list on any failure."""
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError
    try:
        sq = boto3.client("service-quotas", region_name=region)
        quotas = []
        for page in sq.get_paginator("list_service_quotas").paginate(ServiceCode="bedrock"):
            quotas.extend(page.get("Quotas", []))
        return quotas
    except (BotoCoreError, ClientError):
        return []


def probe_target(client, model_id: str, api: str, region: str, quotas: list,
                 dataset_size: int, accepted_image_lifecycle: frozenset = frozenset()) -> dict:
    """Probe ONE target on ITS OWN selected API and attach its quota notes."""
    if is_mantle_model(model_id):
        verdict = probe_mantle_model(model_id, region)
        verdict["model_id"] = model_id
        # Mantle enforces per-model input/output TPM quotas and has no RPM
        # quota, so an RPM-derived pacing warning would be meaningless here.
        verdict["rpm_quota"] = None
        verdict["quota_note"] = (
            "Mantle quotas are per-model input/output tokens per minute; there is no RPM "
            "quota. Pace on token throughput, and note that prompt-cached input tokens are "
            "exempt from the input-TPM quota.")
        if model_id.lower() == "openai.gpt-6-astra":
            verdict["quota_note"] = (
                f"Verify Astra's mantle quotas in the target account and {region}. "
                "Do not assume GPT-5.6's cached-input quota exemption or RPM rules "
                "apply; Astra's documented 10x output burndown is runtime-specific.")
        return verdict
    # Embedding ids never speak a chat API; they are always probed via InvokeModel
    # (probe_model), whatever API their row or the plan carries.
    if is_embedding_model(model_id):
        verdict = probe_model(client, model_id)
    elif api == "invoke" and is_image_model(model_id):
        # An image row is checked on the control plane; a real probe would be a billed image.
        verdict = probe_image_model(model_id, region,
                                    lifecycle_accepted=_base_model_id(model_id) in accepted_image_lifecycle)
    elif api == "messages":
        verdict = probe_runtime_messages_model(model_id, region)
    elif api in ("responses", "chat_completions") and ".openai.gpt-" in model_id \
            and "gpt-oss" not in model_id:
        verdict = probe_runtime_openai_model(model_id, region, api)
    else:
        verdict = probe_model(client, model_id)
    verdict["selected_api"] = api
    rpm = quota_rpm(quotas, model_id)
    verdict["model_id"] = model_id
    verdict["rpm_quota"] = rpm
    if model_id.rsplit("/", 1)[-1] in ("us.openai.gpt-6-astra", "global.openai.gpt-6-astra"):
        verdict["quota_note"] = (
            "Astra runtime TPM usage = input tokens + 10 * output tokens. "
            "Check the selected CRIS profile's token quota; an RPM check alone "
            "does not establish throughput capacity.")
    if rpm is not None and dataset_size > rpm:
        verdict["quota_warning"] = (
            f"Dataset ({dataset_size}) exceeds ~{rpm} RPM quota — "
            f"Eval will pace with backoff and may be slow. This is a best-effort RPM "
            f"read for pacing the eval, not a quota verdict; for whether the account's "
            f"quota covers the measured peak traffic, run the quota check "
            f"(bedrock-migration-assessment/references/checks/quota-check.md).")
    return verdict


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--models", help="comma-separated model ids (legacy single-API form)")
    group.add_argument("--target", action="append", default=[],
                       help="<aws_model_id>=<required_client_api>; repeat per design row")
    group.add_argument("--check-lanes", metavar="AWS_DESIGN_AI_JSON",
                       help="stop with reason unsupported_lane when any bedrock_models[] row "
                            "selects a deferred lane (mantle_messages); probes nothing")
    group.add_argument("--resume-runtime-api", metavar="RUN_CONTEXT_JSON",
                       help="B4 resume gate: exit 0 and print the saved resolved_runtime_api "
                            "only when the saved assess_design_sha256 and target_models still "
                            "match --design; exit 1 (reason saved_identity_mismatch / "
                            "no_saved_context) when the current API must be resolved first")
    ap.add_argument("--design", metavar="AWS_DESIGN_AI_JSON",
                    help="current aws-design-ai.json for --resume-runtime-api")
    ap.add_argument("--dataset-size", type=int, default=0)
    ap.add_argument("--accept-image-lifecycle", action="append", default=[], metavar="AWS_MODEL_ID",
                    help="an image row's id the user chose to keep although Bedrock does not report it as "
                         "ACTIVE; repeat per row. Without it such a row fails with image_model_not_active")
    ap.add_argument("--runtime-api",
                    choices=["converse", "responses", "chat_completions", "messages"],
                    default="converse",
                    help="API applied to every --models id (ignored with --target)")
    args = ap.parse_args(argv)

    if args.check_lanes:
        return check_lanes(args.check_lanes)
    if args.resume_runtime_api:
        if not args.design:
            ap.error("--resume-runtime-api requires --design <aws-design-ai.json>")
        return check_resume_runtime_api(args.resume_runtime_api, args.design)
    if not args.region or not (args.models or args.target):
        ap.error("--region and one of --models / --target are required")

    if args.target:
        targets, failure = parse_targets(args.target)
        if failure is not None:
            print(json.dumps({**failure, "region": args.region, "models": []}, indent=2))
            return 1
    else:
        targets = [(m.strip(), args.runtime_api) for m in args.models.split(",") if m.strip()]
    if not targets:
        print(json.dumps({"ok": False, "region": args.region, "models": [],
                          "reason": "no_models",
                          "detail": "--models/--target resolved to an empty list; nothing to probe."},
                         indent=2))
        return 1

    import boto3
    from botocore.exceptions import BotoCoreError
    try:
        client = boto3.client("bedrock-runtime", region_name=args.region)
    except BotoCoreError as e:
        print(json.dumps({"ok": False, "region": args.region, "models": [],
                          "reason": "credentials",
                          "detail": f"{type(e).__name__}: {e}"}, indent=2))
        return 1

    quotas = fetch_bedrock_quotas(args.region)
    results = []
    all_ok = True
    accepted = frozenset(_base_model_id(m.strip()) for m in args.accept_image_lifecycle if m.strip())
    for model_id, api in targets:
        verdict = probe_target(client, model_id, api, args.region, quotas, args.dataset_size, accepted)
        all_ok = all_ok and verdict["ok"]
        results.append(verdict)

    out = {"ok": all_ok, "region": args.region,
           "probe_cost_note": "Minimal model/API permission probes; output budgets and cost vary by API.",
           "models": results}
    out.update(aggregate_failure(results))
    print(json.dumps(out, indent=2))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
