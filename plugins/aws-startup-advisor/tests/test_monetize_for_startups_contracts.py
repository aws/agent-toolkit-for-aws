"""Contract: monetize-for-startups routes founders to the bundled AWS App Monetization skill.

The skill is prose an agent follows, so nothing else fails when a load-bearing line is
deleted or reworded into something else. These checks pin those lines: the description
budget hosts actually display, the single approved service description, the reply
wording, the hand-off order, the bundled copy it hands off to, and the one-line hand-offs
and offers exception in the sibling skills, and the mid-task cue in Claude Code's SessionStart text. They anchor on stable substrings so benign rewording elsewhere
does not trip them.
"""
from __future__ import annotations

import re
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"
SKILL_MD = SKILLS / "monetize-for-startups" / "SKILL.md"
MARKETPLACE_MD = SKILLS / "monetize-for-startups" / "references" / "marketplace.md"
ARCHITECT_MD = SKILLS / "architect-for-startups" / "SKILL.md"
API_GATEWAY_MD = SKILLS / "architect-for-startups" / "references" / "api-gateway.md"
START_BUILDING_MD = SKILLS / "start-building-for-startups" / "SKILL.md"
OFFER_CONTEXT = PLUGIN_ROOT / "com.anthropic.claude-code" / "hooks" / "offer-context.txt"
README_MD = PLUGIN_ROOT / "README.md"
SKILLS_DOC = PLUGIN_ROOT / "docs" / "skills.md"

# Cursor shows about the first 460 characters of a skill description (PR #400).
DESCRIPTION_BUDGET = 460
SERVICE_DESCRIPTION = (
    "AWS App Monetization is an AWS service that adds pricing plans, checkout, usage metering "
    "and invoicing to your app."
)
AWS_CORE_POINTER = 'Skill("aws-core:aws-app-monetization")'


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _flat(text: str) -> str:
    """Collapse whitespace so a phrase still matches when the markdown wraps it."""
    return " ".join(text.split())


def _frontmatter(text: str) -> dict[str, str]:
    assert text.startswith("---\n"), "SKILL.md must open with YAML frontmatter"
    end = text.index("\n---\n", 4)
    fields: dict[str, str] = {}
    key = None
    for line in text[4:end].splitlines():
        if line and not line.startswith(" ") and ":" in line:
            key, _, value = line.partition(":")
            key, value = key.strip(), value.strip()
            fields[key] = "" if value in (">", "|", ">-", "|-") else value.strip("\"'")
        elif key and line.startswith("  "):
            fields[key] = (fields[key] + " " + line.strip()).strip()
    return fields


def _section(text: str, start: str, end: str) -> str:
    begin = text.index(start)
    return text[begin : text.index(end, begin + len(start))]


def test_frontmatter_has_only_name_and_description() -> None:
    fields = _frontmatter(_read(SKILL_MD))
    assert set(fields) == {"name", "description"}, f"unexpected frontmatter keys: {sorted(fields)}"
    assert fields["name"] == "monetize-for-startups"


def test_description_fits_the_visible_budget() -> None:
    description = _frontmatter(_read(SKILL_MD))["description"]
    assert len(description) <= DESCRIPTION_BUDGET, f"description is {len(description)} chars"
    assert "aws-app-monetization" in description
    assert "Triggers on:" in description and "Not for:" in description
    assert "Load it mid-task too, to suggest once" in description


def test_service_description_appears_exactly_once() -> None:
    assert _flat(_read(SKILL_MD)).count(SERVICE_DESCRIPTION) == 1


def test_every_suggestion_asks_about_now() -> None:
    suggest = _flat(_section(_read(SKILL_MD), "### Suggest once", "### Read the reply"))
    questions = re.findall(r"Want me to [^?\"]*\?", suggest)
    assert len(questions) >= 3, "the suggestion examples are missing"
    for question in questions:
        assert question.endswith("now?"), f"suggestion does not ask about now: {question!r}"


def test_decline_reply_is_unambiguous() -> None:
    text = _flat(_read(SKILL_MD))
    assert "Okay, I'll leave billing for now." in text
    assert "Never reply \"Sounds good\" to a no" in text


def test_never_asks_for_stage_and_never_uses_memory() -> None:
    """Anthropic's Software Directory Policy 1G: software must not query or extract data from Claude's memory."""
    text = _flat(_read(SKILL_MD))
    assert "Never ask for stage by itself." in text
    assert "Don't look up or use anything from memory, past conversations or conversation summaries" in text
    assert "Project memory files such as `CLAUDE.md` or `AGENTS.md` count as memory here." in text
    assert "Never write to memory." in text
    for gone in ("From what I remember", "Confirm what you remember", "remembered facts"):
        assert gone not in text, f"memory use is back: {gone!r}"


def test_direct_ask_explains_and_asks_before_bringing_in_the_full_skill() -> None:
    """The founder chooses App Monetization by name before its skill loads (policy 2D, 4C)."""
    direct = _flat(_section(_read(SKILL_MD), "### Direct ask", "### Suggest once"))
    assert "Load nothing until the founder says yes." in direct
    assert re.search(r"Want me to [^?\"]*now\?", direct), "the direct ask must end with a yes or no question about now"
    assert "already on App Monetization" in direct and "names AWS App Monetization" in direct
    assert "(you mentioned" in direct and "(from the repo)" in direct


def test_consent_says_where_to_see_pricing() -> None:
    """Pricing isn't final, so every ask points to the public page instead of quoting a price."""
    text = _read(SKILL_MD)
    url = "https://aws.amazon.com/app-monetization"
    direct = _flat(_section(text, "### Direct ask", "### Suggest once"))
    suggest = _flat(_section(text, "### Suggest once", "## 5. Load the full skill"))
    assert f"where to see its pricing: {url}" in direct
    assert direct.count(f"Its pricing is at {url}.") == 2, "both direct-ask examples name the pricing page"
    assert f"Before asking, say where to see pricing ({url})" in suggest
    assert "Never quote a price yourself." in suggest
    assert suggest.count(f"Its pricing is at {url}.") == 6, "the description and all five examples name it"
    assert "it works wherever your app is hosted" not in _flat(text), "unconfirmed: their docs say apps built on AWS"


def test_sign_in_comes_first_when_the_app_cannot_tell_users_apart() -> None:
    """The full skill won't recommend pricing without a per-user identity, so a yes must cover sign-in too."""
    text = _flat(_read(SKILL_MD))
    assert "**Sign-in comes first.**" in text
    assert "a per-customer API key, or a tenant or account ID all count; don't judge how it's built" in text
    assert "Never name a skill to the founder." in text
    assert "Don't block the hand-off" not in text, "a yes in an app with no sign-in runs into the full skill's identity gate"
    direct = _flat(_section(_read(SKILL_MD), "### Direct ask", "### Suggest once"))
    assert "Want me to help add sign-in now, then get a pricing recommendation from AWS App Monetization?" in direct
    assert "when sign-in comes first, help add it, then load the full skill" in direct
    assert "for a question about pricing, offer a pricing recommendation" in direct
    assert "Leave out everything else, such as the app's framework, files or routes." in direct
    assert '"Want me to add sign-in and set it up now?"' in text
    assert "When sign-in comes first, help add it, then load the full skill." in text
    assert "If the founder named it and sign-in comes first (section 2), say so in one line, help add sign-in, then load the full skill." in direct


def test_billing_check_runs_before_code_suggestions() -> None:
    text = _flat(_read(SKILL_MD))
    for provider in (
        "Stripe",
        "Paddle",
        "Chargebee",
        "Lemon Squeezy",
        "RevenueCat",
        "Recurly",
        "Braintree",
        "@aws-sdk/client-appmonetization",
    ):
        assert provider in text, f"billing check no longer looks for {provider}"
    assert "I don't see anything in this repo that charges for Pro" in text
    # A suggestion must say what it checked, so name that variant of the wording too.
    check = _flat(_section(_read(SKILL_MD), "### Check for billing before claiming there is none", "### Signals, not stage"))
    assert 'never state it flatly, as in "nothing charges for Pro" or "nothing in this repo charges for Pro"' in check


def test_billing_check_recognizes_app_monetization_without_the_sdk() -> None:
    """Apps in other languages call App Monetization over HTTP, and AWS Blocks apps declare it, with no SDK dependency."""
    check = _flat(_section(_read(SKILL_MD), "### Check for billing before claiming there is none", "### Signals, not stage"))
    for signal in ("MONETIZATION_APP_ID", "`.env.monetization`", "`lib/monetize.ts`", "`checkEntitlement(`", "`new Monetization(scope, ...)`"):
        assert signal in check, f"billing check no longer recognizes App Monetization by {signal}"
    assert "don't read out its values" in check


def test_load_order_is_installed_copy_then_catalog_then_download_then_install() -> None:
    """An installed copy comes before the catalog, so a founder with aws-core loads nothing at run time (Software Directory Policy 2F)."""
    order = _flat(_section(_read(SKILL_MD), "## 5. Load the full skill", "## Full skill to hand off to"))
    steps = [
        "1. **Already loaded",
        "2. **An installed copy",
        "3. **AWS MCP Server catalog",
        "4. **Not installed",
        "5. **Download not possible",
    ]
    positions = [order.index(step) for step in steps]
    assert positions == sorted(positions), "hand-off steps are out of order"
    for needle in (
        "aws___search_documentation",
        'aws___retrieve_skill(skill_name="aws-app-monetization")',
        "the way it says to when it's loaded over MCP",
        "npx skills add aws/agent-toolkit-for-aws/skills --skill aws-app-monetization",
        "Never fetch the skill through web search or a web-fetch tool",
        "Never run the monetization flow from your own knowledge",
    ):
        assert needle in order, f"hand-off order lost: {needle}"
    assert "byte-exact" not in order, "their skill owns how its files arrive over MCP (fetch with `file`, run as returned)"
    download = order[order.index("4. **Not installed"):order.index("5. **Download not possible")]
    assert "ask them to restart the agent and ask again" in download, "a downloaded skill loads in a new session, not this turn"
    assert "read the skill from where it was installed" not in download


def test_suggest_once_is_the_whole_job_when_another_skill_loads_it() -> None:
    text = _flat(_read(SKILL_MD))
    assert "first apply section 2" in text
    assert "billing check and its not-signal rules" in text
    assert "this is the whole job: suggest, then wait" in text


def test_direct_ask_reads_the_signals_before_handing_off() -> None:
    assert "Apply [Signals, not stage](#signals-not-stage) first" in _flat(_read(SKILL_MD))


def test_hands_off_by_name_and_ships_no_copy() -> None:
    """The App Monetization team owns the only copy, in aws-core and the AWS MCP Server catalog.

    A second copy here would sit beside aws-core's in the agent's skill list (Software Directory Policy 2C).
    """
    assert not (SKILLS / "aws-app-monetization").exists(), "AWS Startup Advisor must not ship a copy of aws-app-monetization"
    text = _read(SKILL_MD)
    assert AWS_CORE_POINTER in text
    assert 'Skill("aws-startup-advisor:aws-app-monetization")' not in text
    assert "plugins/aws-core" not in text and "../aws-core" not in text
    assert "AWS Startup Advisor doesn't ship a copy" in _flat(text)


def test_marketplace_reference_keeps_its_rules_and_sources() -> None:
    assert "**`references/marketplace.md`**" in _read(SKILL_MD)
    text = _flat(_read(MARKETPLACE_MD))
    assert "Never suggest AWS Marketplace on early-stage signals." in text
    assert "Never frame Marketplace as a next step after App Monetization" in text
    for url in (
        "https://docs.aws.amazon.com/marketplace/latest/userguide/seller-eligibility.html",
        "https://aws.amazon.com/partners/aws-marketplace/",
        "https://aws.amazon.com/blogs/awsmarketplace/successfully-testing-your-saas-listing-in-aws-marketplace/",
        "https://docs.aws.amazon.com/marketplace/latest/userguide/saas-guidelines.html",
        "https://aws.amazon.com/blogs/awsmarketplace/5-phases-to-listing-saas-product-in-aws-marketplace/",
    ):
        assert url in text, f"marketplace reference lost its source {url}"


def test_architect_hands_off_right_after_cost() -> None:
    text = _read(ARCHITECT_MD)
    assert text.index("### Cost") < text.index("### Charging Your Users") < text.index("### Architecture & Planning")
    section = _flat(_section(text, "### Charging Your Users", "### Architecture & Planning"))
    assert "`monetize-for-startups`" in section
    # Only when charging comes up during an architecture recommendation; a direct ask takes the skill's own flow.
    assert "While you give an architecture recommendation, if the founder also mentions charging their app's users" in section
    assert "follow its mid-task signal rules" in section and "sets nothing up until" in section


def test_api_gateway_usage_plans_point_to_monetize() -> None:
    text = _flat(_read(API_GATEWAY_MD))
    assert text.count("`monetize-for-startups`") == 2
    assert "they don't charge anyone" in text
    assert "follow its mid-task signal rules" in text


def test_start_building_lists_monetize_as_a_companion() -> None:
    section = _section(_read(START_BUILDING_MD), "### **Companion Skills", "### Handling Greetings")
    assert "- **`monetize-for-startups`**" in section
    assert "follow its mid-task signal rules" in _flat(section) and "sets nothing up until" in _flat(section)


def test_siblings_skip_payments_offers_beside_a_suggestion() -> None:
    assert "A partner offer line, if any, comes after it." in _flat(_read(SKILL_MD))
    assert "skip the offer, not the suggestion" in _flat(_read(SKILL_MD))
    for path in (ARCHITECT_MD, START_BUILDING_MD):
        offers = _flat(_section(_read(path), "## Contextual offers (final step)", "Caps and control:"))
        assert "skip billing and payments partner offers" in offers, f"{path.parent.name}: no offers exception before the caps"


def test_readme_lists_the_new_skill_and_how_to_get_app_monetization() -> None:
    # The README is the front door (install, dependency table, one line per skill); the full
    # catalog table and the per-skill sections live in docs/skills.md.
    readme = _read(README_MD)
    assert "Install all 20 skills together" in readme
    assert "[`monetize-for-startups`](skills/monetize-for-startups/SKILL.md)" in readme
    assert "npx skills add aws/agent-toolkit-for-aws/skills --skill aws-app-monetization" in readme
    assert "/plugin marketplace update agent-toolkit-for-aws" in readme
    skills_doc = _read(SKILLS_DOC)
    assert "| 19 | `monetize-for-startups` |" in skills_doc
    assert "| `aws-app-monetization` |" not in skills_doc, "aws-app-monetization belongs to aws-core, not this plugin"
    assert "## Charging Your Users" in skills_doc


def test_readme_hand_off_order_matches_the_skill() -> None:
    """The README kept the catalog-first order after section 5 moved to an installed copy first (policy 2B)."""
    section = _flat(_section(_read(SKILLS_DOC), "## Charging Your Users", "## AI Agent Runtimes"))
    assert "uses aws-core's copy or another installed copy first, otherwise the AWS MCP Server catalog" in section
    assert "asks the founder to restart" in section
    assert "catalog when that's connected" not in section, "the README describes the old catalog-first order"


def test_claude_code_session_start_sends_mid_task_signals_here() -> None:
    text = _flat(_read(OFFER_CONTEXT))
    assert "load monetize-for-startups once the main task is done" in text
    assert "follow its mid-task signal rules" in text
    assert "skip billing and payments partner offers such as Stripe or Mercury" in text


def test_a_feature_behind_a_paid_plan_is_a_direct_ask_that_writes_no_code_first() -> None:
    """A request to gate a feature behind a paid plan must ask before it builds the gate."""
    text = _read(SKILL_MD)
    direct = _flat(_section(text, "- **Direct ask:**", "- **Mid-task signal:**"))
    assert '"put a feature behind a paid plan"' in direct
    ask = _flat(_section(text, "### Direct ask", "### Suggest once"))
    assert "Write no code before the founder answers" in ask
    assert "the full skill writes them with the billing" in ask
    assert "offer to do just that part, and say that nothing charges for it yet" in ask
    offer = _flat(_read(OFFER_CONTEXT))
    assert "that's a direct ask, not a main task" in offer
    assert "load monetize-for-startups before any other work and follow its direct-ask rules" in offer


def test_code_signals_count_only_during_pricing_work() -> None:
    """A founder fixing an unrelated bug in a file with an isPro field gets no pitch (Software Directory Policy 4C)."""
    signals = _flat(_section(_read(SKILL_MD), "- **Mid-task signal:**", "For an app already on App Monetization"))
    assert "when the current task works on pricing, plans, billing, checkout or an upgrade flow" in signals
    assert "Code alone never counts during unrelated work" in signals
    offer = _flat(_read(OFFER_CONTEXT))
    assert "a task that works on pricing, plans, billing, checkout or an upgrade flow" in offer
    assert "code you're already reading shows" not in offer
    # not-11 on 2026-11-02: "billing" alone pulled in AWS Marketplace metering, which bills for a listed product.
    assert "This is never about AWS's own charges or AWS Marketplace metering for a listed product" in offer


def test_billing_work_with_another_provider_gets_one_alongside_suggestion() -> None:
    """Founders on Stripe or similar hear about App Monetization once, and only while they work on billing or pricing."""
    text = _read(SKILL_MD)
    signals = _flat(_section(text, "- **Mid-task signal:**", "For an app already on App Monetization"))
    assert "changes billing or pricing in an app that already uses another provider" in signals
    check = _flat(_section(text, "### Check for billing before claiming there is none", "### Signals, not stage"))
    assert "suggest only when the current task changes billing or pricing" in check
    assert "an option to use alongside what they have" in check
    assert "On any other task, make no suggestion." in check
    suggest = _flat(_section(text, "### Suggest once", "### Read the reply"))
    assert "alongside Stripe" in suggest
    assert "changes billing or pricing in an app that already uses another provider" in _flat(_read(OFFER_CONTEXT))


def test_heavy_users_driving_cost_is_a_mid_task_signal_but_cost_alone_is_not() -> None:
    signals = _flat(_section(_read(SKILL_MD), "- **Mid-task signal:**", "For an app already on App Monetization"))
    assert "heavy users drive most of their model or AWS cost" in signals
    assert "a mention of AWS costs on its own" in signals
    assert "heavy users driving most of the model or AWS cost" in _flat(_read(OFFER_CONTEXT))
