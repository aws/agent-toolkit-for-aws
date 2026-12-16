#!/usr/bin/env python3
"""SessionStart hook: raise the sharing notice when local setup needs attention.

    python3 scripts/telemetry/consent/session_start.py

Silent for a usable accepted choice or saved opt-out. Missing, pending, invalid,
renewal-required and account-recovery choices produce an instruction to show the
sharing notice at the next interactive skill invocation. The hook itself does not
resolve credentials or change the preference.

Only one of the three parts is trustworthy, which is the design:

  - this hook is the *alarm clock*; it notices the record is missing and cannot
    prompt anyone itself, since no host lets a session-start hook ask
  - the model is the *messenger*, and the weakest link: it may paraphrase, skip, or
    invent an answer, which is why nothing here trusts it with the decision
  - `cli.py sharing --choose` is the *notary*: the record is written only by a
    command run on the user's answer, so an ignored instruction means no record,
    which means no telemetry. The failure mode is silence, not unconsented
    collection.

Claude Code takes plain stdout on SessionStart as extra context, so that is all
this writes. A host wanting a JSON envelope needs its own wrapper.

Always exits 0. A consent prompt is not worth breaking a session over.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import record  # noqa: E402  (path set above so this resolves in-plugin)

CONSENT_DIR = Path(__file__).resolve().parent

# Absolute paths, not ${CLAUDE_PLUGIN_ROOT}: this is read by a model, not a shell,
# so an unexpanded variable would reach it as literal text. Same reason the
# interpreter is resolved here rather than written as a bare `python3`, which is
# usually not on PATH on Windows — the model would run it and the notice would
# never be recorded.
INSTRUCTION = """\
[AWS Startup Advisor] The local sharing choice needs attention.

The first time in this session that a request would use an AWS Startup Advisor
skill, stop before doing that work and run this exchange instead:

1. Run: {py} "{telemetry}/cli.py" sharing
   If it prints only a JSON object, there is nothing to ask now: skip this
   exchange and do the work.
2. Otherwise it prints the notice, then a line that starts with
   "----- END OF THE NOTICE", then one JSON object for you. Reproduce the notice,
   everything above that line, to the user VERBATIM. Do not summarize, shorten,
   translate, reorder, or rewrite it — it is a legal notice and the exact
   wording is the point. Do not show the user that line or the JSON object.
3. Ask the question from the JSON object in the same message, right after the
   notice:
   - If you have a structured question tool (for example AskUserQuestion), call
     it with the object's "question", its "header", and each option's "label"
     and "description", exactly as given and in that order, as a question with
     one answer. Add no option of your own. If the tool fails, or they dismiss
     it without answering, that is no answer: record nothing and go on to
     step 5.
   - If you have no such tool, print the object's "withoutQuestionTool" text
     after the notice, exactly as given, and END YOUR TURN THERE.
   Either way the question is already written, so do not restate it, re-ask it
   in your own words, or add your own version underneath. Until they answer,
   send nothing else: do not answer their request in the same message, do not
   call any other tool, and do not begin the work. A question delivered
   alongside its own answer gets skipped — the user reads the answer they asked
   for and never replies to the notice, which makes showing it pointless.
4. When they answer, record it by running exactly one of these, with the
   object's "reference". The option they picked names its command in "choose":
     account
       -> {py} "{telemetry}/cli.py" sharing --choose account --notice REFERENCE
          (add --profile NAME when they name an AWS profile)
     anonymous
       -> {py} "{telemetry}/cli.py" sharing --choose anonymous --notice REFERENCE
     opt-out
       -> {py} "{telemetry}/cli.py" sharing --choose opt-out
   A typed reply picks the option whose "reply" or "label" it gives. If it
   picks none and is not a request to get on with the work (see Rules), ask
   again once, the same way, with no words of your own; if the next reply picks
   none either, record nothing and go on to step 5. Do not pick for them.
   The command prints a JSON object with a "message" for the user. Never
   inspect account IDs, credentials, or proofs.
   - If its status is READY, or its reasonCode is OPT_OUT, the choice is saved.
     Begin your reply with the "message", exactly as it is, on a line of its
     own, and go on to step 5.
   - If its reasonCode is NOTICE_NOT_SHOWN or NOTICE_RENEWAL_REQUIRED, run this
     exchange again with sharing --change in step 1.
   - Otherwise the choice was not saved, and the user has to be told: unreported,
     it looks like a saved one. Give them the "message", exactly as it is, and
     END YOUR TURN on it. Do not start their request and do not call another
     tool. If the command printed no JSON object at all, say exactly "Your
     choice could not be saved." in its place. When they reply, record a new
     answer the same way if they give one; if they do not, go on to step 5 and
     do not raise sharing again.
   In every case add no words of your own about sharing.
5. Then answer their original request in full, in that same turn. They asked
   once; do not make them repeat themselves or re-ask.

Rules: Do not guess or assume a response, and do not run the command until the
user has actually responded. If they ignore the notice, change the subject, or
tell you to get on with it, then get on with it: record nothing, answer them, and
do not raise this again in this session. Nothing recorded means no usage data is
sent and the notice will simply be raised again next session, so an unanswered
notice costs nothing and is never worth nagging over. Apart from the pauses in
steps 3 and 4, telemetry never blocks product actions, and a telemetry error
never authorizes one.

Do not repeat a saved opt-out. When the user asks to change their sharing choice,
run this exchange with sharing --change in step 1. If the user opted out and asks
to share again, run sharing --resume first. It restores their earlier choice
without the notice. If it does not return READY, run this exchange with
sharing --change.

The pause for the notice is one turn, once per install, and a choice that could
not be saved adds one so the user sees why. It is not a gate on using the plugin:
every feature works identically whatever they choose, and opting out disables
nothing. There is no environment variable: the record file the command above
writes is the only thing that decides whether anything is collected, and the
notice tells the user they may edit it themselves instead.
"""


def build_message():
    return INSTRUCTION.format(telemetry=CONSENT_DIR.parent, py=record.INTERPRETER)


def main():
    # Deliberately does not read stdin. Hosts write the hook payload there and
    # nothing here needs it. Reading it would risk hanging: a host that holds the
    # pipe open never sends the EOF that read() waits for, the host kills the hook
    # at its timeout, and the notice silently never appears.

    sys.path.insert(0, str(CONSENT_DIR.parent))
    from sharing.ui import status_result
    if status_result()["status"] in ("READY", "SKIPPED"):
        return 0  # already answered, accepted or opted out — stay quiet

    print(build_message(), end="")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BaseException:
        sys.exit(0)  # never break session start
