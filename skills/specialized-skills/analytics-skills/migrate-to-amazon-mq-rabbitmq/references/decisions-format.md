# Reference: the `decisions.md` entry format

> Loaded from [SKILL.md](../SKILL.md) rule 9, before the first `decisions.md` entry a stage
> writes. `decisions.md` sits in `amq-rabbitmq-migration/<source-name>/` (rule 9).

Append one `decisions.md` entry per answer, after the user answers, and never edit an earlier one. Never write an entry for a question you have only asked (no `Outcome: pending` and no question-only entry), and no entry for anything the user has not answered. Each entry is a heading `## <entry>: <subject>`, then `Q:` with the question as asked, `A (<YYYY-MM-DD> UTC, <who>):` with the reply quoted and secrets as `<redacted>`, and `Outcome:` with what it decided. Use the date of that reply, never the date of an earlier entry.

Entries:

- Each gate (`Gate 3: <application>` once per application, and `Gate 3: <application> smoke test` for a smoke test).
- The backup check (`Backup check: <project>`).
- One `Test plan: <application>` per application from validate. A regenerated `test-plan.md` adds a `Test plan: <application>` entry with only an `Outcome:` line, `not passed: test plan regenerated` (SKILL.md rule 9, Changed facts).
- Each blocker or open item gets its own `Blocker decision: <item>` entry when the user decides it, in assess, plan or at the migrate-clients stop, named as the assessment or `migration-report.md` section 6 names it.
- `Assessed: <source-name>` (assess, ActiveMQ source): the inventory the findings come from, `inventory.json` or `inventory-revision.json`, and the UTC time (`2026-11-07T05:30Z`), in an `Outcome:` line only, written once when assess gives its findings.
- The broker ID and the provision run ID ([provision.md](provision.md) step 5), and each AMQPS endpoint and each `Left out of import: <parameter>` ([provision.md](provision.md) step 6), are entries with only an `Outcome:` line.

A changed answer is a new entry that names the one it replaces. Answers given in assess before the folder exists are written, with their own dates, when it is created.
