"""The shared report validator requires bedrock-migration-assessment's AI appendix block, unedited and current, when the run has an AI track."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess  # nosec B404 — test-only, list args, no shell, committed script path
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = PLUGIN_ROOT / "scripts" / "validate-migration-report.py"
GOLDEN = PLUGIN_ROOT / "fixtures" / "heroku-ai-combined" / "after-generate"
BODY = "<p>Model mapping</p>\n<table><caption>Workloads</caption></table>"
FILES = {"aws-design-ai.json": b'{"design": 1}\n', "estimation-ai.json": b'{"estimate": 1}\n'}
RERUN = "run bedrock-migration-assessment's report-ai.py host-section on this run directory again"


def _load():
    spec = importlib.util.spec_from_file_location("validate_migration_report", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


VALIDATOR = _load()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _block(body: str = BODY) -> str:
    return (f'<div class="bma-ai-sections" data-block-sha256="{_sha(body.encode())}" data-aws-design-ai-sha256="{_sha(FILES["aws-design-ai.json"])}" '
            f'data-estimation-ai-sha256="{_sha(FILES["estimation-ai.json"])}">\n{body}\n</div>')


def _report(inner: str, after: str = "") -> str:
    return f'<main>\n<section id="appendix-ai">\n<h2>Appendix D — AI Migration</h2>\n{inner}\n</section>\n{after}</main>\n'


@pytest.fixture
def run_dir(tmp_path: Path) -> Path:
    for name, data in FILES.items():
        (tmp_path / name).write_bytes(data)
    (tmp_path / "ai-handoff.json").write_text(json.dumps({"status": "assessment_completed"}))
    return tmp_path


def _check(html: str, run_dir: Path | None, mode: str = "full") -> list[str]:
    return VALIDATOR._validate_ai_block(html, run_dir, mode)


@pytest.mark.parametrize("mode", ["full", "ai_only"])
def test_a_correct_block_passes(run_dir: Path, mode: str) -> None:
    assert _check(_report(_block() + "\n<p>A note the host wrote.</p>"), run_dir, mode) == []


def _one(errors: list[str], cause: str) -> None:
    assert len(errors) == 1 and cause in errors[0] and errors[0].endswith(RERUN), errors


def test_a_missing_block_fails(run_dir: Path) -> None:
    _one(_check(_report("<table><caption>AI models written by hand</caption></table>"), run_dir), "exactly one block written by bedrock-migration-assessment, found 0")


def test_a_missing_section_fails(run_dir: Path) -> None:
    _one(_check("<main>\n</main>\n", run_dir), 'the report has 0 <section id="appendix-ai">')


def test_an_edited_body_fails(run_dir: Path) -> None:
    _one(_check(_report(_block().replace("Model mapping", "Model mappings")), run_dir), "was edited after it was written")


@pytest.mark.parametrize("name", sorted(FILES))
def test_a_changed_source_file_fails(run_dir: Path, name: str) -> None:
    (run_dir / name).write_bytes(FILES[name] + b" ")
    _one(_check(_report(_block()), run_dir), f"rendered from another {name}")


def test_a_deleted_source_file_fails(run_dir: Path) -> None:
    (run_dir / "estimation-ai.json").unlink()
    _one(_check(_report(_block()), run_dir), "estimation-ai.json, or that file is missing or unreadable")


def test_two_blocks_fail(run_dir: Path) -> None:
    _one(_check(_report(_block() + "\n" + _block()), run_dir), "found 2")


def test_a_block_outside_the_section_fails(run_dir: Path) -> None:
    _one(_check(_report("<p>Tables written by hand.</p>", after=_block() + "\n"), run_dir), 'sits outside <section id="appendix-ai">')


def test_two_ai_sections_fail(run_dir: Path) -> None:
    _one(_check(_report(_block()) + _report("<p>Again.</p>"), run_dir), 'the report has 2 <section id="appendix-ai">')


@pytest.mark.parametrize("case", ["no_migration_dir", "no_handoff", "deferred_no_ai_files", "decision_mode"])
def test_the_rule_does_not_apply_without_an_ai_track(run_dir: Path, case: str) -> None:
    mode, directory = "full", run_dir
    if case == "no_migration_dir":
        directory = None
    elif case == "no_handoff":
        (run_dir / "ai-handoff.json").unlink()
    elif case == "deferred_no_ai_files":
        (run_dir / "ai-handoff.json").write_text(json.dumps({"status": "deferred", "reason": "bma_absent"}))
        for name in FILES:
            (run_dir / name).unlink()
    else:
        mode = "decision"
    assert _check("<main>\n</main>\n", directory, mode) == []


def test_a_deferred_handoff_needs_no_block_even_with_ai_files_left_in_the_run(run_dir: Path) -> None:
    (run_dir / "ai-handoff.json").write_text(json.dumps({"status": "deferred", "reason": "bma_absent"}))
    assert _check("<main>\n</main>\n", run_dir) == []
    (run_dir / "ai-handoff.json").write_text(json.dumps({"status": "assessment_completed"}))
    _one(_check("<main>\n</main>\n", run_dir), 'the report has 0 <section id="appendix-ai">')


@pytest.mark.parametrize("handoff", [b"\xff\x00 not json", b"[]", b'"deferred"', b'{"status": ["deferred"]}', b"[" * 100000],
                         ids=["not_json", "a_list", "a_string", "status_a_list", "nested_too_deep"])
def test_a_handoff_that_does_not_say_deferred_keeps_the_block_required(run_dir: Path, handoff: bytes) -> None:
    (run_dir / "ai-handoff.json").write_bytes(handoff)
    _one(_check(_report("<p>Tables written by hand.</p>"), run_dir), "found 0")


def test_a_hand_written_table_that_repeats_a_block_caption_fails(run_dir: Path) -> None:
    by_hand = '<table class="t"><caption class="c"> <strong>workloads</strong>\n</caption></table>'
    for report in (_report(_block() + "\n" + by_hand), _report(by_hand + "\n" + _block())):
        errors = _check(report, run_dir)
        assert errors == ['the AI appendix has a second table captioned "workloads" beside the block that already holds it; remove the table written by hand']
    other = '<table><caption>Code changes</caption></table>'
    assert _check(_report(_block() + "\n" + other, after=f'<section id="appendix-artifacts">{by_hand}</section>\n'), run_dir) == []


def test_wrong_typed_inputs_give_a_failure_line_or_nothing_never_an_exception(run_dir: Path) -> None:
    (run_dir / "ai-handoff.json").write_bytes(b"\xff\x00 not json")
    assert _check(_report(_block()), run_dir) == []
    (run_dir / "aws-design-ai.json").unlink()
    (run_dir / "aws-design-ai.json").mkdir()
    _one(_check(_report(_block()), run_dir), "aws-design-ai.json, or that file is missing or unreadable")
    (run_dir / "ai-handoff.json").unlink()
    (run_dir / "ai-handoff.json").mkdir()
    assert _check(_report(_block()), run_dir) == []
    malformed = _report('<div class="bma-ai-sections" data-block-sha256=7>\n' + BODY + "\n</div>")
    (run_dir / "ai-handoff.json").rmdir()
    (run_dir / "ai-handoff.json").write_text("{}")
    assert all(e.endswith(RERUN) for e in _check(malformed, run_dir)) and _check(malformed, run_dir)


def _cli(run_dir: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), str(run_dir / "migration-report.html"), "--profile", "heroku", "--mode", "full",
                           "--estimation-infra", str(run_dir / "estimation-infra.json"), "--migration-dir", str(run_dir)],
                          capture_output=True, text=True, check=False)  # nosec B603


def test_the_command_line_fails_a_report_whose_block_is_out_of_date(tmp_path: Path) -> None:
    run = tmp_path / "after-generate"
    shutil.copytree(GOLDEN, run)
    assert _cli(run).returncode == 0
    with (run / "aws-design-ai.json").open("ab") as out:
        out.write(b"\n")
    result = _cli(run)
    assert result.returncode == 1 and "rendered from another aws-design-ai.json" in result.stderr and "Traceback" not in result.stderr, result.stderr


@pytest.mark.parametrize("damaged", [
    _block().replace("\n</div>", "\n  </div>"),
    _block().replace(">\n<p>", ">\n  <p>"),
    _block().replace(">\n<p>", "><p>"),
], ids=["closing_tag_indented", "body_indented", "no_line_break_after_the_open_tag"])
def test_a_reformatted_block_counts_as_edited(run_dir: Path, damaged: str) -> None:
    assert damaged != _block()
    _one(_check(_report(damaged), run_dir), "was edited after it was written")


def test_a_block_with_no_closing_tag_is_named_and_does_not_reach_into_the_next_section(run_dir: Path) -> None:
    later = '<section id="appendix-artifacts">\n<div class="files">\n<p>main.tf</p>\n</div>\n</section>\n'
    _one(_check(_report(_block().replace("\n</div>", "")), run_dir), "no closing tag inside its section")
    _one(_check(_report(_block().replace("\n</div>", ""), after=later), run_dir), "no closing tag inside its section")


def test_a_commented_out_section_tag_is_not_the_section(run_dir: Path) -> None:
    placeholder = '<!-- <section id="appendix-ai"> when AI artifacts exist -->\n'
    assert _check(placeholder + '<section id="appendix-costs">\n</section>\n' + _report(_block()), run_dir) == []
    _one(_check(placeholder + "<main>\n</main>\n", run_dir), 'the report has 0 <section id="appendix-ai">')


def test_a_contents_list_without_a_link_to_the_ai_appendix_fails(run_dir: Path) -> None:
    entry, link = '<li><a href="#appendix-artifacts">Appendix E</a></li>', '<li><a class="toc" href=\'#appendix-ai\'>Appendix D</a></li>'
    _one(_check(f"<ul>{entry}</ul>\n" + _report(_block()), run_dir), "the contents list has no link to the AI appendix (#appendix-ai)")
    _one(_check(f"<ul><!-- {link} -->{entry}</ul>\n" + _report(_block()), run_dir), "the contents list has no link to the AI appendix")
    assert _check(f"<ul>{link}{entry}</ul>\n" + _report(_block()), run_dir) == []
    assert _check(f"<!-- <ul>{entry}</ul> -->\n" + _report(_block()), run_dir) == []


@pytest.mark.parametrize(("before", "after"), [("<!-- ", " -->"), ("<template>", "</template>"), ("<TEMPLATE hidden>\n", "\n</TEMPLATE >")])
def test_a_block_the_browser_does_not_render_is_not_the_block(run_dir: Path, before: str, after: str) -> None:
    hidden = before + _block() + after
    _one(_check(_report(hidden), run_dir), "exactly one block written by bedrock-migration-assessment, found 0")
    # A hidden old copy beside the rendered block is not a second block.
    assert _check(_report(hidden + "\n" + _block()), run_dir) == []


def test_a_commented_out_closing_tag_does_not_end_the_section(run_dir: Path) -> None:
    assert _check(_report("<!-- </section> -->\n" + _block()), run_dir) == []
    assert _check(_report("<template></section></template>\n" + _block()), run_dir) == []
    # The first live closing tag still ends it.
    _one(_check(_report("<!-- </section> -->", after=_block() + "\n"), run_dir), 'sits outside <section id="appendix-ai">')


TOC = '<nav class="toc" aria-label="Contents"><ul>\n<li><a href="#appendix-ai">Appendix D</a></li>\n<li><a href="#appendix-artifacts">Appendix E</a></li>\n</ul></nav>\n'
NO_ENTRY = TOC.replace('<li><a href="#appendix-ai">Appendix D</a></li>\n', "")


def test_a_link_from_the_body_is_not_the_contents_entry(run_dir: Path) -> None:
    body_link = '<p>See <a href="#appendix-ai">the AI appendix</a>.</p>\n'
    assert _check(TOC + _report(_block()), run_dir) == []
    _one(_check(NO_ENTRY + _report(_block()), run_dir), "the contents list has no link to the AI appendix (#appendix-ai)")
    _one(_check(NO_ENTRY + body_link + _report(_block()), run_dir), "the contents list has no link to the AI appendix (#appendix-ai)")
    _one(_check(NO_ENTRY + _report(_block() + "\n" + body_link), run_dir), "the contents list has no link to the AI appendix (#appendix-ai)")
    # Other class names and quoting on the contents list do not hide it.
    _one(_check(NO_ENTRY.replace('class="toc"', "class='report-nav toc'") + body_link + _report(_block()), run_dir), "the contents list has no link")
    # An entry for another section outside the contents list does not make one required.
    assert _check(TOC.replace('<li><a href="#appendix-artifacts">Appendix E</a></li>\n', "").replace('<li><a href="#appendix-ai">Appendix D</a></li>\n', "")
                  + '<ul><li><a href="#appendix-artifacts">Files</a></li></ul>\n' + _report(_block()), run_dir) == []
