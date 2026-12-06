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
    assert '"reason": "image_model_not_active"' in PREFLIGHT and '"--accept-image-lifecycle"' in PREFLIGHT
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
    assert "before Phase C, tell the user that llm-to-bedrock does not analyze, rewrite or evaluate an image-generation call" in passing
    assert "that call stays on the source provider" in passing
    assert 'AskUserQuestion: "Continue with the other rows" / "Abort", and stop on "Abort"' in passing
    assert "When the plan's only rows are image rows, Phase C has nothing to migrate: say so and stop without asking." in passing
    assert PREP.index("`reason: image_unprobed`") < PREP.index("- `ok == true` → proceed.")


def test_phase_c_never_takes_the_image_id_as_the_chat_model() -> None:
    # the context block names the chat row whenever the plan has an image row
    (line,) = [line for line in EXECUTE.splitlines() if line.startswith("Resolved target model id:")]
    assert "the primary chat row's `aws_model_id` when the plan has an image row" in line
    assert "override for the primary chat model" in line and "omit otherwise" in line
    # and the evaluator's fallback skips image ids the way it skips embedding ids
    (rule,) = [line for line in EVALUATOR.splitlines() if "pick the FIRST chat model" in line]
    assert "the first id that has no `embed` in its name and is not an image model" in rule
    assert "starts with `stability.`" in rule and "profile prefix is removed" in rule
    assert "an image id is never sent to Converse and is not evaluated" in rule
    assert "i.e. the first id without `embed` in its name;" not in rule

