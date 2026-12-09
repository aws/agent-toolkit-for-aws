# model_access_probe.py
"""Per-model Bedrock access-probe: is a model reachable, and by which door.

This is the single source of truth for the "access-only preflight" logic — given
one model id, an AWS Region and (for the chat lanes) the row's client API, probe
the right Bedrock endpoint and classify the result into a structured verdict
(`{"ok", "reason", "detail", ...}`). It answers two questions per model: can this
account invoke it at all, and on which endpoint (bedrock-runtime Converse /
InvokeModel, the runtime OpenAI-compatible or Anthropic Messages APIs, the
bedrock-mantle Responses API, or the control-plane image check).

Canonical copy: `skills/shared/ai/model_access_probe.py`. A byte-identical copy is
kept at `skills/llm-to-bedrock/scripts/model_access_probe.py` so llm-to-bedrock's
`preflight_bedrock.py` can import it as a sibling and run it from its pinned uv
project; a test asserts the two copies are identical. Edit this canonical file,
then copy it over the scripts/ copy in the same change (same rule as
`iam_policy.py` / `model_catalog.py`).

The probes here are intentionally minimal: a one-token request on the selected
API, read for authorization — not a functional test. A throttle (429 /
ThrottlingException) is reported as authorized (`throttled_ok`) because reaching
the quota ceiling still proves the call was allowed. Dependency-missing branches
fail CLOSED (`*_deps_missing`) rather than passing with access unverified.
"""
import json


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


def classify_invoke_error(code: str, message: str) -> dict:
    """Pure: map a botocore error code to a structured preflight verdict."""
    if code in ("AccessDeniedException",):
        # Bedrock raises AccessDeniedException for two distinct problems:
        # (a) model access not enabled in the Bedrock console (message mentions
        #     model access / "use the model"), fixed in the console, not IAM;
        # (b) the IAM principal lacks bedrock:InvokeModel, fixed in IAM.
        # Sending the user to the wrong fix wastes their time — disambiguate
        # on the message text.
        lowered = message.lower()
        if ("model access" in lowered or "access to the model" in lowered
                or "use the model" in lowered or "model is not" in lowered):
            return {"ok": False, "reason": "model_access",
                    "detail": f"Bedrock model access not enabled for this model — {message}. "
                              f"Enable it in the Bedrock console (Model access page); "
                              f"this is separate from IAM."}
        return {"ok": False, "reason": "authz",
                "detail": f"IAM denies bedrock:InvokeModel — {message}. "
                          f"Grant bedrock:InvokeModel to this principal."}
    if code in ("ValidationException", "ResourceNotFoundException"):
        return {"ok": False, "reason": "model_unavailable",
                "detail": f"Model not available in this region — {message}. "
                          f"Try a cross-region inference profile (e.g. us.<model-id>)."}
    if code in ("ThrottlingException", "ServiceQuotaExceededException"):
        # We got far enough to be throttled => we are authorized.
        return {"ok": True, "reason": "throttled_ok",
                "detail": "Authorized (probe throttled, which still proves access)."}
    if code in ("UnrecognizedClientException", "InvalidSignatureException",
                "ExpiredTokenException", "ExpiredToken"):
        return {"ok": False, "reason": "credentials",
                "detail": f"AWS credentials invalid or expired — {message}. "
                          f"Run 'aws configure', refresh your SSO session, or set AWS_PROFILE."}
    return {"ok": False, "reason": "unknown", "detail": f"{code}: {message}"}


def is_embedding_model(model_id: str) -> bool:
    """Pure: embedding models don't speak the Converse API."""
    return "embed" in model_id.lower()


def _base_model_id(model_id: str) -> str:
    """Pure: the foundation-model id, without a Geo/Global inference-profile prefix."""
    head, _, rest = model_id.partition(".")
    return rest if head in model_catalog.profile_prefixes() and rest else model_id


def is_image_model(model_id: str) -> bool:
    """Pure: image-generation ids. Every Stability AI model on Bedrock outputs an image, and
    Stable Image Core / Ultra are the image targets bedrock-migration-assessment Design writes.
    The name only admits the row to the image check; probe_image_model then asks Bedrock for
    the model's output modality, so a mis-named id still fails."""
    return _base_model_id(model_id).lower().startswith("stability.")


def create_bedrock_control_client(region: str):
    import boto3
    return boto3.client("bedrock", region_name=region)


def probe_image_model(model_id: str, region: str, lifecycle_accepted: bool = False) -> dict:
    """Check an image row without generating an image, which Bedrock bills per image.

    GetFoundationModel shows whether the Region serves the id, that it outputs an image, and
    its lifecycle status. It does not show model access or the bedrock:InvokeModel permission,
    so a pass says so (reason image_unprobed).

    A model Bedrock does not report as ACTIVE fails the row (reason image_model_not_active): new
    migrations target Active models, so the user decides. It passes, with lifecycle_warning, only
    when the user accepted that model (lifecycle_accepted, from --accept-image-lifecycle).
    """
    from botocore.exceptions import BotoCoreError, ClientError
    base = _base_model_id(model_id)
    try:
        details = create_bedrock_control_client(region).get_foundation_model(modelIdentifier=base).get("modelDetails") or {}
    except ClientError as e:
        err = e.response.get("Error", {})
        code, message = err.get("Code", "Unknown"), err.get("Message", str(e))
        if code in ("ValidationException", "ResourceNotFoundException"):
            return {"ok": False, "reason": "image_model_unavailable",
                    "detail": f"Bedrock does not offer {base} in {region} — {message.rstrip('.')}. Its model card lists "
                              f"the Regions that serve it."}
        if code == "AccessDeniedException":
            return {"ok": False, "reason": "authz",
                    "detail": f"IAM denies bedrock:GetFoundationModel — {message}. Preflight reads the image "
                              f"model's Region and lifecycle with it instead of generating an image. Grant "
                              f"bedrock:GetFoundationModel to this principal."}
        if code in ("UnrecognizedClientException", "InvalidSignatureException", "ExpiredTokenException", "ExpiredToken"):
            return classify_invoke_error(code, message)
        # Anything else, a throttled lookup included, says nothing about the model: do not pass it.
        return {"ok": False, "reason": "unknown", "detail": f"GetFoundationModel for {base} failed — {code}: {message}"}
    except BotoCoreError as e:
        return {"ok": False, "reason": "credentials", "detail": f"{type(e).__name__}: {e}"}
    modalities = [str(m).upper() for m in details.get("outputModalities") or []]
    if "IMAGE" not in modalities:
        return {"ok": False, "reason": "unknown_runtime_api",
                "detail": f"{base} was given the invoke API of an image row, but Bedrock lists its output as "
                          f"{', '.join(modalities) or 'unknown'} in {region}. invoke is for embedding and image "
                          f"rows only; resolve the row's API in the saved plan first."}
    status = str((details.get("modelLifecycle") or {}).get("status") or "unknown")
    verdict = {"ok": True, "reason": "image_unprobed",
               "detail": f"Bedrock lists {base} in {region} as an image model (lifecycle {status}). Preflight "
                         f"does not generate an image, which is billed per image, so model access and the "
                         f"bedrock:InvokeModel permission are not verified; confirm them in the Bedrock "
                         f"console before cutover."}
    if status.upper() != "ACTIVE":
        end = (details.get("modelLifecycle") or {}).get("endOfLifeTime")
        reported = f"Bedrock reports {base} as {status} in {region}" + (f", end of life {str(end)[:10]}" if end else "")
        if not lifecycle_accepted:
            return {"ok": False, "reason": "image_model_not_active", "lifecycle_status": status,
                    "detail": f"{reported}. New migrations target Active models. Choose an Active image model in "
                              f"bedrock-migration-assessment Design, or run preflight again with "
                              f"--accept-image-lifecycle {base} to continue with this one."}
        verdict["lifecycle_accepted"] = True
        verdict["lifecycle_warning"] = f"{reported}. The user chose to continue with it; plan its replacement."
    return verdict


def is_mantle_model(model_id: str) -> bool:
    """Pure: ids that must be probed via the mantle Responses API rather than
    Converse/InvokeModel. Matches the BARE proprietary GPT ids (`openai.gpt-5*`,
    `openai.gpt-6*` — covers GPT-5.5/5.4/5.6 and GPT-6 Astra/Sol/Luna/6.1 Sol).
    The bare id is the bedrock-mantle form for every proprietary GPT model; none
    of them has a bedrock-runtime in-region form. Deliberately does NOT match:
    - gpt-oss ids (Converse-capable on bedrock-runtime), and
    - CRIS profile ids (`us.`/`in.`/`global.` prefixed) for any proprietary GPT
      model, GPT-5.5/5.4 included (their model cards list `us.`/`global.` ids on
      bedrock-runtime) — those are bedrock-runtime targets where Converse IS
      supported, so falling through to the standard Converse probe is the
      correct behavior, not an accident."""
    mid = model_id.lower()
    return (mid.startswith("openai.gpt-5") or mid.startswith("openai.gpt-6")) and "oss" not in mid



def normalize_api_path(plan_path: str | None, model_ids: list[str],
                       runtime_api: str | None = None) -> str:
    """Resolve a missing legacy path once for evaluator and rewriter dispatch.

    Explicit plans retain their chosen API. A `runtime_openai_cris` plan must
    name the source app's API (`responses` or `chat_completions`; `converse` only
    when the plan recorded it explicitly) — it fails closed rather than silently
    falling back to Converse. Legacy bare proprietary GPT targets use Mantle
    Responses; legacy runtime targets with no path at all retain Converse.
    A mixed legacy target set needs an explicit plan rather than an unsafe guess.
    """
    if plan_path == "mantle" and model_ids and all(is_mantle_model(mid) for mid in model_ids):
        return "mantle_openai_responses"
    if plan_path == "runtime_openai_cris":
        paths = {"converse": plan_path, "responses": "runtime_openai_responses",
                 "chat_completions": "runtime_openai_chat"}
        if runtime_api is None:
            raise ValueError(
                "runtime_openai_cris plan has no explicit API — record the source app's API "
                "(responses or chat_completions) as required_client_api; Converse is never "
                "the implicit default")
        if runtime_api not in paths:
            raise ValueError("Unknown runtime API; resolve the saved migration plan")
        return paths[runtime_api]
    if plan_path:
        return plan_path
    if not model_ids:
        raise ValueError("No validated target model IDs to resolve an API path")
    mantle = [is_mantle_model(mid) for mid in model_ids]
    if all(mantle):
        return "mantle_openai_responses"
    if any(mantle):
        raise ValueError("Mixed Mantle and runtime targets require an explicit migration plan")
    return "converse"


def create_openai_client(model_id: str, region: str, max_retries: int = 2):
    """Build the selected endpoint's client without changing the invocation ID."""
    from aws_bedrock_token_generator import provide_token
    if is_mantle_model(model_id):
        from openai import BedrockOpenAI
        return BedrockOpenAI(
            aws_region=region, bedrock_token_provider=lambda: provide_token(region=region),
            max_retries=max_retries,
        )
    from openai import OpenAI
    return OpenAI(
        base_url=f"https://bedrock-runtime.{region}.amazonaws.com/openai/v1",
        api_key=lambda: provide_token(region=region), max_retries=max_retries,
    )


def probe_runtime_openai_model(model_id: str, region: str, api_surface: str) -> dict:
    """Probe the selected runtime Chat/Responses API, not a Converse substitute."""
    try:
        client = create_openai_client(model_id, region, max_retries=0)
        if api_surface == "chat_completions":
            client.chat.completions.create(
                model=model_id, messages=[{"role": "user", "content": "ping"}])
        else:
            client.responses.create(model=model_id, input="ping", max_output_tokens=16)
        return {"ok": True, "reason": "ok", "detail": f"Runtime {api_surface} API authorized."}
    except ImportError as e:
        return {"ok": False, "reason": "openai_deps_missing",
                "detail": f"Cannot verify the runtime OpenAI API: {e}. Re-sync scripts/pyproject.toml."}
    except Exception as e:
        code = {401: "UnrecognizedClientException", 403: "AccessDeniedException",
                 404: "ResourceNotFoundException", 429: "ThrottlingException"}.get(
                     getattr(e, "status_code", None), "unknown")
        return classify_invoke_error(code, str(e))


def create_messages_client(region: str, http_client=None, max_retries: int = 0):
    """Anthropic SDK client for the bedrock-runtime Messages endpoint.

    Public basis: https://docs.aws.amazon.com/bedrock/latest/userguide/inference-messages-api.html
    (read 2026-11-07) — base_url `https://bedrock-runtime.{region}.amazonaws.com/anthropic`
    and a Bedrock bearer token passed as `api_key`. The pinned Anthropic SDK takes a
    STRING credential only, so the token is minted here, once per client, and never
    passed as a callable; callers create a client per request boundary and close it
    (`with create_messages_client(region) as client:`)."""
    import anthropic
    from aws_bedrock_token_generator import provide_token
    extra = {"http_client": http_client} if http_client is not None else {}
    return anthropic.Anthropic(
        base_url=f"https://bedrock-runtime.{region}.amazonaws.com/anthropic",
        api_key=provide_token(region=region), max_retries=max_retries, **extra,
    )


def probe_runtime_messages_model(model_id: str, region: str) -> dict:
    """Probe the runtime Anthropic Messages API for the exact validated profile.

    Fails CLOSED when the Anthropic SDK or the token generator is missing, for the
    same reason probe_mantle_model does: a missing dependency would otherwise turn
    the preflight into an unconditional pass with access never verified."""
    try:
        with create_messages_client(region) as client:
            client.messages.create(model=model_id, max_tokens=16,
                                   messages=[{"role": "user", "content": "ping"}])
        return {"ok": True, "reason": "ok", "detail": "Runtime Anthropic Messages API authorized."}
    except ImportError as e:
        return {"ok": False, "reason": "messages_deps_missing",
                "detail": f"Cannot verify the runtime Anthropic Messages API for {model_id}: {e}. "
                          f"This needs 'anthropic' and 'aws-bedrock-token-generator', both "
                          f"declared in scripts/pyproject.toml — re-sync the pinned environment "
                          f"(`uv sync --project <scripts dir>`). Access was NOT verified; "
                          f"preflight fails closed rather than assuming it works."}
    except Exception as e:  # noqa: BLE001 - SDK raises many types; status is what matters
        code = {401: "UnrecognizedClientException", 403: "AccessDeniedException",
                 404: "ResourceNotFoundException", 429: "ThrottlingException"}.get(
                     getattr(e, "status_code", None), "unknown")
        return classify_invoke_error(code, str(e))


def classify_mantle_error(status: int | None, message: str) -> dict:
    """Pure: map an OpenAI-SDK HTTP status from the mantle endpoint to a verdict.

    Mirrors classify_invoke_error's contract but for the mantle surface, where the
    remedies differ: IAM needs bedrock-mantle:* actions (not bedrock:InvokeModel),
    and mantle itself has no cross-region form — though for Astra / GPT-5.6 a
    bedrock-runtime CRIS id can cover the region instead."""
    if status in (401, 403):
        lowered = message.lower()
        if ("model access" in lowered or "access to the model" in lowered
                or "use the model" in lowered or "not authorized to use" in lowered):
            return {"ok": False, "reason": "model_access",
                    "detail": f"Bedrock model access not enabled for this model — {message}. "
                              f"Enable it in the Bedrock console (Model access page); "
                              f"this is separate from IAM."}
        return {"ok": False, "reason": "authz",
                "detail": f"IAM denies mantle inference — {message}. Grant bedrock-mantle "
                          f"actions (e.g. the AmazonBedrockMantleInferenceAccess managed "
                          f"policy); bedrock:InvokeModel does NOT authorize these models."}
    if status == 404:
        return {"ok": False, "reason": "model_unavailable",
                "detail": f"Model not available at this mantle endpoint/region — {message}. "
                          f"Mantle is in-region only; for GPT-5.6 try a bedrock-runtime CRIS "
                          f"id (us./in./global. prefixed); for GPT-6 Astra use us-east-1/us-west-2 "
                          f"mantle or a supported us./global. runtime CRIS path. "
                          f"For GPT-5.5/5.4 switch to a supported mantle region, a "
                          f"us./global. bedrock-runtime CRIS id, or a different model."}
    if status == 429:
        # Reaching a token-per-minute ceiling still proves we are authorized.
        return {"ok": True, "reason": "throttled_ok",
                "detail": "Authorized (probe throttled on a TPM quota, which still proves access)."}
    return {"ok": False, "reason": "unknown", "detail": f"{status}: {message}"}


def probe_mantle_model(model_id: str, region: str) -> dict:
    """Real minimal probe against the mantle Responses API.

    Fails CLOSED when the OpenAI SDK is missing. This deliberately does NOT follow
    the `embedding_unprobed` precedent: that one passes because an unrecognized
    embedding family is a rare edge case, whereas a missing SDK here would be the
    normal path for every run if the dependency were absent — returning ok=True
    would turn a fail-fast preflight into an unconditional green light and let the
    migration proceed with endpoint, model, and IAM access never checked. Both
    packages are declared in pyproject.toml, so reaching this branch means the
    pinned environment is broken and the operator needs to know."""
    try:
        from aws_bedrock_token_generator import provide_token
        from openai import BedrockOpenAI
    except ImportError as e:
        return {"ok": False, "reason": "mantle_deps_missing",
                "detail": f"Cannot probe mantle-only model {model_id}: {e}. This needs "
                          f"'openai>=2.45.0' and 'aws-bedrock-token-generator', both declared "
                          f"in scripts/pyproject.toml — re-sync the pinned environment "
                          f"(`uv sync --project <scripts dir>`). Access was NOT verified; "
                          f"preflight fails closed rather than assuming it works."}
    try:
        client = BedrockOpenAI(
            aws_region=region,
            bedrock_token_provider=lambda: provide_token(region=region),
            max_retries=0,
        )
        client.responses.create(model=model_id, input="ping", max_output_tokens=16, store=False)
        return {"ok": True, "reason": "ok", "detail": "Mantle Responses API authorized."}
    except Exception as e:  # noqa: BLE001 - SDK raises many types; status is what matters
        status = getattr(e, "status_code", None)
        if status is None:
            resp = getattr(e, "response", None)
            status = getattr(resp, "status_code", None)
        if status is None:
            return {"ok": False, "reason": "credentials",
                    "detail": f"{type(e).__name__}: {e}. Check AWS credentials, the region "
                              f"name, and network access to the bedrock-mantle endpoint."}
        return classify_mantle_error(int(status), str(e))


def _embed_request_body(model_id: str) -> dict | None:
    """Pure: minimal valid request body per embedding-model family; None if unknown."""
    parts = model_id.split(".")
    vendor = parts[1] if parts[0] in model_catalog.profile_prefixes() and len(parts) > 1 else parts[0]
    if vendor == "amazon":
        return {"inputText": "ping"}
    if vendor == "cohere":
        return {"texts": ["ping"], "input_type": "search_document"}
    return None


def probe_model(client, model_id: str) -> dict:
    """Real minimal probe: Converse for chat models, InvokeModel for embeddings."""
    region = getattr(getattr(client, "meta", None), "region_name", None)
    in_region = model_catalog.opus_55_runtime_in_region_regions()
    if model_id == model_catalog.OPUS_55_ID and region not in in_region:
        return {"ok": False, "reason": "inference_profile_required",
                "detail": f"Opus 5.5 runtime in-region access is documented only in "
                          f"{', '.join(sorted(in_region))} (shared model catalog). Elsewhere, use a "
                          f"supported Geo/Global profile for Converse, or verify a supported Mantle "
                          f"Messages path separately."}
    from botocore.exceptions import BotoCoreError, ClientError
    try:
        if is_embedding_model(model_id):
            body = _embed_request_body(model_id)
            if body is None:
                # Unknown embedding family — probing with a wrong body would
                # produce a ValidationException indistinguishable from a real
                # availability problem. Pass with an explicit caveat instead.
                return {"ok": True, "reason": "embedding_unprobed",
                        "detail": "Embedding model from an unrecognized family — access not "
                                  "verified by preflight; confirm in the Bedrock console."}
            client.invoke_model(modelId=model_id, body=json.dumps(body),
                                contentType="application/json", accept="application/json")
            return {"ok": True, "reason": "ok", "detail": "InvokeModel (embedding) authorized."}
        client.converse(
            modelId=model_id,
            messages=[{"role": "user", "content": [{"text": "ping"}]}],
            inferenceConfig={"maxTokens": 1},
        )
        return {"ok": True, "reason": "ok", "detail": "InvokeModel authorized."}
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code", "Unknown")
        msg = e.response.get("Error", {}).get("Message", str(e))
        return classify_invoke_error(code, msg)
    except BotoCoreError as e:
        # NoCredentialsError, EndpointConnectionError, SSO token errors, etc.
        # These are config problems on the caller's machine, not Bedrock verdicts.
        return {"ok": False, "reason": "credentials",
                "detail": f"{type(e).__name__}: {e}. "
                          f"Run 'aws configure', refresh your SSO session, or check the region name."}
