# Generate — Guide Worker (Heroku)

> **Phase file for the guide worker.** The main window names this file on the
> `Phase file` line when it dispatches the `rw` guide worker (`generate.md` § Guide
> worker). It has no frontmatter: there are no fragments to trigger, no assembler to
> run and no gates to evaluate. The Generate worker does not use this file.

---

## What to do

Follow these steps in order:

1. Load `generate-design-flags.md` and resolve every flag and derived list it defines.
2. When `has_data_store` is true, load `generate-docs-data.md` and follow every step
   (its Step 4 is a rule for the commands the guide prints, not a command to run).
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
- Where `generate-docs.md` or a template takes `project_name` or `environment` from
  `terraform.tfvars` or `var.*`, read the value from `terraform/terraform.tfvars.example`,
  the file the Generate worker wrote (`terraform.tfvars` does not exist until the user
  copies it).
- Do not parse the `.tf` files for names, with the two exceptions below:
  `generate-design-flags.md` and `generate-docs.md` give the rule for every name the guide
  prints except `<eb_app_slug>` and the promote pair.
- When the design has two or more Elastic Beanstalk apps, do not compute `<eb_app_slug>`.
  The rule those two files cite as § EB name resolution is in a file this worker does not
  load, and the Generate worker already resolved it. Read each app's names from
  `terraform/beanstalk.tf`: the `aws_elastic_beanstalk_application` whose `description`
  is `Migrated from Heroku app: <heroku_app>` holds that app's application name in `name`,
  and each `aws_elastic_beanstalk_environment` whose `application` refers to it holds one
  environment name in `name`. Replace `${var.project_name}` with that `project_name` value
  and print the rest of each name as written, never recomputed. With one Elastic Beanstalk
  app the names have no slug.
- Do not resolve `promote_pair` from the pipeline alone. `generate-docs.md` cites
  § `promote.yml` for the rest of the rule; that section is in a file this worker does not
  load, and the Generate worker already applied it. `promote_pair` is true only when
  `.github/workflows/promote.yml` exists, the app's generated application name is that
  file's `PRODUCTION_APP` and the file has a `STAGING_APP` entry. Then read the staging
  application name from `STAGING_APP` and one staging environment name from
  `STAGING_ENVIRONMENT`. In every other case `promote_pair` is false.

## No commands

This worker runs no command, so the scripts it writes do not have the executable bit, and
no later step of Generate sets it. In `MIGRATION_GUIDE.md` and `README.md`, start each script
as `bash scripts/<name>.sh` (with `--verify` where a template has it), never as
`./scripts/<name>.sh`: `generate-docs-data.md` Step 4 and `generate-docs.md` Step 5.

Do the `--verify` check of `generate-docs.md` Step 5 by reading
`scripts/migrate-postgres.sh`, not by running it: confirm that its `--verify` mode has no
`pg_dump` or `pg_restore` call. Do not block on the stub run that line names.

## Self-check and return

The self-check is the list in `generate-docs.md` Step 5, plus these two cross-checks:

- `README.md` references all files that actually exist
- `MIGRATION_GUIDE.md` data migration sections match design content (no empty sections)

End with one of these lines:

- `WORKER_DONE | phase=generate | artifacts=MIGRATION_GUIDE.md,README.md`
- `WORKER_BLOCKED | phase=generate | reason=<short reason>`

A script this worker cannot write is a `WORKER_BLOCKED` reason: this worker does not edit
`generation-warnings.json`, so the failure has no other channel.
