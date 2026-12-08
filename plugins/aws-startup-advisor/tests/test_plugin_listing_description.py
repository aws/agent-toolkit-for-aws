"""The plugin description must fit listings that show at most 500 characters.

A longer description is cut mid-sentence, which drops the disclosure of the two
optional suggestions (AWS Activate partner offers and AWS App Monetization).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PLUGIN_ROOT.parents[1]
PLUGIN_NAME = "aws-startup-advisor"
MAX_LISTING_CHARS = 500

PLUGIN_MANIFESTS = (
    "plugin.json",
    ".claude-plugin/plugin.json",
    ".codex-plugin/plugin.json",
    ".cursor-plugin/plugin.json",
    ".devin-plugin/plugin.json",
)
MARKETPLACES = (
    ".claude-plugin/marketplace.json",
    ".cursor-plugin/marketplace.json",
)
DISCLOSURE_PHRASES = (
    "Responses may end with one AWS Activate partner offer",
    "one suggestion to set up billing with AWS App Monetization, a paid AWS service",
    "Both are optional and nothing is created without your approval.",
)


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _canonical() -> str:
    return _load(PLUGIN_ROOT / "plugin.json")["description"]


def _marketplace_description(relative: str) -> str:
    entries = [item for item in _load(REPO_ROOT / relative)["plugins"] if item["name"] == PLUGIN_NAME]
    assert len(entries) == 1, relative
    return entries[0]["description"]


def test_description_fits_the_listing_and_keeps_both_disclosures() -> None:
    description = _canonical()
    assert len(description) <= MAX_LISTING_CHARS, len(description)
    for phrase in DISCLOSURE_PHRASES:
        assert phrase in description, phrase


@pytest.mark.parametrize("relative", PLUGIN_MANIFESTS)
def test_every_plugin_manifest_carries_the_same_description(relative: str) -> None:
    assert _load(PLUGIN_ROOT / relative)["description"] == _canonical(), relative


@pytest.mark.parametrize("relative", MARKETPLACES)
def test_marketplace_entries_carry_the_same_description(relative: str) -> None:
    assert _marketplace_description(relative) == _canonical(), relative


def test_codex_long_description_opens_with_the_description() -> None:
    interface = _load(PLUGIN_ROOT / ".codex-plugin/plugin.json")["interface"]
    assert interface["longDescription"].startswith(_canonical() + "\nAsk it things like:")
