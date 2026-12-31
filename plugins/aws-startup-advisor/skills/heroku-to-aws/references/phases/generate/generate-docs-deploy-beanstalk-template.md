# Elastic Beanstalk deployment section template

> Conditional template, not a fragment. `generate-docs.md` Step 1 reads this file only
> when `has_beanstalk` is true and renders it in place of the Phase 3 Elastic Beanstalk
> deployment placeholder in `MIGRATION_GUIDE.md`.
>
> **Beanstalk Standard only.** Every branch below names `deploy-eb.yml`, `promote.yml` or
> `pipeline.tf`, which exist only for a Standard service. A Beanstalk Cluster service takes
> its deployment section from `generate-terraform-beanstalk-cluster.md` instead — the
> `deploy-eb-cluster.yml` workflow, or the manual CLI steps when `eb_deploy_method` is
> `"manual"`. A design holding both modes renders both sections.

## Rendering rules

- Resolve every `{{...}}` placeholder and conditional block with `generate-docs.md`'s
  Template Variable Resolution and Conditional Section Rules.
- Render the markdown below without the outer code fence.
- When a buildpack app's `cnb_builder_tag` is `22`, its builder is `heroku/builder:22`,
  which is deprecated upstream: note it in `MIGRATION_GUIDE.md`.
- The `"codepipeline"` and `"manual"` deploy methods have no
  `.github/workflows/promote.yml`. The generated `pipeline.tf` has `Source` and `Deploy`
  stages only; a CodePipeline promotion approval action is not generated yet, so document
  the CLI promote path in `MIGRATION_GUIDE.md` for those methods.

````markdown

### Deploy to Elastic Beanstalk

{{IF app_containerization_method == "cnb_heroku_builder"}}
The generated EB path for this app builds its image with Heroku buildpacks (`pack build --publish` to ECR) and deploys one `Dockerrun.aws.json` bundle per process type; the bundle's `Entrypoint` (`/cnb/process/<process_type>`) selects the process. GitHub Actions is the default deploy mechanism; CodePipeline is not available for buildpack apps (it ships the source tree straight to Elastic Beanstalk without a build stage).
{{ELSE}}
The generated EB path deploys a source bundle containing your Dockerfile. GitHub Actions is the default deploy mechanism; CodePipeline is available only when selected during Clarify.
{{ENDIF}}

{{IF eb_deploy_method == "github_actions"}}

### GitHub Actions Deploy (Default)

{{IF app_containerization_method == "cnb_heroku_builder"}}
The generated `.github/workflows/deploy-eb.yml` workflow (with two or more Elastic Beanstalk apps, one `.github/workflows/deploy-eb-<eb_app_slug>.yml` per app with Standard formations) uses GitHub OIDC role assumption, builds the image with `pack` and the Heroku builder for `linux/amd64` (the architecture of the generated compute), publishes it to ECR tagged with the commit SHA (reusing the image when a rerun finds that tag already published and verified as `amd64`; a tag of another architecture fails the run and names the tag to delete), writes one `Dockerrun.aws.json` bundle per process type, creates one Elastic Beanstalk application version per bundle (label `<sha>-<run number>-<run attempt>-<process>`, so a rerun after a failed environment update gets a fresh label), and updates each generated EB environment of its app. An app that is the production side of a Heroku pipeline has a manually run workflow only, so a push to `main` cannot reach production; its approved releases come through `promote.yml` (see below). Keep `EB_CONTAINER_PORT` in the workflow equal to `eb_application_port_{{app_sanitized}}_web` in `terraform.tfvars` when this app has an EB web environment: it is the port the EB `PORT` property and the Dockerrun `ContainerPort` both carry. A worker-only app has no such variable and uses `8080` (EB's Docker platform requires a `ContainerPort`; nothing listens on it).

Before first run, create or provide a GitHub OIDC IAM role with permissions to call `elasticbeanstalk create-storage-location`, `elasticbeanstalk create-application-version`, `elasticbeanstalk update-environment`, and upload the bundles to the EB storage bucket. Because this app's image is built by `pack` and pushed to ECR, the same role also needs two ECR statements:

- `ecr:GetAuthorizationToken` with `"Resource": "*"` — this action is not resource-scoped, so a statement that names the repository ARN fails with AccessDenied at `amazon-ecr-login`.
- On the app's repository ARN (`arn:aws:ecr:{{target_region}}:{{AWS_ACCOUNT_ID}}:repository/{{project_name}}/{{app_name}}`, the repository `terraform/ecr.tf` creates): `ecr:DescribeImages`, `ecr:BatchGetImage`, `ecr:BatchCheckLayerAvailability`, `ecr:InitiateLayerUpload`, `ecr:UploadLayerPart`, `ecr:CompleteLayerUpload`, `ecr:PutImage`.

Store the role ARN as the repository secret `AWS_ROLE_ARN`.
{{ELSE}}
The generated `.github/workflows/deploy-eb.yml` workflow (with two or more Elastic Beanstalk apps, one `.github/workflows/deploy-eb-<eb_app_slug>.yml` per app with Standard formations) uses GitHub OIDC role assumption, packages the source bundle, creates an Elastic Beanstalk application version, and updates each generated EB environment of its app. An app that is the production side of a Heroku pipeline has a manually run workflow only, so a push to `main` cannot reach production; its approved releases come through `promote.yml` (see below).

Before first run, create or provide a GitHub OIDC IAM role with permissions to call `elasticbeanstalk create-storage-location`, `elasticbeanstalk create-application-version`, `elasticbeanstalk update-environment`, and upload the source bundle to the EB storage bucket. Store the role ARN as the repository secret `AWS_ROLE_ARN`.
{{ENDIF}}

### Promote to Production (`heroku pipelines:promote` equivalent)

{{IF promote_pair}}
Your Heroku pipeline `{{pipeline_name}}` maps staging `{{STAGING_APP_NAME}}` → production
`{{app_name}}`. The staging app's deploy workflow deploys every push to `main` to the staging environments
only (`{{STAGING_EB_ENVIRONMENT_NAMES}}`); this app's own deploy workflow runs only when you start it. Production receives versions only through the
generated `.github/workflows/promote.yml`: it reads the version label running on
`{{STAGING_EB_ENVIRONMENT}}`, registers that same source bundle in the production
application, and updates `{{EB_ENVIRONMENT_NAMES}}`. Elastic Beanstalk builds the
Dockerfile in that bundle on the production instances, so promote redeploys the exact
source version tested on staging; the image itself is rebuilt unless you switch to the
image-based (`Dockerrun.aws.json`) bundle variant.
{{ELSE}}
This app has no generated staging source: it is in no Heroku pipeline, its pipeline
partner was not migrated, or the two apps do not share one repository. This app's deploy workflow deploys every push to `main` to this app's
environments (`{{EB_ENVIRONMENT_NAMES}}`). The generated `.github/workflows/promote.yml`
is an approval-gated redeploy of a version label you choose to those same environments:
use it for controlled releases and rollbacks, with `version_label` always filled in.
{{ENDIF}}
{{IF app_containerization_method == "cnb_heroku_builder"}}
This app is built with buildpacks, so its deploys register one version label per process
type (`<base>-web`, `<base>-worker`, …) and each environment must run its own. Promote
therefore takes the **base label** (the `<base>` part, shown in the deploy run's version
labels) and updates every production environment with its own `<base>-<process_type>`
label; it does not read staging for you. Never give one label to every environment: the
`-web` version starts the web process wherever it is applied.
{{ENDIF}}

Promote is a manual run (**Actions → Promote to production → Run workflow**) and waits
for approval. One-time setup, in the GitHub repository:

1. **Prerequisite: required reviewers must be available.** On GitHub Free, Pro and Team,
   required reviewers on an environment work only in public repositories; a private
   repository needs GitHub Enterprise (see
   [Managing environments for deployment](https://docs.github.com/en/actions/managing-workflow-runs-and-deployments/managing-deployments/managing-environments-for-deployment)).
   A job that names `environment: production` does not wait for anyone unless that
   protection is actually enabled.
2. **Settings → Environments → New environment → `production`**, then add the people who
   may approve as _Required reviewers_. Confirm the rule is saved before the first run.
   Do not enable the production path (`promote.yml`) until the protection is in place.
3. Add the production environment subject to the IAM role trust policy. A job with
   `environment: production` presents the OIDC subject
   `repo:<org>/<repo>:environment:production` instead of `repo:<org>/<repo>:ref:refs/heads/main`,
   so a role trusted only for `main` rejects `promote.yml`. List both exact subjects
   (no wildcard) and keep the audience condition:

   ```json
   {
     "Effect": "Allow",
     "Principal": {
       "Federated": "arn:aws:iam::<account-id>:oidc-provider/token.actions.githubusercontent.com"
     },
     "Action": "sts:AssumeRoleWithWebIdentity",
     "Condition": {
       "StringEquals": {
         "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
         "token.actions.githubusercontent.com:sub": [
           "repo:<org>/<repo>:ref:refs/heads/main",
           "repo:<org>/<repo>:environment:production"
         ]
       }
     }
   }
   ```

   If the repository customizes its OIDC subject claim template, use the subject format
   it actually emits.
4. The OIDC role also needs the read-only `elasticbeanstalk:DescribeEnvironments` and
   `elasticbeanstalk:DescribeApplicationVersions`.

If required reviewers are unavailable (for example a private repository on Free, Pro or
Team), do not rely on the `production` environment as a gate. Release manually instead:
run the production deploy `workflow_dispatch` only from a protected branch or tag whose
branch protection requires a reviewed pull request, or put a manual approval stage in
CodePipeline before the production deploy.

Rollback is the same workflow with the previous version label typed into the
`version_label` input (letters, digits, `.`, `_`, `-`; up to 100 characters).

{{ENDIF}}
{{IF eb_deploy_method == "codepipeline"}}

### CodePipeline Deploy

The generated `terraform/pipeline.tf` creates an AWS-managed CodePipeline path from GitHub to Elastic Beanstalk. Complete the one-time GitHub connection authorization in the AWS console before expecting push-triggered deployments to run.

{{ENDIF}}
{{IF eb_deploy_method == "manual"}}

### Manual EB CLI Deploy

No automated deploy artifact was generated. Package and deploy manually:

{{IF app_containerization_method == "cnb_heroku_builder"}}

```bash
# 1. Build with Heroku buildpacks (no Dockerfile) for linux/amd64 (the generated compute is
#    x86_64; builders 24/26 would otherwise build for this machine's architecture) and publish
#    to ECR, tagged by commit. The repository has immutable tags: reuse the commit's image when
#    it is already published AND is amd64; stop if it is another architecture. Run this on an
#    x86 machine or in CI: cross-architecture buildpack builds are not supported.
IMAGE="{{AWS_ACCOUNT_ID}}.dkr.ecr.{{target_region}}.amazonaws.com/{{project_name}}/{{app_name}}:$(git rev-parse HEAD)"
aws ecr get-login-password --region {{target_region}} | docker login --username AWS --password-stdin {{AWS_ACCOUNT_ID}}.dkr.ecr.{{target_region}}.amazonaws.com
if aws ecr describe-images --repository-name {{project_name}}/{{app_name}} --image-ids "imageTag=$(git rev-parse HEAD)" --region {{target_region}} > /dev/null 2>&1; then
  ARCHES="$(docker manifest inspect --verbose "${IMAGE}" | jq -r 'if type == "array" then map(.Descriptor.platform.architecture) | join(" ") else .Descriptor.platform.architecture end')"
  case " ${ARCHES} " in
    *" amd64 "*) echo "Reusing existing linux/amd64 image ${IMAGE}" ;;
    *) echo "${IMAGE} exists but is '${ARCHES}', not amd64: delete the tag (aws ecr batch-delete-image) and rebuild" >&2; exit 1 ;;
  esac
else
  # BUILD_ENV_FLAGS: one `--env NAME` per build-time config var (names only, values come from your
  # shell environment), e.g. BUILD_ENV_FLAGS=(--env NPM_TOKEN --env RAILS_MASTER_KEY); empty when none.
  BUILD_ENV_FLAGS=()
  pack build "${IMAGE}" --builder heroku/builder:{{cnb_builder_tag}} --platform linux/amd64 --publish "${BUILD_ENV_FLAGS[@]}"
fi

# 2. One Dockerrun.aws.json bundle per process type; the Entrypoint selects the process.
#    EB_CONTAINER_PORT: the value of eb_application_port_{{app_sanitized}}_web in terraform.tfvars when
#    this app has an EB web environment; the literal 8080 for a worker-only app (no such variable;
#    EB's Docker platform still requires a ContainerPort and nothing listens on it).
EB_CONTAINER_PORT="<eb_application_port_{{app_sanitized}}_web | 8080 when the app has no EB web environment>"
VERSION_BASE="v$(date +%Y%m%d%H%M%S)"
BUCKET="$(aws elasticbeanstalk create-storage-location --query S3Bucket --output text --region {{target_region}})"
for PROCESS in {{EB_PROCESS_TYPES}}; do          # e.g. web worker — never release
  mkdir -p "dockerrun/${PROCESS}"
  cat > "dockerrun/${PROCESS}/Dockerrun.aws.json" <<JSON
{
  "AWSEBDockerrunVersion": "1",
  "Image": { "Name": "${IMAGE}", "Update": "true" },
  "Ports": [{ "ContainerPort": "${EB_CONTAINER_PORT}" }],
  "Entrypoint": "/cnb/process/${PROCESS}"
}
JSON
  zip -q -j "dockerrun/${PROCESS}.zip" "dockerrun/${PROCESS}/Dockerrun.aws.json"
  aws s3 cp "dockerrun/${PROCESS}.zip" "s3://${BUCKET}/{{EB_APPLICATION}}/${VERSION_BASE}-${PROCESS}.zip" --region {{target_region}}
  aws elasticbeanstalk create-application-version \
    --application-name {{EB_APPLICATION}} \
    --version-label "${VERSION_BASE}-${PROCESS}" \
    --source-bundle "S3Bucket=${BUCKET},S3Key={{EB_APPLICATION}}/${VERSION_BASE}-${PROCESS}.zip" \
    --region {{target_region}}
  aws elasticbeanstalk update-environment \
    --environment-name "{{EB_APPLICATION}}-${PROCESS}" \
    --version-label "${VERSION_BASE}-${PROCESS}" \
    --region {{target_region}}
done
```

{{ELSE}}

```bash
VERSION_LABEL="v$(date +%Y%m%d%H%M%S)"
BUCKET="$(aws elasticbeanstalk create-storage-location --query S3Bucket --output text --region {{target_region}})"
zip -r app.zip . -x '.git/*' 'node_modules/*'
aws s3 cp app.zip "s3://${BUCKET}/{{EB_APPLICATION}}/${VERSION_LABEL}.zip" --region {{target_region}}
aws elasticbeanstalk create-application-version \
  --application-name {{EB_APPLICATION}} \
  --version-label "${VERSION_LABEL}" \
  --source-bundle "S3Bucket=${BUCKET},S3Key={{EB_APPLICATION}}/${VERSION_LABEL}.zip" \
  --region {{target_region}}
for ENVIRONMENT in {{EB_ENVIRONMENT_NAMES}}; do
  aws elasticbeanstalk update-environment \
    --environment-name "${ENVIRONMENT}" \
    --version-label "${VERSION_LABEL}" \
    --region {{target_region}}
done
```

{{ENDIF}}
{{ENDIF}}

### EB Config Var Migration

Export all Heroku config vars and import sensitive values to AWS Secrets Manager or SSM Parameter Store. Reference secrets in EB via the `environmentsecrets` namespace configured in `beanstalk.tf`; set non-sensitive config directly as EB environment properties.

````
