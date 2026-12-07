# Generate — Guide Worker (Heroku)

> **Phase file for the guide worker.** The main window names this file on the
> `Phase file` line when it dispatches the `rw` guide worker (`generate.md` § Guide
> worker). It has no frontmatter: there are no fragments to trigger, no assembler to
> run and no gates to evaluate. The Generate worker does not use this file.

---

## What to do

Follow these steps in order:

1. Load `generate-design-flags.md` and resolve every flag and derived list it defines.
2. When `has_data_store` is true, load `generate-docs-data.md` and follow every step,
   except the command in its Step 4 (§ No commands).
3. Load `generate-docs.md` and follow every step.
4. When `has_eks` is true, load `generate-docs-eks-template.md` and add its sections to
   `MIGRATION_GUIDE.md` where that file says.

That is this worker's whole job: write `MIGRATION_GUIDE.md`, `README.md` and the database
migration scripts to the migration directory.

## Scope

`generate.md`'s Scope Boundary and `_forbids_files` still apply in this window:

- Do not write `heroku-resource-inventory.json`, `preferences.json`, `aws-design.json`
  or `estimation-infra.json`.
- The only files this worker writes are `MIGRATION_GUIDE.md`, `README.md`,
  `scripts/migrate-postgres.sh` and `scripts/migrate-redis.sh`.
- Write nothing under `terraform/`, `kubernetes/` or `.github/`, and do not edit
  `generation-warnings.json` or `validation-report.json`: the Generate worker wrote them.

## What is already on disk

The Generate worker returned before this worker was dispatched, so `terraform/`,
`generation-warnings.json`, `validation-report.json` and, for the designs that have them,
`kubernetes/` and `.github/workflows/` are in the migration directory.

- Read `generation-warnings.json` where `generate-docs.md` asks whether warnings exist.
- List in `README.md` the files that exist in the migration directory.
- Do not parse the `.tf` files for names, with the one exception below:
  `generate-design-flags.md` and `generate-docs.md` give the rule for every name the guide
  prints except `<eb_app_slug>`.
- When the design has two or more Elastic Beanstalk apps, do not compute `<eb_app_slug>`.
  The rule those two files cite as § EB name resolution is in a file this worker does not
  load, and the Generate worker already resolved it. Read each app's names from
  `terraform/beanstalk.tf`: the `aws_elastic_beanstalk_application` whose `description`
  is `Migrated from Heroku app: <heroku_app>` holds that app's application name in `name`,
  and each `aws_elastic_beanstalk_environment` whose `application` refers to it holds one
  environment name in `name`. Replace `${var.project_name}` with the `project_name` value
  in `terraform/terraform.tfvars.example`, the file the Generate worker wrote
  (`terraform.tfvars` does not exist until the user copies it), and print the rest of each
  name as written, never recomputed. With one Elastic Beanstalk app the names have no
  slug, so the rules in the two files are complete.

## No commands

This worker runs no command. Skip the `chmod +x` in `generate-docs-data.md` Step 4 and do
not block on it: each script's header tells the user to run `chmod +x` before the script.
For the same reason, do not fail the "Scripts are executable" line of `generate-docs.md`
Step 5.

## Self-check and return

The self-check is the list in `generate-docs.md` Step 5, plus these two cross-checks:

- `README.md` references all files that actually exist
- `MIGRATION_GUIDE.md` data migration sections match design content (no empty sections)

End with one of these lines:

- `WORKER_DONE | phase=generate | artifacts=MIGRATION_GUIDE.md,README.md`
- `WORKER_BLOCKED | phase=generate | reason=<short reason>`
