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


def test_q1_reduces_zones_urls_and_upper_case_locations_before_the_lookup() -> None:
    # Inventory carries `us-central1-a` (VM zones, GKE locations), zone URLs, and upper-case
    # bucket locations. The map is keyed by bare region names, so a Q1 that does not say how to
    # reduce them leaves the lookup to judgment for exactly the inputs live discovery produces.
    q1 = (PLUGIN_ROOT / "skills/gcp-to-aws/references/phases/clarify/clarify-global.md").read_text(encoding="utf-8")
    for phrase in ("trailing `-<letter>`", "last path segment", "lower-case it"):
        assert phrase in q1, phrase
    # And the reduction the prose describes gives a key the map has, for every zone of every region.
    for region in GCP_REGIONS:
        for zone in (f"{region}-a", f"{region}-b", f"{region}-c"):
            assert zone.rsplit("-", 1)[0] in _regions(), zone
    assert "ASIA-SOUTHEAST1".lower() in _regions()


def test_a_non_primary_multi_region_location_does_not_force_the_region_question() -> None:
    # Q1's disposition is decided by PRIMARY compute/database resources only. A bucket in the US
    # location must not turn a single-region estate into an ESSENTIAL question.
    q1 = (PLUGIN_ROOT / "skills/gcp-to-aws/references/phases/clarify/clarify-global.md").read_text(encoding="utf-8")
    assert "A PRIMARY compute or database resource in a multi-region" in q1
    assert "does not decide Q1" in q1
    note = json.loads(MAP.read_text(encoding="utf-8"))["_multi_region_locations"]
    assert "PRIMARY" in note and "does not decide" in note


def test_a_skipped_region_question_with_no_single_region_has_a_stated_default() -> None:
    # Q1 is ESSENTIAL for several regions, a PRIMARY resource in a multi-region location, or no
    # inventory. None of those has a table row, so "skip" must still resolve to a real Region.
    clarify = PLUGIN_ROOT / "skills/gcp-to-aws/references/phases/clarify"
    q1 = (clarify / "clarify-global.md").read_text(encoding="utf-8")
    assert "default `target_region` to `us-east-1`" in q1
    assert "`us-east-1` when no single region is present" in (clarify / "clarify-assemble.md").read_text(encoding="utf-8")
