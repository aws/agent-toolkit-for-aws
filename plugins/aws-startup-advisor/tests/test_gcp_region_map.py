"""gcp-to-aws maps each GCP region to a default AWS Region from `gcp-region-map.json`.

Before this file existed, Q1 said "the closest AWS region to the GCP region" with no table behind
it, so `asia-southeast1` -> `ap-southeast-1` was model judgment and a region it got wrong made every
downstream price wrong. A region that is missing from the map is still resolved by the model from
geography (`_unlisted_region`), so these tests pin the map against the two lists read on
2026-12-03 and against the rules the file states about itself. Update both snapshots when the map
is next refreshed.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
MAP = PLUGIN_ROOT / "skills" / "gcp-to-aws" / "knowledge" / "design" / "gcp-region-map.json"
AZURE_MAP = PLUGIN_ROOT / "skills" / "azure-to-aws" / "knowledge" / "design" / "azure-region-map.json"

# Region names on https://docs.cloud.google.com/compute/docs/regions-zones (read 2026-12-03).
# The page lists a zone table whose rows carry 43 distinct regions. The count is asserted below.
GCP_REGIONS = {
    "africa-south1", "asia-east1", "asia-east2", "asia-northeast1", "asia-northeast2",
    "asia-northeast3", "asia-south1", "asia-south2", "asia-southeast1", "asia-southeast2",
    "asia-southeast3", "australia-southeast1", "australia-southeast2", "europe-central2",
    "europe-north1", "europe-north2", "europe-southwest1", "europe-west1", "europe-west10",
    "europe-west12", "europe-west2", "europe-west3", "europe-west4", "europe-west6", "europe-west8",
    "europe-west9", "me-central1", "me-central2", "me-west1", "northamerica-northeast1",
    "northamerica-northeast2", "northamerica-south1", "southamerica-east1", "southamerica-west1",
    "us-central1", "us-east1", "us-east4", "us-east5", "us-south1", "us-west1", "us-west2",
    "us-west3", "us-west4",
}

# AWS commercial-partition Region codes from the AWS Region list (aws___list_regions, read
# 2026-12-03). The list also holds two GovCloud Regions and the European Sovereign Cloud Region,
# which are separate partitions and are never a default for a GCP region.
AWS_REGIONS = {
    "af-south-1", "ap-east-1", "ap-east-2", "ap-northeast-1", "ap-northeast-2", "ap-northeast-3",
    "ap-south-1", "ap-south-2", "ap-southeast-1", "ap-southeast-2", "ap-southeast-3", "ap-southeast-4",
    "ap-southeast-5", "ap-southeast-6", "ap-southeast-7", "ca-central-1", "ca-west-1", "eu-central-1",
    "eu-central-2", "eu-north-1", "eu-south-1", "eu-south-2", "eu-west-1", "eu-west-2", "eu-west-3",
    "il-central-1", "me-central-1", "me-south-1", "mx-central-1", "sa-east-1", "us-east-1", "us-east-2",
    "us-west-1", "us-west-2",
}

# Regions an account must enable before use, from
# https://docs.aws.amazon.com/accounts/latest/reference/manage-acct-regions.html (read 2026-12-03).
OPT_IN = {
    "af-south-1", "ap-east-1", "ap-east-2", "ap-south-2", "ap-southeast-3", "ap-southeast-4",
    "ap-southeast-5", "ap-southeast-6", "ap-southeast-7", "ca-west-1", "eu-central-2", "eu-south-1",
    "eu-south-2", "il-central-1", "me-central-1", "me-south-1", "mx-central-1",
}


def _regions() -> dict[str, dict]:
    return json.loads(MAP.read_text(encoding="utf-8"))["regions"]


def test_every_gcp_region_is_mapped() -> None:
    missing = GCP_REGIONS - set(_regions())
    assert not missing, f"GCP regions with no row (the model would infer them): {sorted(missing)}"


def test_the_map_has_no_unknown_or_misspelled_region_keys() -> None:
    extra = set(_regions()) - GCP_REGIONS
    assert not extra, f"keys that are not GCP region names: {sorted(extra)}"


def test_the_gcp_list_is_the_size_of_the_page_it_cites() -> None:
    # A list that loses a region would make the first test pass while that region has no row.
    assert len(GCP_REGIONS) == 43
    assert set(_regions()) == GCP_REGIONS


def test_every_target_is_a_real_commercial_aws_region() -> None:
    for key, row in _regions().items():
        assert row["aws"] in AWS_REGIONS, (key, row["aws"])


def test_rows_carry_exactly_the_documented_fields() -> None:
    for key, row in _regions().items():
        assert set(row) <= {"aws", "same_country", "geo", "note"}, key
        assert {"aws", "same_country", "geo"} <= set(row), key
        assert isinstance(row["same_country"], bool), key
        assert row["geo"].strip(), key


def test_crossing_a_border_always_explains_itself() -> None:
    # `_residency_warning`: a row with same_country false must not be resolved silently.
    for key, row in _regions().items():
        if row["same_country"] is False:
            assert row.get("note", "").strip(), key


def test_opt_in_targets_say_so() -> None:
    # A default that needs an account setting is a surprise at apply time unless the row says so.
    for key, row in _regions().items():
        if row["aws"] in OPT_IN:
            assert "opt-in" in row.get("note", ""), (key, row["aws"])


def test_singapore_resolves_to_the_enabled_by_default_singapore_region() -> None:
    row = _regions()["asia-southeast1"]
    assert (row["aws"], row["same_country"]) == ("ap-southeast-1", True)
    assert row["aws"] not in OPT_IN


def test_regions_with_no_aws_region_in_the_country_use_the_nearest_and_say_so() -> None:
    rows = _regions()
    # No AWS Region in Chile, Poland, Finland, Belgium, the Netherlands, Qatar or Saudi Arabia.
    for key, target in (
        ("southamerica-west1", "sa-east-1"),
        ("europe-central2", "eu-central-1"),
        ("europe-north1", "eu-north-1"),
        ("europe-west1", "eu-west-3"),
        ("europe-west4", "eu-west-1"),
        ("me-central1", "me-central-1"),
        ("me-central2", "me-south-1"),
    ):
        assert (rows[key]["aws"], rows[key]["same_country"]) == (target, False), key
    # The Netherlands row names the better latency choice for the Dutch and German users.
    assert "eu-central-1" in rows["europe-west4"]["note"]


def test_same_country_regions_include_opt_in_ones_which_say_so() -> None:
    rows = _regions()
    for key, target in (
        ("asia-southeast2", "ap-southeast-3"),
        ("asia-southeast3", "ap-southeast-7"),
        ("asia-east1", "ap-east-2"),
        ("northamerica-south1", "mx-central-1"),
        ("europe-southwest1", "eu-south-2"),
        ("me-west1", "il-central-1"),
    ):
        assert (rows[key]["aws"], rows[key]["same_country"]) == (target, True), key
        assert "opt-in" in rows[key]["note"], key


def test_a_gcp_region_in_the_same_place_as_an_azure_one_maps_to_the_same_aws_region() -> None:
    # Two maps that disagree about the same geography would price one estate two ways.
    azure = json.loads(AZURE_MAP.read_text(encoding="utf-8"))["regions"]
    same_place = {
        "us-east4": "eastus",           # Virginia
        "us-west1": "westus2",          # Oregon / Washington
        "europe-west3": "germanywestcentral",
        "europe-west2": "uksouth",
        "europe-west9": "francecentral",
        "europe-west6": "switzerlandnorth",
        "europe-north2": "swedencentral",
        "europe-west4": "westeurope",
        "asia-southeast1": "southeastasia",
        "asia-northeast1": "japaneast",
        "asia-northeast2": "japanwest",
        "asia-northeast3": "koreacentral",
        "asia-south1": "westindia",
        "asia-east2": "eastasia",
        "australia-southeast1": "australiaeast",
        "southamerica-east1": "brazilsouth",
        "northamerica-northeast2": "canadacentral",
        "me-west1": "israelcentral",
        "africa-south1": "southafricanorth",
        "us-south1": "southcentralus",
        "us-central1": "centralus",
    }
    rows = _regions()
    for gcp, az in same_place.items():
        assert rows[gcp]["aws"] == azure[az]["aws"], (gcp, az)
        assert rows[gcp]["same_country"] == azure[az]["same_country"], (gcp, az)


def test_the_file_is_still_valid_and_keeps_its_rules() -> None:
    data = json.loads(MAP.read_text(encoding="utf-8"))
    for rule in (
        "_selection_rule", "_override", "_residency_warning", "_multi_region_locations",
        "_provenance", "_unlisted_region",
    ):
        assert data[rule].strip(), rule
    assert "2026-12-03" in data["_provenance"]


def test_the_map_is_wired_into_every_place_that_chooses_a_gcp_target_region() -> None:
    # A map nothing reads is dead data: Q1, the SKILL.md default, the Clarify assembler's
    # default row and the shared region contract must each name it.
    skills = PLUGIN_ROOT / "skills"
    for rel in (
        "gcp-to-aws/references/phases/clarify/clarify-global.md",
        "gcp-to-aws/references/phases/clarify/clarify-assemble.md",
        "gcp-to-aws/SKILL.md",
        "shared/clarify/clarify-region.md",
    ):
        assert "gcp-region-map.json" in (skills / rel).read_text(encoding="utf-8"), rel
    q1 = (skills / "gcp-to-aws/references/phases/clarify/clarify-global.md").read_text(encoding="utf-8")
    # The border, opt-in, unlisted and multi-region rules are stated where Q1 is answered.
    for phrase in ("same_country: false", "opt-in", "derive it from geography", "multi-region or dual-region"):
        assert phrase in q1, phrase


CLARIFY = PLUGIN_ROOT / "skills/gcp-to-aws/references/phases/clarify"
RULES = PLUGIN_ROOT / "skills/gcp-to-aws/references/clustering/terraform/classification-rules.md"


def _q1() -> str:
    return (CLARIFY / "clarify-global.md").read_text(encoding="utf-8")


def _reduce(location: str) -> str:
    """The reduction Q1 describes, written as code so its cases are checked against the map."""
    name = location.rstrip("/").rsplit("/", 1)[-1].lower()  # URL -> last segment; upper case -> lower
    name = {"us-central": "us-central1", "europe-west": "europe-west1"}.get(name, name)  # App Engine names
    if name.startswith("regional-"):  # Spanner regional configuration
        name = name[len("regional-"):]
    if name not in GCP_REGIONS and name[-2:-1] == "-" and name[-1].isalpha():  # zone: region + -<letter>
        name = name[:-2]
    return name


def test_every_location_form_q1_names_reduces_to_a_map_key() -> None:
    q1 = _q1()
    for phrase in ("trailing `-<letter>`", "last path segment", "lower-cased", "`regional-`"):
        assert phrase in q1, phrase
    # The App Engine names are the two a lower-case-and-strip rule would get wrong, so pin both
    # whole mappings (the prose wraps after "is", so collapse whitespace first).
    flat = " ".join(q1.split())
    assert "`us-central` is `us-central1`" in flat
    assert "`europe-west` is `europe-west1`" in flat
    cases = {
        "asia-southeast1-b": "asia-southeast1",
        "https://www.googleapis.com/compute/v1/projects/p/zones/asia-southeast1-b": "asia-southeast1",
        "projects/p/regions/europe-west3": "europe-west3",
        "ASIA-SOUTHEAST1": "asia-southeast1",
        "regional-us-central1": "us-central1",
        "projects/p/instanceConfigs/regional-europe-west10": "europe-west10",
        "us-central": "us-central1",
        "europe-west": "europe-west1",
        "us-east4": "us-east4",
    }
    for raw, expected in cases.items():
        assert _reduce(raw) == expected, raw
        assert expected in _regions(), raw
    # A multi-region configuration has no row and must not be mistaken for a region.
    for multi in ("nam3", "nam5", "nam7", "eur3"):
        assert _reduce(multi) not in _regions(), multi


def test_q1_is_decided_by_tier_and_the_classifier_agrees_with_the_examples_it_gives() -> None:
    q1 = _q1()
    assert "classifier `tier` is `compute` or `database`" in q1
    rules = RULES.read_text(encoding="utf-8")
    sections = {m.group(1): m.group(2) for m in re.finditer(r"^### [A-Za-z]+ \(`tier: \"([a-z]+)\"`\)\n(.*?)(?=^### |^## )", rules, re.M | re.S)}
    assert {"compute", "database", "storage"} <= set(sections)
    # Examples Q1 says decide the region are compute or database in the classifier.
    for resource in ("google_app_engine_application", "google_compute_instance"):
        assert f"`{resource}`" in sections["compute"], resource
    for resource in ("google_spanner_instance", "google_firestore_database", "google_sql_database_instance"):
        assert f"`{resource}`" in sections["database"], resource
    # Examples Q1 says do not decide it are storage-tier, so the prose cannot call them non-PRIMARY.
    for resource in ("google_storage_bucket", "google_bigquery_dataset", "google_filestore_instance"):
        assert f"`{resource}`" in sections["storage"], resource
        assert f"`{resource}`" not in sections["compute"] + sections["database"], resource
    assert "Storage-tier resources never do" in q1
    assert "non-primary" not in q1
    note = json.loads(MAP.read_text(encoding="utf-8"))["_multi_region_locations"]
    assert "storage-tier" in note and "compute or database" in note and "non-primary" not in note


# An App Engine app's default Firestore database is created in a multi-region location.
APP_ENGINE_DEFAULT_FIRESTORE = {"us-central": "nam5", "europe-west": "eur3"}


def _skipped_q1_default(resources: list[dict]) -> str:
    """The skipped-Q1 default Q1 describes, as code, so its cases are checked against the map.

    Each resource is {"tier": "compute" | "database" | "storage", "location": <GCP location>}.
    A `(default)` Firestore database may carry "app_location": the location of the App Engine app
    beside it; when the pair is the one App Engine creates, the database counts as the app's region.
    """
    counted = []
    for r in resources:
        if r["tier"] not in ("compute", "database"):
            continue
        app = r.get("app_location")
        if app and APP_ENGINE_DEFAULT_FIRESTORE.get(app) == r["location"]:
            counted.append({"tier": r["tier"], "location": app})  # the app's own database: the app's region
        else:
            counted.append(r)
    if not counted:
        return "us-east-1"
    regions = [_reduce(r["location"]) for r in counted]
    if any(region not in _regions() for region in regions):  # a multi-region location has no row
        return "us-east-1"
    by_region: dict[str, tuple[int, int]] = {}
    for r, region in zip(counted, regions):
        db, comp = by_region.get(region, (0, 0))
        by_region[region] = (db + (r["tier"] == "database"), comp + (r["tier"] == "compute"))
    top = max(by_region.values())
    leaders = {_regions()[region]["aws"] for region, counts in by_region.items() if counts == top}
    # The leading regions (the primary, or every region tied for it) decide it when they agree on one AWS Region.
    return leaders.pop() if len(leaders) == 1 else "us-east-1"


def test_a_skipped_q1_defaults_to_the_primary_regions_table_row() -> None:
    q1 = _q1()
    for phrase in (
        "the **primary** region: the region that holds the most `database`-tier",
        "ties broken by the most `compute`-tier resources",
        "whichever of them is primary, a tie included",
        "no table row decides it: default `target_region` to `us-east-1`",
        "points the user at Q2",
    ):
        assert phrase in " ".join(q1.split()), phrase
    flat = " ".join(q1.split())
    assert "When the tied regions map to different AWS Regions (there is no primary)" in flat
    row = next(l for l in (CLARIFY / "clarify-assemble.md").read_text(encoding="utf-8").splitlines() if l.startswith("| Q1 "))
    for phrase in ("for the primary region when there are several", "when the tied regions map to different AWS Regions (no primary)", "no inventory",
                   "other than an App Engine app's own `(default)` Firestore database, which counts as the app's region"):
        assert phrase in row, phrase
    assert "other than an App Engine app's own `(default)` Firestore database, which counts as the app's region" in flat
    assert "when no single region is present" not in row

    db, comp, stor = "database", "compute", "storage"
    cases = [
        # the reviewer's example: two German regions, both Frankfurt, whichever is primary
        ([(comp, "europe-west3-a"), (db, "europe-west10")], "eu-central-1"),
        # the same two regions TIED on both counts: both are Frankfurt, so the tie decides nothing
        ([(comp, "europe-west3"), (comp, "europe-west10")], "eu-central-1"),
        ([(db, "europe-west3"), (db, "europe-west10"), (comp, "europe-west3"), (comp, "europe-west10")], "eu-central-1"),
        # data gravity: the database region wins over a larger compute footprint elsewhere
        ([(db, "europe-west3"), (comp, "europe-west4-a"), (comp, "europe-west4-b")], "eu-central-1"),
        # tie on databases broken by compute
        ([(db, "asia-northeast1"), (db, "asia-southeast1"), (comp, "asia-northeast1-a")], "ap-northeast-1"),
        # tie on both counts between regions that map to different AWS Regions: nothing is guessed
        ([(comp, "us-central1"), (comp, "europe-west1")], "us-east-1"),
        # a tie between two Frankfurt regions does not rescue a third, different, leader
        ([(comp, "europe-west3"), (comp, "europe-west10"), (comp, "us-central1")], "us-east-1"),
        # a storage-tier resource elsewhere does not count
        ([(db, "asia-southeast1"), (stor, "europe-west1"), (stor, "europe-west1")], "ap-southeast-1"),
        # a database in a multi-region location has no row
        ([(db, "nam5"), (comp, "us-central1")], "us-east-1"),
        # no inventory
        ([], "us-east-1"),
        ([(stor, "us-east1")], "us-east-1"),
    ]
    for resources, expected in cases:
        got = _skipped_q1_default([{"tier": tier, "location": loc} for tier, loc in resources])
        assert got == expected, (resources, got)


def test_an_app_engine_default_firestore_database_counts_as_the_apps_region() -> None:
    """The F5 case: App Engine `europe-west` beside Firestore `eur3` is one region, not two rules."""
    flat = " ".join(_q1().split())
    assert "is that app's own database: it counts as the app's region and does not make Q1 ESSENTIAL" in flat
    assert "Any other Firestore database in a multi-region location still does." in flat
    for pair in ("`nam5` beside an App Engine app in `us-central`", "`eur3` beside one in `europe-west`"):
        assert pair in flat, pair
    regions = _regions()
    resources = lambda *rs: [{"tier": t, "location": loc, **extra} for t, loc, extra in rs]
    app_eu = ("compute", "europe-west", {})
    assert _skipped_q1_default(resources(app_eu, ("database", "eur3", {"app_location": "europe-west"}))) == regions["europe-west1"]["aws"]
    app_us = ("compute", "us-central", {})
    assert _skipped_q1_default(resources(app_us, ("database", "nam5", {"app_location": "us-central"}))) == regions["us-central1"]["aws"]
    # the F6 case: the app's own database beside a Cloud Run service in another region still defaults to the app's region
    assert _skipped_q1_default(resources(app_eu, ("database", "eur3", {"app_location": "europe-west"}), ("compute", "us-central1", {}))) == regions["europe-west1"]["aws"]
    # a Firestore database in a multi-region location that is NOT the app's default still has no row
    assert _skipped_q1_default(resources(app_eu, ("database", "eur3", {}))) == "us-east-1"
    # a mismatched pair is not App Engine's default database
    assert _skipped_q1_default(resources(app_eu, ("database", "nam5", {"app_location": "europe-west"}))) == "us-east-1"


def test_the_default_enabled_tie_break_is_stated_and_pins_the_rows_that_apply_it() -> None:
    data = json.loads(MAP.read_text(encoding="utf-8"))
    rows = data["regions"]
    assert "default-enabled one wins" in data["_selection_rule"]
    assert "same default-enabled tie-break" in data["_unlisted_region"]
    # Rows where a nearer or same-city opt-in Region was passed over for an enabled one.
    for key, target, opt_in_alternative in (
        ("australia-southeast2", "ap-southeast-2", "ap-southeast-4"),
        ("asia-south2", "ap-south-1", "ap-south-2"),
    ):
        assert rows[key]["aws"] == target and target not in OPT_IN, key
        assert opt_in_alternative in OPT_IN, key
        assert opt_in_alternative in data["_selection_rule"], key
        assert opt_in_alternative in rows[key]["note"], key
    # The converse the rule also states: no enabled same-country alternative, so the opt-in Region is used.
    assert rows["asia-southeast2"]["aws"] == "ap-southeast-3" and "opt-in" in rows["asia-southeast2"]["note"]
