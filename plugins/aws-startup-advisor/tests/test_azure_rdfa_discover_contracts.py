"""Behavioral and prose contracts for Azure RDfA discovery."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
DISCOVER_DIR = PLUGIN_ROOT / "skills/azure-to-aws/references/phases/discover"
DISCOVER = DISCOVER_DIR / "discover.md"
DISCOVER_RDFA = DISCOVER_DIR / "discover-rdfa.md"
DISCOVER_ASSEMBLE = DISCOVER_DIR / "discover-assemble.md"
DISCOVER_LIVE = DISCOVER_DIR / "discover-live.md"
ESTIMATE = DISCOVER_DIR.parent / "estimate/estimate.md"
ESTIMATE_INFRA = DISCOVER_DIR.parent / "estimate/estimate-infra.md"
SCHEMA_AZURE = PLUGIN_ROOT / "skills/azure-to-aws/references/shared/schema-discover-azure.md"
SCHEMA_AI = PLUGIN_ROOT / "skills/azure-to-aws/references/shared/schema-discover-ai.md"
THRESHOLDS = PLUGIN_ROOT / "skills/azure-to-aws/knowledge/estimate/rightsizing-thresholds.json"
DISK_EBS = PLUGIN_ROOT / "skills/azure-to-aws/knowledge/design/disk-ebs-sizing.json"
FAST_PATH = PLUGIN_ROOT / "skills/azure-to-aws/knowledge/design/fast-path-services.json"
FIXTURE_ROOT = PLUGIN_ROOT / "fixtures/azure-rdfa-report"
PROJECTION_VERSION = 2
ESTIMATE_INFRA = DISCOVER_DIR.parent / "estimate/estimate-infra.md"
FINAL_RUN = PLUGIN_ROOT / "fixtures/azure-rdfa-final/after-discover"
VALIDATOR = PLUGIN_ROOT / "scripts/validate-artifacts.py"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _load(name: str) -> dict:
    return json.loads((FIXTURE_ROOT / name).read_text(encoding="utf-8"))


def _flatten_metric_batches(batches: list[dict]) -> list[dict]:
    rows = []
    for batch in batches:
        assert isinstance(batch, dict) and isinstance(batch.get("Metrics"), list)
        rows.extend(batch["Metrics"])
    return rows


def _eligible(row: dict, window_days=None, minimum=14) -> bool:
    return (
        row["MetricError"] is False
        and row["MetricCount"] > 0
        and isinstance(window_days, (int, float))
        and window_days >= minimum
    )


def _parse_grain_hours(value) -> float | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    timespan = re.fullmatch(
        r"(?:(?P<days>\d+)\.)?(?P<hours>\d{1,2}):(?P<minutes>\d{2}):(?P<seconds>\d{2}(?:\.\d+)?)",
        text,
    )
    if timespan:
        parts = {key: float(number or 0) for key, number in timespan.groupdict().items()}
        if parts["hours"] > 23 or parts["minutes"] > 59 or parts["seconds"] >= 60:
            return None
        hours = parts["days"] * 24 + parts["hours"] + parts["minutes"] / 60 + parts["seconds"] / 3600
        return hours if hours > 0 else None
    iso8601 = re.fullmatch(
        r"P(?:(?P<days>\d+(?:\.\d+)?)D)?(?:T(?:(?P<hours>\d+(?:\.\d+)?)H)?(?:(?P<minutes>\d+(?:\.\d+)?)M)?(?:(?P<seconds>\d+(?:\.\d+)?)S)?)?",
        text,
    )
    if not iso8601 or not any(iso8601.groupdict().values()):
        return None
    parts = {key: float(number or 0) for key, number in iso8601.groupdict().items()}
    hours = parts["days"] * 24 + parts["hours"] + parts["minutes"] / 60 + parts["seconds"] / 3600
    return hours if hours > 0 else None


def _window_days(row: dict):
    # MetricCount counts non-null samples; MetricTotalCount counts every grid slot,
    # so only the former reflects how long the resource actually reported.
    grain_hours = _parse_grain_hours(row.get("MetricTimeGrain"))
    count = row.get("MetricCount")
    if (
        grain_hours is None
        or isinstance(count, bool)
        or not isinstance(count, (int, float))
        or count <= 0
    ):
        return None
    return round(count * grain_hours / 24, 4)


def _prepared_metric_fields() -> tuple[str, ...]:
    """The retained-field list exactly as discover.md step 5 instructs the preparer."""
    step = _text(DISCOVER)
    match = re.search(
        r"keep exactly the fields named in\s+`discover-rdfa\.md` Step 1 \((?P<fields>[^)]*)\)",
        step,
    )
    assert match, "discover.md step 5 no longer names the retained metric fields"
    return tuple(re.findall(r"`([A-Za-z]+)`", match.group("fields")))


def _project_metric(row: dict) -> dict:
    return {field: row.get(field) for field in _prepared_metric_fields()}


def _normalize_pool(row: dict) -> dict:
    desired = int(row["Nodes"])
    minimum, maximum = int(row["AutoscaleMin"]), int(row["AutoscaleMax"])
    if row["Autoscale"].lower() != "true" or (
        desired > 0 and minimum == maximum == 0
    ):
        minimum = maximum = desired
    # EKS requires maxSize >= 1 (Capacity minimum). A legitimate zero-node Azure
    # user pool would otherwise normalize to max_size 0 and be rejected by the EKS
    # API. Floor the maximum to 1 while keeping desired/minimum at their real zero.
    if maximum == 0:
        maximum = 1
    assert minimum <= desired <= maximum
    assert maximum >= 1
    return {"desired_size": desired, "min_size": minimum, "max_size": maximum}


# VirtualMachines.ps1 builds HybridBenefit from the ARM licenseType; the canonical value is the ARM one.
_LICENSE_BY_DISPLAY = {
    "AHUB for Windows": "Windows_Server",
    "Windows Client Multi-Tenant": "Windows_Client",
    "AHUB for Redhat": "RHEL_BYOS",
    "AHUB for SUSE": "SLES_BYOS",
    "License Included": "None",
}


def _map_vm(row: dict) -> dict:
    disk = {}
    if row.get("OSDisk") not in {None, "None", "Custom VHD"}:
        disk["storage_account_type"] = row["OSDisk"]
    if row.get("OSDiskSizeGB") is not None:
        disk["disk_size_gb"] = row["OSDiskSizeGB"]
    availability = row.get("AvailabilitySet")
    mapped = {
        "size": row["Size"],
        "os_type": row.get("OSType"),
        "image_publisher": row.get("ImageReference"),
        "image_offer": row.get("ImageOffer"),
        "image_sku": row.get("ImageSku"),
        "vcpus": row.get("CPU"),
        "memory_gb": row.get("Memory"),
        "vmss_id": row.get("Set"),
        "in_availability_set": None if availability is None else str(availability).lower() == "true",
        "license_type": _LICENSE_BY_DISPLAY.get(row.get("HybridBenefit"), row.get("HybridBenefit")),
        "created_at": row.get("CreatedTime"),
        "power_state": row.get("PowerState"),
        "zone_count": row.get("Zones"),
        "os_disk": disk,
    }
    return {key: value for key, value in mapped.items() if value is not None}


def _map_flexible(row: dict) -> dict:
    prefixes = {"Burstable": "B", "GeneralPurpose": "GP", "MemoryOptimized": "MO"}
    prefix = prefixes.get(row.get("Tier"))
    sku = row["SKU"]
    if prefix and not sku.startswith(f"{prefix}_"):
        sku = f"{prefix}_{sku}"
    mapped = {
        "sku_name": sku,
        "storage_mb": row["StorageSizeGB"] * 1024,
        "version": row.get("Version"),
        "zone": row.get("Zone"),
        "backup_retention_days": row.get("BackupRetentionDays"),
    }
    if row.get("HighAvailability") not in {None, "None"}:
        mapped["high_availability"] = {"mode": row["HighAvailability"]}
    return {key: value for key, value in mapped.items() if value is not None}


def _map_single_server(row: dict) -> dict:
    """POSTGRE.ps1, MySQL.ps1 and MariaDB.ps1 rows: StorageMB, an engine-specific version, no Zone."""
    version = row.get("PostgreVersion") or row.get("MySQLVersion") or row.get("MariaDBVersion")
    if isinstance(version, str):
        version = version.removeprefix("=")  # MySQL.ps1 writes "=<version>"
    mapped = {
        "sku_name": row["SKU"],
        "storage_mb": row.get("StorageMB"),
        "version": version,
        "backup_retention_days": row.get("BackupRetentionDays"),
    }
    return {key: value for key, value in mapped.items() if value is not None}


def _map_sql_db(row: dict) -> dict:
    mapped = {
        "sku_name": row.get("Sku"),
        "tier": row.get("Tier"),
        "capacity": row.get("Capacity"),
        "capacity_type": row.get("Type"),
        "compute_tier": row.get("ComputeTier"),
        "storage_account_type": row.get("StorageAccountType"),
        "max_size_gb": row.get("DataMaxSizeGB"),
        "zone_redundant": row.get("ZoneRedundant"),
        "license_type": row.get("License"),
    }
    if row.get("ElasticPoolID") not in {None, "None"}:
        mapped["elastic_pool_id"] = row["ElasticPoolID"]
    return {key: value for key, value in mapped.items() if value is not None}


def _map_app_service_plan(row: dict) -> dict:
    return {
        "sku_name": row["Size"],
        "worker_count": row["CurrentInstances"],
        "max_worker_count": row.get("MaxInstances"),
        "autoscale_enabled": row.get("AutoscaleEnabled"),
        "os_type": row.get("AppPlanOS"),
        "spot": row.get("Spot"),
        "zone_balancing_enabled": row.get("ZoneRedundant"),
    }


def _map_redis(row: dict) -> dict:
    return {"sku_name": row["Sku"], "family": row["Family"], "capacity": row["Capacity"]}


def _map_storage(row: dict) -> dict:
    tier, separator, replication = row["SKU"].partition("_")
    return {
        "account_tier": tier,
        "account_replication_type": replication if separator else None,
        "account_kind": row.get("Kind"),
        "access_tier": row.get("AccessTier"),
        "is_hns_enabled": row.get("HierarchicalNamespace"),
    }


def _is_attached(row: dict) -> bool:
    """Attached means a VM owns it: an AssociatedResource and a State that is not Unattached."""
    return bool(row.get("AssociatedResource")) and row.get("State") != "Unattached"


def _map_disk(row: dict) -> dict:
    mapped = {
        "storage_account_type": row.get("SKU"),
        "disk_tier": row.get("Tier"),
        "disk_size_gb": row.get("Size"),
        "disk_iops_read_write": row.get("DiskIOPS"),
        "disk_mbps_read_write": row.get("DiskMBps"),
        "os_type": row.get("OSType"),
        "disk_role": "os" if row.get("OSType") and _is_attached(row) else "data",
        "attached_to": row.get("AssociatedResource"),
        "disk_state": row.get("State"),
        "created_at": row.get("CreatedTime"),
    }
    return {key: value for key, value in mapped.items() if value is not None}


def _fingerprint_directory(files: dict[str, bytes]) -> str:
    digest = hashlib.sha256()
    for name, value in sorted(files.items()):
        digest.update(name.encode())
        digest.update(b"\0")
        digest.update(value)
    return digest.hexdigest()


def _source_manifest(path: str, source_type: str, files: dict[str, bytes]) -> dict:
    return {
        "source_path": path,
        "source_type": source_type,
        "fingerprint": _fingerprint_directory(files),
        "projection_version": PROJECTION_VERSION,
    }


def _discover_candidates(workspace: Path, prior_manifest: dict | None = None) -> list[Path]:
    candidates = list(workspace.rglob("*ResourcesReport*.zip"))
    candidates.extend({path.parent for path in workspace.rglob("Inventory_*.json")})
    if prior_manifest:
        prior_source = Path(prior_manifest["source_path"])
        if prior_source.exists() and prior_source not in candidates:
            candidates.append(prior_source)
    return candidates


def _prepare_zip(source: Path, output: Path) -> tuple[list[dict], list[dict]]:
    inventories = []
    warnings = []

    def prepare_archive(archive: Path) -> None:
        try:
            with zipfile.ZipFile(archive) as report:
                report.extractall(output / archive.stem)
        except (OSError, zipfile.BadZipFile, RuntimeError) as error:
            warnings.append({
                "code": "rdfa_report_unreadable",
                "identifier": archive.name,
                "detail": str(error),
            })
            return
        for nested in (output / archive.stem).rglob("*.zip"):
            prepare_archive(nested)
        for inventory in (output / archive.stem).rglob("Inventory_*.json"):
            try:
                inventories.append(json.loads(inventory.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError) as error:
                warnings.append({
                    "code": "rdfa_report_unreadable",
                    "identifier": inventory.name,
                    "detail": str(error),
                })

    prepare_archive(source)
    return inventories, warnings


def _discover_outputs(*, iac=False, live=False, rdfa=False, app_ai=False) -> set[str]:
    outputs = set()
    if iac or live or rdfa:
        outputs.update({"azure-resource-inventory.json", "azure-resource-clusters.json"})
    if app_ai:
        outputs.add("ai-workload-profile.json")
    return outputs


def _reconcile_ai(entries: list[dict]) -> tuple[list[dict], set[str]]:
    by_id = {}
    sources = set()
    for entry in entries:
        sources.add(entry["source"])
        current = by_id.setdefault(entry["azure_id"], {"azure_id": entry["azure_id"], "sources": []})
        current["sources"].append(entry["source"])
        current.update({k: v for k, v in entry.items() if k not in {"source", "config"}})
        current.setdefault("config", {}).update(entry.get("config", {}))
    return list(by_id.values()), sources


# Producer-compatible execution simulations

def test_metrics_batches_flatten_real_envelopes_and_accept_empty_batch() -> None:
    batch = _load("metrics.json")
    rows = _flatten_metric_batches([batch, {"Metrics": []}])
    assert len(rows) == len(batch["Metrics"])
    assert all("StartTime" not in row and "EndTime" not in row for row in rows)


def test_metric_projection_keeps_sample_grid_and_drops_series() -> None:
    # The projection runs in discover.md step 5 (main window) before the rdfa fragment
    # loads, so the preparer instruction itself must name the fields the window needs.
    assert "MetricTimeGrain" in _prepared_metric_fields()
    assert "MetricCount" in _prepared_metric_fields()
    fragment = " ".join(_text(DISCOVER_RDFA).split())
    for field in _prepared_metric_fields():
        assert f"`{field}`" in fragment
    row = _load("metrics.json")["Metrics"][0]
    projected = _project_metric(row)
    assert projected["MetricTimeGrain"] == "1:00:00"
    assert projected["MetricCount"] == 720
    assert "MetricSeries" not in projected
    assert "MetricValue" not in projected
    assert _window_days(projected) == 30


def test_window_derives_from_sample_grid_for_each_row() -> None:
    rows = _load("metrics.json")["Metrics"]
    web = next(row for row in rows if row["Name"] == "vm-web-01" and row["Metric"] == "Percentage CPU")
    errored = next(row for row in rows if row["MetricError"])
    empty = next(row for row in rows if row["Name"] == "vm-empty")
    sampled_zero = next(row for row in rows if row["Name"] == "vm-idle")
    assert _window_days(web) == 30
    assert _window_days(errored) is None
    assert _window_days(empty) is None
    assert _window_days(sampled_zero) == 30
    assert _eligible(web, _window_days(web))
    assert not _eligible(errored, _window_days(errored))
    assert not _eligible(empty, _window_days(empty))
    assert _eligible(sampled_zero, _window_days(sampled_zero))


def test_sparse_row_does_not_pass_the_window_gate() -> None:
    # A 31-day hourly query returns 744 grid slots; RDfA reports MetricTotalCount 744 even
    # when the VM reported for one day (MetricCount 24). Counting slots would give 31 days.
    sparse = {
        "MetricTimeGrain": "1:00:00",
        "MetricTotalCount": 744,
        "MetricCount": 24,
        "MetricError": False,
        "MetricPercentile": 3.0,
    }
    assert _window_days(sparse) == 1
    assert not _eligible(sparse, _window_days(sparse))
    assert _eligible({**sparse, "MetricCount": 336}, _window_days({**sparse, "MetricCount": 336}))


def test_window_parser_accepts_rdfa_timespan_and_iso8601() -> None:
    cases = {
        "1:00:00": 1,
        "01:00:00": 1,
        "1.00:00:00": 24,
        "0.00:01:00": 1 / 60,
        "PT1H": 1,
        "PT15M": 0.25,
        "P1DT1H": 25,
    }
    for raw, expected in cases.items():
        assert _parse_grain_hours(raw) == expected
    for raw in (None, "", "P", "PT", "not-a-duration", "25:00:00"):
        assert _parse_grain_hours(raw) is None
    assert _window_days({"MetricTimeGrain": "1:00:00", "MetricCount": 0}) is None
    assert _window_days({"MetricTimeGrain": "bad", "MetricCount": 720}) is None
    assert _window_days({"MetricTimeGrain": "1:00:00"}) is None


def test_error_empty_and_sampled_zero_have_distinct_eligibility() -> None:
    rows = _load("metrics.json")["Metrics"]
    errored = next(row for row in rows if row["MetricError"])
    empty = next(row for row in rows if row["Name"] == "vm-empty")
    sampled_zero = next(row for row in rows if row["Name"] == "vm-idle")
    assert not _eligible(errored, 31)
    assert not _eligible(empty, 31)
    assert _eligible(sampled_zero, 31)
    assert not _eligible(sampled_zero, None)


def test_report_only_and_app_code_plus_report_are_admitted() -> None:
    assert _discover_outputs(rdfa=True) == {
        "azure-resource-inventory.json",
        "azure-resource-clusters.json",
    }
    assert _discover_outputs(rdfa=True, app_ai=True) == {
        "azure-resource-inventory.json",
        "azure-resource-clusters.json",
        "ai-workload-profile.json",
    }
    assert _discover_outputs() == set()


def test_source_identity_reuses_only_exact_source_and_replacement_wins() -> None:
    first = _source_manifest("/reports/a", "directory", {"Inventory_a.json": b"one"})
    repeated = _source_manifest("/reports/a", "directory", {"Inventory_a.json": b"one"})
    replaced = _source_manifest("/reports/b", "directory", {"Inventory_b.json": b"two"})
    changed_zip = _source_manifest("/reports/a.zip", "zip", {"a.zip": b"new bytes"})
    assert first == repeated
    assert first != replaced
    assert first != changed_zip
def test_cache_prepared_under_older_projection_is_rebuilt() -> None:
    phase = " ".join(_text(DISCOVER).split())
    rdfa = " ".join(_text(DISCOVER_RDFA).split())
    # Step 4 compares all four identity keys, projection_version included.
    assert "Compare `{source_path, source_type, fingerprint, projection_version}` with" in phase
    assert "Reuse prepared files only on an exact match." in phase
    assert f"The current `projection_version` is `{PROJECTION_VERSION}`" in phase
    assert ("A manifest with no `projection_version` or a lower one was prepared under an older "
            "field list, so rebuild it even when the source is unchanged.") in phase
    # Step 5 writes projection_version into the manifest it writes last.
    assert ("Write the successful identity manifest last (including `projection_version`)") in phase
    # The RDfA fragment's Step 0 reuse rule requires the same version.
    assert "`fingerprint`, `projection_version`, `prepared_at`" in rdfa
    assert ("reuse derived files only when all three identity fields exactly match the currently "
            "selected source and `projection_version` equals the version `discover.md` step 4 names"
            ) in rdfa
    # The manifest the tests build carries the current version, so a stale one cannot match it.
    current = _source_manifest("/reports/a", "directory", {"Inventory_a.json": b"one"})
    assert current["projection_version"] == PROJECTION_VERSION


def test_external_directory_reentry_seeds_recorded_source_without_new_input(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    external = tmp_path / "outside-workspace" / "report"
    workspace.mkdir()
    external.mkdir(parents=True)
    inventory = external / "Inventory_external.json"
    inventory.write_text('{"VirtualMachines": []}', encoding="utf-8")
    prior = _source_manifest(str(external), "directory", {inventory.name: inventory.read_bytes()})

    assert _discover_candidates(workspace, prior) == [external]


def test_corrupt_selected_report_records_preparation_warning(tmp_path: Path) -> None:
    corrupt = tmp_path / "Selected_ResourcesReport_2025.zip"
    corrupt.write_bytes(b"not a zip")

    inventories, warnings = _prepare_zip(corrupt, tmp_path / "prepared")

    assert inventories == []
    assert warnings[0]["code"] == "rdfa_report_unreadable"
    assert warnings[0]["identifier"] == corrupt.name


def test_partial_nested_report_keeps_valid_inner_and_warns_for_bad_inner(tmp_path: Path) -> None:
    good_inner = tmp_path / "good.zip"
    with zipfile.ZipFile(good_inner, "w") as report:
        report.writestr("Inventory_good.json", '{"VirtualMachines": []}')
    outer = tmp_path / "AllSubscriptions_ResourcesReport_2025.zip"
    with zipfile.ZipFile(outer, "w") as report:
        report.write(good_inner, "good.zip")
        report.writestr("bad.zip", b"not a zip")

    inventories, warnings = _prepare_zip(outer, tmp_path / "prepared")

    assert inventories == [{"VirtualMachines": []}]
    assert any(warning["identifier"] == "bad.zip" for warning in warnings)


def test_fixed_and_autoscaled_aks_bounds_are_valid() -> None:
    pools = _load("inventory.json")["AKS"]
    assert pools[0]["Autoscale"] == "true"
    fixed = _normalize_pool(pools[0])
    autoscaled = _normalize_pool(pools[2])
    assert fixed == {"desired_size": 3, "min_size": 3, "max_size": 3}
    assert autoscaled == {"desired_size": 1, "min_size": 0, "max_size": 2}


def test_zero_node_aks_pool_gets_eks_valid_max_size() -> None:
    """Azure permits a user pool with zero nodes. Normalizing its absent 0/0 bounds
    to 0/0/0 would emit max_size 0, which the EKS API rejects (maxSize minimum 1).
    Keep desired/minimum at the real zero and floor the maximum to 1."""
    zero_node = {"Nodes": "0", "Autoscale": "false", "AutoscaleMin": "0", "AutoscaleMax": "0"}
    assert _normalize_pool(zero_node) == {"desired_size": 0, "min_size": 0, "max_size": 1}


def test_vm_os_disk_maps_to_canonical_nested_shape() -> None:
    mapped = _map_vm(_load("inventory.json")["VirtualMachines"][0])
    assert mapped["os_disk"] == {
        "storage_account_type": "Premium_LRS",
        "disk_size_gb": 128,
    }
    assert "caching" not in mapped["os_disk"]


def test_vm_os_image_and_capacity_reach_licensing_and_sizing() -> None:
    mapped = _map_vm(_load("inventory.json")["VirtualMachines"][0])
    assert mapped["os_type"] == "Windows"
    assert mapped["image_publisher"] == "MicrosoftWindowsServer"
    assert mapped["image_offer"] == "WindowsServer"
    assert mapped["image_sku"] == "2022-datacenter-azure-edition"
    assert mapped["vcpus"] == 4
    assert mapped["memory_gb"] == 16
    assert mapped["vmss_id"].endswith("/vmss-web")
    assert mapped["in_availability_set"] is False
    assert mapped["license_type"] == "Windows_Server"
    assert mapped["created_at"] == "2025-01-15 12:30"


def test_flexible_server_sku_prefix_storage_and_ha_are_canonical() -> None:
    mapped = _map_flexible(_load("inventory.json")["PostgreSQLflexible"][0])
    assert mapped["sku_name"] == "GP_Standard_D2s_v3"
    assert mapped["storage_mb"] == 65536
    assert mapped["version"] == "16"
    assert mapped["high_availability"] == {"mode": "ZoneRedundant"}
    assert mapped["backup_retention_days"] == 7


def test_app_service_plan_uses_current_instances_as_worker_count() -> None:
    mapped = _map_app_service_plan(_load("inventory.json")["AppServicePlan"][0])
    assert mapped == {
        "sku_name": "S1",
        "worker_count": 2,
        "max_worker_count": 5,
        "autoscale_enabled": True,
        "os_type": "Linux",
        "spot": False,
        "zone_balancing_enabled": False,
    }


def test_redis_sku_is_written_as_the_other_sources_write_it() -> None:
    basic, enterprise = _load("inventory.json")["RedisCache"]
    assert _map_redis(basic) == {"sku_name": "Basic", "family": "C", "capacity": 1}
    assert _map_redis(enterprise) == {
        "sku_name": "Enterprise_E5",
        "family": "enterprise",
        "capacity": 2,
    }


def test_storage_sku_splits_tier_and_replication() -> None:
    mapped = _map_storage(_load("inventory.json")["StorageAcc"][0])
    assert mapped == {
        "account_tier": "Standard",
        "account_replication_type": "GRS",
        "account_kind": "StorageV2",
        "access_tier": "Hot",
        "is_hns_enabled": False,
    }


def test_sqldb_uses_producer_fields_including_max_size() -> None:
    row = _load("inventory.json")["SQLDB"][0]
    assert "MaxSizeBytes" not in row
    assert row["DataMaxSizeGB"] == 250
    assert _map_sql_db(row) == {
        "sku_name": "GP_Gen5_2",
        "tier": "GeneralPurpose",
        "capacity": 2,
        "capacity_type": "vcore",
        "compute_tier": "Provisioned",
        "storage_account_type": "GRS",
        "max_size_gb": 250,
        "zone_redundant": False,
        "license_type": "LicenseIncluded",
    }


def test_vmdisk_distinguishes_os_data_and_unattached_disks() -> None:
    os_disk, data_disk, orphan, orphan_os = _load("inventory.json")["VMDisk"]
    assert _map_disk(os_disk)["disk_role"] == "os"
    assert _map_disk(os_disk)["os_type"] == "Windows"
    assert _map_disk(data_disk)["disk_role"] == "data"
    assert _map_disk(data_disk)["disk_iops_read_write"] == 5000
    assert _map_disk(data_disk)["attached_to"] == "vm-web-01"
    assert _map_disk(orphan)["disk_role"] == "data"
    assert _map_disk(orphan)["disk_state"] == "Unattached"
    assert "attached_to" not in _map_disk(orphan)
    # an orphaned OS disk keeps its OSType but is a standalone data disk, not a root volume
    assert _map_disk(orphan_os)["os_type"] == "Linux"
    assert _map_disk(orphan_os)["disk_role"] == "data"
    assert _map_disk(orphan_os)["disk_state"] == "Unattached"
    assert "attached_to" not in _map_disk(orphan_os)


def test_managed_disk_metrics_use_sample_grid_window() -> None:
    rows = [
        row
        for row in _load("metrics.json")["Metrics"]
        if row["Service"] == "Managed Disk"
    ]
    assert {row["Metric"] for row in rows} == {
        "Composite Disk Read Operations/sec",
        "Composite Disk Write Operations/sec",
        "Composite Disk Read Bytes/sec",
        "Composite Disk Write Bytes/sec",
    }
    assert all(_window_days(row) == 30 for row in rows)
    assert all(_eligible(row, _window_days(row)) for row in rows)


def test_disk_sizing_contract_consumes_measured_iops_and_blocks_os_double_count() -> None:
    rules = json.loads(DISK_EBS.read_text())
    assert "ceil(read p95 + write p95)" in rules["measured_provisioning"]["rule"]
    assert "disk_role == 'os'" in rules["os_disk_vs_data_disk"]["inline_os_disk"]
    assert rules["unattached_disks"]["rule"].startswith("A managed disk with no VM attachment")
    fast_path = json.loads(FAST_PATH.read_text())
    assert 'config.disk_role != "os"' in fast_path["direct_mappings"]["Microsoft.Compute/disks"]["condition"]


def test_rdfa_ml_workspace_contributes_and_mixed_identity_reconciles() -> None:
    workspace = _load("inventory.json")["MachineLearning"][0]
    rdfa = {"azure_id": workspace["ID"], "source": "rdfa", "config": {"sku": "Basic"}}
    merged, sources = _reconcile_ai([
        {"azure_id": workspace["ID"], "source": "terraform", "address": "azurerm_machine_learning_workspace.main", "config": {}},
        rdfa,
        {"azure_id": workspace["ID"], "source": "live", "config": {"sku": "Enterprise"}},
    ])
    assert len(merged) == 1
    assert set(merged[0]["sources"]) == {"terraform", "rdfa", "live"}
    assert sources == {"terraform", "rdfa", "live"}


# Published prose and artifact contracts

def test_rw_fragment_owns_no_executable_preparation() -> None:
    phase = _text(DISCOVER)
    fragment = _text(DISCOVER_RDFA)
    assert "main-window pre-dispatch action" in phase
    assert "never extracts ZIPs, runs Python" in phase
    assert "This `rw` fragment reads only prepared files" in fragment
    assert "Write a throwaway extraction script" not in fragment


def test_absent_report_guidance_is_reachable_before_trigger() -> None:
    phase = _text(DISCOVER)
    guidance = phase.index("If no candidate exists, output")
    dispatch = phase.index("Run each fragment whose `_trigger` holds")
    assert guidance < dispatch


def test_main_window_owns_reentry_and_preparation_failure_contracts() -> None:
    phase = _text(DISCOVER)
    assembler = _text(DISCOVER_ASSEMBLE)
    assert "existing manifest's `source_path`" in phase
    assert "preparation-result.json" in phase
    assert "rdfa_report_unreadable" in phase
    assert "corrupt or password-protected ZIP" in phase
    assert "continue preparing every other valid inner ZIP" in phase
    assert "preparation-result.json" in assembler


def test_discover_and_assembler_include_rdfa_everywhere() -> None:
    phase = _text(DISCOVER)
    assembler = _text(DISCOVER_ASSEMBLE)
    assert "OR a validated RDfA preparation manifest" in phase
    assert "A report-only run is an infrastructure run" in assembler
    assert "rdfa (fragment contribution" in assembler


def test_schema_registers_rdfa_inventory_and_ai_provenance() -> None:
    azure = _text(SCHEMA_AZURE)
    ai = _text(SCHEMA_AI)
    assert '"rdfa_metadata": {}' in azure
    assert "## rdfa_metadata" in azure
    assert '"rdfa": false' in ai
    assert "rdfa_report" in ai


def test_confidence_contract_requires_samples_and_known_window() -> None:
    rules = json.loads(THRESHOLDS.read_text())
    requirement = rules["confidence_rules"]["measured_requires"]
    assert "sample_count > 0" in requirement
    assert "Null/unknown window_days fails closed" in requirement


def test_live_and_rdfa_use_same_node_pool_key() -> None:
    assert "config.node_pools[]" in _text(DISCOVER_RDFA)
    assert "rename the array's own key `nodePools` → `node_pools`" in _text(DISCOVER_LIVE)


def test_fixture_corrupt_zip_is_invalid_and_tie_break_is_deterministic() -> None:
    corrupt = next((PLUGIN_ROOT / "fixtures/azure-rdfa-report-corrupt-zip").glob("*.zip"))
    assert not zipfile.is_zipfile(corrupt)
    files = [p.name for p in (PLUGIN_ROOT / "fixtures/azure-rdfa-report-multi-zip").glob("*.zip")]
    newest = max(files, key=lambda name: "".join(ch for ch in name if ch.isdigit()))
    assert newest == "AllSubscriptions_ResourcesReport_2025-06-01_12-00-00.zip"


def test_final_rdfa_inventory_passes_real_artifact_validator() -> None:
    result = subprocess.run(
        [sys.executable, str(VALIDATOR), "--run-dir", str(FINAL_RUN), "--skill", "azure-to-aws", "--no-baseline", "--json"],
        cwd=PLUGIN_ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    inventory = json.loads((FINAL_RUN / "azure-resource-inventory.json").read_text())
    metric = inventory["resources"][0]["config"]["measured_utilization"]["cpu_percent"]
    assert metric["window_days"] == 30
    assert metric["window_provenance"] == "derived_from_sample_grid"
    assert inventory["metadata"]["total_resources"] == len(inventory["resources"])
    by_name = {resource["name"]: resource for resource in inventory["resources"]}
    data_disk = by_name["vm-web-01_DataDisk_0"]["config"]
    assert data_disk["disk_role"] == "data"
    assert data_disk["measured_utilization"]["disk_read_iops"]["window_days"] == 30
    assert by_name["vm-web-01_OsDisk_1"]["config"]["disk_role"] == "os"
    assert by_name["orphan-disk"]["config"]["disk_state"] == "Unattached"


def test_sample_grid_window_contract_reaches_consumers() -> None:
    fragment = _text(DISCOVER_RDFA)
    consumers = [_text(ESTIMATE), _text(ESTIMATE_INFRA), _text(DISCOVER_ASSEMBLE)]
    estimate = consumers[0]
    assert "MetricCount × MetricTimeGrain" in fragment
    assert "MetricTotalCount × MetricTimeGrain" not in fragment
    assert "MetricCount × MetricTimeGrain" in consumers[1]
    assert "MetricCount × MetricTimeGrain" in consumers[2]
    for text in consumers:
        assert "MetricTotalCount × MetricTimeGrain" not in text
    assert "derived_from_sample_grid" in fragment
    assert "Every emitted metric carries `window_days: null`" not in fragment
    assert "current RDfA exports) fall back" not in estimate


def test_rdfa_guidance_matches_current_producer() -> None:
    fragment = " ".join(_text(DISCOVER_RDFA).split())
    estimate_infra = _text(ESTIMATE_INFRA)
    assert "Status — net-new" not in fragment
    assert "separate, per-run cache" not in fragment
    assert "same `$ResourceIdDictionary`" in fragment
    assert "reserved-vs-pay-as-you-go status" not in fragment
    assert "Reader, Billing Reader, and Monitoring Reader" in fragment
    assert "Cost Management Reader alone is not enough" in fragment
    assert "an obfuscated_<guid> token also counts" in fragment
    assert "legacy obfuscated_<guid>" not in fragment
    # Consumption shares the primary ResourceIdDictionary: no consumer may still describe a separate cache
    assert "separate token" not in fragment and "Consumption's separate" not in fragment
    assert "Inventory, Metrics and Consumption rows alike" in fragment
    # current RDfA writes no rg_mc_ marker; it survives only as an older shape the detector accepts
    assert "rg_mc_ marks" not in fragment
    assert "aks_ hint on its name segment" in fragment and "older masked-id shapes the detector still accepts" in fragment
    assemble = " ".join(_text(DISCOVER_ASSEMBLE).split())
    assert "utilization, reservations, consumption" not in assemble
    assert "**RDfA** (utilization only" in assemble
    design = " ".join((PLUGIN_ROOT / "skills/azure-to-aws/references/phases/design/design-infra.md").read_text(encoding="utf-8").split())
    assert "whenever RDfA or billing ran" not in design
    assert "RDfA/billing" not in design  # no spelling of "RDfA consumption exists" may return: it parses none
    assert "with non-zero cost in a consumption or billing source parsed this run" in design
    # the Benign bullet is where an RDfA-only run went wrong: with no consumption data ever parsed, "no non-zero cost in
    # consumption data" is vacuously true, so it may only hold when a consumption or billing source was actually parsed
    assert "no non-zero cost in consumption data" not in design
    assert "billing source was parsed this run and shows no non-zero cost for it, or none was parsed" in design
    assert "its provider namespace is configuration or metadata rather than a billable service" in design
    assert "mechanical only when a consumption or billing source was actually parsed this run" in design
    assert "an RDfA-only run has no consumption data and uses the namespace test" in design
    assert "every estate today" not in estimate_infra
    assert "without eligible live or RDfA metrics" in estimate_infra
    # The Estimate phase loads estimate.md and estimate-infra.md together: neither may contradict the other.
    flat_infra = " ".join(estimate_infra.split())
    assert "Whatever the discovery sources, rungs 1, 2 and 4 cannot fire for a dollar baseline today" in flat_infra
    assert "On an estate with no Cost Management export" not in flat_infra
    assert "until a future PR lands" not in flat_infra
    estimate = " ".join(_text(ESTIMATE).split())
    assert "No billing or metrics source is built" not in estimate
    assert "No billing source is built" in estimate
    assert "needs eligible live or RDfA metrics" in estimate
    assert "Terraform-only run exercises" not in estimate and "on a Terraform-only estate" not in estimate
    assert "when the billing source lands" not in estimate


# Rows shaped exactly like the producers write them (Services/Data/POSTGRE.ps1, MySQL.ps1, MariaDB.ps1
# at the RDfA commit the fragment cites): StorageMB and an engine-specific version, no StorageSizeGB,
# Version or Zone; MySQL.ps1 writes the version as "=<version>".
SINGLE_SERVER_ROWS = {
    "POSTGRE": {"SKU": "GP_Gen5_4", "Tier": "GeneralPurpose", "PostgreVersion": "11", "StorageMB": 102400, "BackupRetentionDays": 7},
    "MySQL": {"SKU": "B_Gen5_1", "Tier": "Basic", "MySQLVersion": "=5.7", "StorageMB": 51200, "BackupRetentionDays": 14},
    "MariaDB": {"SKU": "GP_Gen5_2", "Tier": "GeneralPurpose", "MariaDBVersion": "10.3", "StorageMB": 5120, "BackupRetentionDays": 7},
}


def test_single_server_rows_keep_storage_and_version_from_the_fields_the_collectors_emit() -> None:
    assert _map_single_server(SINGLE_SERVER_ROWS["POSTGRE"]) == {"sku_name": "GP_Gen5_4", "storage_mb": 102400, "version": "11", "backup_retention_days": 7}
    assert _map_single_server(SINGLE_SERVER_ROWS["MySQL"]) == {"sku_name": "B_Gen5_1", "storage_mb": 51200, "version": "5.7", "backup_retention_days": 14}
    assert _map_single_server(SINGLE_SERVER_ROWS["MariaDB"]) == {"sku_name": "GP_Gen5_2", "storage_mb": 5120, "version": "10.3", "backup_retention_days": 7}
    for module, row in SINGLE_SERVER_ROWS.items():
        assert "Zone" not in row and "StorageSizeGB" not in row and "Version" not in row, module
        assert "zone" not in _map_single_server(row), module


def test_single_server_prose_names_only_fields_the_collectors_emit() -> None:
    row = next(line for line in _text(DISCOVER_RDFA).splitlines() if line.startswith("| `POSTGRE`, `MySQL`, `MariaDB`"))
    for emitted in ("`StorageMB`", "`PostgreVersion`", "`MySQLVersion`", "`MariaDBVersion`", "leading `=`", "no ×1024"):
        assert emitted in row, emitted
    for not_emitted in ("StorageSizeGB", "`Version`", "`Zone` → `zone`"):
        assert not_emitted not in row, not_emitted


def test_rdfa_writes_the_same_redis_vm_license_and_storage_keys_as_live_and_terraform() -> None:
    fragment = " ".join(_text(DISCOVER_RDFA).split())
    assert "Never fold family and capacity into `sku_name`" in fragment
    assert "Basic_C1" not in fragment.split("Never fold family and capacity into `sku_name`")[0].split("`RedisCache`")[-1]
    for pair in ("`AHUB for Windows` → `Windows_Server`", "`License Included` → `None`", "`AHUB for Redhat` → `RHEL_BYOS`"):
        assert pair in fragment, pair
    assert "`HierarchicalNamespace` → `is_hns_enabled`" in fragment
    assert "hierarchical_namespace" not in fragment
    # the reader of the Data Lake signal and the Terraform table use the same key
    storage_ref = (PLUGIN_ROOT / "skills/azure-to-aws/references/design-refs/storage.md").read_text(encoding="utf-8")
    terraform = (PLUGIN_ROOT / "skills/azure-to-aws/references/shared/extract-terraform.md").read_text(encoding="utf-8")
    assert "`is_hns_enabled`" in storage_ref and "`is_hns_enabled`" in terraform
    assert "hierarchical_namespace" not in terraform
    live = " ".join(_text(DISCOVER_LIVE).split())
    assert "Rename `tier` → `access_tier`" in live
    # a Windows Server VM and a License Included VM carry the ARM values terraform carries
    assert _map_vm({"Size": "Standard_D2s_v3", "HybridBenefit": "License Included"})["license_type"] == "None"
    assert _map_vm({"Size": "Standard_D2s_v3", "HybridBenefit": "AHUB for Windows"})["license_type"] == "Windows_Server"


def _fast_path() -> dict:
    return json.loads((PLUGIN_ROOT / "skills/azure-to-aws/knowledge/design/fast-path-services.json").read_text(encoding="utf-8"))


def _holds(condition_role: str, config: dict) -> bool:
    return (config["disk_role"] == "os") if condition_role == "os" else (config["disk_role"] != "os")


def _disk_dispositions(row: dict) -> tuple[list[str], bool]:
    """Every disposition a VMDisk row can reach in Design, and whether it raises unattached_disks.

    Design applies skip_mappings first (the conditional #attached_os_disk row), then direct_mappings.
    """
    config = _map_disk(row)
    fast = _fast_path()
    reached = []
    if _holds("os", config):  # skip_mappings Microsoft.Compute/disks#attached_os_disk: condition config.disk_role == "os"
        reached.append("skipped_config_source")
    elif _holds("not-os", config):  # direct_mappings Microsoft.Compute/disks: condition config.disk_role != "os"
        reached.append("ebs")
    assert fast["skip_mappings"]["Microsoft.Compute/disks#attached_os_disk"]["kind"] == "config_source"
    return reached, not _is_attached(row)


def test_every_vmdisk_fixture_row_resolves_to_exactly_one_documented_disposition() -> None:
    rows = {row["Name"]: row for row in _load("inventory.json")["VMDisk"]}
    expected = {
        "vm-web-01_OsDisk_1": (["skipped_config_source"], False),   # attached OS disk: the VM's root volume
        "vm-web-01_DataDisk_0": (["ebs"], False),                    # attached data disk: its own EBS line
        "orphan-disk": (["ebs"], True),                              # unattached data disk: EBS + unattached_disks
        "old-vm_OsDisk_1": (["ebs"], True),                          # unattached OS disk: EBS + unattached_disks, never dropped
    }
    assert set(rows) == set(expected)
    for name, row in rows.items():
        reached, unattached = _disk_dispositions(row)
        assert len(reached) == 1, (name, reached)
        assert (reached, unattached) == expected[name], name


def test_the_config_source_row_counts_quoted_in_prose_match_skip_mappings() -> None:
    """child_type_rule._evidence and design-infra.md quote counts of skip_mappings rows; a row added without
    updating them (the attached-OS-disk row made it 34) leaves two documents disagreeing with the data."""
    fast = json.loads(FAST_PATH.read_text(encoding="utf-8"))
    rows = {k: v for k, v in fast["skip_mappings"].items() if not k.startswith("_") and isinstance(v, dict)}
    config_source = [k for k, v in rows.items() if v.get("kind") == "config_source"]
    noise = [k for k, v in rows.items() if v.get("kind") == "noise"]
    child = [k for k in config_source if k.split("#")[0].count("/") >= 2]
    assert (len(child), len(config_source), len(noise)) == (27, 34, 19)
    evidence = fast["child_type_rule"]["_evidence"]
    assert f"{len(child)} of the {len(config_source)} config_source rows" in evidence
    assert f"{len([k for k in noise if k.split('#')[0].count('/') >= 2])} of the {len(noise)} noise rows" in evidence
    prose = " ".join((PLUGIN_ROOT / "skills/azure-to-aws/references/phases/design/design-infra.md").read_text(encoding="utf-8").split())
    assert f"Twenty-seven of the {len(config_source)} `config_source` rows" in prose
    assert f"none of the {len(noise)} `noise` rows are" in prose


def test_the_attached_os_disk_fold_is_documented_in_design_data_and_prose() -> None:
    fast = _fast_path()
    skip = fast["skip_mappings"]["Microsoft.Compute/disks#attached_os_disk"]
    assert skip["kind"] == "config_source" and 'config.disk_role == "os"' in skip["condition"]
    assert "skipped_config_source" in " ".join(
        (PLUGIN_ROOT / "skills/azure-to-aws/references/phases/design/design-infra.md").read_text(encoding="utf-8").split()
    )
    direct = fast["direct_mappings"]["Microsoft.Compute/disks"]
    assert direct["condition"].startswith('config.disk_role != "os"')
    assert "attached_os_disk" in direct["notes"] and "unattached_disks" in direct["notes"]
    # the conditional form is the only disks entry outside direct_mappings: the plain type is in one table
    assert "Microsoft.Compute/disks" not in fast["skip_mappings"] and "Microsoft.Compute/disks" not in fast["specialist_gates"]
    steps = " ".join((PLUGIN_ROOT / "skills/azure-to-aws/references/design-refs/fast-path.md").read_text(encoding="utf-8").split())
    assert "Check conditional skips (the `#attached_os_disk` form)" in steps
    index = next(l for l in (PLUGIN_ROOT / "skills/azure-to-aws/references/design-refs/index.md").read_text(encoding="utf-8").splitlines() if "`Microsoft.Compute/disks`" in l)
    assert "attached_os_disk" in index and "skipped_config_source" in index
    rules = json.loads(DISK_EBS.read_text(encoding="utf-8"))
    assert "attached_os_disk" in rules["os_disk_vs_data_disk"]["inline_os_disk"]
    assert "OS disk or data disk" in rules["unattached_disks"]["rule"]
    fragment = " ".join(_text(DISCOVER_RDFA).split())
    assert "only when `OSType` is non-empty **and** it is attached" in fragment
    assert 'including an unattached disk that still carries `OSType`' in fragment
