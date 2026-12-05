"""Guard: every terminal exit deletes the admin-key file.

Finding 6 (PR425, SECURITY-SENSITIVE): the Anthropic usage-discovery sub-files
(both the gcp-to-aws and azure-to-aws copies) and the Azure OpenAI usage-
discovery sub-file only documented deleting their admin-key env file on the
Step 4 success path. Every terminal exit that happens before Step 4 — the
Anthropic organization-type fork, an all-rows-failed capture, and the
`KEY_INVALID_MID_RUN` abort — left the key file undeleted.

The hosts now run the vendored capture scripts (`references/vendored/usage/
<provider>_capture.py`), and the script deletes the key file on every exit:
after every capture however it ends, and after every probe that does not
succeed. The old `retry_pending` carve-out, which kept the key after
`KEY_INVALID_MID_RUN`, is gone on purpose: the adapter sends the user back to
Step 1 intake instead. These tests run the vendored scripts against fake HTTP
(see `usage_capture_fakes.py`) and check that each adapter says so.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import usage_capture_fakes as fakes  # noqa: E402

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
PROVIDERS = ("openai", "anthropic", "openrouter")
CASES = [(skill, provider) for skill in fakes.HOSTS for provider in PROVIDERS]

ANTHROPIC_FILES = [
    PLUGIN_ROOT / "skills" / "gcp-to-aws" / "references" / "phases" / "discover" / "discover-anthropic-api.md",
    PLUGIN_ROOT / "skills" / "azure-to-aws" / "references" / "phases" / "discover" / "discover-anthropic-api.md",
]

AZURE_OPENAI_FILE = (
    PLUGIN_ROOT / "skills" / "azure-to-aws" / "references" / "phases" / "discover" / "discover-openai-api.md"
)

ALL_FILES = ANTHROPIC_FILES + [AZURE_OPENAI_FILE]
MID_RUN_401 = {"openai": {(fakes.OPENAI_COMPLETIONS, "1d"): 401}, "anthropic": {(fakes.ANTHROPIC_USAGE, "1d"): 401},
               "openrouter": {"/activity": 401}}
ALL_USAGE_FAILED = {
    "openai": {(p, "1d"): 500 for p in (fakes.OPENAI_COMPLETIONS, "/v1/organization/usage/embeddings", "/v1/organization/usage/images",
                                        "/v1/organization/usage/audio_speeches", "/v1/organization/usage/audio_transcriptions")},
    "anthropic": {(fakes.ANTHROPIC_USAGE, "1d"): 500},
    "openrouter": {"/activity": 500},
}


def _adapter(skill: str, provider: str) -> str:
    return (PLUGIN_ROOT / "skills" / skill / "references" / "phases" / "discover" / f"discover-{provider}-api.md").read_text(encoding="utf-8")


def test_no_adapter_keeps_a_retry_pending_carve_out() -> None:
    # Was test_manifest_schema_declares_retry_pending: the resume state is now the script manifest's `result`.
    for f in ALL_FILES:
        text = f.read_text(encoding="utf-8")
        assert "retry_pending" not in text, f"{f.name}: still documents the retry_pending key-keeping carve-out"
        assert "`key_invalid_mid_run`" in text, f"{f.name}: resume rows no longer route by the manifest result"


@pytest.mark.parametrize(("skill", "provider"), CASES)
def test_key_invalid_mid_run_deletes_the_key_and_sends_the_user_to_intake(monkeypatch, tmp_path, skill, provider) -> None:
    # Was test_key_invalid_mid_run_is_the_only_documented_retry_carve_out, test_anthropic_key_invalid_mid_run_keeps_key_file,
    # and test_azure_openai_key_invalid_mid_run_keeps_key_file: the key no longer survives this exit.
    code, _, manifest, key, _ = fakes.capture(monkeypatch, tmp_path, skill, provider, MID_RUN_401[provider])
    assert code == 3 and manifest["result"] == "key_invalid_mid_run" and "retry_pending" not in manifest
    assert not key.exists(), f"{skill} {provider}: KEY_INVALID_MID_RUN left the key file on disk"
    text = _adapter(skill, provider)
    row = next(line for line in text.splitlines() if line.startswith("| `KEY_INVALID_MID_RUN`"))
    assert "Step 1 re-intake" in row and "deleted" in row, f"{skill} {provider}: KEY_INVALID_MID_RUN row no longer sends the user to intake"


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_anthropic_org_type_fork_deletes_key_file(monkeypatch, tmp_path, skill) -> None:
    code, _, key = fakes.probe(monkeypatch, tmp_path, skill, "anthropic", {(fakes.ANTHROPIC_COST, "1d"): 404})
    assert code == 8 and not key.exists(), "the Enterprise-org-type exit no longer deletes the admin-key file"
    text = _adapter(skill, "anthropic")
    branch = text[text.index("On `ORG_NOT_SUPPORTED`"):][:300]
    assert "deleted the key file" in branch, "the adapter no longer says the org-type exit deleted the key file"


@pytest.mark.parametrize(("skill", "provider"), CASES)
def test_all_usage_failed_deletes_key_file(monkeypatch, tmp_path, skill, provider) -> None:
    # Was test_anthropic_all_rows_failed_deletes_key_file and test_azure_openai_all_usage_failed_deletes_key_file.
    code, _, manifest, key, _ = fakes.capture(monkeypatch, tmp_path, skill, provider, ALL_USAGE_FAILED[provider])
    assert code == 4 and manifest["result"] == "all_usage_failed"
    assert not key.exists(), f"{skill} {provider}: the all-usage-failed exit no longer deletes the key file"


@pytest.mark.parametrize(("skill", "provider"), CASES)
def test_step4_success_path_deletes_the_key_and_the_adapter_runs_rm_anyway(monkeypatch, tmp_path, skill, provider) -> None:
    # Was test_step4_success_path_deletion_language_is_unchanged: the script deletes the key, then Step 4 runs rm -f.
    code, _, manifest, key, _ = fakes.capture(monkeypatch, tmp_path, skill, provider)
    assert code == 0 and manifest["result"] == "complete" and not key.exists()
    name = fakes.KEYS[provider][0]
    step4 = _adapter(skill, provider).split("## Step 4:", 1)[1].split("\n---\n", 1)[0]
    assert "**Clean up (default, not optional):** the capture script already deleted" in step4
    assert f'run `rm -f "$MIGRATION_DIR/{name}"` anyway' in step4


# A manifest an earlier version wrote has no `result`. That version could keep the key for a retry, and its consent
# text did not name every request the capture script sends, so resume deletes the key first and, with no usage
# profile, goes back to Step 0 instead of Step 1 intake. With a usage profile the hosts differ: gcp-to-aws keeps it and
# makes no request (its `complete` route goes straight to Step 3), while azure-to-aws re-offers Step 0 for this attempt
# and removes the manifest and profile on decline, as it does for every other profile an earlier attempt left.
KEY_FILES = {"openai": ".openai-admin-env", "anthropic": ".anthropic-admin-env", "openrouter": ".openrouter-key-env"}
HOST_LEGACY_BULLETS = {"gcp-to-aws": "- No `result` key (a manifest written by an earlier version of this skill)",
                       "azure-to-aws": "- **No `result` key** (a manifest written by an earlier version of this skill)"}


@pytest.mark.parametrize(("skill", "provider"), CASES)
def test_legacy_manifest_row_deletes_the_key_then_follows_the_host_profile_rule(skill, provider) -> None:
    row = next(line for line in _adapter(skill, provider).splitlines() if "manifest has no `result` key" in line)
    rm = f'rm -f "$MIGRATION_DIR/{KEY_FILES[provider]}"'
    assert "never straight to Step 1 intake" in row and "otherwise start at Step 1 intake" not in row, row
    if skill == "azure-to-aws":
        step0 = "Then go to Step 0"
        reoffer = f"If `{provider}-usage-profile.json` exists, do not keep it silently: re-offer Step 0 for this attempt"
        decline = "on decline, delete or rename the manifest and the profile"
        assert rm in row and step0 in row and reoffer in row and decline in row, row
        assert row.index(rm) < row.index(step0) < row.index(reoffer) < row.index(decline), row
        assert "keep it and do not recapture" not in row, row
    else:
        keep, step0 = "keep it and do not recapture", "otherwise go to Step 0"
        assert rm in row and keep in row and step0 in row, row
        assert row.index(rm) < row.index(keep) < row.index(step0), row


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_host_legacy_manifest_rule_deletes_the_key_then_follows_the_host_profile_rule(skill) -> None:
    text = (PLUGIN_ROOT / "skills" / skill / "references" / "phases" / "discover" / "discover.md").read_text(encoding="utf-8")
    start = text.index(HOST_LEGACY_BULLETS[skill])
    # The legacy bullet is the last one in its rule; the next section starts at **1e. (gcp) or ### (azure).
    end = min(i for i in (text.find("**1e.", start), text.find("### ", start)) if i != -1)
    bullet = " ".join(text[start:end].split())
    assert "first run `rm -f` on that provider's key file in `$MIGRATION_DIR`" in bullet, bullet
    assert all(f"`{key}`" in bullet for key in KEY_FILES.values()), bullet
    assert "offer the sub-file's Step 0 consent gate, not Step 1 intake" in bullet, bullet
    if skill == "azure-to-aws":
        distrust = "If the source's usage profile exists, do NOT silently trust it for THIS attempt"
        decline = "on decline delete/rename the existing manifest and usage profile before continuing"
        assert distrust in bullet and decline in bullet and "keep it and make no new request" not in bullet, bullet
        assert bullet.index("rm -f") < bullet.index("Step 0 consent gate") < bullet.index(distrust) < bullet.index(decline), bullet
    else:
        assert "keep it and make no new request" in bullet, bullet
        assert bullet.index("rm -f") < bullet.index("keep it") < bullet.index("Step 0 consent gate"), bullet
