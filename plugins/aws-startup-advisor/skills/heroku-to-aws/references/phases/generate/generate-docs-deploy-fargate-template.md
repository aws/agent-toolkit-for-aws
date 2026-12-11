# Fargate deployment section template

> Conditional template, not a fragment. `generate-docs.md` Step 1 reads this file only
> when `has_fargate` is true and renders it in place of the Phase 3 Fargate deployment
> placeholder in `MIGRATION_GUIDE.md`.

## Rendering rules

- Resolve every `{{...}}` placeholder and conditional block with `generate-docs.md`'s
  Template Variable Resolution and Conditional Section Rules.
- Render the markdown below without the outer code fence.

````markdown

### Build and Push Container Image

```bash
{{IF app_containerization_method == "cnb_heroku_builder"}}
# Build with Heroku buildpacks (no Dockerfile) for linux/amd64 — the generated Fargate tasks are
# x86_64 and builders 24/26 would otherwise build for this machine's architecture — and publish
# straight to ECR, tagged by commit. Run this on an x86 machine or in CI (cross-architecture
# buildpack builds are not supported). The repository (terraform/ecr.tf) exists since the Phase 1
# apply, which ran with image_tag_{{app_sanitized}} unset and the service at desired_count 0.
# Immutable tags: a commit that is already published is reused only when it is amd64.
IMAGE="{{AWS_ACCOUNT_ID}}.dkr.ecr.{{target_region}}.amazonaws.com/{{project_name}}/{{app_name}}:{{git_sha}}"
aws ecr get-login-password --region {{target_region}} | docker login --username AWS --password-stdin {{AWS_ACCOUNT_ID}}.dkr.ecr.{{target_region}}.amazonaws.com
if aws ecr describe-images --repository-name {{project_name}}/{{app_name}} --image-ids imageTag={{git_sha}} --region {{target_region}} > /dev/null 2>&1; then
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
# The task definition selects the process type with entryPoint = ["/cnb/process/<process_type>"]
# and sets PORT=8080 on the web container. Its image is the repository from terraform/ecr.tf
# plus this tag. Now that the image exists, set image_tag_{{app_sanitized}} = "{{git_sha}}" in
# terraform.tfvars and run `terraform apply`: the service leaves desired_count 0 and starts
# its designed number of tasks (Phase 1 § "First deployment of buildpack (CNB) apps on Fargate").
{{ELSE}}
# Build Docker image
docker build -t {{app_name}}:latest .

# Tag for ECR
docker tag {{app_name}}:latest {{AWS_ACCOUNT_ID}}.dkr.ecr.{{target_region}}.amazonaws.com/{{app_name}}:latest

# Push to ECR
aws ecr get-login-password --region {{target_region}} | docker login --username AWS --password-stdin {{AWS_ACCOUNT_ID}}.dkr.ecr.{{target_region}}.amazonaws.com
docker push {{AWS_ACCOUNT_ID}}.dkr.ecr.{{target_region}}.amazonaws.com/{{app_name}}:latest
{{ENDIF}}
```

### Deploy to Fargate
The Terraform configuration creates ECS services automatically. How an image update reaches a service depends on the shape Design chose for it (`aws-design.json` → `aws_config.ecs_mode`, and `preferences.design_constraints.release_strategy`); render only the branches the design uses.

**Standard ECS service, rolling or canary release (`ecs_mode: "standard"`, `release_strategy` absent or `canary`):** the service uses the ECS deployment controller. For a buildpack (CNB) app the deployment is the `terraform apply` that sets `image_tag_{{app_sanitized}}` (above); for a Dockerfile app, force a new deployment after pushing the image:

Promote (run the image that is deployed on staging in production, no rebuild): take the
image digest from one running staging task. ECS reports the digest of the image the task
actually pulled, so this is immune to the family's latest `ACTIVE` revision and to a
`:latest` tag that moved in the registry after staging started. Do not resolve the
digest from the registry tag (`aws ecr describe-images --image-ids imageTag=...` reads
what the tag points to now, which may not be what staging runs).

The selected task must have `lastStatus` `RUNNING` (a `PENDING` task has no digest yet)
and its container must report a `sha256:` digest. Read the status, the task definition
and the digest from that same `describe-tasks` response, never from a separate
`describe-services` call: during a rollout, tasks of one service can run different
definitions. If any check fails, stop. Wait and retry until the staging deployment has
settled, or report that the running image identity is unavailable or ambiguous (for
example several tasks on different digests). Never continue with an empty digest.

```bash
STAGING_TASK="$(aws ecs list-tasks --cluster <staging cluster> --service-name <staging service>   --desired-status RUNNING --query 'taskArns[0]' --output text)"
read -r STAGING_STATUS STAGING_TASK_DEF STAGING_DIGEST < <(aws ecs describe-tasks   --cluster <staging cluster> --tasks "${STAGING_TASK}" --output text   --query 'tasks[0].[lastStatus,taskDefinitionArn,containers[?name==`<process>`]|[0].imageDigest]')
if [ "${STAGING_STATUS}" != "RUNNING" ] || ! [[ "${STAGING_DIGEST}" =~ ^sha256:[0-9a-f]{64}$ ]]; then
  echo "Staging task ${STAGING_TASK} is not RUNNING with a sha256 image digest" \
    "(status=${STAGING_STATUS}, digest=${STAGING_DIGEST}). Wait and retry, or report the" \
    "running image identity as unavailable." >&2
  exit 1
fi
```

`STAGING_TASK_DEF` identifies the staging revision for the promotion record only. Do not
copy its container definition into production: staging and production usually differ in
environment variables, secrets and log groups. Start from the PRODUCTION service's
current task definition and change only the image of the one container to the verified
staging digest (`image = <repository>@${STAGING_DIGEST}`). Everything else
(environment, secrets, log configuration, CPU, memory, roles) stays as production has it:

```bash
PROD_TASK_DEF="$(aws ecs describe-services --cluster <prod cluster> --services <prod service> \
  --query 'services[0].taskDefinition' --output text)"
aws ecs describe-task-definition --task-definition "${PROD_TASK_DEF}" --query taskDefinition --output json \
  | jq --arg name "<process>" --arg image "<repository>@${STAGING_DIGEST}" \
    'del(.taskDefinitionArn, .revision, .status, .requiresAttributes, .compatibilities, .registeredAt, .registeredBy) | .containerDefinitions |= map(if .name == $name then .image = $image else . end)' \
  > prod-task-definition.json
NEW_REVISION="$(aws ecs register-task-definition --cli-input-json file://prod-task-definition.json \
  --query taskDefinition.taskDefinitionArn --output text)"
aws ecs update-service --cluster <prod cluster> --service <prod service> --task-definition "${NEW_REVISION}"
```

A generated workflow for this is not yet emitted (the Elastic Beanstalk one is,
`promote.yml`).

```bash
aws ecs update-service \
  --cluster {{app_name}}-cluster \
  --service {{app_name}}-<process_type> \
  --force-new-deployment \
  --region {{target_region}}
```

Repeat per formation (`-web`, `-worker`, …); the service names are the standard `aws_ecs_service` names from `generate-terraform-fargate.md` Step 6.

{{IF has_blue_green}}
**Standard ECS service, blue/green release (`release_strategy == "blue_green"`, web formations only):** the service is emitted with `deployment_controller { type = "CODE_DEPLOY" }` and `ignore_changes = [task_definition, load_balancer]`, so neither `terraform apply` nor `update-service --force-new-deployment` ships a new image — `update-service` is rejected for a CodeDeploy-controlled service. Register a new task definition revision and start a CodeDeploy deployment with an AppSpec, one per blue/green web app:

```bash
# 1. New task definition revision pointing at the pushed image
TD_ARN=$(aws ecs describe-services --cluster {{app_name}}-cluster --service {{app_name}}-<app_sanitized>-web \
  --region {{target_region}} --query 'services[0].taskDefinition' --output text)
aws ecs describe-task-definition --task-definition "$TD_ARN" --region {{target_region}} \
  --query 'taskDefinition' > td.json
# Replace the image, drop the read-only fields, register
jq --arg img "{{AWS_ACCOUNT_ID}}.dkr.ecr.{{target_region}}.amazonaws.com/{{app_name}}:latest" \
  '.containerDefinitions[0].image = $img
   | del(.taskDefinitionArn, .revision, .status, .requiresAttributes, .compatibilities, .registeredAt, .registeredBy)' \
  td.json > td-new.json
NEW_TD=$(aws ecs register-task-definition --cli-input-json file://td-new.json --region {{target_region}} \
  --query 'taskDefinition.taskDefinitionArn' --output text)

# 2. AppSpec for CodeDeploy (ECS compute platform)
cat > appspec.yaml <<EOF
version: 0.0
Resources:
  - TargetService:
      Type: AWS::ECS::Service
      Properties:
        TaskDefinition: "$NEW_TD"
        LoadBalancerInfo:
          ContainerName: "<container name from the task definition>"
          ContainerPort: 8080
EOF

# 3. Deploy — CodeDeploy shifts traffic blue -> green on the 443 listener after the 8443 test listener passes
aws deploy create-deployment \
  --application-name {{app_name}}-<app_sanitized>-web \
  --deployment-group-name {{app_name}}-<app_sanitized>-web \
  --revision "revisionType=AppSpecContent,appSpecContent={content=$(jq -Rs . < appspec.yaml)}" \
  --region {{target_region}}
```

The CodeDeploy application and deployment group names are the per-app names `generate-terraform-fargate.md` emits (`${project_name}-${environment}-<app_sanitized>-web`). The test listener on 8443 admits only `var.codedeploy_test_cidrs`; run the deployment from an address in that list (or set `terraform.tfvars` `codedeploy_test_cidrs` to the CI egress CIDR first).
{{ENDIF}}

{{IF has_express}}
**ECS Express Mode service (`ecs_mode: "express"`):** Express Mode owns the deployment (canary). Push the image to the tag the service references and force a new deployment the same way as the rolling branch, using the Express service name `{{app_name}}-<app_sanitized>-web`; the service ARN is in the `<app_sanitized>_web_service_arn` output.
{{ENDIF}}

### Fargate Config Var Migration

Export all Heroku config vars and import to AWS Secrets Manager / Parameter Store, then reference them in your ECS task definition.

### ECS Express Mode (web dynos on Fargate)

Web formations routed to Fargate with `aws_config.ecs_mode: "express"` (never a CNB app, whose image comes from its own ECR repository and a tag variable that Express Mode cannot reference; those get a standard ECS service and ALB) are emitted as `aws_ecs_express_gateway_service` (see `generate-terraform-fargate.md` Step 6): AWS provisions the ALB, HTTPS listener and certificate, auto scaling, and logs, and exposes an AWS-provided HTTPS endpoint (`<app>_web_endpoint` output). Workers, Route 53-cutover designs, oversized tasks, and non-canary release strategies use the standard ECS/Fargate Terraform. Express Mode is a shape of the Fargate override, not a replacement for the Elastic Beanstalk default without explicit user choice.

````
