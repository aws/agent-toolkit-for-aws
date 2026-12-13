"""Generate a least-privilege IAM policy for Bedrock model invocation.

Pure module: takes model IDs, region, and account ID — returns a policy dict.
Handles the dual-ARN pattern (foundation-model + inference-profile) required
when cross-region inference profile IDs (including au. and jp.) are in use.
"""
from __future__ import annotations

import json
import re
import sys


def _load_model_catalog():
    """Import the sibling model_catalog.py, also when this file is loaded by path from
    another skill's tests (its directory is then not on sys.path)."""
    import importlib.util
    import sys as _sys
    from pathlib import Path as _Path
    if "model_catalog" in _sys.modules:
        return _sys.modules["model_catalog"]
    path = _Path(__file__).resolve().with_name("model_catalog.py")
    spec = importlib.util.spec_from_file_location("model_catalog", path)
    module = importlib.util.module_from_spec(spec)
    _sys.modules["model_catalog"] = module
    spec.loader.exec_module(module)
    return module


model_catalog = _load_model_catalog()

# Every inference-profile prefix the shared model catalogs publish (plus legacy `apac.`),
# read from references/vendored/ai/models/ rather than restated here.
_GEO_PREFIX = model_catalog.profile_prefix_regex()

# The runtime APIs a plan can select (bedrock_models[].required_client_api). The
# OpenAI-compatible pair is what the default-project grant keys on.
RUNTIME_APIS = frozenset({"converse", "responses", "chat_completions", "messages"})
_OPENAI_COMPATIBLE_APIS = frozenset({"responses", "chat_completions"})
# A per-row `--target ID=API` spec may also say `invoke` for an embedding row (the
# value preflight accepts for those rows); it never selects the OpenAI-compatible path.
TARGET_APIS = RUNTIME_APIS | {"invoke"}

# Stored-response operations a source app may RETAIN after the rewrite, and the action
# each one authorizes on the default project for a bedrock-RUNTIME Responses row.
# Creating a response on bedrock-runtime authorizes `bedrock:InvokeModel` on the
# inference target and the project; retrieving, canceling and deleting a stored
# response authorize these three, each on the project. Stored responses exist on the
# Responses API of EITHER endpoint: on bedrock-mantle a stored response is retrieved
# at `GET /v1/responses/{id}` and inference authorizes `bedrock-mantle:CreateInference`,
# so a Mantle Responses row is covered by the Mantle statement and gets none of these
# runtime actions (https://docs.aws.amazon.com/bedrock/latest/userguide/inference-responses-api.html,
# "Prerequisites → Permissions" and "Using the Responses API on the bedrock-runtime
# endpoint → Permissions", read 2026-11-09). Converse, Anthropic Messages and Chat
# Completions rows never carry stored responses on any endpoint.
STORED_RESPONSE_OPS = {
    "retrieve": "bedrock:GetInvoke",
    "cancel": "bedrock:CancelInvoke",
    "delete": "bedrock:DeleteInvoke",
}

# Mantle selectors a plan row may carry (bedrock_models[].mantle_selector); the
# vocabulary of skills/shared/ai/bedrock-endpoint-policy.md. Only `web_search` adds a
# grant — the others are satisfied by the Mantle statements and add nothing here.
MANTLE_SELECTORS = frozenset({
    "background_inference",
    "server_side_tools",
    "web_search",
    "projects",
    "workspaces",
    "mantle_only_model_or_api",
    "in_region_processing",
})

# Web Search on Amazon Bedrock is served on the bedrock-mantle Responses API only
# (GPT-5.4 and later). Its IAM prefix is `bedrock-websearch`; InvokeSearch,
# InvokeFetch and ExternalWebAccess are all ACTIONS on resource `*` and
# `aws:RequestedRegion` is the only condition key. The request parameter
# `external_web_access` defaults to `true`; without the ExternalWebAccess action every
# Fetch then fails authorization before the cache is read while the request still
# returns 200, so the generated client sets `"external_web_access": false` unless the
# user confirmed external access and `--external-web-access` adds the third action
# (https://docs.aws.amazon.com/bedrock/latest/userguide/web-search.html and
# https://docs.aws.amazon.com/bedrock/latest/userguide/security-web-search.html,
# read 2026-11-09).
WEB_SEARCH_ACTIONS = ("bedrock-websearch:InvokeSearch", "bedrock-websearch:InvokeFetch")
WEB_SEARCH_EXTERNAL_ACTION = "bedrock-websearch:ExternalWebAccess"

# Amazon Bedrock Guardrails. Using a guardrail in InvokeModel / Converse requires
# `bedrock:ApplyGuardrail` on the guardrail ARN (Bedrock applies it server-side);
# `bedrock:GetGuardrail` lets the app read its status/version. Pinning the guardrail
# with the `bedrock:GuardrailIdentifier` condition on the inference statement makes a
# call that OMITS the guardrail fail closed — it cannot be bypassed by leaving the
# guardrail off the request. The condition key is honoured on bedrock:InvokeModel,
# InvokeModelWithResponseStream, Converse and ConverseStream (Converse/ConverseStream
# are authorized by bedrock:InvokeModel, so the one statement covers them). See
# ai-security-core.md Part 4 and the guardrails docs, read 2026-12-10.
GUARDRAIL_ACTIONS = ("bedrock:ApplyGuardrail", "bedrock:GetGuardrail")
# APIs whose generated client can actually send guardrailIdentifier/guardrailConfig:
# boto3's invoke_model and converse both accept it. Chat Completions, Responses and the
# Anthropic Messages SDK call have no such parameter on this skill's generated clients.
GUARDRAIL_CAPABLE_APIS = frozenset({"converse", "invoke"})
# Accepts a runtime-substituted placeholder account (`ACCOUNT_ID`) and guardrail id
# (`GUARDRAIL_ID`), since setup_bedrock.sh fills both in before the policy is created.
_GUARDRAIL_ARN_RE = re.compile(r"^arn:(aws|aws-us-gov|aws-cn):bedrock:[a-z0-9-]+:[^:]+:guardrail/\S+$")

# Execution lanes this helper refuses to authorize. `mantle_messages` (Anthropic SDK
# on the bedrock-mantle `/anthropic` endpoint, selected by the `workspaces` mantle
# selector) is deferred: llm-to-bedrock has no preflight, evaluation or rewrite route
# for it, so emitting runtime `bedrock:InvokeModel*` for its bare Claude id would
# authorize the wrong endpoint. Callers stop before dispatch instead.
UNSUPPORTED_LANES = frozenset({"mantle_messages"})


# Partitions in the Bedrock InferenceProfileSummary inferenceProfileArn pattern.
PROFILE_ARN = re.compile(r"arn:(aws|aws-us-gov|aws-cn):bedrock:([a-z0-9-]+):([0-9]{12}):inference-profile/([^/]+)")


def is_inference_profile(model_id: str) -> bool:
    """True when the model ID uses a geo-prefix (cross-region inference profile)."""
    return bool(_GEO_PREFIX.match(model_id) or PROFILE_ARN.fullmatch(model_id))


def check_profile_arn(model_id: str, region: str, account_id: str) -> None:
    """Raise ValueError for an ARN that is not an inference profile in this policy's partition, Region and account."""
    if not model_id.lower().startswith("arn:"):
        return
    match = PROFILE_ARN.fullmatch(model_id)
    if not match:
        raise ValueError(f"inference-profile ARN {model_id!r} is not arn:<aws|aws-us-gov|aws-cn>:bedrock:<region>:<account>:inference-profile/<id>")
    partition, arn_region, arn_account, _ = match.groups()
    if partition != _partition(region) or arn_region != region:
        raise ValueError(f"inference-profile ARN {model_id!r} is not in {region} (partition {_partition(region)})")
    if re.fullmatch(r"[0-9]{12}", account_id) and arn_account != account_id:
        raise ValueError(f"inference-profile ARN {model_id!r} belongs to account {arn_account}, not {account_id}")


def is_mantle_model(model_id: str, region: str = "") -> bool:
    """True for bare proprietary GPT-5/GPT-6 IDs and the bare Opus 5.5 ID, which use
    bedrock-mantle (Responses/Chat Completions and Messages respectively). They need
    `bedrock-mantle:*` actions — a policy
    granting only `bedrock:InvokeModel` against a foundation-model ARN cannot
    authorize these bare IDs. Bare Opus 5.5 is a Mantle target only in the Regions
    the shared catalog lists for its Mantle Messages path (and, when the Region is not
    known, it is assumed to be one); in a runtime in-region Region (eu-west-2) or any
    other Region it is not a Mantle id.
    The `us.`/`in.`/`global.` prefixed forms use bedrock-runtime instead — for every
    proprietary GPT model, GPT-5.5/5.4 included (their model cards list `us.`/`global.`
    CRIS ids; none has a runtime in-region form), so a prefixed id must NOT match.
    The open-weight gpt-oss models DO use bedrock-runtime and must not match."""
    mid = model_id.lower()
    if (mid.startswith("openai.gpt-5") or mid.startswith("openai.gpt-6")) and "oss" not in mid:
        return True
    if mid == model_catalog.OPUS_55_ID:
        # Outside the Mantle Regions (and eu-west-2, a runtime in-region target) the bare id
        # is not invocable at all; it gets an inert foundation-model grant here, and
        # preflight_bedrock.probe_model blocks it with `inference_profile_required`.
        return not region or region in model_catalog.opus_55_mantle_regions()
    return False


def _partition(region: str) -> str:
    return "aws-us-gov" if region.startswith("us-gov-") else "aws-cn" if region.startswith("cn-") else "aws"


def mantle_project_arn(region: str, account_id: str) -> str:
    """ARN scope for mantle inference. Mantle authorizes at project granularity,
    not per model, so this cannot be narrowed to specific model IDs — use a
    service control policy to restrict the model set."""
    return f"arn:{_partition(region)}:bedrock-mantle:{region}:{account_id}:project/*"


def foundation_model_arn(model_id: str, region: str = "") -> str:
    """ARN for a plain foundation-model ID (no geo prefix)."""
    return f"arn:{_partition(region)}:bedrock:*::foundation-model/{model_id}"


def inference_profile_arn(model_id: str, region: str, account_id: str) -> str:
    """ARN for a cross-region inference profile."""
    if model_id.startswith("arn:"):
        return model_id
    return f"arn:{_partition(region)}:bedrock:{region}:{account_id}:inference-profile/{model_id}"


def default_project_arn(region: str, account_id: str) -> str:
    """ARN for the default Bedrock project, scoped to the account/region.

    A Responses request on bedrock-runtime authorizes `bedrock:InvokeModel` on the
    inference target AND on this ARN
    (https://docs.aws.amazon.com/bedrock/latest/userguide/inference-responses-api.html,
    "Permissions", read 2026-11-07). Every proprietary GPT model card — GPT-5.6 Sol /
    Terra / Luna, GPT-6, GPT-5.5, GPT-5.4 (read 2026-11-07) — repeats it for its
    runtime CRIS ids: the identity "also needs bedrock:InvokeModel on your account's
    default project ... in addition to the inference profile"."""
    return f"arn:{_partition(region)}:bedrock:{region}:{account_id}:project/default"


def is_gpt6_cris_model(model_id: str) -> bool:
    """True for a geo-prefixed (CRIS) GPT-6 id, e.g. `us.openai.gpt-6-astra` or
    `global.openai.gpt-6.1-sol`. A bare `openai.gpt-6-*` id (mantle) does NOT
    match — that path is covered by `is_mantle_model`, not this predicate."""
    if not is_inference_profile(model_id):
        return False
    base_id = _GEO_PREFIX.sub("", model_id.rsplit("/", 1)[-1]).lower()
    return base_id.startswith("openai.gpt-6")


# The exact bedrock-runtime ids the GPT-5.4 / GPT-5.5 model cards list (read
# 2026-11-07: us. and global. only — no in. or in-region form). Both cards say the
# identity "also needs bedrock:InvokeModel on your account's default project
# (arn:aws:bedrock:{region}:{account-id}:project/default) in addition to the
# inference profile".
_GPT54_55_CRIS_IDS = frozenset({
    "us.openai.gpt-5.4",
    "global.openai.gpt-5.4",
    "us.openai.gpt-5.5",
    "global.openai.gpt-5.5",
})


def is_gpt54_55_cris_model(model_id: str) -> bool:
    """True for exactly `us.`/`global.openai.gpt-5.4` / `-5.5`, as a short id or as
    an `arn:...:inference-profile/<id>` ARN. The bare `openai.gpt-5.4` / `-5.5` ids
    (mantle) and every other model, GPT-5.6 CRIS ids included, do NOT match. This
    is a model-family predicate (the exact ids those two cards publish); the
    default-project grant itself is decided by `requires_default_project_grant`."""
    if not is_inference_profile(model_id):
        return False
    return model_id.rsplit("/", 1)[-1].lower() in _GPT54_55_CRIS_IDS


def is_runtime_openai_cris_model(model_id: str) -> bool:
    """True for every proprietary GPT id in its bedrock-runtime CRIS form: a
    `us.` / `in.` / `us-gov.` / `global.` prefixed `openai.gpt-*` id (GPT-5.6 Sol,
    Terra and Luna, the GPT-6 family, GPT-5.5, GPT-5.4) or its
    `arn:...:inference-profile/<id>` ARN. Bare ids (mantle), the open-weight
    gpt-oss models and every non-OpenAI id do NOT match — classification is by id
    form, not by model family."""
    if not is_inference_profile(model_id):
        return False
    base_id = _GEO_PREFIX.sub("", model_id.rsplit("/", 1)[-1]).lower()
    return base_id.startswith("openai.gpt-") and "oss" not in base_id


def requires_default_project_grant(model_id: str, runtime_api: str | None = None) -> bool:
    """True when the policy must grant `bedrock:InvokeModel` on the default project
    ARN alongside the inference-profile ARN for this target.

    The grant belongs to the runtime OpenAI-compatible path, not to a model
    family: a Responses request on bedrock-runtime authorizes the default project
    separately from the inference target (inference-responses-api.html,
    "Permissions", read 2026-11-07), and every proprietary GPT card — GPT-5.6 Sol /
    Terra / Luna, GPT-6, GPT-5.5, GPT-5.4 — attaches the same requirement to its
    runtime CRIS ids for both the Responses and the Chat tab of its sample code.
    Decided by the SELECTED API when the pipeline knows it:
    - `responses` / `chat_completions` → grant for every runtime GPT CRIS target
    - `converse` / `messages`         → no grant (inference-prereq.html lists only
      `bedrock:InvokeModel*` + `bedrock:GetInferenceProfile` for Converse through a
      profile; Anthropic Messages targets are not OpenAI-compatible)
    - None (id-only caller)           → grant for every runtime GPT CRIS target, the
      conservative reading of the cards when the path is unknown
    Bare mantle ids, gpt-oss and every non-OpenAI id never get it."""
    if not is_runtime_openai_cris_model(model_id):
        return False
    if runtime_api is None:
        return True
    return runtime_api in _OPENAI_COMPATIBLE_APIS


def parse_targets(specs: list[str]) -> list[tuple[str, str]]:
    """Pure: parse repeatable `--target ID=API` specs (comma-joined items allowed)
    into (model_id, api) pairs, one per `bedrock_models[]` row.

    Fails CLOSED: a spec without `=API`, or with an API outside TARGET_APIS, raises
    `ValueError` before any policy is built, so a row whose API the plan does not
    record is never granted (or denied) the default project on a guess."""
    pairs: list[tuple[str, str]] = []
    bad: list[str] = []
    for spec in specs:
        for item in spec.split(","):
            item = item.strip()
            if not item:
                continue
            model_id, sep, api = item.rpartition("=")
            model_id, api = model_id.strip(), api.strip()
            if not sep or not model_id or api not in TARGET_APIS:
                bad.append(item if sep else f"{item}=<missing>")
                continue
            pairs.append((model_id, api))
    if bad:
        raise ValueError(
            "Every --target must be <aws_model_id>=<required_client_api> with the API from that "
            f"row ({' | '.join(sorted(TARGET_APIS))}). Unknown or missing: {', '.join(bad)}. "
            "Resolve the row's API in the saved plan instead of guessing it.")
    return pairs


def target_apis_by_id(pairs: list[tuple[str, str]]) -> dict[str, set[str]]:
    """Pure: group parsed `(model_id, api)` pairs into EVERY API each id is called on.

    One Bedrock id may sit in two `bedrock_models[]` rows with different APIs — a
    `converse` row for a Guardrails / application-inference-profile call site and a
    `chat_completions` / `responses` row for a second source model mapped to the same
    target. `dict(pairs)` would keep only the last row, so the grant would depend on
    row order; the set keeps every row and the grant is any-row-wins."""
    by_id: dict[str, set[str]] = {}
    for model_id, api in pairs:
        by_id.setdefault(model_id, set()).add(api)
    return by_id


def parse_stored_response_ops(specs: list[str]) -> list[str]:
    """Pure: parse repeatable `--stored-response-ops OP[,OP]` specs into an ordered,
    de-duplicated list of `retrieve` / `cancel` / `delete`. Fails CLOSED on any other
    value so an action is never granted on a guess."""
    ops: list[str] = []
    bad: list[str] = []
    for spec in specs:
        for item in spec.split(","):
            item = item.strip()
            if not item:
                continue
            if item not in STORED_RESPONSE_OPS:
                bad.append(item)
            elif item not in ops:
                ops.append(item)
    if bad:
        raise ValueError(
            "Every --stored-response-ops value must be one of "
            f"{' | '.join(STORED_RESPONSE_OPS)} (the client.responses.<op>(id) calls the source "
            f"app RETAINS). Unknown: {', '.join(bad)}.")
    return ops


def parse_mantle_selectors(specs: list[str]) -> list[str]:
    """Pure: parse repeatable `--mantle-selector SEL[,SEL]` specs into an ordered,
    de-duplicated list of MANTLE_SELECTORS values. Fails CLOSED on any other value so
    a grant is never added on a misspelt selector."""
    selectors: list[str] = []
    bad: list[str] = []
    for spec in specs:
        for item in spec.split(","):
            item = item.strip()
            if not item:
                continue
            if item not in MANTLE_SELECTORS:
                bad.append(item)
            elif item not in selectors:
                selectors.append(item)
    if bad:
        raise ValueError(
            "Every --mantle-selector value must be one of "
            f"{' | '.join(sorted(MANTLE_SELECTORS))} (bedrock_models[].mantle_selector of a "
            f"mantle_* row). Unknown: {', '.join(bad)}.")
    return selectors


def validated_target_pairs(rows: list[dict], validated_mapping: list[str] | dict[str, str],
                           primary_model_id: str | None = None,
                           primary_api: str | None = None) -> list[tuple[str, str]]:
    """Pure: build the `--target ID=API` pairs for the report's IAM recipe by JOINING
    each `bedrock_models[]` row to the FINAL validated source→target mapping.

    The id comes from `validated_mapping` — the validated analysis `target_models`
    entries (`"<source-model> -> <bedrock-model>"`, one per row, re-emitted after every
    C4 `resolved_model_overrides` change) or an equivalent `{source: target}` dict —
    never from the row's own `aws_model_id`, which `aws-design-ai.json` keeps as the
    ORIGINAL design id after the user changes the target in C4 (a Sol → Terra change
    must emit Terra's profile, not Sol's). The API comes from the row
    (`required_client_api`, older plans `runtime_api`); the ONE row whose validated
    target is `primary_model_id` may fall back to `primary_api` (B4's resolved surface)
    when it records none. Fails CLOSED: a row with no validated mapping entry, or a
    row with no API, raises `ValueError` instead of granting on the design's stale id."""
    if isinstance(validated_mapping, dict):
        mapping = dict(validated_mapping)
    else:
        mapping = {}
        for entry in validated_mapping:
            source, sep, target = entry.partition("->")
            if not sep or not source.strip() or not target.strip():
                raise ValueError(
                    f"validated mapping entry {entry!r} is not '<source-model> -> <bedrock-model>'")
            mapping[source.strip()] = target.strip()
    pairs: list[tuple[str, str]] = []
    for row in rows:
        source = row.get("source_model") or row.get("source_model_id") or ""
        if source not in mapping:
            raise ValueError(
                f"bedrock_models[] row for source {source!r} (design id "
                f"{row.get('aws_model_id')!r}) has no entry in the validated target mapping; "
                "re-run C1 so analysis.target_models covers every row — never grant the "
                "design's original id on a guess.")
        target = mapping[source]
        api = row.get("required_client_api") or row.get("runtime_api")
        if not api and primary_api and target == primary_model_id:
            api = primary_api
        if not api:
            raise ValueError(
                f"bedrock_models[] row for source {source!r} → {target!r} records no "
                "required_client_api; resolve it in the saved plan instead of guessing it.")
        pairs.append((target, api))
    return pairs


def generate_policy(model_ids: list[str], region: str, account_id: str,
                    runtime_api: str | None = None,
                    migration_path: str | None = None,
                    target_apis: dict[str, str | set[str]] | None = None,
                    stored_response_ops: list[str] | None = None,
                    mantle_selectors: list[str] | None = None,
                    external_web_access: bool = False,
                    guardrail_arn: str | None = None,
                    guardrail_exempt_ids: list[str] | None = None) -> dict:
    """Build a scoped IAM policy covering exactly the given model IDs.

    `runtime_api` is the plan's selected API (`responses`, `chat_completions`,
    `converse`, `messages`); it decides the default-project grant (see
    `requires_default_project_grant`). None keeps the id-only behaviour.
    `target_apis` maps a model id to ITS OWN row's API — a single API, or the set
    of APIs from every row that names the id (see `target_apis_by_id`) — and takes
    precedence over `runtime_api` for that id, so a mixed plan (Claude Messages
    primary + GPT Chat secondary) grants the default project to the GPT row and not
    to the Claude row. When one id carries several APIs, ANY row on `responses` /
    `chat_completions` grants it, regardless of row order.
    `migration_path` is the plan's `code_migration.migration_path`; an
    UNSUPPORTED lane (`mantle_messages`) raises `ValueError` instead of emitting
    runtime `bedrock:InvokeModel*` for a bare Claude id that the lane would never
    send to bedrock-runtime.
    `stored_response_ops` lists the stored-response operations the source app
    RETAINS (`retrieve` / `cancel` / `delete`, see STORED_RESPONSE_OPS). The grant
    is dispatched by the endpoint of each `responses` row: a runtime GPT CRIS row
    adds its action — `bedrock:GetInvoke` / `CancelInvoke` / `DeleteInvoke` — on
    the default project, which is what retrieving, canceling or deleting a stored
    response authorizes on bedrock-runtime; a bare Mantle id on `responses` is
    already covered by the `BedrockMantleInference` statement (Mantle inference,
    stored-response retrieval included, authorizes `bedrock-mantle:CreateInference`
    — inference-responses-api.html, "Permissions", read 2026-11-09) and adds no
    runtime action. Only a `responses` row on either endpoint can carry stored
    responses, so declaring ops when no such row exists raises `ValueError`: a
    Converse, Anthropic Messages or Chat Completions plan never gets these grants.
    `mantle_selectors` lists the `bedrock_models[].mantle_selector` values of the
    plan's `mantle_*` rows (see MANTLE_SELECTORS; unknown → `ValueError`). Only
    `web_search` adds a statement: `bedrock-websearch:InvokeSearch` + `InvokeFetch`
    on `*`, conditioned on `aws:RequestedRegion`, and — only when
    `external_web_access` is True because the user explicitly confirmed external
    web access — `bedrock-websearch:ExternalWebAccess`. Web Search is served on
    the bedrock-mantle Responses API only, so `web_search` without a Mantle row,
    or `external_web_access` without `web_search`, raises `ValueError`.
    `guardrail_arn` is an Amazon Bedrock guardrail ARN (a runtime-substituted
    `ACCOUNT_ID` / `GUARDRAIL_ID` placeholder is accepted). `guardrail_exempt_ids`
    names ids that never carry the guardrail regardless of API — a Titan embedding
    id has no output for a guardrail to filter even though `invoke` is otherwise
    guardable; an id here is always unguarded, the same as a non-guardable API.
    Only a row whose API can actually send a guardrail (`converse`, `invoke` —
    `GUARDRAIL_CAPABLE_APIS`) and that is not listed in `guardrail_exempt_ids` is
    pinned: those ids go on `BedrockInvokeModelScoped` with a `bedrock:GuardrailIdentifier`
    `ArnLike` condition (matches the DRAFT ARN and any published version) — a call that
    omits the guardrail is DENIED (fail closed) — plus a `BedrockDenyInvokeWithoutGuardrail`
    Deny on the same resources so no broader grant elsewhere can bypass it. A row whose API
    cannot carry a guardrail (`chat_completions`, `responses`, `messages`) goes on a
    separate, unconditioned `BedrockInvokeModelUnguarded` statement instead of being
    silently blocked by a condition its client can never satisfy; the caller is
    responsible for disclosing that gap. Either way, a `BedrockApplyGuardrail` statement
    grants `bedrock:ApplyGuardrail` / `GetGuardrail` on the guardrail. A mantle-only plan
    has no bedrock-runtime statement at all to attach the guardrail to and raises
    `ValueError`; so does a malformed ARN.

    Emits up to eight statements, depending on which endpoints the targets use:
    - `bedrock:InvokeModel*` scoped to foundation-model ARNs (plain IDs) and
      inference-profile ARNs (geo-prefixed IDs), for bedrock-runtime targets
    - `bedrock:GetInferenceProfile` scoped to the inference-profile ARNs, when any
      runtime target is a cross-region inference profile — the documented
      prerequisite for invoking through a profile
      (https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-prereq.html,
      read 2026-11-07)
    - `bedrock:GetInvoke` / `CancelInvoke` / `DeleteInvoke` (only the retained ones)
      on the default project ARN, for a runtime Responses row with stored responses
    - `bedrock-mantle:CreateInference` / `Get*` / `List*` scoped to the account's
      mantle projects, for mantle-only targets (SigV4 auth)
    - `bedrock-mantle:CallWithBearerToken` on `*`, for Bedrock API-key auth
    - `bedrock-websearch:InvokeSearch` / `InvokeFetch` (+ `ExternalWebAccess` when
      confirmed) on `*` with the region condition, for a `web_search` Mantle row
    - `bedrock:ApplyGuardrail` / `GetGuardrail` on the guardrail ARN, plus the
      `bedrock:GuardrailIdentifier` `ArnLike` condition on the guardrail-capable rows'
      InvokeModel statement and a matching Deny on those same resources, when
      `guardrail_arn` is set
    - `bedrock:InvokeModel*` on the rows whose API cannot carry a guardrail, unconditioned,
      on a separate statement, when `guardrail_arn` is set and such a row exists

    A statement is omitted entirely when no target needs it — notably, an
    all-mantle run must not emit an InvokeModel statement with an empty Resource
    list, which is an invalid policy.
    """
    if migration_path in UNSUPPORTED_LANES:
        raise ValueError(
            f"migration_path {migration_path!r} is a deferred execution lane (Anthropic SDK on "
            f"the bedrock-mantle /anthropic endpoint, selected by the `workspaces` mantle "
            f"selector); llm-to-bedrock has no preflight, evaluation or rewrite route for it "
            f"and this helper emits no runtime permissions for its bare Claude id")
    if runtime_api is not None and runtime_api not in RUNTIME_APIS:
        raise ValueError(f"Unknown runtime API {runtime_api!r}; expected one of "
                         f"{sorted(RUNTIME_APIS)}")
    target_apis = {mid: {apis} if isinstance(apis, str) else set(apis)
                   for mid, apis in (target_apis or {}).items()}
    for mid, apis in target_apis.items():
        for api in sorted(apis):
            if api not in TARGET_APIS:
                raise ValueError(f"Unknown runtime API {api!r} for target {mid!r}; expected one of "
                                 f"{sorted(TARGET_APIS)}")
    stored_response_ops = list(stored_response_ops or [])
    for op in stored_response_ops:
        if op not in STORED_RESPONSE_OPS:
            raise ValueError(f"Unknown stored-response op {op!r}; expected one of "
                             f"{sorted(STORED_RESPONSE_OPS)}")
    mantle_selectors = list(mantle_selectors or [])
    for selector in mantle_selectors:
        if selector not in MANTLE_SELECTORS:
            raise ValueError(f"Unknown mantle selector {selector!r}; expected one of "
                             f"{sorted(MANTLE_SELECTORS)}")
    if guardrail_arn is not None and (
            not isinstance(guardrail_arn, str) or not _GUARDRAIL_ARN_RE.match(guardrail_arn)):
        raise ValueError(
            f"guardrail_arn {guardrail_arn!r} is not a Bedrock guardrail ARN "
            f"(expected arn:<partition>:bedrock:<region>:<account>:guardrail/<id>)")
    for mid in model_ids:
        check_profile_arn(mid, region, account_id)
    runtime_ids = [m for m in model_ids if not is_mantle_model(m, region)]
    mantle_ids = [m for m in model_ids if is_mantle_model(m, region)]
    web_search = "web_search" in mantle_selectors
    if web_search and not mantle_ids:
        raise ValueError(
            "web_search selector declared but no --target row is a bare Mantle id; Web Search is "
            "served on the bedrock-mantle Responses API only (web-search.html, read 2026-11-09), so "
            "a bedrock-runtime plan never gets bedrock-websearch:InvokeSearch / InvokeFetch")
    if external_web_access and not web_search:
        raise ValueError(
            "external web access confirmed but no web_search selector was declared; "
            "bedrock-websearch:ExternalWebAccess is granted only alongside a Web Search row")

    statements = []

    # A guardrail can be forced only on a row whose API actually carries it: boto3's
    # bedrock-runtime InvokeModel and Converse both accept a guardrailIdentifier /
    # guardrailConfig, but Chat Completions, Responses and the Anthropic Messages SDK
    # have no equivalent parameter on this skill's generated clients (ai-security-core.md
    # Part 4). When no guardrail is requested every runtime id is "guarded" so the split
    # below is a no-op and behaviour is unchanged from before this parameter existed.
    if guardrail_arn is None:
        guarded_mids, unguarded_mids = sorted(set(runtime_ids)), []
    else:
        # No API info at all (legacy id-only call) defaults to guarded, matching
        # behaviour before this split existed. A known, non-guardable-only (or mixed)
        # API set opts a row out instead. Distinct from the project-grant lookup below:
        # that one treats a bare `runtime_api=None` as a real (if unknown) API to check,
        # not as "no information" — so it keeps its own, unrelated fallback.
        def _guard_apis(mid: str) -> set[str]:
            return target_apis.get(mid) or ({runtime_api} if runtime_api else set())
        exempt = set(guardrail_exempt_ids or [])
        guarded_mids = [mid for mid in sorted(set(runtime_ids))
                        if mid not in exempt and (not _guard_apis(mid) or _guard_apis(mid) <= GUARDRAIL_CAPABLE_APIS)]
        unguarded_mids = [mid for mid in sorted(set(runtime_ids)) if mid not in guarded_mids]

    def _resources_for(mids: list[str]) -> list[str]:
        out = []
        for mid in mids:
            if is_inference_profile(mid):
                out.append(inference_profile_arn(mid, region, account_id))
                base_id = _GEO_PREFIX.sub("", mid.rsplit("/", 1)[-1])
                out.append(foundation_model_arn(base_id, region))
                # A runtime Responses / Chat Completions target (any proprietary GPT
                # CRIS id — GPT-5.6, GPT-6, GPT-5.5, GPT-5.4 — by id form) needs
                # InvokeModel on the inference-profile ARN AND the default project
                # ARN; both are required, neither replaces the other. Converse-only
                # routes, Anthropic ids and every other runtime target keep the
                # 2-ARN shape above. The row's own API wins over the plan-wide one,
                # and when the id sits in several rows ANY Responses / Chat row grants
                # it (never last-row-wins, so row order cannot drop the grant).
                row_apis = target_apis.get(mid) or {runtime_api}
                if any(requires_default_project_grant(mid, api) for api in row_apis):
                    out.append(default_project_arn(region, account_id))
            else:
                out.append(foundation_model_arn(mid, region))
        return out

    guarded_resources = _resources_for(guarded_mids)
    unguarded_resources = _resources_for(unguarded_mids)

    # A bare foundation-model id resolves to exactly one resource (its own ARN, with no
    # profile ARN of its own to fall back on). If an unguarded row's inference profile
    # reduces to that same base model, the base ARN is granted unconditionally there —
    # IAM cannot require the guardrail on one route to an ARN while allowing it
    # unconditionally on another route to the identical ARN, so this guarded id's
    # guardrail could never actually be enforced. Profile-routed guarded ids are not
    # affected: their own profile ARN is never shared with another id's profile ARN, so
    # it stays off the unguarded set and keeps its Deny coverage.
    for mid in guarded_mids:
        mid_resources = set(_resources_for([mid]))
        if mid_resources and mid_resources <= set(unguarded_resources):
            raise ValueError(
                f"model id {mid!r} is requested as guarded, but every resource it needs "
                f"({sorted(mid_resources)}) is also granted unconditionally to an unguarded "
                f"row in this same plan, so IAM cannot enforce the guardrail on it. Route "
                f"this id through its own inference profile, or drop the guardrail "
                f"requirement for it.")

    # Emit unless the ONLY reason there are no resources is that every target is
    # mantle-only. A genuinely empty model list keeps the legacy shape (a statement
    # with an empty Resource) so existing callers and tests see no behaviour change.
    runtime_statement = None
    if guarded_resources or (not mantle_ids and not unguarded_resources):
        runtime_statement = {
            "Sid": "BedrockInvokeModelScoped",
            "Effect": "Allow",
            "Action": [
                "bedrock:InvokeModel",
                "bedrock:InvokeModelWithResponseStream",
            ],
            "Resource": sorted(set(guarded_resources)),
        }
        if guardrail_arn is not None:
            # Fail closed: a call that omits this guardrail is denied, so it cannot be
            # bypassed by leaving it off the request. Covers Converse / ConverseStream
            # too, which bedrock:InvokeModel authorizes. ArnLike (not StringEquals) so a
            # published numbered version matches too, not only the DRAFT guardrail_arn
            # setup_bedrock.sh creates (ai-security-core.md Part 4).
            runtime_statement["Condition"] = {
                "ArnLike": {"bedrock:GuardrailIdentifier": f"{guardrail_arn}*"}}
        statements.append(runtime_statement)

    unguarded_statement = None
    if unguarded_resources:
        # These rows cannot carry the guardrail at all, so they are granted the plain,
        # unconditioned InvokeModel/Converse permission rather than being silently
        # blocked by a condition their client code can never satisfy. The guardrail
        # must be enforced in application code (ApplyGuardrail) or by moving the row to
        # a guardrail-capable API; see the Generate-time disclosure for these ids.
        unguarded_statement = {
            "Sid": "BedrockInvokeModelUnguarded",
            "Effect": "Allow",
            "Action": [
                "bedrock:InvokeModel",
                "bedrock:InvokeModelWithResponseStream",
            ],
            "Resource": sorted(set(unguarded_resources)),
        }
        statements.append(unguarded_statement)

    if guardrail_arn is not None and runtime_statement is not None and runtime_statement["Resource"]:
        # Defense in depth (ai-security-core.md Part 4): without this Deny, a broader
        # InvokeModel/Converse grant elsewhere in the account (or a future statement in
        # this same policy) could authorize the same models without the guardrail
        # condition, bypassing the Allow's enforcement. Scoped to exactly the guarded
        # resources — the unguarded ones above are deliberately left ungated. A base
        # foundation-model ARN that a guarded AND an unguarded inference profile both
        # reduce to (same base model, different geo prefix) is dropped from the Deny:
        # it is a real resource the unguarded statement needs, and an explicit Deny
        # would win over that Allow and block the unguarded route too.
        deny_resources = sorted(set(runtime_statement["Resource"]) - set(unguarded_resources))
        if deny_resources:
            statements.append({
                "Sid": "BedrockDenyInvokeWithoutGuardrail",
                "Effect": "Deny",
                "Action": [
                    "bedrock:InvokeModel",
                    "bedrock:InvokeModelWithResponseStream",
                ],
                "Resource": deny_resources,
                "Condition": {"ArnNotLike": {"bedrock:GuardrailIdentifier": f"{guardrail_arn}*"}},
            })

    profile_arns = [inference_profile_arn(mid, region, account_id)
                    for mid in runtime_ids if is_inference_profile(mid)]
    if profile_arns:
        statements.append({
            "Sid": "BedrockGetInferenceProfile",
            "Effect": "Allow",
            "Action": ["bedrock:GetInferenceProfile"],
            "Resource": sorted(set(profile_arns)),
        })

    if stored_response_ops:
        # Stored responses exist on the Responses API of either endpoint, so the grant
        # is dispatched by the endpoint of each `responses` row. A runtime GPT CRIS
        # row on `responses` (the same rows that get the default-project InvokeModel
        # grant for creation) gets GetInvoke / CancelInvoke / DeleteInvoke on the
        # project. A bare Mantle id on `responses` retrieves its stored responses at
        # `GET /v1/responses/{id}` under `bedrock-mantle:CreateInference`, which the
        # BedrockMantleInference statement below already grants — no runtime action is
        # added for it. A Converse / Messages / Chat Completions plan, or a legacy
        # id-only call with no API, has no Responses row on any endpoint and fails
        # closed instead of receiving GetInvoke.
        def _apis(mid: str) -> set:
            return target_apis.get(mid) or {runtime_api}
        runtime_responses_rows = [
            mid for mid in runtime_ids
            if "responses" in _apis(mid) and requires_default_project_grant(mid, "responses")]
        mantle_responses_rows = [mid for mid in mantle_ids if "responses" in _apis(mid)]
        if not runtime_responses_rows and not mantle_responses_rows:
            raise ValueError(
                f"stored-response ops {stored_response_ops} declared but no --target row is a "
                "runtime GPT CRIS id or a bare Mantle id on the `responses` API; retrieving / "
                "canceling / deleting a stored response exists only there, so a converse / "
                "messages / chat_completions plan never gets bedrock:GetInvoke / CancelInvoke / "
                "DeleteInvoke")
        if runtime_responses_rows:
            statements.append({
                "Sid": "BedrockStoredResponseOps",
                "Effect": "Allow",
                "Action": sorted(STORED_RESPONSE_OPS[op] for op in stored_response_ops),
                "Resource": [default_project_arn(region, account_id)],
            })

    if mantle_ids:
        statements.append({
            "Sid": "BedrockMantleInference",
            "Effect": "Allow",
            "Action": [
                "bedrock-mantle:CreateInference",
                "bedrock-mantle:Get*",
                "bedrock-mantle:List*",
            ],
            "Resource": mantle_project_arn(region, account_id),
        })
        # CallWithBearerToken must be scoped to "*" — AWS does not support
        # narrowing it. Required for Bedrock API-key (bearer token) auth, which is
        # how the rewriter's generated client authenticates. Omit only if the app
        # uses SigV4 exclusively.
        statements.append({
            "Sid": "BedrockMantleCallWithBearerToken",
            "Effect": "Allow",
            "Action": ["bedrock-mantle:CallWithBearerToken"],
            "Resource": "*",
        })

    if web_search:
        # All three bedrock-websearch actions take resource `*`; the service's own
        # example scopes them with `aws:RequestedRegion`, its only condition key, and
        # Web Search is strictly regional (security-web-search.html, web-search.html,
        # read 2026-11-09). ExternalWebAccess is added only on explicit confirmation;
        # otherwise the generated client must send `"external_web_access": false`.
        actions = list(WEB_SEARCH_ACTIONS)
        if external_web_access:
            actions.append(WEB_SEARCH_EXTERNAL_ACTION)
        statements.append({
            "Sid": "BedrockWebSearch",
            "Effect": "Allow",
            "Action": sorted(actions),
            "Resource": "*",
            "Condition": {"StringEquals": {"aws:RequestedRegion": region}},
        })

    if guardrail_arn is not None:
        if runtime_statement is None and unguarded_statement is None:
            raise ValueError(
                "guardrail_arn was given but this plan emits no bedrock-runtime "
                "InvokeModel statement to pin it to (every target is mantle-only); the "
                "bedrock:GuardrailIdentifier condition only enforces a guardrail on "
                "bedrock:InvokeModel / Converse, so attach the guardrail on the Mantle "
                "path instead")
        statements.append({
            "Sid": "BedrockApplyGuardrail",
            "Effect": "Allow",
            "Action": sorted(GUARDRAIL_ACTIONS),
            "Resource": [guardrail_arn],
        })

    return {"Version": "2012-10-17", "Statement": statements}


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Generate scoped Bedrock IAM policy")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--models", help="Comma-separated model IDs (legacy single-API form)")
    group.add_argument("--target", action="append", default=[],
                       help="<aws_model_id>=<required_client_api>; repeat once per "
                            "bedrock_models[] row. Each row's API decides its own "
                            "default-project grant (responses/chat_completions add it for a "
                            "runtime GPT CRIS id; converse/messages/invoke do not). An unknown "
                            "or missing API exits 1 with reason unknown_runtime_api.")
    parser.add_argument("--region", required=True, help="AWS region")
    parser.add_argument("--account-id", required=True, help="AWS account ID")
    parser.add_argument("--output", help="Output file (default: stdout)")
    parser.add_argument("--runtime-api", choices=sorted(RUNTIME_APIS),
                        help="Selected runtime API applied to every --models id "
                             "(ignored with --target); responses/chat_completions add the "
                             "default-project grant for runtime GPT CRIS ids, converse/messages "
                             "do not. Omit for the id-only behaviour.")
    parser.add_argument("--migration-path",
                        help="Plan's code_migration.migration_path; an unsupported lane "
                             "(mantle_messages) exits 1 with a JSON reason instead of a policy.")
    parser.add_argument("--stored-response-ops", action="append", default=[],
                        help="retrieve | cancel | delete (comma-joined or repeated): the "
                             "client.responses.<op>(id) calls the source app RETAINS. Adds "
                             "bedrock:GetInvoke / CancelInvoke / DeleteInvoke on project/default "
                             "for a runtime GPT CRIS row on `responses`; a bare Mantle id on "
                             "`responses` is covered by the Mantle statement and adds nothing; "
                             "exits 1 with reason stored_response_ops_no_responses_row when no "
                             "`responses` row exists on either endpoint.")
    parser.add_argument("--mantle-selector", action="append", default=[],
                        help="bedrock_models[].mantle_selector of every mantle_* row (comma-joined "
                             "or repeated). `web_search` adds bedrock-websearch:InvokeSearch + "
                             "InvokeFetch on * with an aws:RequestedRegion condition; the other "
                             "selectors add nothing. Exits 1 with reason unknown_mantle_selector "
                             "for an unknown value, or web_search_without_mantle_row when no "
                             "--target row is a bare Mantle id.")
    parser.add_argument("--external-web-access", action="store_true",
                        help="Pass ONLY when the user explicitly confirmed external web access: "
                             "adds bedrock-websearch:ExternalWebAccess to the web_search "
                             "statement. Without it the generated client must send "
                             "\"external_web_access\": false (the parameter defaults to true and "
                             "every Fetch then fails authorization). Exits 1 with reason "
                             "external_web_access_without_web_search when no web_search selector "
                             "is declared.")
    args = parser.parse_args()

    def _fail(reason: str, detail: str) -> None:
        print(json.dumps({"ok": False, "reason": reason, "lane": args.migration_path,
                          "detail": detail}, indent=2))
        sys.exit(1)

    if args.migration_path in UNSUPPORTED_LANES:
        # The lane stop wins over every other check: nothing on this path is authorized.
        try:
            generate_policy([], args.region, args.account_id, migration_path=args.migration_path)
        except ValueError as e:
            _fail("unsupported_lane", str(e))
    target_apis = None
    if args.target:
        try:
            targets = parse_targets(args.target)
        except ValueError as e:
            _fail("unknown_runtime_api", str(e))
        model_ids = [m for m, _ in targets]
        target_apis = target_apis_by_id(targets)
    else:
        model_ids = [m.strip() for m in args.models.split(",") if m.strip()]
    try:
        stored_response_ops = parse_stored_response_ops(args.stored_response_ops)
    except ValueError as e:
        _fail("unknown_stored_response_op", str(e))
    try:
        mantle_selectors = parse_mantle_selectors(args.mantle_selector)
    except ValueError as e:
        _fail("unknown_mantle_selector", str(e))
    try:
        policy = generate_policy(model_ids, args.region, args.account_id,
                                 runtime_api=args.runtime_api if not args.target else None,
                                 migration_path=args.migration_path, target_apis=target_apis,
                                 stored_response_ops=stored_response_ops,
                                 mantle_selectors=mantle_selectors,
                                 external_web_access=args.external_web_access)
    except ValueError as e:
        message = str(e)
        if message.startswith("stored-response ops"):
            reason = "stored_response_ops_no_responses_row"
        elif message.startswith("web_search selector"):
            reason = "web_search_without_mantle_row"
        elif message.startswith("external web access"):
            reason = "external_web_access_without_web_search"
        elif message.startswith("inference-profile ARN"):
            reason = "inference_profile_arn_invalid"
        else:
            reason = "unknown_runtime_api"
        _fail(reason, message)

    output = json.dumps(policy, indent=2) + "\n"
    if args.output:
        with open(args.output, "w") as f:
            f.write(output)
        print(f"Policy written to {args.output}", file=sys.stderr)
    else:
        print(output)
