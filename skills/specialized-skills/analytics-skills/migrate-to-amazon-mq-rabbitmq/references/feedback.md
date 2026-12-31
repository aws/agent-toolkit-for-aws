# Sub-skill: feedback (stage 7)

> Loaded from [SKILL.md](../SKILL.md).

**Goal:** make it easy for the user to tell the team what worked and what blocked them. This
skill has no telemetry, so this debrief is the only signal.

Offer this when the user finishes a stage, stops part-way, hits a blocker, or asks to give
feedback. Keep it to a few questions, and accept "skip".

## 1. Ask

1. Which stages did you run, and where did you stop?
2. What worked well?
3. What blocked you or was wrong? Include any finding you disagreed with.
4. What would you want the skill to do that it did not?
5. Roughly how many brokers and applications is this migration for? (Optional.)

If the user already says what happened, or asks you to write the feedback up, do not ask first. Write `feedback.md` from what they said and the facts of the run, mark each question they did not answer as not answered, and give the section 3 links in the same reply.

## 2. Write `feedback.md`

Write it only after the user answers or says skip (or as section 1's last paragraph allows), in the
output folder: the answers in the user's own words, redacted, never the skill's summary as theirs, plus facts
from the run: which stages completed, the verdicts, blocker and decision counts, and each place the
run departed from this skill's rules (a gate, check or script skipped). **Redact before writing**: keep only
stage names, verdicts, counts, this skill's own rule, check and script names, and the user's
words with every identifier from their systems or organisation replaced by `<redacted>` (any
name, ID, address, range, endpoint, ARN, path, credential or code). Show the user
the file.

## 3. Let the user decide whether to send it

Nothing is sent automatically. If the user wants to share it, point them to the public issue
tracker and let them paste it themselves:

- Feature request: https://github.com/aws/agent-toolkit-for-aws/issues/new?template=feature_request.yml
- Bug report: https://github.com/aws/agent-toolkit-for-aws/issues/new?template=bug_report.yml

Remind them that issues are public, and that the file is redacted but they should read it
before posting.
