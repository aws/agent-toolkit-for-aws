"""The shared report validator requires bedrock-migration-assessment's AI blocks, unedited and current, when the run has an AI track:
the appendix tables, the AI migration risks group and the AI glossary terms."""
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
# --------------------------------------------------------------------------- the AI migration risks group and the AI glossary terms

RISKS_BODY = "<h3>AI migration risks</h3>\n<ul><li>Compare outputs before you move traffic.</li></ul>"
TERMS_BODY = '<table class="glossary-table"><caption>AI terms used in this report</caption></table>'
HOST_TERMS = '<table class="glossary-table"><caption>Terms</caption></table>'
GENERATION = b'{"generation": 1}\n'
DECISION_RERUN = RERUN + " with --decision"


def _risks(body: str = RISKS_BODY, generation: str = "none") -> str:
    return (f'<div class="bma-ai-risks" data-block-sha256="{_sha(body.encode())}" data-aws-design-ai-sha256="{_sha(FILES["aws-design-ai.json"])}" '
            f'data-generation-ai-sha256="{generation}">\n{body}\n</div>')


def _risk_section(inner: str) -> str:
    return f'<section id="exec-risks">\n<h2>Top risks</h2>\n<table class="risk-table"></table>\n{inner}</section>\n'


def _doc(risks: str | None = None, host_terms: str = HOST_TERMS) -> str:
    """A full report with the appendix block and the risks group in place and no glossary block yet."""
    risks = _risks() if risks is None else risks
    return (f"<main>\n{_risk_section(risks + chr(10) if risks else '')}" + _report(_block())[len("<main>\n"):-len("</main>\n")]
            + f'<section id="appendix-glossary">\n<h2>Glossary</h2>\n{host_terms}\n</section>\n</main>\n')


def _terms(body: str = TERMS_BODY, rest: str | None = None) -> str:
    return (f'<div class="bma-ai-glossary" data-block-sha256="{_sha(body.encode())}" '
            f'data-report-sha256="{_sha((_doc() if rest is None else rest).encode())}">\n{body}\n</div>')


def _with_terms(doc: str, block: str | None = None) -> str:
    """The glossary block on its own line above the last closing section tag, where report-ai.py puts it."""
    head, tail = doc.rsplit("</section>", 1)
    return head + (_terms(rest=doc) if block is None else block) + "\n</section>" + tail


GOOD = _with_terms(_doc())


def _named(errors: list[str], cause: str, rerun: str = RERUN) -> None:
    assert len(errors) == 1 and cause in errors[0] and errors[0].endswith(rerun), errors


@pytest.mark.parametrize("mode", ["full", "ai_only"])
def test_a_report_with_all_three_blocks_passes(run_dir: Path, mode: str) -> None:
    assert _check(GOOD, run_dir, mode) == []
    assert _check(_with_terms(_doc(), _terms("")), run_dir, mode) == []  # no term in use: an empty block still records the report


def test_a_report_without_the_risk_or_glossary_section_is_not_checked_for_those_blocks(run_dir: Path) -> None:
    assert _check(_report(_block()), run_dir) == []
    assert _check(_report(_block()) + _risks() + "\n" + _terms(), run_dir) == []


def test_a_missing_risks_block_fails(run_dir: Path) -> None:
    _named(_check(_with_terms(_doc("")), run_dir),
           '<section id="exec-risks"> must hold exactly one AI migration risks block written by bedrock-migration-assessment, found 0')


def test_an_edited_risks_block_fails(run_dir: Path) -> None:
    doc = _doc(_risks().replace("Compare outputs", "Compare answers"))
    _named(_check(_with_terms(doc), run_dir), "the AI migration risks block was edited after it was written")


def test_two_risks_blocks_fail(run_dir: Path) -> None:
    _named(_check(_with_terms(_doc(_risks() + "\n" + _risks())), run_dir),
           "exactly one AI migration risks block written by bedrock-migration-assessment, found 2")


def test_a_risks_block_outside_its_section_or_followed_by_other_content_fails(run_dir: Path) -> None:
    outside = _doc("").replace('<section id="appendix-ai">', _risks() + '\n<section id="appendix-ai">')
    _named(_check(_with_terms(outside), run_dir), 'the AI migration risks block sits outside <section id="exec-risks">')
    followed = _doc(_risks() + "\n<p>A risk the host added below.</p>")
    _named(_check(_with_terms(followed), run_dir), 'the AI migration risks block is not the last thing in <section id="exec-risks">')


def test_a_risks_block_rendered_from_another_design_fails(run_dir: Path) -> None:
    (run_dir / "aws-design-ai.json").write_bytes(FILES["aws-design-ai.json"] + b" ")
    errors = _check(GOOD, run_dir)
    assert sorted(e.split(";")[0] for e in errors) == [
        "the AI appendix block was rendered from another aws-design-ai.json, or that file is missing or unreadable",
        "the AI migration risks block was rendered from another aws-design-ai.json, or that file is missing or unreadable"], errors
    assert all(e.endswith(RERUN) for e in errors)


def _record_generation(run_dir: Path) -> str:
    (run_dir / "generation-ai.json").write_bytes(GENERATION)
    (run_dir / "ai-handoff.json").write_text(json.dumps({"status": "assessment_completed", "artifacts": {"generation-ai.json": _sha(GENERATION)}}))
    return _sha(GENERATION)


def test_the_risks_block_follows_generation_ai_when_the_handoff_records_it(run_dir: Path) -> None:
    sha = _record_generation(run_dir)
    good = _with_terms(_doc(_risks(generation=sha)))
    assert _check(good, run_dir) == []
    _named(_check(GOOD, run_dir), "the AI migration risks block was rendered from another generation-ai.json, or that file is missing or unreadable")
    (run_dir / "generation-ai.json").write_bytes(GENERATION + b" ")
    _named(_check(good, run_dir), "the AI migration risks block was rendered from another generation-ai.json")
    (run_dir / "generation-ai.json").unlink()
    _named(_check(good, run_dir), "generation-ai.json, or that file is missing or unreadable")


def test_a_risks_block_rendered_from_a_generation_ai_the_handoff_does_not_record_fails(run_dir: Path) -> None:
    (run_dir / "generation-ai.json").write_bytes(GENERATION)
    assert _check(GOOD, run_dir) == []  # a stray file the handoff did not accept is not read
    stray = _with_terms(_doc(_risks(generation=_sha(GENERATION))))
    _named(_check(stray, run_dir), "the AI migration risks block was rendered from a generation-ai.json that ai-handoff.json does not record")


def test_a_missing_glossary_block_fails(run_dir: Path) -> None:
    _named(_check(_doc(), run_dir),
           '<section id="appendix-glossary"> must hold exactly one AI glossary block written by bedrock-migration-assessment, found 0')


def test_an_edited_glossary_block_fails(run_dir: Path) -> None:
    _named(_check(GOOD.replace("AI terms used in this report", "AI terms in this report"), run_dir), "the AI glossary block was edited after it was written")


def test_two_glossary_blocks_fail(run_dir: Path) -> None:
    _named(_check(_with_terms(_doc(), _terms() + "\n" + _terms()), run_dir),
           "exactly one AI glossary block written by bedrock-migration-assessment, found 2")


def test_a_glossary_block_outside_its_section_or_followed_by_other_content_fails(run_dir: Path) -> None:
    doc = _doc()
    _named(_check(doc.replace("</main>", _terms(rest=doc) + "\n</main>"), run_dir), 'the AI glossary block sits outside <section id="appendix-glossary">')
    followed = _with_terms(doc).replace("</div>\n</section>\n</main>", "</div>\n<p>One more term.</p>\n</section>\n</main>")
    _named(_check(followed, run_dir), 'the AI glossary block is not the last thing in <section id="appendix-glossary">')


def test_a_change_anywhere_else_in_the_report_puts_the_glossary_block_out_of_date(run_dir: Path) -> None:
    assert GOOD.count("<h2>Top risks</h2>") == 1
    _named(_check(GOOD.replace("<h2>Top risks</h2>", "<h2>Top risk</h2>"), run_dir), "the AI glossary block was written for another version of this report")
    indented = GOOD.replace('<div class="bma-ai-glossary"', '    <div class="bma-ai-glossary"')
    assert indented != GOOD and _check(indented, run_dir) == []  # the block's own indentation is removed with it, as report-ai.py does


def test_the_glossary_block_needs_the_hosts_own_table_before_it_and_no_table_with_its_caption(run_dir: Path) -> None:
    bare = _doc(host_terms="<p>No table.</p>")
    _named(_check(_with_terms(bare), run_dir), 'the AI glossary block must come after the <table class="glossary-table"> the report writes itself')
    copied = _doc(host_terms=HOST_TERMS + '\n<table><caption><em>AI terms</em> used in this report</caption></table>')
    assert _check(_with_terms(copied), run_dir) == [
        'the glossary has a second table captioned "ai terms used in this report" beside the block that already holds it; remove the table written by hand']


@pytest.mark.parametrize(("cls", "label"), [("bma-ai-risks", "AI migration risks"), ("bma-ai-glossary", "AI glossary")])
def test_a_new_block_with_no_closing_tag_is_named(run_dir: Path, cls: str, label: str) -> None:
    start = GOOD.index(f'<div class="{cls}"')
    end = GOOD.index("\n</div>", start)
    broken = GOOD[:end] + GOOD[end + len("\n</div>"):]
    _named([e for e in _check(broken, run_dir) if label in e], f"the {label} block has no closing tag inside its section")
    second = GOOD.replace("</main>", f'<div class="{cls}" data-block-sha256="0">\n<p>left over</p>\n</main>')
    assert any(f"the {label} block has no closing tag inside its section" in e for e in _check(second, run_dir))


@pytest.mark.parametrize("sid", ["exec-risks", "appendix-glossary"])
def test_two_sections_for_a_new_block_fail(run_dir: Path, sid: str) -> None:
    doubled = GOOD.replace("</main>", f'<section id="{sid}">\n</section>\n</main>')
    assert any(f'needs one <section id="{sid}"> and the report has 2' in e for e in _check(doubled, run_dir))


def _decision(inner: str) -> str:
    return f"<main>\n{_risk_section(inner)}</main>\n"


def test_a_decision_report_carries_the_risks_block_and_no_other(run_dir: Path) -> None:
    assert _check(_decision(_risks() + "\n"), run_dir, "decision") == []
    _named(_check(_decision(""), run_dir, "decision"),
           "exactly one AI migration risks block written by bedrock-migration-assessment, found 0", DECISION_RERUN)
    _named(_check(_decision(_risks().replace("Compare", "compare") + "\n"), run_dir, "decision"), "the AI migration risks block was edited", DECISION_RERUN)
    (run_dir / "aws-design-ai.json").write_bytes(b"{}")
    _named(_check(_decision(_risks() + "\n"), run_dir, "decision"), "rendered from another aws-design-ai.json", DECISION_RERUN)


@pytest.mark.parametrize("case", ["no_migration_dir", "no_handoff", "deferred", "no_ai_files", "no_risk_section"])
def test_a_decision_report_is_not_checked_without_an_ai_track_or_a_risk_section(run_dir: Path, case: str) -> None:
    directory, html = run_dir, _decision("")
    if case == "no_migration_dir":
        directory = None
    elif case == "no_handoff":
        (run_dir / "ai-handoff.json").unlink()
    elif case == "deferred":
        (run_dir / "ai-handoff.json").write_text(json.dumps({"status": "deferred", "reason": "bma_absent"}))
    elif case == "no_ai_files":
        for name in FILES:
            (run_dir / name).unlink()
    else:
        html = "<main>\n</main>\n"
    assert _check(html, directory, "decision") == []


@pytest.mark.parametrize("handoff", [b'{"artifacts": "generation-ai.json"}', b'{"artifacts": ["generation-ai.json"]}', b'{"artifacts": null}',
                                     b"[]", b"\xff\x00 not json", b'{"artifacts": {"generation-ai.json": 7}}'],
                         ids=["a_string", "a_list", "null", "handoff_a_list", "not_json", "hash_a_number"])
def test_wrong_typed_handoff_artifacts_give_a_failure_line_or_nothing_for_the_new_blocks(run_dir: Path, handoff: bytes) -> None:
    (run_dir / "ai-handoff.json").write_bytes(handoff)
    (run_dir / "generation-ai.json").mkdir()
    errors = _check(GOOD, run_dir) + _check(_decision(_risks() + "\n"), run_dir, "decision")
    if b"7" in handoff:
        assert len(errors) == 2 and all("generation-ai.json, or that file is missing or unreadable" in e for e in errors), errors
    else:
        assert errors == []
    malformed = GOOD.replace('data-report-sha256="', 'data-report-sha256=7 data-x="').replace('data-generation-ai-sha256="none"', "data-generation-ai-sha256")
    assert _check(malformed, run_dir) and all(isinstance(e, str) for e in _check(malformed, run_dir))


# --------------------------------------------------------------------------- the two added blocks are checked in rendered markup only
HIDDEN = [("<!-- ", " -->"), ("<template>", "</template>"), ("<TEMPLATE hidden>\n", "\n</TEMPLATE >")]


@pytest.mark.parametrize(("before", "after"), HIDDEN)
def test_a_risks_block_the_browser_does_not_render_is_not_the_block(run_dir: Path, before: str, after: str) -> None:
    hidden = before + _risks() + after
    _named(_check(_with_terms(_doc(hidden)), run_dir), "exactly one AI migration risks block written by bedrock-migration-assessment, found 0")
    # A hidden old copy beside the rendered block is not a second block.
    assert _check(_with_terms(_doc(hidden + "\n" + _risks())), run_dir) == []


@pytest.mark.parametrize(("before", "after"), HIDDEN)
def test_a_risks_block_the_browser_does_not_render_is_not_the_block_of_a_decision_report(run_dir: Path, before: str, after: str) -> None:
    hidden = before + _risks() + after
    _named(_check(_decision(hidden + "\n"), run_dir, "decision"),
           "exactly one AI migration risks block written by bedrock-migration-assessment, found 0", DECISION_RERUN)
    assert _check(_decision(hidden + "\n" + _risks() + "\n"), run_dir, "decision") == []


@pytest.mark.parametrize(("before", "after"), HIDDEN)
def test_a_glossary_block_the_browser_does_not_render_is_not_the_block(run_dir: Path, before: str, after: str) -> None:
    hidden = before + _terms() + after
    _named(_check(_with_terms(_doc(), hidden), run_dir), "exactly one AI glossary block written by bedrock-migration-assessment, found 0")
    # A hidden old copy beside the rendered block is not a second block or a repeated caption. It is part of the rest of the
    # report, so the rendered block records it and a change to it puts the block out of date.
    beside = _doc(host_terms=HOST_TERMS + "\n" + hidden)
    assert "<caption>AI terms used in this report</caption>" in hidden and _check(_with_terms(beside), run_dir) == []
    changed = _with_terms(beside).replace(before + '<div class="bma-ai-glossary" data-block-sha256="', before + '<div class="bma-ai-glossary" data-block-sha256="0')
    _named(_check(changed, run_dir), "the AI glossary block was written for another version of this report")


@pytest.mark.parametrize("unrendered", ["<!-- </section> -->", "<template></section></template>"])
def test_a_closing_tag_the_browser_does_not_render_does_not_end_the_section_of_a_new_block(run_dir: Path, unrendered: str) -> None:
    doc = _doc(unrendered + "\n" + _risks(), host_terms=HOST_TERMS + "\n" + unrendered)
    assert _check(_with_terms(doc), run_dir) == []
    assert _check(_decision(unrendered + "\n" + _risks() + "\n"), run_dir, "decision") == []
    # The first rendered closing tag still ends each section.
    after_risks = _doc(unrendered).replace('<section id="appendix-ai">', _risks() + '\n<section id="appendix-ai">')
    _named(_check(_with_terms(after_risks), run_dir), 'the AI migration risks block sits outside <section id="exec-risks">')
    _named(_check(_decision(unrendered + "\n").replace("</main>", _risks() + "\n</main>"), run_dir, "decision"),
           'the AI migration risks block sits outside <section id="exec-risks">', DECISION_RERUN)
    late = _doc(host_terms=HOST_TERMS + "\n" + unrendered)
    _named(_check(late.replace("</main>", _terms(rest=late) + "\n</main>"), run_dir), 'the AI glossary block sits outside <section id="appendix-glossary">')


@pytest.mark.parametrize(("before", "after"), HIDDEN)
def test_a_glossary_table_the_browser_does_not_render_is_not_the_hosts_table_or_a_second_table(run_dir: Path, before: str, after: str) -> None:
    _named(_check(_with_terms(_doc(host_terms=before + HOST_TERMS + after)), run_dir),
           'the AI glossary block must come after the <table class="glossary-table"> the report writes itself')
    copy = before + "<table><caption>AI terms used in this report</caption></table>" + after
    assert _check(_with_terms(_doc(host_terms=HOST_TERMS + "\n" + copy)), run_dir) == []


@pytest.mark.parametrize(("cls", "label"), [("bma-ai-risks", "AI migration risks"), ("bma-ai-glossary", "AI glossary")])
def test_a_hidden_open_tag_with_no_closing_tag_is_named_because_report_ai_refuses_it(run_dir: Path, cls: str, label: str) -> None:
    remains = GOOD.replace("<h2>Top risks</h2>", f'<h2>Top risks</h2>\n<!-- <div class="{cls}"> -->')
    assert any(f"the {label} block has no closing tag inside its section" in e for e in _check(remains, run_dir))
