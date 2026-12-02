"""Skills that run their AI track in bedrock-migration-assessment must not call gcp-to-aws for it (#389)."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"
GUARDED = ("azure-to-aws", "heroku-to-aws", "render-to-aws", "llm-to-bedrock")
GCP_REFERENCE = re.compile(r"\$\{?GCP_BASE\b|<GCP_BASE>|gcp-to-aws[/\\]|[\"']gcp-to-aws[\"']")
SKIP_DIRS = {".venv", "__pycache__", "node_modules"}
# Prose that names gcp-to-aws's handoff doc as an example host, and test lines that skip gcp-to-aws when it is absent.
ALLOWED = {
    ("azure-to-aws/references/vendored/ai/schema-estimate-ai.md", "skills/gcp-to-aws/references/shared/ai-handoff.md"),
    ("azure-to-aws/references/vendored/ai/schema-generate-ai.md", "skills/gcp-to-aws/references/shared/ai-handoff.md"),
    ("azure-to-aws/references/vendored/ai/schema-design-aws-ai.md", "skills/gcp-to-aws/references/shared/ai-handoff.md"),
    ("llm-to-bedrock/scripts/test_astra_execution_contract.py", "skills/gcp-to-aws/SKILL.md"),
    ("llm-to-bedrock/scripts/test_astra_execution_contract.py", '"bedrock-migration-assessment", "gcp-to-aws"]'),
    ("llm-to-bedrock/scripts/test_astra_execution_contract.py", 's != "gcp-to-aws" or GCP_INSTALLED'),
    ("llm-to-bedrock/scripts/test_astra_execution_contract.py", 'pytest.param("gcp-to-aws", marks=requires_gcp)'),
    ("llm-to-bedrock/scripts/test_astra_execution_contract.py", "skills/gcp-to-aws/references/phases/generate/generate-artifacts-report.md"),
}


def _files(root: Path):
    for path in sorted(root.rglob("*")):
        if path.is_file() and not SKIP_DIRS & set(path.relative_to(root).parts):
            yield path


def gcp_references(skills: Path, guarded: tuple[str, ...]) -> list[tuple[str, int, str]]:
    found = []
    for skill in guarded:
        for path in _files(skills / skill):
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except UnicodeDecodeError:
                continue
            rel = path.relative_to(skills).as_posix()
            allowed = [text for f, text in ALLOWED if f == rel]
            for number, line in enumerate(lines, 1):
                rest = line
                for text in allowed:
                    rest = rest.replace(text, "")
                if GCP_REFERENCE.search(rest):
                    found.append((rel, number, line.strip()))
    return found


def test_no_guarded_skill_invokes_gcp_to_aws() -> None:
    assert gcp_references(SKILLS, GUARDED) == []


@pytest.mark.parametrize("line", [
    'python3 "$GCP_BASE/scripts/bma-handoff.py" probe',
    "Load `<GCP_BASE>/references/shared/ai-handoff.md`.",
    "python3 <SKILL_BASE>/../gcp-to-aws/scripts/bma-handoff.py route",
    'GCP = HERE.parent.parent / "gcp-to-aws/scripts"',
    'GCP = HERE.parent.parent / "gcp-to-aws" / "scripts"',
    "base = os.path.join(root, 'gcp-to-aws', 'scripts')",
])
@pytest.mark.parametrize("skill", GUARDED)
def test_the_guard_catches_each_form_of_a_gcp_to_aws_call(line, skill, tmp_path: Path) -> None:
    (tmp_path / skill / "references").mkdir(parents=True)
    (tmp_path / skill / "references" / "ai.md").write_text(f"intro\n{line}\n", encoding="utf-8")
    assert gcp_references(tmp_path, (skill,)) == [(f"{skill}/references/ai.md", 2, line)]


def test_the_allowlist_covers_only_its_own_file_and_text(tmp_path: Path) -> None:
    allowed_file, allowed_text = sorted(ALLOWED)[0]
    path = tmp_path / allowed_file
    path.parent.mkdir(parents=True)
    path.write_text(f"`{allowed_text}`\nrun `gcp-to-aws/scripts/bma-handoff.py`\n", encoding="utf-8")
    skill = allowed_file.split("/", 1)[0]
    assert [n for _, n, _ in gcp_references(tmp_path, (skill,))] == [2]


def test_prose_naming_gcp_to_aws_without_a_path_is_allowed(tmp_path: Path) -> None:
    (tmp_path / "heroku-to-aws").mkdir()
    (tmp_path / "heroku-to-aws" / "SKILL.md").write_text("Do not use for GCP migrations (see gcp-to-aws).\n", encoding="utf-8")
    assert gcp_references(tmp_path, ("heroku-to-aws",)) == []


def test_an_allowlisted_citation_does_not_hide_a_call_on_the_same_line(tmp_path: Path) -> None:
    allowed_file, allowed_text = sorted(ALLOWED)[0]
    path = tmp_path / allowed_file
    path.parent.mkdir(parents=True)
    path.write_text(f"see `{allowed_text}` and run `gcp-to-aws/scripts/bma-handoff.py`\n", encoding="utf-8")
    assert [n for _, n, _ in gcp_references(tmp_path, (allowed_file.split("/", 1)[0],))] == [1]
