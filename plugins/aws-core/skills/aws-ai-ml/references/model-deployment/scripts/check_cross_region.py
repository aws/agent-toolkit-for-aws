"""Check which approved regions can host a JumpStart base model (references/cross-region-fallback.md).

Usage:
    python3 model-deployment/scripts/check_cross_region.py --regions <region>[,<region>...] \
        --model-id <model-id> --model-version <version> --instance-types <type>[,<type>...] \
        [--inference-config-name <name>] [--instance-count <n>] [--home-region <region>] \
        [--only-instance-types]

Run it only with the regions the user approved, after they approved them. It makes read-only calls,
all at once:

  * in the home region (--home-region, else the session's region), one `service-quotas
    list-service-quotas` listing that maps each `<instance-type> for endpoint usage` quota to its
    quota code, which is the same in every region (`list-aws-default-service-quotas` only for a type
    that listing does not name);
  * in each approved region, `sagemaker describe-hub-content` on SageMakerPublicHub for the pinned
    model and version, which also shows whether an organization policy blocks the region, and
    `service-quotas get-service-quota` by code for each instance type it needs and for the
    account's `Number of instances across active endpoints` quota (the AWS default quota when the
    account has none applied).
    The script also counts the instances that the region's endpoints hold, with `sagemaker
    list-endpoints`, `describe-endpoint` and `describe-endpoint-config`.

Prints one JSON object: `regions`, in the order given, each with `region`, `eligible`, `reason`,
and `instance_types` (the requested types the region's hub supports, in the order given, each with
its endpoint quota, or null when it could not be read). When the script counted the region's
endpoints, each type also has `in_use`: the instances of that type that those endpoints hold. A
type fits when its headroom (the quota minus `in_use`) is at least --instance-count. Without
`in_use`, a type fits when its quota is at least --instance-count. Each region also has
`account_total`: its `Number of instances across active endpoints` quota (or null), with `in_use`
when the script counted the endpoints. It fits by the same rule. A region is eligible on three
conditions. Its hub has the model and version. At least one supported type fits or has an unread
quota. Its `account_total` fits or has an unread quota.

An eligible region also lists `instance_pool`: the instance pool to deploy there, at most MAX_POOL
types. It starts with the requested types that fit, and, unless --only-instance-types, adds the
config's other types in that region that fit (or have an unread quota), closest to the requested
types first, so a single requested type still gets fallbacks.
`reason` is null for an eligible region, otherwise one of: `model_not_in_region`,
`config_not_in_region`, `no_supported_instance_type`, `no_quota` (no supported type fits, or
`account_total` does not fit), `endpoint_url_configured`,
`blocked_by_policy`, `access_denied`, `timeout`, `error`. For the last four, `detail` holds the AWS
error code and the start of its message, with the caller's ARN replaced by `<caller>`, so the user
can see which policy blocked the region. For `endpoint_url_configured`, `detail` names the endpoint
URL SageMaker calls go to: a configured URL, such as a VPC interface endpoint, serves one region.

A region that is not eligible but has the model also lists `alternatives`: up to MAX_ALTERNATIVES
other instance types its hub supports that fit (or have an unread quota), closest to the requested
types first (same family, then same size, then the rest, each in hub order), and
`alternatives_config`: the inference config they belong to. That is the requested config when the
region has it; otherwise the region's config closest to the request (one that supports a requested
type, else one with a requested type's family), else null (the model's default).
When the region's hub has the model but not the requested version (a version rolls out region by
region), the region is checked with the version its hub has, named in `model_version`; the field is
present only then.
The whole check stops after DEADLINE seconds: a region still waiting then is reported as it stands,
with `quotas_read: false` when its quotas were not read (they count as unknown), else with reason
`timeout`.
Exits 0 whenever it printed a result, 2 on bad arguments.
"""

import argparse
import json
import os
import re
import sys
import threading
import time
from typing import Any, NamedTuple, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from check_endpoint_quota import ENDPOINT_QUOTA_SUFFIX as QUOTA_SUFFIX  # noqa: E402
from check_endpoint_quota import TOTAL_QUOTA_NAME, count_endpoint_instances  # noqa: E402

HUB_NAME = "SageMakerPublicHub"
TOTAL_QUOTA = "account_total"  # the key of the account's quota across all endpoints, beside the instance types
MAX_ALTERNATIVES = 5
MAX_POOL = 5  # the first type and at most 4 fallback instance types
QUOTA_PAGE_SIZE = 100
USAGE_SECONDS = (
    8.0  # seconds a region gets to count its endpoints' instances. After that, they are unknown.
)


class RegionReads(NamedTuple):
    """What the check read in one region so far."""

    quotas: (
        dict  # instance type, or TOTAL_QUOTA -> endpoint quota. An absent key has an unread quota.
    )
    in_use: Optional[
        dict
    ]  # instance type -> instances that the region's endpoints hold. None: no count.


def _csv(value):
    return [item.strip() for item in value.split(",") if item.strip()]


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--regions", required=True, type=_csv, help="the regions the user approved")
    parser.add_argument("--model-id", required=True)
    parser.add_argument("--model-version", required=True)
    parser.add_argument("--instance-types", required=True, type=_csv)
    parser.add_argument("--inference-config-name")
    parser.add_argument("--instance-count", type=int, default=1)
    parser.add_argument(
        "--home-region", help="where the quota codes are read; defaults to the session's region"
    )
    parser.add_argument(
        "--only-instance-types",
        action="store_true",
        help="the user opted out of an instance pool: use only the requested types",
    )
    return parser


def _quota_key(quota_name):
    """The key of a quota in the check: its instance type, TOTAL_QUOTA for the account total, else None."""
    if quota_name == TOTAL_QUOTA_NAME:
        return TOTAL_QUOTA
    return quota_name[: -len(QUOTA_SUFFIX)] if quota_name.endswith(QUOTA_SUFFIX) else None


def _family_and_size(instance_type):
    parts = instance_type.split(".")
    return (parts[1], parts[2]) if len(parts) == 3 else (instance_type, "")


def rank_alternatives(candidates, requested):
    """Candidates closest to the requested types first: same family, then same size, then the rest."""
    families = {_family_and_size(t)[0] for t in requested}
    sizes = {_family_and_size(t)[1] for t in requested}

    def tier(instance_type):
        family, size = _family_and_size(instance_type)
        return 0 if family in families else 1 if size in sizes else 2

    return sorted(candidates, key=tier)  # stable: hub order within a tier


def closest_config(document, requested):
    """The region's inference config closest to the requested types, or None for the model's default."""
    families = {_family_and_size(t)[0] for t in requested}
    names = list(document.get("InferenceConfigs") or {})
    for matches in (lambda t: t in requested, lambda t: _family_and_size(t)[0] in families):
        for name in names:
            if any(matches(t) for t in supported_instance_types(document, name)):
                return name
    return None


def has_config(document, config_name):
    return isinstance((document.get("InferenceConfigs") or {}).get(config_name), dict)


def supported_instance_types(document, config_name=None):
    """The instance types a hub document supports, for one inference config when it names one."""
    if config_name:
        if not has_config(document, config_name):
            return []
        config = document["InferenceConfigs"][config_name]
        merged = dict(document)
        components = document.get("InferenceConfigComponents") or {}
        for name in config.get("ComponentNames") or []:
            merged.update(components.get(name) or {})
        return list(merged.get("SupportedInferenceInstanceTypes") or [])
    return list(document.get("SupportedInferenceInstanceTypes") or [])


DETAIL_MAX = 300
# The caller's ARN in an access-denied message names the account and the role session.
_CALLER = re.compile(
    r"arn:aws[a-z-]*:(?:sts|iam)::\d{12}:(?:assumed-role|user|role|federated-user)/\S+"
)


def _error_detail(exc):
    error = (getattr(exc, "response", None) or {}).get("Error", {})
    code = error.get("Code") or type(exc).__name__
    message = _CALLER.sub("<caller>", error.get("Message") or str(exc))
    return f"{code}: {message}"[:DETAIL_MAX]


def _error_reason(exc):
    code = (getattr(exc, "response", None) or {}).get("Error", {}).get("Code", "")
    message = str(exc)
    if code in ("ResourceNotFound", "ResourceNotFoundException"):
        return "model_not_in_region"
    if code in ("AccessDeniedException", "AccessDenied"):
        return "blocked_by_policy" if "service control policy" in message else "access_denied"
    if type(exc).__name__ in ("ConnectTimeoutError", "ReadTimeoutError", "EndpointConnectionError"):
        return "timeout"
    return "error"


class QuotaCodes:
    """The codes of the endpoint quotas (each instance type, and the account total), read in the home region.

    Listing quotas is the slow part of the check (thousands of quotas, many pages), so the listing is
    shared by all regions and read only as far as needed: up to the codes of the types asked about,
    and further only when a region needs an alternative's code. The codes are the same in every region.
    """

    def __init__(self, client_for, home_region):
        self._client_for = client_for
        self._home_region = home_region
        self._codes = {}
        self._lock = threading.Lock()
        self._listings = None

    def _pages(self):
        client = self._client_for("service-quotas", self._home_region)
        for operation in ("list_service_quotas", "list_aws_default_service_quotas"):
            pages = client.get_paginator(operation).paginate(
                ServiceCode="sagemaker", PaginationConfig={"PageSize": QUOTA_PAGE_SIZE}
            )
            yield from pages

    def get(self, instance_type):
        """The type's quota code, reading further into the listing only while it is still unknown."""
        with self._lock:
            if self._listings is None:
                self._listings = self._pages()
            while instance_type not in self._codes and self._listings is not None:
                try:
                    page = next(self._listings)
                except StopIteration:
                    self._listings = iter(())  # read to the end: the type has no quota code
                    break
                except Exception:  # noqa: BLE001 - codes unknown from here; quotas read as unknown
                    self._listings = iter(())
                    break
                for quota in page.get("Quotas", []):
                    key = _quota_key(quota.get("QuotaName") or "")
                    if key and quota.get("QuotaCode"):
                        self._codes.setdefault(key, quota["QuotaCode"])
            return self._codes.get(instance_type)

    def prefetch(self, instance_types):
        for instance_type in instance_types:
            self.get(instance_type)


def _quota_value(client, code):
    """The applied quota, else the AWS default; None when neither can be read."""
    for read in (client.get_service_quota, client.get_aws_default_service_quota):
        try:
            return read(ServiceCode="sagemaker", QuotaCode=code)["Quota"]["Value"]
        except Exception as exc:  # noqa: BLE001
            code_name = (getattr(exc, "response", None) or {}).get("Error", {}).get("Code", "")
            if code_name != "NoSuchResourceException":
                return None
    return None


def endpoint_quotas(client, instance_types, codes):
    """Map each instance type to its `for endpoint usage` quota in the client's region (None: unknown)."""
    found = {}

    def read(instance_type):
        code = codes.get(instance_type)
        found[instance_type] = _quota_value(client, code) if code else None

    # Daemon threads, like the regions': a read that never returns cannot hold the process open.
    threads = [threading.Thread(target=read, args=(t,), daemon=True) for t in instance_types]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return {t: found.get(t) for t in instance_types}


def _quotas_or_empty(client, instance_types, codes):
    if not instance_types:
        return {}
    try:
        return endpoint_quotas(client, instance_types, codes)
    except Exception:  # noqa: BLE001 - quotas unknown; the deploy itself is the final check
        return {}


def _instances_in_use(sagemaker):
    """The instances that the region's endpoints hold, by instance type, or None when the count failed."""
    try:
        return count_endpoint_instances(sagemaker, time.monotonic() + USAGE_SECONDS)
    except Exception:  # noqa: BLE001 - usage unknown: the quota alone then decides
        return None


def _account_total(reads):
    """The `account_total` of a region: the quota across all endpoints, and the instances they hold when counted."""
    used = {} if reads.in_use is None else {"in_use": sum(reads.in_use.values())}
    return {"quota": reads.quotas.get(TOTAL_QUOTA), **used}


def check_region(region, args, client_for, codes, progress=lambda row: None):
    """One region's result. `client_for(service, region)` returns a boto3 client; `progress` receives
    the region's result so far, with quotas unknown, once its hub read is done."""
    row = {"region": region, "eligible": False, "reason": None, "instance_types": []}
    request = {"HubName": HUB_NAME, "HubContentType": "Model", "HubContentName": args.model_id}
    try:
        sagemaker = client_for("sagemaker", region)
        if f".{region}." not in sagemaker.meta.endpoint_url:
            row.update(
                reason="endpoint_url_configured",
                detail=f"SageMaker calls go to {sagemaker.meta.endpoint_url}",
            )
            return row
        try:
            response = sagemaker.describe_hub_content(
                **request, HubContentVersion=args.model_version
            )
        except Exception as exc:  # noqa: BLE001
            if _error_reason(exc) != "model_not_in_region":
                raise
            response = sagemaker.describe_hub_content(
                **request
            )  # the version this region has, if any
            row["model_version"] = response.get("HubContentVersion")
        document = json.loads(response.get("HubContentDocument") or "{}")
    except Exception as exc:  # noqa: BLE001 - every failure becomes a reason, never a crash
        row["reason"] = _error_reason(exc)
        if row["reason"] != "model_not_in_region":
            row["detail"] = _error_detail(exc)
        return row
    config = args.inference_config_name
    config_missing = bool(config) and not has_config(document, config)
    # Alternatives come from the requested config, or, when the region lacks it, from the closest one.
    alternatives_config = (
        closest_config(document, args.instance_types) if config_missing else config
    )
    supported = supported_instance_types(document, alternatives_config)
    in_region = [] if config_missing else [t for t in args.instance_types if t in supported]
    # Under another config, the requested types themselves are candidates too.
    others = [t for t in supported if config_missing or t not in args.instance_types]
    # The requested types' quotas and the others' (for the instance pool, or the alternatives) are read
    # at once; with --only-instance-types, the others' only when the region needs alternatives.
    pool_others = not args.only_instance_types

    def build(reads):
        def entry(instance_type):
            used = {} if reads.in_use is None else {"in_use": reads.in_use.get(instance_type, 0)}
            return {
                "instance_type": instance_type,
                "quota": reads.quotas.get(instance_type),
                **used,
            }

        def fits(instance_type):  # a quota that could not be read does not rule a type out
            quota = reads.quotas.get(instance_type)
            return (
                quota is None
                or quota - (reads.in_use or {}).get(instance_type, 0) >= args.instance_count
            )

        total = _account_total(reads)
        total_fits = (
            total["quota"] is None or total["quota"] - total.get("in_use", 0) >= args.instance_count
        )
        out = dict(row, instance_types=[entry(t) for t in in_region], account_total=total)
        if not total_fits:
            # No type can start in a region whose account total is in use, so the region has no alternative.
            out.update(reason="no_quota", alternatives=[], alternatives_config=alternatives_config)
            return out
        if any(fits(t) for t in in_region):
            extra = (
                rank_alternatives([t for t in others if fits(t)], args.instance_types)
                if pool_others
                else []
            )
            out.update(
                eligible=True,
                instance_pool=[entry(t) for t in [t for t in in_region if fits(t)] + extra][
                    :MAX_POOL
                ],
            )
            return out
        out["reason"] = (
            "config_not_in_region"
            if config_missing
            else "no_supported_instance_type" if not in_region else "no_quota"
        )
        out["alternatives"] = [
            entry(t) for t in rank_alternatives([t for t in others if fits(t)], args.instance_types)
        ][:MAX_ALTERNATIVES]
        out["alternatives_config"] = alternatives_config
        return out

    # Until the quotas are read, the region stands with quotas unknown, so a slow quota read still
    # leaves a result when the check's deadline comes.
    # Before the endpoint count ends, the region stands with the quotas alone.
    progress(dict(build(RegionReads({}, None)), quotas_read=False))
    quotas_client = client_for("service-quotas", region)
    quotas = _quotas_or_empty(
        quotas_client, [TOTAL_QUOTA] + in_region + (others if pool_others else []), codes
    )
    progress(build(RegionReads(quotas, None)))
    in_use = _instances_in_use(sagemaker)
    if not pool_others and not build(RegionReads(quotas, in_use))["eligible"]:
        quotas.update(_quotas_or_empty(quotas_client, others, codes))
    return build(RegionReads(quotas, in_use))


def default_client_for():
    import boto3
    from botocore.config import Config

    # Short timeouts and few retries: an endpoint the network cannot reach fails fast, within DEADLINE.
    config = Config(
        connect_timeout=2, read_timeout=5, retries={"max_attempts": 2, "mode": "adaptive"}
    )
    # A session per call: sessions are not thread-safe, and each region runs on its own thread.
    return lambda service, region: boto3.session.Session().client(
        service, region_name=region, config=config
    )


DEADLINE = 20.0  # seconds for the whole check; a region still waiting then is reported as it stands


def run(args, client_for, deadline=DEADLINE):
    codes = QuotaCodes(client_for, args.home_region)
    latest: dict[str, Any] = {}  # region -> its result so far

    def one(region):
        latest[region] = check_region(
            region, args, client_for, codes, progress=lambda row: latest.__setitem__(region, row)
        )

    # Daemon threads: a call that never returns cannot hold the process past the deadline.
    threads = [
        threading.Thread(
            target=codes.prefetch, args=([*args.instance_types, TOTAL_QUOTA],), daemon=True
        )
    ]
    threads += [
        threading.Thread(target=one, args=(region,), daemon=True) for region in args.regions
    ]
    for thread in threads:
        thread.start()
    end = time.monotonic() + deadline
    for thread in threads[1:]:
        thread.join(max(0.0, end - time.monotonic()))
    timeout = {
        "eligible": False,
        "reason": "timeout",
        "instance_types": [],
        "detail": f"no answer from the region within {deadline:.0f} s",
    }
    # A region that finished, else its result with quotas unknown, else a timeout.
    return {
        "regions": [latest.get(region) or dict(timeout, region=region) for region in args.regions]
    }


def _session_region():
    import boto3

    return boto3.session.Session().region_name or os.environ.get("AWS_REGION")


def main(argv=None, client_for=None):
    args = build_parser().parse_args(argv)
    if args.instance_count < 1:
        print("--instance-count must be at least 1", file=sys.stderr)
        return 2
    if not args.regions:
        print("--regions must name at least one region", file=sys.stderr)
        return 2
    args.home_region = args.home_region or _session_region()
    if not args.home_region:
        print("--home-region is required when the session has no region", file=sys.stderr)
        return 2
    print(json.dumps(run(args, client_for or default_client_for()), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
