# Generate — Report Worker (Heroku)

> **Phase file for the report worker.** The main window names this file on the
> `Phase file` line when it dispatches the `rw` report worker (`generate.md` § Report
> worker). It has no frontmatter: there are no fragments to trigger, no assembler to
> run and no gates to evaluate. The Generate worker does not use this file.

---

## What to do

Load `generate-report.md` and follow every step.

That is this worker's whole job: write `migration-report.html` to the migration
directory.

## Scope

`generate.md`'s Scope Boundary and `_forbids_files` still apply in this window:

- Do not write `heroku-resource-inventory.json`, `preferences.json`, `aws-design.json`
  or `estimation-infra.json`.
- The only file this worker writes is `migration-report.html`.

## `validation-report.json`

`validation-report.json` is already on disk when this worker runs: the Generate
worker's assembler wrote it. Do not read it, and do not list it among the pack files.
`generate-report.md` § Parameters keeps it on the "Written after this report by the
completion step" line and states no Terraform status.

## No commands

This worker runs no command. The integration check and both report validators run in
the main window after this worker returns.

## Self-check and return

The self-check is the in-fragment list in `generate-report.md` Step 3. End with one of
these lines:

- `WORKER_DONE | phase=generate | artifacts=migration-report.html`
- `WORKER_BLOCKED | phase=generate | reason=<short reason>`
