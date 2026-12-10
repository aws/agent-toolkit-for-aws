#!/usr/bin/env python3
"""Tell whether the account can actually invoke each designed Bedrock model — is a model
reachable, and if not, what step unblocks it — from the read-only GetFoundationModelAvailability
status.

access != quota != IAM: a model can have ample quota and a correct IAM policy and still be
unreachable because it was never enabled. This check answers that fifth question.

It reads aws-design-ai.json (the target Bedrock models) and an availability file the user captured
with the read-only `aws bedrock get-foundation-model-availability` call per model (see
references/checks/access-check.md). It makes NO network call itself, calls no model, costs nothing,
and changes nothing in the account. It never requests access and never submits an agreement.

It never claims a model works that it did not see reachable: a target with no captured availability,
or whose capture errored, is reported `unknown`. "Not read" is never "enabled".
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# The per-model access-probe is the shared source of truth for model-id/endpoint classification
# (skills/shared/ai/model_access_probe.py, vendored here). We reuse its base-id and mantle helpers
# so this check splits endpoints the same way the llm-to-bedrock preflight does.
# It and the model_catalog.py it loads sit under references/vendored/, where a stray __pycache__ breaks the vendored-parity
# contract, so they are loaded without writing bytecode.
_previous_bytecode, sys.dont_write_bytecode = sys.dont_write_bytecode, True
try:
    probe = _load("bma_access_probe", str(HERE.parent / "references" / "vendored" / "ai" / "model_access_probe.py"))
finally:
    sys.dont_write_bytecode = _previous_bytecode

# Anthropic's one-time First-Time-Use form is required only for Claude models earlier than Opus 4.7.
# This is the same cutoff the bedrock-model-access-for-startups skill states to users ("Claude Opus
# 4.7 and later ... don't need this; Claude models earlier than Claude Opus 4.7, such as Claude
# Sonnet 4.6, need Anthropic's one-time use case details" — scripts/lib/copy.js). A Claude model whose
# (major, minor) version is below this, when not yet enabled, additionally needs that form. Reached
# via bedrock-mantle it is never required, which `needs_mantle` already covers.
ANTHROPIC_FTU_BELOW = (4, 7)
_ANTHROPIC_VERSION = re.compile(r"^anthropic\.claude-(?:[a-z]+-)*?(\d+)-(\d+)\b")

# Status order, least to most serious. The top-level status is the most serious among the targets.
# `unknown` is deliberately near the top: a model the check could not read is not a model it can
# vouch for. `enabled` is the only status that means reachable-now.
SEVERITY = (
    "enabled",
    "requested_pending",
    "not_available_in_region",
    "model_not_found",
    "needs_explicit_enable",
    "needs_first_use_form",
    "needs_mantle",
    "needs_marketplace_perms",
    "needs_account_access",
    "unknown",
)

# Providers whose models AWS sells through AWS Marketplace, where an unauthorized account is fixed by
# the aws-marketplace:* permissions and a first invoke that subscribes it. Anthropic (Claude) and the
# proprietary OpenAI GPT models are the Marketplace-sold families this skill targets (the
# bedrock-model-access-for-startups copy names "some models, including Claude and GPT"). First-party
# Amazon models and providers such as Meta and Mistral AI are not sold through Marketplace, so those
# permissions cannot unblock them — they need account-level model access instead.
def sold_via_marketplace(aws_model_id: str) -> bool:
    base = probe._base_model_id(aws_model_id).lower()
    if base.startswith("anthropic."):
        return True
    if base.startswith("openai.gpt-") and "oss" not in base:
        return True
    return False
_RANK = {s: i for i, s in enumerate(SEVERITY)}


class AccessInputError(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


def anthropic_needs_ftu(aws_model_id: str) -> bool:
    """True when the base id is an Anthropic Claude model earlier than Opus 4.7. Conservative: an id
    whose version cannot be parsed returns False, so the form is never asserted on a guess."""
    base = probe._base_model_id(aws_model_id).lower()
    match = _ANTHROPIC_VERSION.match(base)
    if not match:
        return False
    major, minor_text = int(match.group(1)), match.group(2)
    # A dated release id carries an 8-digit YYYYMMDD where a minor version would be
    # (e.g. anthropic.claude-sonnet-4-<YYYYMMDD>-v1:0). Read it as minor 0 so a dated Claude 4
    # id is treated as 4.0 and still falls below the Opus 4.7 cutoff.
    minor = 0 if len(minor_text) == 8 and minor_text.isdigit() else int(minor_text)
    return (major, minor) < ANTHROPIC_FTU_BELOW


def _availability_index(availability: Any) -> dict[str, Any]:
    """Accept either a `{model_id: response}` object or a list of GetFoundationModelAvailability
    responses (each carrying its own `modelId`), and index by model id."""
    if isinstance(availability, dict):
        return {str(k): v for k, v in availability.items()}
    if isinstance(availability, list):
        out: dict[str, Any] = {}
        for item in availability:
            if not isinstance(item, dict) or not item.get("modelId"):
                raise AccessInputError("availability_invalid",
                                       "each entry of an availability list must be an object with a modelId")
            out[str(item["modelId"])] = item
        return out
    raise AccessInputError("availability_invalid",
                           "availability must be a JSON object keyed by model id, or a list of responses")


def classify(record: Any, aws_model_id: str, endpoint: str) -> dict:
    """Map one model's captured availability to a status and an operator-facing detail. `record` is
    the GetFoundationModelAvailability response, or `{"error": <code>, "message": ...}` from a failed
    capture, or None when the model was not captured at all."""
    if endpoint == "bedrock-mantle":
        return {"status": "needs_mantle",
                "detail": f"{aws_model_id} is a bedrock-mantle model; GetFoundationModelAvailability "
                          f"covers bedrock-runtime foundation models. Verify access on the mantle "
                          f"endpoint (bedrock-mantle:* actions) separately — this check cannot."}
    if record is None:
        return {"status": "unknown",
                "detail": "No availability was captured for this model, so access is unknown. "
                          "Capture it (see the guide) or confirm in the Bedrock console; do not assume it is enabled."}
    if isinstance(record, dict) and record.get("error"):
        code = str(record.get("error"))
        message = str(record.get("message") or "")
        if code == "ResourceNotFoundException":
            return {"status": "model_not_found",
                    "detail": f"Bedrock does not list {probe._base_model_id(aws_model_id)} in this Region "
                              f"({message or 'ResourceNotFoundException'}). Check the id and Region, or pick a model the Region serves."}
        return {"status": "unknown",
                "detail": f"The availability capture for this model failed ({code}: {message or 'no message'}); "
                          f"access is unknown. {'Grant bedrock:GetFoundationModelAvailability and re-capture.' if code == 'AccessDeniedException' else 'Re-capture and retry.'}"}
    if not isinstance(record, dict):
        return {"status": "unknown", "detail": "Availability entry was not an object; access is unknown."}

    region = str(record.get("regionAvailability") or "").upper()
    authz = str(record.get("authorizationStatus") or "").upper()
    entitlement = str(record.get("entitlementAvailability") or "").upper()
    agreement = record.get("agreementAvailability")
    agreement = agreement if isinstance(agreement, dict) else {}
    agr_status = str(agreement.get("status") or "").upper()
    agr_error = str(agreement.get("errorMessage") or "")

    if region == "NOT_AVAILABLE":
        return {"status": "not_available_in_region",
                "detail": f"Bedrock does not serve {probe._base_model_id(aws_model_id)} in this Region. "
                          f"Run the migration in a Region that serves it, or choose another model."}
    if agr_status == "ERROR":
        return {"status": "unknown",
                "detail": f"Bedrock reported an agreement error for this model ({agr_error or 'no message'}); "
                          f"access is unknown. Re-capture after resolving it."}
    if agr_status == "PENDING":
        return {"status": "requested_pending",
                "detail": "Access was requested and is still processing (subscription can take up to ~15 minutes, "
                          "an agreement longer). Re-capture before cutover; do not treat it as enabled yet."}
    if region == "AVAILABLE" and authz == "AUTHORIZED" and entitlement == "AVAILABLE" and agr_status == "AVAILABLE":
        return {"status": "enabled", "detail": "Reachable: the Region serves it, the account is authorized, and access is enabled."}
    if authz == "NOT_AUTHORIZED":
        if sold_via_marketplace(aws_model_id):
            return {"status": "needs_marketplace_perms",
                    "detail": "The account is not authorized for this Marketplace-sold model (Claude and GPT are sold "
                              "through AWS Marketplace). Grant the Marketplace permissions (aws-marketplace:Subscribe / "
                              "Unsubscribe / ViewSubscriptions) and invoke it once to subscribe the account; a model "
                              "behind an agreement or program needs that agreement accepted first."}
        return {"status": "needs_account_access",
                "detail": "The account is not authorized for this model, and it is not sold through AWS Marketplace "
                          "(Amazon's own models and providers such as Meta and Mistral AI are not), so the Marketplace "
                          "permissions do not apply. Confirm the model's access requirements on its Bedrock model card "
                          "and enable it from the Model catalog; it may need account-level access that Marketplace "
                          "activation does not grant."}
    if entitlement != "AVAILABLE" or agr_status != "AVAILABLE":
        if anthropic_needs_ftu(aws_model_id):
            return {"status": "needs_first_use_form",
                    "detail": "Not yet enabled, and this Anthropic model (earlier than Claude Opus 4.7) also needs "
                              "Anthropic's one-time use-case details (PutUseCaseForModelAccess) per account before "
                              "invoke. In commercial Regions submit them from the model's Anthropic providers page in "
                              "the Bedrock console (or via PutUseCaseForModelAccess) and invoke it once; in AWS GovCloud "
                              "(US) use the Model access page. bedrock-model-access-for-startups can submit the form."}
        return {"status": "needs_explicit_enable",
                "detail": "The Region serves it and the account is authorized, but access is not enabled yet. In "
                          "commercial Regions enable it by invoking it once from the Bedrock Model catalog or playground "
                          "(it auto-subscribes on first use once any Marketplace permissions are present); in AWS "
                          "GovCloud (US) enable it on the Bedrock console Model access page."}
    return {"status": "unknown",
            "detail": f"Unrecognized availability combination (region={region or '?'}, authorization={authz or '?'}, "
                      f"entitlement={entitlement or '?'}, agreement={agr_status or '?'}); access is unknown."}


def _endpoint_for(row: dict, aws_model_id: str) -> str:
    """The endpoint to classify the row on. Design marks a bedrock-mantle row with a `mantle_*`
    migration_path (and `--map SRC=mantle:<id>` sets it to `mantle`); that marker is authoritative,
    since a Mantle row can carry a bare runtime-looking id (e.g. a `mantle_messages` anthropic.claude-*
    row). Fall back to the id-shape heuristic only when the row carries no path at all."""
    path = str(row.get("migration_path") or "").lower()
    if path:
        return "bedrock-mantle" if path.startswith("mantle") else "bedrock-runtime"
    return "bedrock-mantle" if probe.is_mantle_model(aws_model_id) else "bedrock-runtime"


def check(design: dict, availability: Any, design_region: str | None, availability_region: str | None,
          design_sha256: str | None = None) -> dict:
    """Core: one entry per designed target model with its access status. `availability` is the parsed
    capture file, or None when none was supplied (every target is then `unknown`)."""
    try:
        rows = design["ai_architecture"]["bedrock_models"]
    except (TypeError, KeyError):
        raise AccessInputError("design_invalid", "aws-design-ai.json has no ai_architecture.bedrock_models array")
    if not isinstance(rows, list) or not rows:
        raise AccessInputError("design_invalid", "ai_architecture.bedrock_models is empty; nothing to check")
    index = _availability_index(availability) if availability is not None else None
    # Access is per Region: a capture taken in a different Region than the design targets cannot vouch
    # for reachability there, so a bedrock-runtime verdict read from it is downgraded to `unknown`.
    region_mismatch = bool(design_region and availability_region and design_region != availability_region)

    targets = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise AccessInputError("design_invalid", "a bedrock_models row is not an object")
        aws_model_id = str(row.get("aws_model_id") or "")
        source_model_id = str(row.get("source_model_id") or "")
        if not aws_model_id:
            raise AccessInputError("design_invalid", "a bedrock_models row has no aws_model_id")
        key = (source_model_id, aws_model_id)
        if key in seen:
            continue
        seen.add(key)
        foundation_model_id = probe._base_model_id(aws_model_id)
        endpoint = _endpoint_for(row, aws_model_id)
        if index is None:
            record: Any = None
        else:
            record = index.get(aws_model_id)
            if record is None:
                record = index.get(foundation_model_id)
        verdict = classify(record, aws_model_id, endpoint)
        if region_mismatch and record is not None and endpoint != "bedrock-mantle":
            verdict = {"status": "unknown",
                       "detail": f"Availability was captured in {availability_region}, but the design targets "
                                 f"{design_region}. Access is per Region, so this capture cannot vouch for "
                                 f"{design_region}; re-capture there before cutover."}
        targets.append({
            "source_model_id": source_model_id,
            "aws_model_id": aws_model_id,
            "foundation_model_id": foundation_model_id,
            "endpoint": endpoint,
            "status": verdict["status"],
            "detail": verdict["detail"],
            "availability": record if isinstance(record, dict) and not record.get("error") else None,
        })

    top = max((t["status"] for t in targets), key=lambda s: _RANK.get(s, len(SEVERITY)))
    return {
        "ok": True,
        "check": "access",
        "status": top,
        "design_region": design_region,
        "availability_region": availability_region,
        "design_sha256": design_sha256,
        "availability_read": availability is not None,
        "targets": targets,
    }


def _region_from_prefs(run_dir: Path) -> str | None:
    try:
        prefs = json.loads((run_dir / "preferences.json").read_text(encoding="utf-8"))
        return ((prefs.get("design_constraints") or {}).get("target_region") or {}).get("value")
    except (OSError, ValueError, AttributeError):
        return None


def run(run_dir: Path, availability_path: Path | None, map_pairs: list[str],
        design_region: str | None, availability_region: str | None) -> dict:
    design_sha256: str | None = None
    if map_pairs:
        rows = []
        for pair in map_pairs:
            source, _, target = pair.partition("=")
            if not _ or not target:
                raise AccessInputError("map_invalid", f"--map needs SOURCE=TARGET, got {pair!r}")
            mantle, _, bare = target.partition(":")
            aws_model_id = bare if (_ and mantle == "mantle") else target
            rows.append({"source_model_id": source, "aws_model_id": aws_model_id,
                         "migration_path": "mantle" if (_ and mantle == "mantle") else "runtime"})
        design = {"ai_architecture": {"bedrock_models": rows}}
    else:
        design_path = run_dir / "aws-design-ai.json"
        try:
            design_raw = design_path.read_bytes()
            design = json.loads(design_raw.decode("utf-8"))
        except FileNotFoundError:
            raise AccessInputError("design_missing", f"no aws-design-ai.json in {run_dir}; run Design first or pass --map")
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            raise AccessInputError("design_unreadable", f"{design_path}: {exc}")
        # Bind the result to the design it checked, so readiness.py and report-ai.py can ignore a
        # stale result left over from an earlier design (the user changed Region or model and re-ran Design).
        design_sha256 = hashlib.sha256(design_raw).hexdigest()

    availability = None
    if availability_path is not None:
        try:
            availability = json.loads(availability_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise AccessInputError("availability_unreadable", f"{availability_path}: {exc}")

    region = design_region or _region_from_prefs(run_dir)
    return check(design, availability, region, availability_region or region, design_sha256)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--availability", type=Path,
                        help="JSON the user captured with `aws bedrock get-foundation-model-availability` per target model "
                             "(an object keyed by model id, or a list of responses). Without it every target is reported unknown.")
    parser.add_argument("--map", action="append", default=[], metavar="SOURCE=TARGET",
                        help="use instead of aws-design-ai.json: a source model and the Bedrock model id it moves to; "
                             "prefix the target with mantle: for a bedrock-mantle model")
    parser.add_argument("--region", help="the Region the design targets; defaults to preferences.json design_constraints.target_region")
    parser.add_argument("--availability-region", help="the Region the availability file was captured in (defaults to --region)")
    parser.add_argument("--out", type=Path, help="write the result here as well as printing it")
    args = parser.parse_args(argv)
    try:
        result = run(args.run_dir, args.availability, args.map, args.region, args.availability_region)
    except AccessInputError as exc:
        print(json.dumps({"ok": False, "error": exc.code, "detail": exc.detail}, indent=2))
        return 1
    text = json.dumps(result, indent=2)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
