---
_fragment: terraform-beanstalk-cluster
_of_phase: generate
_contributes:
  - terraform/beanstalk-cluster-app-role.tf
  - .github/workflows/deploy-eb-cluster.yml
  - .github/workflows/deploy-eb-cluster-*.yml
---

# Beanstalk Cluster deploy artifacts

> Conditional fragment. Load only when `aws-design.json` has a service with
> `aws_service == "Beanstalk Cluster"`. Produces no Terraform for the Cluster environment
> itself — no released AWS provider can express one — and creates it through the official
> GitHub Action or documented AWS CLI steps. A design holding both Beanstalk modes loads
> this fragment and `generate-terraform-beanstalk.md`.

## Inputs this fragment owns

| Input | Where the user sets it | Used by |
| --- | --- | --- |
| `AWS_ROLE_ARN` | repository secret | OIDC role the workflow assumes (§ below) |
| `EB_CLUSTER_ROLE_ARN`, `EB_NODE_ROLE_ARN`, `EB_OBSERVABILITY_ROLE_ARN` | repository variables, from `terraform.tfvars` | `cluster-role`, `node-role`, `observability-role` |
| `EB_CLUSTER_SUBNETS`, `EB_CLUSTER_ALB_SUBNETS` | repository variables, from the Terraform outputs (§ Subnet outputs) | `subnets` and the web ALB `subnets` |
| `EB_APPLICATION_ROLE_ARN` | repository variable, from the Terraform output; only when a formation has secrets | `application-role` |
| `EB_CLUSTER_WEB_PORT` | repository variable, optional, default `8080`; named `EB_CLUSTER_WEB_PORT_<SLUG>` (slug upper-cased, `-` as `_`) when the design has two or more Beanstalk apps, so each app has its own. Below, "the port variable" means whichever name applies | `service-port` of the app's `web` environment |
| `EB_CLUSTER_HEALTHCHECK_PATH` | repository variable, optional, default `/`; slugged like the port variable with two or more Beanstalk apps | `healthcheck-path` of the app's `web` ALB |
| ECR repository | created by `ecr.tf` (`generate-terraform.md` Step 5.5) | image URIs |

Nothing here reads a Terraform variable at deploy time, and nothing is left without a producer:
`MIGRATION_GUIDE.md` lists each input beside the step that sets it. The CLI path uses the same
values as shell variables. A web port is not a Terraform input for a Cluster app.

## The GitHub OIDC deploy role — a prerequisite the guide must name

The workflow's `configure-aws-credentials` step assumes `secrets.AWS_ROLE_ARN`, and nothing
in this pack creates that role, so `MIGRATION_GUIDE.md` must tell the user to create it and
store its ARN as the repository secret `AWS_ROLE_ARN` before the first run. Without it the
first step fails on an empty secret. The guide's Cluster section states, beside the
three EKS roles (and **only** when a workflow is generated; a manual deploy needs no OIDC role):

- Create a GitHub OIDC identity provider and an IAM role that trusts it, with the trust
  policy's `sub` condition limited to this repository and its deploy branch. Never a
  wildcard.
- The role needs `elasticbeanstalk:*` on the application and its environments,
  `iam:PassRole` on the cluster, node and observability roles (and the application role when
  there is one), `ecr:GetAuthorizationToken` on `*`, and ECR push on the app's repository
  (`ecr:BatchCheckLayerAvailability`, `ecr:InitiateLayerUpload`, `ecr:UploadLayerPart`,
  `ecr:CompleteLayerUpload`, `ecr:PutImage`, plus `ecr:BatchGetImage`, which `pack` reads).
- `iam:PassRole` must carry `iam:PassedToService` for `eks.amazonaws.com`,
  `ec2.amazonaws.com`, `pods.eks.amazonaws.com` and `elasticbeanstalk.amazonaws.com`.
- The first deploy also needs `iam:CreateServiceLinkedRole` for the Elastic Beanstalk and EKS
  service-linked roles when the account has never created a Cluster environment.

Do not reproduce a policy document: the Beanstalk Cluster permissions documentation
publishes the `PassRole` statements, and a copy here would drift.

## Subnet outputs

On the `new_vpc` path the subnet IDs a Cluster environment needs exist only after this
pack's `terraform apply`, so emit them as outputs in `terraform/outputs.tf`:
`eb_cluster_subnet_ids` (the private application subnets, comma-joined) and
`eb_cluster_alb_subnet_ids` (the public subnets for an `internet-facing` web ALB, or the
private ones for `internal`). `MIGRATION_GUIDE.md` tells the user to copy them into the
repository variables `EB_CLUSTER_SUBNETS` and `EB_CLUSTER_ALB_SUBNETS` before the first
deploy. On `existing_vpc` the IDs are known at design time and are written into the
variables directly.

## Cluster name resolution

Name every application and environment from `generate-terraform-beanstalk.md` § "EB name
resolution". **Read that section even when the design has no Standard service**: it counts
the apps of both modes together, so a Standard app and a Cluster app never share an
application or environment name. With exactly one Beanstalk app the names are
`var.project_name` and `${var.project_name}-<process_type>`; with two or more, open that
section and use its resolved slugs, never recompute them. Build `cluster_apps` from every `aws-design.json` service
with `aws_service: "Beanstalk Cluster"`, grouped by `heroku_app` and sorted. Each group yields
one workflow file and one matrix entry per formation. The workflow file is
`deploy-eb-cluster.yml` when the design has exactly one Beanstalk app across both modes, and
`deploy-eb-cluster-<eb_app_slug>.yml` otherwise.

## `terraform/beanstalk-cluster-app-role.tf` — the application role

Emitted when any Cluster entry has a non-empty `aws_config.secrets`. Unlike the cluster, node
and observability roles below, this role has no fixed name, so this pack owns it. It trusts
`pods.eks.amazonaws.com` for `sts:AssumeRole` and `sts:TagSession` — Beanstalk delivers it to
the replicas through EKS Pod Identity, not an instance profile — and grants
`secretsmanager:GetSecretValue` and `secretsmanager:DescribeSecret` on
`arn:aws:secretsmanager:*:*:secret:${var.project_name}/*`, the same scope the Standard
instance profile gets. Output its ARN as `eb_cluster_application_role_arn`. It is immutable on
the environment after creation, so it must exist before the first deploy. When no entry has
secrets, emit neither the file, the output nor any `application-role` or `secrets` option.

## Beanstalk Cluster IAM roles — a prerequisite, never generated

A Cluster environment needs three roles the customer provides: a cluster role, a node role
and an observability role. **Do not emit Terraform for them**, and do not emit a
`beanstalk-cluster-roles.tf`. Three reasons, all from the Beanstalk Cluster permissions
documentation:

- The names are fixed — `aws-elasticbeanstalk-eks-cluster-role`,
  `aws-elasticbeanstalk-eks-node-role`, `aws-elasticbeanstalk-eks-observability-role` —
  because the console selects existing roles by name. They cannot be namespaced per project
  the way the rest of the generated pack is.
- The Elastic Beanstalk console creates all three automatically when they do not already
  exist in the account, so generated Terraform would fail with `EntityAlreadyExists` for
  any account that has ever created a Cluster environment.
- Elastic Beanstalk registers them with the cluster it creates, and a later environment
  reuses that cluster. They are account-level and shared beyond this migration, so a
  `terraform destroy` of this pack must not be able to remove them.

Instead, write a prerequisite step in `MIGRATION_GUIDE.md` before any Cluster deploy step:
create the roles in the Elastic Beanstalk console by accepting the default service access
settings, or run the `aws iam create-role` and `attach-role-policy` commands from the
Beanstalk Cluster getting-started documentation, using those exact names. Then declare
`var.eb_cluster_role_arn`, `var.eb_node_role_arn` and `var.eb_observability_role_arn` in
`variables.tf` as required strings with no defaults, and list them in
`terraform.tfvars.example`. Do not reproduce the trust policies or the managed policy lists
here; point at the documentation, which publishes both.

## Images: one per process type, built in CI, pushed to the app's ECR repository

A Cluster environment runs its image's default process and cannot override the command, and
Beanstalk's own build has no process field, so each process type gets its own image with that
process as its default. The tag is `<ecr_repository>:<sha>-<run>-<process_type>`, where `<run>`
is the run number and attempt in the workflow and a `RUN` timestamp set once per invocation on
the CLI path, because the repository is `IMMUTABLE` and a rerun must not collide. The repository is `${var.project_name}/<heroku_app>`, created by
`ecr.tf`; neither path creates it.

- **CNB app** (`app_containerization_method == "cnb_heroku_builder"`): install `pack` with
  `buildpacks/github-actions/setup-pack@v6.2.2` (a full tag; the repository publishes no
  moving major) and run `pack build "$IMAGE" --builder "$CNB_BUILDER" --platform linux/amd64
  --default-process "$PROCESS" --publish`, passing `--env NAME` for each name in
  `BUILD_ENV_NAMES` exactly as the Standard CNB variant does (`generate-terraform-beanstalk.md`
  § CNB variant rules: `CNB_BUILDER` from the app's stack, `BUILD_ENV_NAMES` written as `""` and
  filled in from the guide's Containerization Prerequisites, values read from GitHub secrets,
  never interpolated).
- **Dockerfile app**: `docker build --platform linux/amd64 -t base-image .`, then a one-line
  derived image per process: `printf 'FROM base-image\nCMD %s\n' "$PROCESS_COMMAND" |
  docker build --platform linux/amd64 -t "$IMAGE" -` and `docker push "$IMAGE"`. Shell-form
  `CMD` runs the Procfile command through `/bin/sh -c`, so a command with quotes survives,
  and it leaves the base image's own `ENTRYPOINT` in place, as Heroku's `run` command does.
  Pass `PROCESS_COMMAND` through `env:`, never inline. When `aws_config.process_command` is
  `image_default`, skip the derived image and push the base image unchanged. When it is null
  for a non-web formation of a Dockerfile app, **halt and inform** naming the formation: its
  image would run the web process; ask for the start command (Clarify Q12c follow-up) or
  another target for it. A null `web` command pushes the base image, whose default is web.

`aws_config.arch` is `amd64`, so every build targets `linux/amd64`.

## Beanstalk Cluster, manual CLI path

Emitted instead of the workflow when `preferences.design_constraints.eb_deploy_method.value`
is `"manual"`. No workflow file and no `pipeline.tf`. Put the steps in
`MIGRATION_GUIDE.md`, in this order, after the role prerequisite above:

1. Set shell variables from the table above: the role ARNs, `SUBNETS`, `ALB_SUBNETS`,
   `WEB_PORT` (the port variable's value, default `8080`), `HEALTHCHECK_PATH` (default `/`), `REPO_URL` from `terraform output -raw
   ecr_repository_url_<app_name>`, `SHA`, and `RUN=$(date +%Y%m%d%H%M%S)`, so the image tag and
   version label are `$SHA-$RUN-<process_type>`. The OIDC role is not needed.
2. `aws ecr get-login-password | docker login …`, then build and push one image per process
   type as above, tagged `$SHA-$RUN-<process_type>`.
3. `aws elasticbeanstalk create-application --application-name <eb_application_name>`, once
   per application.
4. `aws elasticbeanstalk create-application-version` per process type with
   `--image-configuration "Source={Uri=$REPO_URL:$SHA-$RUN-<process_type>}"` and nothing else:
   Beanstalk's `Build` field cannot select a process, so the CLI path never uses it. Do not
   wait for a status: a prebuilt-image version can be deployed at once (the action treats
   `UNPROCESSED` as deployable too).
5. One option-settings file per environment, carrying **that formation's own** cpu, memory,
   memory-limit, arch and replica values from its design entry, then
   `aws elasticbeanstalk create-environment --tier Name=Cluster,Type=EKS --version-label
   $SHA-$RUN-<process_type>` with it. The
   options are the same list the workflow's `options` field carries (§ below). The `web`
   environment goes first and sets `service-port` from `WEB_PORT` and the ALB `healthcheck-path`
   from `HEALTHCHECK_PATH`; do not also set `PORT`.
6. Say that the first environment takes 15 to 20 minutes while the cluster is created, and
   that later environments on the same subnet set join it and start faster.

Document the AWS CLI, not the EB CLI: the EB CLI's Cluster support has not been checked
here, so do not present it as a path. Never document a Terraform path — no released AWS
provider can express the environment.

## `.github/workflows/deploy-eb-cluster.yml` — GitHub Actions Beanstalk Cluster Deploy

Emitted when the design contains `aws_service: "Beanstalk Cluster"` entries, one file per
the naming rule above. It does **not** package a source bundle and call the CLI the way the
Standard workflow does. It uses the official action, which creates the application and the
environment when they do not exist and selects the Cluster tier from `image-uri`:

```yaml
name: Deploy to Beanstalk Cluster<eb_app_label>
on:
  <eb_deploy_trigger>

concurrency:
  group: eb-cluster-deploy
  cancel-in-progress: false

permissions:
  id-token: write
  contents: read

env:
  AWS_REGION: <region>
  EB_APPLICATION_NAME: <eb_application_name>
  ECR_REPOSITORY: <project_name>/<heroku_app>
  CNB_BUILDER: heroku/builder:<22|24|26>
  BUILD_ENV_NAMES: ""

jobs:
  deploy:
    runs-on: ubuntu-latest
    strategy:
      max-parallel: 1
      matrix:
        include:
          - process: web
            environment: <eb_environment_name>
            command: '<aws_config.process_command, single-quoted, each ''  doubled>'
            options: |
              [ ...the web formation's option list, below... ]
          - process: worker
            environment: <eb_environment_name>
            command: '<process_command>'
            options: |
              [ ...the worker formation's option list... ]
    env:
      VERSION: ${{ github.sha }}-${{ github.run_number }}-${{ github.run_attempt }}-${{ matrix.process }}
    steps:
      - uses: actions/checkout@v4
      - name: Require the repository variables
        env:
          EB_CLUSTER_ROLE_ARN: ${{ vars.EB_CLUSTER_ROLE_ARN }}
          EB_CLUSTER_SUBNETS: ${{ vars.EB_CLUSTER_SUBNETS }}
        run: |
          # one env line and one NAME below for every variable used by this app's options
          for NAME in EB_CLUSTER_ROLE_ARN EB_CLUSTER_SUBNETS; do
            [ -n "${!NAME}" ] || { echo "::error::Set the repository variable ${NAME}"; exit 1; }
          done
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ secrets.AWS_ROLE_ARN }}
          aws-region: ${{ env.AWS_REGION }}
      - uses: aws-actions/amazon-ecr-login@v2
        id: ecr
      - name: Build and push the image for this process type
        env:
          IMAGE: ${{ steps.ecr.outputs.registry }}/${{ env.ECR_REPOSITORY }}:${{ env.VERSION }}
          PROCESS: ${{ matrix.process }}
          PROCESS_COMMAND: ${{ matrix.command }}
        run: <the CNB or Dockerfile build from § Images; a CNB app adds the setup-pack step before this one>
      - uses: aws-actions/aws-elasticbeanstalk-deploy@v1
        with:
          aws-region: ${{ env.AWS_REGION }}
          application-name: ${{ env.EB_APPLICATION_NAME }}
          environment-name: ${{ matrix.environment }}
          version-label: ${{ env.VERSION }}
          image-uri: ${{ steps.ecr.outputs.registry }}/${{ env.ECR_REPOSITORY }}:${{ env.VERSION }}
          option-settings: ${{ matrix.options }}
```

Each formation's `options` is a JSON array of `{Namespace, OptionName, Value}` written
literally into its matrix entry, so cpu, memory and replicas differ per formation. Every
`Value` is a string. The list, with `aws:elasticbeanstalk:eks:environment` shortened to `env`:

| Namespace / option | Value |
| --- | --- |
| `aws:elasticbeanstalk:eks` / `cluster-role` | `${{ vars.EB_CLUSTER_ROLE_ARN }}` |
| `aws:elasticbeanstalk:eks` / `node-role` | `${{ vars.EB_NODE_ROLE_ARN }}` |
| `env` / `observability-role` | `${{ vars.EB_OBSERVABILITY_ROLE_ARN }}` |
| `env` / `subnets` | `${{ vars.EB_CLUSTER_SUBNETS }}` (or the literal IDs on `existing_vpc`) |
| `env` / `load-balancer-type` | `ALB` for `web`, `None` otherwise |
| `env` / `cpu`, `memory`, `memory-limit`, `arch` | this formation's `aws_config` values |
| `env` / `env-variables` | `aws_config.env_variables` as a JSON-escaped string |
| `env` / `secrets`, `application-role` | **only** when this formation's `aws_config.secrets` is non-empty: the secrets as a JSON-escaped string, and `${{ vars.EB_APPLICATION_ROLE_ARN }}` |
| `env` / `service-port` | `web` only: `${{ vars.<the port variable> \|\| '8080' }}` |
| `aws:elasticbeanstalk:eks:alb` / `scheme`, `subnets` | `web` only: `aws_config.alb_scheme` and `${{ vars.EB_CLUSTER_ALB_SUBNETS }}` |
| `aws:elasticbeanstalk:eks:alb` / `healthcheck-path` | `web` only: `${{ vars.<the health-check variable> \|\| '/' }}` |
| `aws:elasticbeanstalk:eks:environment:autoscaling` / `min-replica`, `max-replica` | `aws_config.min_replica` and `max_replica` |

**Rules.**

- **The variable check lists every required variable** the app's options use: the three role
  ARNs and `EB_CLUSTER_SUBNETS`, plus `EB_CLUSTER_ALB_SUBNETS` for a web app and
  `EB_APPLICATION_ROLE_ARN` for an app with secrets. The last two cannot change after the
  environment exists, so an empty value must fail here, not on the first create.
- **Role ARNs and subnets are repository variables, not secrets**, because the `secrets`
  context is not available in `strategy.matrix` and an ARN is not a secret. The action
  rejects a value that is not an IAM role ARN before it packages anything.
- **A unique `version-label` per matrix entry and per attempt.** The action's default label is
  the commit SHA; a second entry then finds the label taken and fails (it reuses an existing
  version only with `use-existing-application-version-if-available`, which stays off here).
  `github.run_attempt` keeps a rerun from colliding for the same reason.
- **`<eb_deploy_trigger>` is the Standard workflow's rule** (`generate-terraform-beanstalk.md`
  § GitHub Actions rules): push to `main` plus `workflow_dispatch`, and `workflow_dispatch`
  only for a production-stage app, since a Cluster app has no `promote.yml` to gate it.
- **One `concurrency` group across every Cluster workflow.** `max-parallel` serialises one
  file only; two apps on one subnet set would otherwise race to create the same cluster.
- **`max-parallel: 1`, `web` first.** The first environment creates the EKS cluster and takes
  15 to 20 minutes (the action's own Cluster timeout is 40 minutes); parallel entries would
  race to create the same cluster and the same application. Later entries join it.
- **`aws-region` is a required input of the deploy action itself**, separate from the one
  passed to `configure-aws-credentials`. Omitting it fails the step before the action body
  runs, with "Input required and not supplied".
- **Always `image-uri`, never `build-configuration`.** Cluster mode is selected by supplying
  `image-uri`; the action has no `tier` input, and `image-uri` and `build-configuration` are
  mutually exclusive.
- **Never emit `solution-stack-name` or `platform-arn`**; a Cluster environment has no platform.
- **Namespaces are exact.** `cluster-role` and `node-role` live in `aws:elasticbeanstalk:eks`;
  `observability-role`, `application-role`, `subnets`, `load-balancer-type`, `cpu`, `memory`,
  `memory-limit`, `arch`, `service-port`, `env-variables` and `secrets` live in
  `aws:elasticbeanstalk:eks:environment`; the replica options live in
  `aws:elasticbeanstalk:eks:environment:autoscaling`. An unknown namespace returns
  `InvalidParameterValueException`.
- **Always pass `subnets`.** The subnet set selects which cluster the environment joins, and
  it cannot be changed afterwards. `aws:elasticbeanstalk:eks:alb` `subnets` is required for a
  `web` environment, and `scheme` is passed explicitly because the service otherwise derives
  it from the subnets.
- **`service-port` is injected as `PORT`**, so never also set `PORT` in `env-variables`.
- **No WAF option is emitted.** `wafv2-acl-arn` is documented for a Cluster ALB but attaching
  an ACL has not been verified, so none is emitted and
  the guide says the web environment has no web ACL. A web formation with restricted Trusted
  IP ranges is never generated here (Clarify and Design send it to Standard).
- **`load-balancer-type` is required**, so it is always emitted.
- **The first run takes 15 to 20 minutes**; say so in `MIGRATION_GUIDE.md` so a timeout is
  not read as a failure.
- **No `promote.yml` twin yet.** Say in `MIGRATION_GUIDE.md` that promoting a Cluster version
  is a manual redeploy of an existing application version, rather than emitting a workflow
  that has not been exercised.
