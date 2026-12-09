"""Doc lock for the bedrock-runtime default (PR 3 of the endpoint-policy stack).

The engines (anthropic_model_recommendation.py, openai_model_recommendation.py) default to
bedrock-runtime and select a Mantle path only with a recorded mantle_selector. These tests pin
the agent-advisor prose to that behavior: the Model Recommend questionnaire asks for the
selector and in-Region residency, the decision ref points at the vendored endpoint policy
instead of restating it, the advisor->migration translation emits PR 2's migration_path /
required_client_api / mantle_selector vocabulary for every new path, and the stale PR 1
disclosures about catalog-order fallbacks and unrecognized GPT-5.5/5.4 identities are gone.
Matching is whitespace-normalized (markdown wraps lines).
"""
import pathlib
import re

import pytest

SKILL = pathlib.Path(__file__).parent.parent
PLUGIN_SKILLS = SKILL.parent
MODEL_RECOMMEND_MD = SKILL / "references" / "phases" / "model-recommend" / "model-recommend.md"
MODEL_SELECTION_MD = SKILL / "references" / "decision-refs" / "model-selection.md"
MIGRATION_PLAN_MD = SKILL / "references" / "phases" / "migration-plan" / "migration-plan.md"
HANDOFF_MD = SKILL / "references" / "handoff" / "handoff-migration.md"
CONFIRM_MD = SKILL / "references" / "phases" / "confirm" / "confirm.md"
DESIGN_MD = SKILL / "references" / "phases" / "design" / "design.md"
POC_MD = SKILL / "references" / "phases" / "poc" / "poc.md"
SKILL_MD = SKILL / "SKILL.md"

POLICY_REF = "bedrock-endpoint-policy.md"
NEW_PATHS = ("runtime_openai_responses", "runtime_openai_chat", "runtime_messages")
STALE_PHRASES = (
    "deliberate consequence",
    "ordering limitation",
    "does not yet recognize",
    "currently reshaped to Responses",
)


def _norm(path):
    return re.sub(r"\s+", " ", path.read_text())


@pytest.mark.parametrize("path", [MODEL_RECOMMEND_MD, MODEL_SELECTION_MD])
def test_model_docs_reference_the_vendored_endpoint_policy(path):
    assert POLICY_REF in _norm(path), f"{path.name} must point at the vendored endpoint policy"


def test_model_recommend_asks_for_selector_and_in_region_residency():
    text = _norm(MODEL_RECOMMEND_MD)
    for needle in ("mantle_selector", "in_region_required", *NEW_PATHS):
        assert needle in text, f"model-recommend.md must name {needle}"
    frontmatter = text.split("---", 2)[1]
    assert "references/vendored/ai/bedrock-endpoint-policy.md" in frontmatter, \
        "model-recommend.md must load the vendored endpoint policy as knowledge"


@pytest.mark.parametrize("phrase", STALE_PHRASES)
def test_model_recommend_drops_pr1_fallback_disclosures(phrase):
    assert phrase not in _norm(MODEL_RECOMMEND_MD), \
        f"model-recommend.md still carries the stale disclosure {phrase!r}"


def test_model_selection_lists_the_runtime_paths_and_the_selector_rule():
    text = _norm(MODEL_SELECTION_MD)
    for needle in (*NEW_PATHS, "mantle_selector", "runtime_converse", "runtime_invoke",
                   "mantle_messages", "mantle_openai_chat", "mantle_openai_responses"):
        assert f"`{needle}`" in text, f"model-selection.md must list {needle}"
    assert "verified Mantle selector plus Converse-only governance" in text
    assert "API continuity plus runtime-only governance" not in text


@pytest.mark.parametrize("path", [MIGRATION_PLAN_MD, HANDOFF_MD])
def test_handoff_translation_names_every_new_path_and_the_selector(path):
    text = _norm(path)
    for needle in (*NEW_PATHS, "mantle_selector", "runtime_openai_cris", "required_client_api"):
        assert needle in text, f"{path.name} must translate {needle}"
    for api in ("responses", "chat_completions", "messages", "converse"):
        assert f"`{api}`" in text or f'"{api}"' in text, f"{path.name} must name required_client_api {api}"


def test_migration_plan_snippet_translates_runtime_and_mantle_paths():
    text = _norm(MIGRATION_PLAN_MD)
    assert "_RUNTIME_OPENAI" in text
    assert "_PROPRIETARY_GPT" in text
    for model in ("openai.gpt-6", "openai.gpt-5.6-", "openai.gpt-5.5", "openai.gpt-5.4"):
        assert f'"{model}"' in text, f"the proprietary GPT tuple must cover {model}"
    assert 'migration_path == "runtime_messages"' in text
    assert 'path.startswith("mantle_")' in text
    assert "mantle_selector == selector" in text
    assert "mantle_selector=None" in text


def _comparator():
    section = MIGRATION_PLAN_MD.read_text().split("### Step 3.5", 1)[1].split("### Phase D", 1)[0]
    code = re.search(r"```python\n(.*?)\n```", section, re.S).group(1)
    ns = {}
    exec(compile(code, str(MIGRATION_PLAN_MD), "exec"), ns)  # nosec B102 - committed handoff algorithm
    return ns["matches_advisor_model"]


@pytest.mark.parametrize("path,api,model,invocation", [
    ("runtime_openai_responses", "responses", "openai.gpt-5.4", "global.openai.gpt-5.4"),
    ("runtime_openai_chat", "chat_completions", "openai.gpt-5.5", "us.openai.gpt-5.5"),
    ("runtime_converse", "converse", "openai.gpt-5.4", "us.openai.gpt-5.4"),
    ("runtime_converse", "converse", "openai.gpt-6-astra", "global.openai.gpt-6-astra"),
    ("runtime_openai_responses", "responses", "openai.gpt-5.6-terra", "us-gov.openai.gpt-5.6-terra"),
])
def test_comparator_translates_runtime_openai_paths_to_runtime_openai_cris(path, api, model, invocation):
    matches = _comparator()
    advisor = {"model": model, "api_path": path, "invocation_model_id": invocation,
               "mantle_selector": None}
    assert matches(advisor, invocation, "runtime_openai_cris", api)
    other = {"responses", "chat_completions", "converse"} - {api}
    for wrong_api in other:
        assert not matches(advisor, invocation, "runtime_openai_cris", wrong_api)
    assert not matches(advisor, model, "runtime_openai_cris", api)  # bare id is not the CRIS id
    assert not matches(advisor, invocation, path, api)  # advisor path names are not GCP paths
    assert not matches({**advisor, "invocation_model_id": None}, invocation, "runtime_openai_cris", api)


def test_comparator_translates_runtime_messages():
    matches = _comparator()
    advisor = {"model": "anthropic.claude-sonnet-5", "api_path": "runtime_messages",
               "invocation_model_id": "global.anthropic.claude-sonnet-5", "mantle_selector": None}
    assert matches(advisor, "global.anthropic.claude-sonnet-5", "runtime_messages")
    assert matches(advisor, "global.anthropic.claude-sonnet-5", "runtime_messages", "messages")
    assert not matches(advisor, "global.anthropic.claude-sonnet-5", "runtime_messages", "converse")
    assert not matches(advisor, "anthropic.claude-sonnet-5", "runtime_messages", "messages")
    assert not matches(advisor, "global.anthropic.claude-sonnet-5", "converse", "converse")
    assert not matches({**advisor, "invocation_model_id": None},
                       "global.anthropic.claude-sonnet-5", "runtime_messages", "messages")


@pytest.mark.parametrize("path,model", [
    ("mantle_openai_responses", "openai.gpt-5.6-sol"),
    ("mantle_openai_chat", "openai.gpt-6-astra"),
    ("mantle_messages", "anthropic.claude-opus-5-5"),
])
def test_comparator_requires_an_equal_non_null_mantle_selector(path, model):
    matches = _comparator()
    advisor = {"model": model, "api_path": path, "invocation_model_id": model,
               "mantle_selector": "background_inference"}
    assert matches(advisor, model, path, None, "background_inference")
    assert not matches(advisor, model, path)  # plan row without a selector
    assert not matches(advisor, model, path, None, "web_search")
    assert not matches(advisor, model, "runtime_openai_cris", None, "background_inference")
    # an advisor Mantle contract that carries a null selector never validates
    assert not matches({**advisor, "mantle_selector": None}, model, path, None, "background_inference")
    assert not matches({**advisor, "mantle_selector": None}, model, path)


def _injection_template():
    section = MIGRATION_PLAN_MD.read_text().split("migration-plan-injection.json`:", 1)[1]
    return re.search(r"```json\n(.*?)\n```", section, re.S).group(1)


def test_injection_template_carries_selector_and_requirement():
    template = _injection_template()
    units = template.split('"units"', 1)[1].split('"platform"', 1)[0]
    for key in ('"mantle_selector"', '"mantle_requirement"'):
        assert key in units, f"migration-plan-injection.json units[] must carry {key}"
    assert units.index('"invocation_model_id"') < units.index('"mantle_selector"') \
        < units.index('"mantle_requirement"') < units.index('"source"')


def test_injection_round_trip_preserves_accepted_selector():
    matches = _comparator()
    advisor = {"model": "openai.gpt-5.6-sol", "api_path": "mantle_openai_chat",
               "invocation_model_id": "openai.gpt-5.6-sol", "mantle_selector": "projects",
               "mantle_requirement": {"workload_id": "chat-svc", "selector": "projects",
                                      "source": "user"}}
    injection_unit = {k: advisor[k] for k in ("model", "api_path", "invocation_model_id",
                                              "mantle_selector", "mantle_requirement")}
    gcp_row = {"aws_model_id": injection_unit["model"],
               "migration_path": injection_unit["api_path"],
               "required_client_api": "chat_completions",
               "mantle_selector": injection_unit["mantle_selector"],
               "mantle_requirement": injection_unit["mantle_requirement"]}
    assert matches(advisor, gcp_row["aws_model_id"], gcp_row["migration_path"], None,
                   gcp_row["mantle_selector"]) is True
    assert gcp_row["mantle_requirement"] == advisor["mantle_requirement"]
    # a legacy injection unit without the selector yields a GCP row without one
    legacy_unit = {k: advisor[k] for k in ("model", "api_path", "invocation_model_id")}
    assert matches(advisor, legacy_unit["model"], legacy_unit["api_path"], None, None) is False
    assert matches(advisor, gcp_row["aws_model_id"], gcp_row["migration_path"], None,
                   "web_search") is False


def test_poc_constructs_runtime_messages_and_runtime_openai_clients():
    text = _norm(POC_MD)
    for needle in NEW_PATHS:
        assert f"`{needle}`" in text, f"poc.md must branch on {needle}"
    assert "bedrock-runtime.{region}.amazonaws.com/anthropic" in text
    assert "bedrock-runtime.{region}.amazonaws.com/openai/v1" in text


@pytest.mark.parametrize("path", [CONFIRM_MD, DESIGN_MD])
def test_confirm_and_design_carry_mantle_selector(path):
    assert "mantle_selector" in _norm(path), f"{path.name} must carry mantle_selector"


def test_skill_md_files_table_lists_the_vendored_policy():
    text = SKILL_MD.read_text()
    files_section = text.split("## Files", 1)[1]
    assert "`references/vendored/ai/bedrock-endpoint-policy.md`" in files_section


def test_migration_plan_routes_the_ai_track_through_the_advisor_wrapper():
    text = _norm(MIGRATION_PLAN_MD)
    assert '`python3 "$ADVISOR_BASE/scripts/bma-handoff.py"`' in text
    assert "migration-plan-ai-track.md" in text
    assert (SKILL / "scripts" / "bma-handoff.py").is_file()


# --- Step 2 asks a founder in plain words and records the same fields as before ---

def _step2():
    text = MODEL_RECOMMEND_MD.read_text()
    return text[text.index("## Step 2"):text.index("## Step 3")]


def _asking():
    """The part of Step 2 that says what to ask and what to record."""
    section = _step2()
    return section[section.index("### How to ask"):section.index("OpenAI is handled by")]


def _questions():
    """The quoted sentences Step 2 tells the agent to say to the user."""
    return re.findall(r'"([^"]+\?[^"]*)"', _asking())


USER_JARGON = ("Bedrock", "Mantle", "mantle", "Converse", "CRIS", "Guardrails", "runtime", "inference profile",
               "Messages API", "Responses API", "Chat Completions", "previous_response_id", "selector", "payload")


def _from_the_code_rows():
    """(Ask cell, Record cell) of each Step 2 row that the scan answers."""
    rows = [line.strip().strip("|").split(" | ") for line in _asking().splitlines() if line.startswith("| From the code:")]
    return [(cells[0].strip(), cells[1].strip()) for cells in rows]


def test_every_from_the_code_row_has_a_plain_fallback_question():
    rows = _from_the_code_rows()
    assert len(rows) == 4, rows
    asked = _questions()
    for ask, _record in rows:
        quoted = re.findall(r'"([^"]+)"', ask)
        assert len(quoted) == 1, f"expected one quoted fallback question in {ask!r}"
        assert quoted[0].endswith("?") and quoted[0] in asked, quoted[0]
        assert ask.endswith("(Yes / No / Not sure)"), ask
        assert "If unread, ask" in ask, ask
    section = re.sub(r"\s+", " ", _step2())
    assert "only when a source path could not be read, in the row's quoted wording" in section


def test_step2_questions_use_no_aws_or_api_jargon():
    questions = _questions()
    # 13 questions asked of every user plus the four fallbacks for unread source paths.
    assert len(questions) >= 17, questions
    for question in questions:
        for term in USER_JARGON:
            assert term not in question, f"{term!r} in the user-facing question {question!r}"
        assert "`" not in question, f"a field or code name in the user-facing question {question!r}"


@pytest.mark.parametrize("old", [
    "a verified Mantle-only need?",
    "allow Global CRIS, require a geography-scoped profile",
    "require a shared multi-model Converse surface?",
    "must the OpenAI SDK and API surface be preserved?",
    "preserve the first-party Messages API?",
    "require a provider-native Bedrock request body?",
])
def test_step2_no_longer_asks_in_internal_terms(old):
    assert old not in _norm(MODEL_RECOMMEND_MD)


@pytest.mark.parametrize("field", [
    "api_continuity", "preserve_messages_api", "newest_anthropic_betas", "uses_n", "uses_hosted_state", "governance[]",
    "guardrails", "invocation_logging", "cloudwatch", "multi_model_converse", "requires_native_payload", "mantle_selector",
    "min_context_tokens", "expected_output_tokens", "thinking_enabled", "data_residency", "cris_geography",
    "required", "preferred", "not_required", "global_allowed", "geo_required", "in_region_required",
    "background_inference", "web_search", "server_side_tools", "projects", "workspaces", "mantle_only_model_or_api",
])
def test_step2_still_records_every_field_and_value(field):
    assert f"`{field}`" in _asking() or f"`{field}:" in _asking(), field


def test_step2_recorded_names_exist_in_the_input_schema():
    schema = (SKILL / "scripts" / "schemas" / "model-recommendation-input.json").read_text()
    for name in ("api_continuity", "preserve_messages_api", "newest_anthropic_betas", "uses_n", "uses_hosted_state", "governance",
                 "multi_model_converse", "requires_native_payload", "mantle_selector", "min_context_tokens",
                 "expected_output_tokens", "thinking_enabled", "data_residency", "cris_geography"):
        assert f'"{name}"' in schema, name


def test_step2_keeps_runtime_as_the_default_and_never_offers_an_endpoint_choice():
    section = re.sub(r"\s+", " ", _step2())
    assert "The answer never chooses an endpoint" in section
    assert "keeps the workload on `bedrock-runtime` with its source API unless a recorded requirement says otherwise" in section
    assert "do not name an AWS endpoint, API or feature the user has not named first" in section
    assert "Preserving the Responses, Chat Completions or Messages API is not a selector" in section
    assert "only when the user confirms the need" in section


def test_step2_records_thinking_as_false_only_when_it_must_stay_off():
    record = next(record for ask, record in _from_the_code_rows() if "extended thinking" in ask)
    assert record.startswith("`thinking_enabled`: `true` when found or on Yes.")
    assert "`false` only when the code explicitly turns thinking off or the user says it must stay off." in record
    assert "Otherwise leave it absent" in record
    # The rule this replaced recorded `false` for every app that simply does not use thinking.
    assert "every source path was read and it is not used" not in _norm(MODEL_RECOMMEND_MD)
    assert record.count("`false`") == 2 and "`false` when" not in record


def _claude_recommendation(priority, **requirements):
    import model_recommendation as mr

    data = {
        "schema_version": 2, "region": "us-east-1", "primary_unit": "w",
        "workloads": [{
            "workload_id": "w",
            "source": {"provider": "anthropic", "model_ids": ["claude-3-7-sonnet-latest"], "sdk": "anthropic",
                       "api_surface": "messages", "source_paths": ["src/app.py"]},
            "requirements": {"data_residency": "global_allowed", "priority": priority, **requirements},
            "detected_features": [],
        }],
    }
    return mr.recommend(data)["workloads"]["w"]


def test_absent_thinking_keeps_the_default_model_and_false_changes_it():
    # Why Step 2 leaves the field absent for an app that never sets thinking: the engine reads
    # `false` as "thinking must be off" and moves the workload off the adaptive-thinking models.
    absent = _claude_recommendation("balanced")
    assert absent["primary_model"] == "anthropic.claude-sonnet-5-5"
    assert "adaptive_thinking_required" in {finding["code"] for finding in absent["tuning"]}
    assert "adaptive_thinking_required" not in {finding["code"] for finding in absent["blocks"]}
    assert _claude_recommendation("balanced", thinking_enabled=False)["primary_model"] == "anthropic.claude-sonnet-5"

    quality = _claude_recommendation("quality")
    assert quality["primary_model"] == "anthropic.claude-opus-5-5"
    assert "adaptive_thinking_required" in {finding["code"] for finding in quality["tuning"]}
    off = _claude_recommendation("quality", thinking_enabled=False)
    assert "adaptive_thinking_required" in {finding["code"] for finding in off["blocks"]}


def test_step2_does_not_ask_what_the_code_shows():
    section = re.sub(r"\s+", " ", _step2())
    assert "Run the Step 3 scan of the source paths before asking. Do not ask about a fact the code shows." in section
    assert "When the scan finds none of these, do not ask about them." in section
    assert "always ask the location question unless a prior answer settled it" in section
