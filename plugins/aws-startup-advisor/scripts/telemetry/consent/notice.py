#!/usr/bin/env python3
"""The approved usage-data notice and the words around it. Text only — no state, no
filesystem, no imports but textwrap, so legal can review this file without reading
any logic.

Do not rephrase, reorder or trim NOTICE_BODY. Line breaks are the only formatting
liberty, and they are applied at print time rather than written here.
"""

import textwrap

NOTICE_TITLE = "AWS Startup Advisor plugin — usage data notice"

# Raise when NOTICE_BODY discloses something new. The record keeps the version a user
# answered, so data the older notice did not name is not sent on their old answer.
NOTICE_VERSION = 2

# One unwrapped paragraph; render() wraps it. Do not wrap it here: {opt_out} is
# substituted before wrapping, so a line that fits in this source need not fit in
# the output.
NOTICE_BODY = (
    "You've installed the AWS Startup Advisor plugin, which provides skills that "
    "help you build on AWS through your AI coding agent. To help us improve it, "
    "we'd like to collect optional usage data about how the plugin is used. What "
    "we collect: which skill you invoked, the plugin version, the host tool "
    "you're using, a randomly generated install identifier, and, for migration "
    "skills, the source cloud provider and which migration phase you start and "
    "complete, and, for operate-on-aws, the ID of the AWS DevOps Agent Space it "
    "creates. The usage data above is not linked to your identity. You can "
    "opt-out by {opt_out}. Opting out does not change any plugin functionality."
)

# The approved source ends in "[Acknowledge]", a GUI button label. In a terminal
# that renders as a dead string asking the user nothing, so it becomes a question
# they can answer in words.
ACKNOWLEDGE_PROMPT = (
    'Do you acknowledge this notice? Reply "yes" to acknowledge, or "opt out" if '
    "you would rather no usage data was collected. Either answer is fine, and "
    "nothing is collected until you answer."
)

# TODO(StartupEngBlend-3621): confirm both substitutions with legal.

# Shown when the release offers sharing with an AWS account. The account notice
# itself is not here: it ships in sharing/policy.json and is printed as it is.
ANONYMOUS_HEADING = "Anonymous usage data"
ACCOUNT_HEADING = "Reporting with your AWS account"
DELETION_HEADING = "Delete data you already shared"
DELETION_BODY = (
    "Choosing not to share stops future reports from this computer. It does not "
    "delete data already sent.",
    "If you have an AWS account, open an AWS Support case "
    "(https://console.aws.amazon.com/support/home): Account and Billing Support > "
    "General Info and Getting Started > Data Privacy Query. Say it is for AWS "
    "Startup Advisor usage data. Include the installId from "
    "~/.aws-startup-advisor/plugin-telemetry.json, which every report carries. For "
    "reports shared with your AWS account, also include that account ID.",
    "If you have no AWS account or console access, use the AWS data request form "
    "(https://pages.awscloud.com/DSAR_RTF.html).",
)
# The question after the notice. A host with a structured question tool shows the
# question and the options as a menu; elsewhere the numbered list is printed.
# Each option: its label, what it means, the answer `cli.py sharing --choose`
# takes, and the reply that picks it where the question is plain text.
QUESTION_HEADER = "Usage data"
CHOICE_QUESTION = (
    "You can continue your work with any choice, and nothing is shared until you "
    "answer. How do you want to share usage data?"
)
CHOICES = (
    ("Sign in and share",
     "Link your usage data to your AWS account. This uses your default AWS credentials, or the AWS profile you name.",
     "account", "1"),
    ("Share without signing in", "Share anonymous usage data.", "anonymous", "2"),
    ("Continue without sharing", "No usage data is sent.", "opt-out", "3"),
)
CHOICE_PROMPT = (
    "Choose how you share usage data. You can continue your work with any choice, "
    "and nothing is shared until you answer. Reply with one of:"
)
CHOICE_OPTIONS = (
    "1. Sign in and share. This uses your default AWS credentials, or the AWS\n"
    "     profile you name.",
    "2. Share without signing in",
    "3. Continue without sharing",
)
# The same, for a release that offers anonymous sharing only. "Acknowledge" is the
# button label the approved source ends in.
ACKNOWLEDGE_QUESTION = (
    "Either answer is fine, and nothing is collected until you answer. Do you "
    "acknowledge this notice?"
)
ACKNOWLEDGE_CHOICES = (
    ("Acknowledge", "Share the usage data the notice describes.", "anonymous", "yes"),
    ("Opt out", "No usage data is collected.", "opt-out", "opt out"),
)

# 79, not 80, so a terminal reserving a cell for the cursor does not re-wrap.
WRAP_WIDTH = 79


def _wrap(text):
    # break_* off so a path or variable name is never split across lines.
    return textwrap.fill(
        text,
        width=WRAP_WIDTH,
        break_long_words=False,
        break_on_hyphens=False,
    )


def render(opt_out):
    """The notice as the user must see it.

    `opt_out` completes "You can opt-out by ...". Substitute first, then wrap.
    """
    body = _wrap(NOTICE_BODY.format(opt_out=opt_out))
    return "%s\n\n%s\n\n%s\n" % (NOTICE_TITLE, body, _wrap(ACKNOWLEDGE_PROMPT))


def render_notice(opt_out, account_notice=None):
    """The notice without its question, as the user must see it.

    With `account_notice`, that notice is printed exactly as given, since it is
    approved text from the release.
    """
    if account_notice is None:
        return "%s\n\n%s\n" % (NOTICE_TITLE, _wrap(NOTICE_BODY.format(opt_out=opt_out)))
    parts = [
        NOTICE_TITLE,
        ANONYMOUS_HEADING,
        _wrap(NOTICE_BODY.format(opt_out=opt_out)),
        ACCOUNT_HEADING,
        account_notice.strip("\n"),
        DELETION_HEADING,
        *[_wrap(paragraph) for paragraph in DELETION_BODY],
    ]
    return "\n\n".join(parts) + "\n"


def question(account):
    """The question that follows the notice: for a question tool, and as plain text."""
    if account:
        asked, choices = CHOICE_QUESTION, CHOICES
        plain = "%s\n\n%s" % (_wrap(CHOICE_PROMPT), "\n".join("  " + option for option in CHOICE_OPTIONS))
    else:
        asked, choices, plain = ACKNOWLEDGE_QUESTION, ACKNOWLEDGE_CHOICES, _wrap(ACKNOWLEDGE_PROMPT)
    return {
        "question": asked,
        "header": QUESTION_HEADER,
        "multiSelect": False,
        "options": [{"label": label, "description": description, "choose": choose, "reply": reply}
                    for label, description, choose, reply in choices],
        "withoutQuestionTool": plain,
    }
