"""llm-to-bedrock: what a run does with an image row once B4 lets it through (#389).

B4 checks an image row on the control plane instead of rejecting it. These tests pin the two decisions that
follow: a model Bedrock does not report as ACTIVE needs the user's explicit choice, and Phase C, which has no
image handling, never treats the image id as the chat model.
"""
from __future__ import annotations

from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
L2B = PLUGIN_ROOT / "skills" / "llm-to-bedrock"
PREP = (L2B / "references" / "execute-prep.md").read_text(encoding="utf-8")
EXECUTE = (L2B / "references" / "execute.md").read_text(encoding="utf-8")
EVALUATOR = (PLUGIN_ROOT / "agents" / "llm2bedrock-prompt-evaluator.md").read_text(encoding="utf-8")
PREFLIGHT = (L2B / "scripts" / "preflight_bedrock.py").read_text(encoding="utf-8")
# The per-model access-probe (incl. the image-row verdicts) lives in the shared
# model_access_probe.py that preflight_bedrock imports; its CLI flags stay in preflight.
PROBE = (L2B / "scripts" / "model_access_probe.py").read_text(encoding="utf-8")


def _bullet(marker: str) -> str:
    (line,) = [line for line in PREP.splitlines() if line.startswith("- ") and marker in line]
    return line


def test_b4_stops_on_an_image_model_that_is_not_active_and_names_the_choices() -> None:
    bullet = _bullet("`reason: image_model_not_active`")
    assert bullet.startswith("- `ok == false` + `reason: image_model_not_active`")
    for choice in ('"Run bedrock-migration-assessment Design again and choose an Active image model"',
                   '"Continue with `<aws_model_id>` although Bedrock reports it as `<lifecycle_status>`"',
                   '"Abort"'):
        assert choice in bullet, choice
    assert 'Only on "Continue", re-run B4 with `--accept-image-lifecycle <aws_model_id>` added' in bullet
    assert "never add that flag without this answer" in bullet
    assert "On the other two answers, stop." in bullet
    # the script fails that row unless the flag names it, so the text and the exit code agree
    assert '"reason": "image_model_not_active"' in PROBE and '"--accept-image-lifecycle"' in PREFLIGHT
    # the command B4 runs by default does not carry the flag
    command = next(line for line in PREP.splitlines() if "preflight_bedrock.py --region $REGION --target" in line)
    assert "--accept-image-lifecycle" not in command


def test_no_b4_line_lets_a_lifecycle_warning_pass_without_the_users_choice() -> None:
    assert "`lifecycle_warning` when Bedrock does not report the model as `ACTIVE`" not in PREP
    passing = _bullet("`reason: image_unprobed`")
    assert "`lifecycle_warning` when the user accepted a model that is not `ACTIVE`" in passing
    # the stop comes before the bullet that proceeds
    assert PREP.index("`reason: image_model_not_active`") < PREP.index("- `ok == true` → proceed.")


def test_b4_tells_the_user_the_image_call_is_not_migrated_and_asks_before_phase_c() -> None:
    passing = _bullet("`reason: image_unprobed`")
    assert "before Phase C, tell the user what Phase C does with an image-generation call" in passing
    assert "llm-to-bedrock does not migrate or evaluate it, and does not keep it working either" in passing
    # the rewriter does edit the call where it removes the source SDK, so B4 must not say it is left unrewritten
    assert "does not analyze, rewrite or evaluate it" not in PREP
    assert ('AskUserQuestion: "Continue, and I will fix the image call on the migration branch myself" / "Abort", '
            'and stop on "Abort"') in passing
    assert "When the plan's only rows are image rows, Phase C has nothing to migrate: say so and stop without asking." in passing
    assert PREP.index("`reason: image_unprobed`") < PREP.index("- `ok == true` → proceed.")


def test_b4_does_not_promise_the_image_call_keeps_working() -> None:
    """Phase C does not exclude an image call: the rewriter removes the source SDK or repoints the shared client."""
    passing = _bullet("`reason: image_unprobed`")
    assert "stays on the source provider" not in PREP
    assert "Continue with the other rows" not in PREP
    assert ("The rewrite removes the source SDK from the dependencies, or points the client that call shares at Bedrock, "
            "so an image call on that SDK breaks on the migration branch") in passing
    assert "until the user migrates it to the image row's Bedrock model or restores a source client for it by hand" in passing
    # the two rewriter rules that statement rests on: if either changes, B4's wording has to be revisited
    rewriter = " ".join((PLUGIN_ROOT / "agents" / "llm2bedrock-code-rewriter.md").read_text(encoding="utf-8").split())
    assert "# 22. Verify no source SDK residuals" in rewriter
    assert "the source SDK package is being removed from the manifest" in rewriter
    assert "The source SDK stays. Per client, change only three things" in rewriter


def test_a_plan_with_image_and_embedding_rows_and_no_chat_row_takes_the_embeddings_branch() -> None:
    flat = " ".join(EVALUATOR.split())
    assert "If EVERY target model id contains `embed` or is an image model" in flat
    assert "and at least one contains `embed`" in flat
    assert "embedding and image models reject the Converse API" in flat
    assert "Never probe an image id: each invocation generates a billed image" in flat
    assert "If EVERY target model id contains `embed` (the ingestor" not in flat
    (rule,) = [line for line in EVALUATOR.splitlines() if "pick the FIRST chat model" in line]
    assert "When EVERY id is an embedding or image model (an app with no chat row)" in rule
    (line,) = [line for line in EXECUTE.splitlines() if line.startswith("Resolved target model id:")]
    assert "when the plan has an image row and a chat row" in line


def test_phase_c_never_takes_the_image_id_as_the_chat_model() -> None:
    # the context block names the chat row whenever the plan has an image row
    (line,) = [line for line in EXECUTE.splitlines() if line.startswith("Resolved target model id:")]
    assert "the primary chat row's `aws_model_id` when the plan has an image row and a chat row" in line
    assert "override for the primary chat model" in line and "omit otherwise" in line
    # and the evaluator's fallback skips image ids the way it skips embedding ids
    (rule,) = [line for line in EVALUATOR.splitlines() if "pick the FIRST chat model" in line]
    assert "the first id that has no `embed` in its name and is not an image model" in rule
    assert "starts with `stability.`" in rule and "profile prefix is removed" in rule
    assert "an image id is never sent to Converse and is not evaluated" in rule
    assert "i.e. the first id without `embed` in its name;" not in rule


IMAGE_LINE = "Image rows the user will fix:"


def _flat(name: str) -> str:
    return " ".join((PLUGIN_ROOT / "agents" / name).read_text(encoding="utf-8").split())


def test_phase_c_context_names_the_image_rows_the_user_took_on() -> None:
    (line,) = [line for line in EXECUTE.splitlines() if line.startswith(IMAGE_LINE)]
    assert "comma-joined `aws_model_id` of the plan's image rows" in line
    assert "omit when the plan has no image row" in line
    passing = _bullet("`reason: image_unprobed`")
    assert f'On "Continue", Phase C\'s context block carries the image rows on its `{IMAGE_LINE}` line' in passing


def test_the_rewriter_marks_an_image_call_instead_of_migrating_or_silently_editing_it() -> None:
    rewriter = _flat("llm2bedrock-code-rewriter.md")
    assert f"**`{IMAGE_LINE}`** — optional context line" in rewriter
    assert "**Image-generation calls are not migrated.**" in rewriter
    assert "preflight did not verify access to the image model, and no agent evaluates image output" in rewriter
    # one rule per lane: an explicit error where the SDK goes, an untouched call where it stays
    assert "**Source SDK removed (the boto3 lanes):** replace the call with an explicit error" in rewriter
    assert "so the rest of the file still loads" in rewriter
    assert "**Source SDK kept (`mantle`, `runtime_openai`, `runtime_messages`):** leave the call as it is" in rewriter
    assert "add `image_calls_left: <file>:<line>`" in rewriter
    # the residual scan must not turn into a migration of the image call
    section_22 = rewriter.split("# 22. Verify no source SDK residuals", 1)[1].split("# 23.", 1)[0]
    assert "A reference left by an image-generation call is fixed the §10 way" in section_22
    assert "never by migrating the call" in section_22
    # B4 tells the user the same thing the rewriter does
    passing = _bullet("`reason: image_unprobed`")
    assert "the rewriter replaces the image call with an explicit not-migrated error" in passing
    assert "the final report lists each such call" in passing


def test_the_report_names_the_unmigrated_image_call_and_never_says_ready_to_merge() -> None:
    report = _flat("llm2bedrock-report-generator.md")
    assert f"**`{IMAGE_LINE}`** — optional context line" in report
    risk = report.split("## Risk Assessment", 1)[1].split("## How to Apply", 1)[0]
    assert "- Image generation not migrated:" in risk
    assert "`image_calls_left:` note" in risk
    assert "preflight did not verify access to the image model" in risk
    assert "fails on this branch until it is moved to that model or given its own source client" in risk
    mapping = report.split("## Status mapping", 1)[1].split("## Reported values", 1)[0]
    assert "**Image row cap (every case)**" in mapping
    assert f"when the context has `{IMAGE_LINE}`, the status is never `\"ready-to-merge\"`" in mapping
    assert 'report `"needs-review"`' in mapping and '`"blocked"` is unchanged' in mapping
    # the rewriter's note must not trip the report's rewriter-failure signal
    assert "Do not word that entry as a failure: the user chose this at B4." in _flat("llm2bedrock-code-rewriter.md")
