"""Prose/artifact contracts for gcp-to-aws boot-disk -> EC2 root-volume sizing.

Mirrors the azure-to-aws disk-sizing contract: the rules live in
knowledge/design/disk-ebs-sizing.json and are consumed by Design (compute.md,
design-infra.md), Estimate (estimate-infra.md) and the pricing cache. These
checks pin the single source of truth and each consumer that reads it, so a
rename or a dropped rule fails here rather than silently in a migration run.
"""
from __future__ import annotations

import json
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
GCP = PLUGIN_ROOT / "skills" / "gcp-to-aws"
DISK_EBS = GCP / "knowledge" / "design" / "disk-ebs-sizing.json"
COMPUTE = GCP / "references" / "design-refs" / "compute.md"
DESIGN_INFRA = GCP / "references" / "phases" / "design" / "design-infra.md"
ESTIMATE_INFRA = GCP / "references" / "phases" / "estimate" / "estimate-infra.md"
PRICING_CACHE = GCP / "references" / "shared" / "pricing-cache.md"


def test_tier_mapping_covers_gcp_pd_types():
    rules = json.loads(DISK_EBS.read_text())
    tm = rules["tier_mapping"]
    assert tm["pd-balanced"]["aws"] == "gp3"
    assert tm["pd-ssd"]["aws"] == "gp3"
    assert tm["pd-standard"]["aws"] == "gp3"  # a boot disk is NOT st1/sc1
    assert tm["hyperdisk-balanced"]["aws"] == "gp3"
    assert tm["pd-extreme"]["aws"] == "io2"
    assert tm["hyperdisk-extreme"]["aws"] == "io2"  # every io2 volume is Block Express since 2025-04-30
    assert tm["_absent"]["aws"] == "gp3"  # absent type defaults to gp3


def test_size_rules_never_shrink_and_honor_unstated_default():
    rules = json.loads(DISK_EBS.read_text())
    assert rules["size"]["never_shrink"].startswith("Do not round down")
    assert "image_default_unstated" in rules["size"]["absent_size"]


def test_boot_disk_is_root_volume_not_a_separate_line_item():
    rules = json.loads(DISK_EBS.read_text())
    rvd = rules["root_disk_vs_data_disk"]
    assert "root volume" in rvd["boot_disk"]
    assert "does NOT get its own services[] entry" in rvd["boot_disk"]
    # standalone data disks are explicitly deferred, not silently priced
    assert "DEFERRED" in rvd["data_disk"]


def test_compute_rubric_emits_root_volume_only_for_ec2():
    text = COMPUTE.read_text()
    assert "## Boot disk → EC2 root volume" in text
    assert "knowledge/design/disk-ebs-sizing.json" in text
    # Fargate/Lambda targets get no root volume (ephemeral storage)
    assert "no" in text and "Fargate" in text and "ephemeral" in text
    # EKS worker-node root volumes are deferred — Estimate has no EKS compute pricing row yet
    assert "EKS node gets" in text and "no EKS worker-node compute pricing row" in text
    assert "size_source" in text and "image_default_unstated" in text
    assert "CPU-architecture-independent" in text


def test_design_finalize_step_sets_root_volume():
    text = DESIGN_INFRA.read_text()
    assert "aws_config.root_volume" in text
    assert "Boot disk → EC2 root volume" in text


def test_estimate_prices_root_volume_as_gp3():
    text = ESTIMATE_INFRA.read_text()
    assert "Compute (EC2)" in text
    assert "root_volume.size_gib" in text
    assert "EBS gp3 rate" in text


def test_estimate_never_assumes_a_size_for_unstated_root_volume():
    text = ESTIMATE_INFRA.read_text()
    # the EC2 line must not invent a size when size_gib is null
    assert "assume **8 GiB**" not in text
    assert "price the instance only" in text
    assert "size.absent_size" in text


def test_pricing_cache_has_gp3_rate():
    text = PRICING_CACHE.read_text()
    assert "EBS (block storage)" in text
    assert "gp3 per GB-month" in text
    assert "$0.08" in text
