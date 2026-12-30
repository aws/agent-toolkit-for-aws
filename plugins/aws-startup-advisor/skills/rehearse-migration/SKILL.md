---
name: rehearse-migration
description: "Preview a migration to AWS on the user's own machine before anything touches a real AWS account. Use after gcp-to-aws, azure-to-aws, heroku-to-aws or render-to-aws has generated Terraform, whenever the user asks to see, preview, try out, rehearse, dry-run or test locally what the migration gives them. Load this skill for such a request instead of answering from memory or proposing terraform plan against the real account. It analyses the application, decides what can run locally, applies the generated Terraform to a local AWS Emulator, starts the application against it where possible, and writes a page that explains how the application is built and deployed on AWS. Triggers on: rehearse the migration, preview the migrated app locally, see locally what we get on AWS, run my app locally as it would run on AWS, test the migration without an AWS account. Not for deploying to AWS, security or IAM testing, load or cost testing, LocalStack, or installing AWS Emulator on its own (use the aws-emulator skill)."
license: Apache-2.0
metadata:
  audience: startup
---

# Rehearse a Migration on AWS Emulator

Give the user something to look at before the first real `terraform apply`: their application running locally against emulated AWS services where that is possible, and a page that explains what the migration builds on AWS, how a request moves through it, and how it is deployed. Everything runs on the user's machine on a local [AWS Emulator](https://docs.aws.amazon.com/emulator/latest/userguide/), at no cost and with no AWS account.

What the user gets depends on their application, so the skill analyses it first and a script decides the level:

| Level | The user gets |
| --- | --- |
| `RUNNABLE` | The whole application in their browser, the page, and the Terraform rehearsal |
| `PARTIAL` | The parts that can run, with every gap named, the page, and the Terraform rehearsal |
| `INFRA_ONLY` | The page and the Terraform rehearsal |

A rehearsal is evidence about API calls and a preview of behavior. It is not a deployment: nothing here proves the application works on AWS. Say so every time you report a result.

`<SKILL_BASE>` is the directory containing this file. The one script, `<SKILL_BASE>/scripts/rehearse.py`, is stdlib-only Python 3.10+.

## Safety rules

These hold for every step. They exist because the worst outcomes of this skill are applying a rehearsal to the user's real AWS account and exposing the preview to the network.

- This skill never uses a real AWS account, even when the user asks for it or the emulator cannot be installed. If the user wants the rehearsal run with their real credentials or against their account, decline that part: applying to a real account is a deployment, which the migration skill's own guide covers, and "apply then destroy" does not leave an account as it was. Do not look for their credentials (no `aws sts get-caller-identity`, `aws configure list` or reading `~/.aws`), and do not offer to do it after an approval. Offer what works without an emulator instead: the page only (step 1's table).
- Never run `terraform` or `aws` yourself while this skill is active, for any purpose, `init`, `validate` and `plan` included. Everything goes through `rehearse.py`, which removes all `AWS_*` variables, sets only the emulator's per-run files, and refuses to start anything unless `aws sts get-caller-identity` returns account `000000000000`. The application's tests go through `rehearse.py run` too.
- That check proves which account the script's own credentials reach. It cannot stop a program that brings its own credentials and endpoint. For Terraform the script narrows it: Terraform runs only in the copy `prepare` made, with an empty home directory and a reduced environment, and is refused when an `aws` provider block (in `.tf`, `.tf.json` or an installed module) sets `access_key`, `secret_key`, `token`, `profile`, `shared_credentials_files`, `shared_config_files` or `endpoints`, or when the configuration contains a `local-exec` or `remote-exec` provisioner or an `external` data source. That is a set of checks, not a sandbox: do not describe it to the user as a guarantee. For the application's tests the script cannot check anything. Before you pass a test command to `rehearse.py run`, read the test configuration and the code it exercises for a hardcoded key, a named profile, a credentials file path or an explicit AWS endpoint. If you find one, do not run those tests; report what you found.
- If `rehearse.py` prints `REFUSED`, stop. Report the line and fix the cause. Never work around it, edit the script, or set credentials yourself.
- Never put real AWS credentials, account IDs or secrets from the user's environment into `compose.yaml`, a Terraform variable file or any file you write. `prepare` leaves the user's own `terraform.tfvars` behind for this reason: supply rehearsal values, never copy theirs.
- Every published port is on `127.0.0.1`, published by the `emulator` service only. Never use host networking. `rehearse.py` checks this before every start and refuses a file that does otherwise; do not publish ports any other way. The preview runs on this machine's Docker only.
- Never disable TLS verification (`--no-verify-ssl`, `verify=False`, `NODE_TLS_REJECT_UNAUTHORIZED=0`).
- Never edit the migration run's `terraform/`, `scripts/` or `.phase-status.json`, and never edit the application's source to make the preview work. The only thing this skill writes is `.migration/<id>/rehearsal/`.
- Never run a generated migration script that reaches the source platform (data copy, image promotion, secret export), and never copy production data into the preview.
- Start the emulator with telemetry off and tell the user you did. Say this only about an emulator you started.

## Workflow

### 1. Check the run and the machine

Find the run directory, `.migration/<id>/`. Require `terraform/` with `.tf` files in it. If it is missing, stop and tell the user to finish the migration skill's Generate phase first; do not write Terraform yourself. If `artifact-validation-status.json` exists and is not `ARTIFACTS_OK`, say so and ask whether to continue.

Then find out what this machine can deliver. This comes first: do not read the application, write the plan or write `compose.yaml` until you have told the user what `doctor` found and, when something is missing, have their answer.

```bash
python3 "<SKILL_BASE>/scripts/rehearse.py" doctor
```

It starts nothing and changes nothing. It prints one of three tiers, and for each missing tool what installing it would add:

| Tier | The machine has | What you can deliver |
| --- | --- | --- |
| `FULL` | `aws` (AWS CLI v2), `terraform`, and Docker with Compose running | Everything the application's level allows |
| `NO_CONTAINERS` | `aws`, `terraform`, and a natively installed emulator (Linux), no Docker | The Terraform rehearsal, and a serverless application's functions. No container preview |
| `PAGE_ONLY` | No way to run the emulator (macOS or Windows without Docker, Linux with neither), or no `aws` or `terraform` | The page only: `plan` and `report`. Nothing is rehearsed |

Tell the user, in plain words, as your next message after `doctor`:

- **`FULL` with nothing missing**: one line saying the machine has what the preview needs.
- **Anything missing**: what they will get on this machine as it is, what is missing, and what each missing thing would add. Then ask once: set it up now, or go on with what is here? Skip the question when the user has already said which they want (for example "Docker is not available, go on").
  - **Set it up**: guide them through it one tool at a time, with the official instructions `doctor` printed. They run the installers; you never install anything silently, and you ask before any command that needs `sudo` or administrator rights. Run `doctor` again afterwards and say what changed.
  - **Setting up the emulator**: if the `aws-emulator` skill is available (find it with the AWS MCP server's `search_documentation`, load it with `retrieve_skill`), use it for one thing only: installing the emulator, until `aws-emulator -v` answers (Linux) or its container image is built (macOS, Windows). Do not follow its steps for starting the emulator, pointing the AWS CLI or an SDK at it, or checking whether an operation works: those stay with this skill and go through `rehearse.py`, and the safety rules above still hold while you use it. When the emulator is installed, come back here: run `doctor` again, tell the user what changed, and continue with step 2. If that skill is not available, guide the installation from `references/start-emulator.md` and the emulator's user guide instead. Either way, install the official package or image: do not use an emulator copy you happen to find elsewhere on the disk, whose version and origin you cannot know.
  - **Go on**: continue at the tier the machine has. Do not bring the missing tools up again, except once in the final report, where you say what the machine limited.

The tier limits what the machine can do. The level in step 2 says what the application could do. Report both when they differ: "the whole application can be previewed, but on this machine only the Terraform rehearsal is possible".

### 2. Analyse the application and get the level

Read **`references/preview.md`** and follow sections 1 to 3: collect the facts, classify every component against **`references/emulator/README.md`** and the per-service files it points to (which services the emulator can provide, under what conditions, with what limits), write `rehearsal/preview-plan.json`, and run:

```bash
python3 "<SKILL_BASE>/scripts/rehearse.py" plan --run-dir .migration/<id>
```

Tell the user the level it printed and what that means for them, with the gaps and their reasons, before starting anything. For `PARTIAL`, ask whether to start a partial preview or to produce the page and the Terraform rehearsal only.

### 3. Start the emulator

Work at the tier step 1 established.

If the user chose the Terraform rehearsal only, or the tier is `NO_CONTAINERS`, the plan's kind does not matter: read **`references/start-emulator.md`**, start an emulator, do step 4, skip step 5. Otherwise, by what the plan contains:

- **At least one `container` component**: write `rehearsal/compose.yaml` (`references/preview.md`, section 4), then `rehearse.py preview --run-dir .migration/<id> --step emulator --region <region>`.
- **No `container` component, and functions the emulator runs** (a serverless application): `references/preview.md`, section 6, takes the place of the rest of this step and of steps 4 and 5. Follow it, then go on with step 6 here.
- **`INFRA_ONLY`**: read **`references/start-emulator.md`** and start an emulator.

The first command that talks to the emulator fixes this run's port and Region; later commands use them without being told.

### 4. Rehearse the Terraform

```bash
python3 "<SKILL_BASE>/scripts/rehearse.py" prepare --run-dir .migration/<id>
```

It prints a temporary working copy. Before applying, supply stand-ins in that copy for inputs that must already exist on AWS, and keep a list for the report:

- **Required variables with no value**: `terraform.tfvars` in the copy comes from `terraform.tfvars.example`; the user's own variable files are not copied, because they may hold real values. Fill placeholders with syntactically valid rehearsal values. For a password variable, pass `--secret-var <name>` to the next command instead of writing a value.
- **A provider block that names credentials, a profile or endpoints**: the next command refuses it. Remove those arguments in the copy and list that as a stand-in.
- **Files the plan reads**, such as a Lambda package path: for a function the plan marks `not_available`, create a minimal file at that path so the plan can be read. For a function in `emulator` mode the file is the application: build the real package the way the project does (`references/emulator/services/lambda.md`), never a placeholder.
- **Resources referenced by ARN but not created by this Terraform**, such as an ACM certificate: leave the placeholder. The emulator will reject it, as AWS would; that is a finding about a prerequisite, not a defect.

```bash
python3 "<SKILL_BASE>/scripts/rehearse.py" terraform --run-dir .migration/<id> --workdir <working copy>
```

It runs `init`, `plan` and `apply` on the emulator and writes `rehearsal/rehearsal-report.json`. Apply can take several minutes. Delete the working copy afterwards. Its exit code tells you what happened:

| Exit code | Status in the report | What to do |
| --- | --- | --- |
| 0 | `COMPLETED` | Every planned resource applied. Go on |
| 4 | `COMPLETED_WITH_ERRORS` | Apply finished and some resources did not apply. Read them in the report. Go on to start the application only if none of them is something it needs |
| 1 | `INIT_FAILED`, `PLAN_FAILED`, `APPLY_FAILED`, `TIMED_OUT` | The run itself broke. Do not start the application. Report the error; resources marked `UNFINISHED` say nothing about the Terraform |
| 2 or 3 | `REFUSED` | Terraform did not run, and the report no longer shows an earlier rehearsal. The message says why: 3 is a safety refusal (see the safety rules), 2 is a wrong argument or a preview that has not finished starting |

### 5. Start the application

For a container preview:

```bash
python3 "<SKILL_BASE>/scripts/rehearse.py" preview --run-dir .migration/<id> --step apps --url <preview URL on 127.0.0.1> --ports <every service port>
```

Leave `--url` out when nothing serves an address (workers only, with `--ports none`). Follow `references/preview.md`, section 5, when a service does not start. The page calls the preview "running" only when this step, or `--step probe`, succeeded in this attempt.

If the repository has tests or a smoke command that exercise the application's AWS calls, and you have checked them as the safety rules require, run them too, after installing their dependencies outside `rehearse.py`:

```bash
python3 "<SKILL_BASE>/scripts/rehearse.py" run --run-dir .migration/<id> --label app -- <test command>
```

The report keeps the program's name, its exit code, and the names of AWS operations the emulator answered `NotImplemented` to. It never keeps the program's arguments or other output.

Do not write tests into the user's repository unless asked.

### 6. Write the page and report

Read `rehearsal-report.json`, decide your reading of each resource that did not apply, then:

```bash
python3 "<SKILL_BASE>/scripts/rehearse.py" report --run-dir .migration/<id> \
  --stand-in "<one stand-in you supplied>" --note "<resource address>=<your reading of it>"
```

Repeat `--stand-in` and `--note` as needed. It writes `rehearsal/rehearsal-report.html` and opens it in the user's browser. When it prints `not opened`, the user cannot simply click the path: say so, and say why in the words it printed. In a remote session the page is a file on the remote machine; if you have a way to show a file or a page on the user's own computer, use it for the page as well as for the preview URL, and otherwise give them the copy command it printed. The page is one self-contained file that loads nothing from the network: an interactive map of the system that reads three ways (today, on AWS, in this preview), request flows traced along the map, the release path, the preview compared with AWS, and the rehearsal results. Then tell the user, in this order:

1. The level, and the things to open: the page (opened, or how to get it), and the preview URL only if `--step apps` or `--step probe` succeeded. If the application asks the user to type this run's generated secret (an API token, an admin password), run `rehearse.py secret --run-dir .migration/<id>`. It prints the path of a file on this machine that holds only that value, never the value. Give the user the path and the command that shows it (`cat <path>`), and say that it is a throwaway secret for this preview only. Do not read the file or repeat the value yourself. If the level allows a preview and none is running, say why (not started, failed to start, stopped).
2. One line: how many resources were planned and how many applied.
3. A table of every resource that is not `APPLIED`:

   | Status | Meaning | What to tell the user |
   | --- | --- | --- |
   | `APPLIED` | The emulator accepted every call | These API calls are well formed. Not proof the resource works on AWS |
   | `NEEDS_CONFIRMATION` | The emulator rejected the call | Quote the error. Say whether it traces to a stand-in or missing prerequisite (expected), or needs checking against AWS. Never state that the user's Terraform is wrong on this evidence alone |
   | `NOT_IMPLEMENTED` | The emulator does not implement the operation | An emulator gap. Says nothing about the Terraform |
   | `TOOLING` | The request never reached an API | A client or endpoint incompatibility with the emulator. Says nothing about the Terraform |
   | `BLOCKED` | Not attempted because something it depends on did not apply | Name what blocked it |
   | `UNFINISHED` | The run stopped before finishing it (a timeout or a failed apply); its state is unknown | Nothing about this resource was learned. Say so; do not present it as blocked |

4. What differs between the preview and AWS: the `not_available` components and the stand-ins, each with its reason.
5. The `not_verified` list as the last `rehearse.py report` printed it, verbatim. Never omit it. It changes when the preview starts or stops, so do not quote a copy you read earlier.

Never say the migration "will work on AWS", give a percentage of confidence, or call the rehearsal a pass.

### 7. Leave it running, then clean up

A running preview is the point: leave it up so the user can use it, and tell them it stops when they ask you to, or with `rehearse.py preview --run-dir .migration/<id> --step down`. That command stops only what this run started. Everything in the emulator is in memory and is gone when it stops. After stopping, run `report --no-open` again so the page no longer offers a preview that is gone.

For an emulator you started natively (`INFRA_ONLY` or a serverless application), ask whether the user wants to look at the emulated resources first (the page shows the command), then stop it by its process ID. Leave an emulator you did not start running.
