# Generate Phase: 03-migrate-containers.sh template

> Loaded by generate-artifacts-scripts.md Step 2 only when `has_containers` is true. Step 1's flags and the Script Rules in that file apply here.

This script has two independent sections; emit each only if its services are present in `aws-design.json`:

- **Shared preamble** — **always emit** (shebang, `DRY_RUN`, account/region). Both sections depend on it, so it must not live inside either one.
- **ECR image migration** — emit if any resource maps to Fargate/ECS/EKS (container images move GCR/Artifact Registry → ECR).
- **Elastic Beanstalk source deploy** — emit if any resource maps to Elastic Beanstalk. **EB does not take a pre-built image from a registry:** for the Docker platform you ship a **source bundle containing the `Dockerfile`** (plus a `Dockerrun.aws.json` only for the pre-built-image case, which this skill does not use) and EB builds the image during deployment; for the language platforms (Python/Node/etc.) you ship the app source. So there is **no ECR push for EB** — do not create an ECR repo for an EB service. The EB section bundles the app source, uploads it to the EB-managed S3 bucket, creates an application version, and deploys it to the environment Terraform provisioned.

Shared preamble (always emitted):

```bash
#!/usr/bin/env bash
set -euo pipefail

# App migration: container images (→ ECR) and/or Elastic Beanstalk source deploy
# Usage: ./03-migrate-containers.sh [--execute]

DRY_RUN=true
[ "$#" -le 1 ] || { echo "Usage: $0 [--execute]" >&2; exit 2; }
case "${1:-}" in
  "") ;;
  --execute) DRY_RUN=false ;;
  *) echo "Usage: $0 [--execute]" >&2; exit 2 ;;
esac

AWS_ACCOUNT_ID="${AWS_ACCOUNT_ID:-}"
AWS_REGION="${AWS_REGION:-us-east-1}" # Default from preferences.json target_region
if [ -z "$AWS_ACCOUNT_ID" ]; then
  if [ "$DRY_RUN" = true ]; then
    AWS_ACCOUNT_ID="<AWS_ACCOUNT_ID>"
  else
    AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
  fi
fi
```

ECR image migration — GCR/Artifact Registry → ECR (**include ONLY if Fargate/ECS/EKS present**):

```bash
ECR_REGISTRY="${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"

# TODO: List container images from aws-design.json compute resources
IMAGES=(
  "gcr.io/project/image1:latest"
  # Add more images from your GCP container registry
)

for IMAGE in "${IMAGES[@]}"; do
  IMAGE_NAME=$(echo "$IMAGE" | rev | cut -d'/' -f1 | rev | cut -d':' -f1)
  IMAGE_TAG=$(echo "$IMAGE" | rev | cut -d':' -f1 | rev)

  if [ "$DRY_RUN" = true ]; then
    echo "[DRY RUN] Would migrate: $IMAGE → $ECR_REGISTRY/$IMAGE_NAME:$IMAGE_TAG"
  else
    echo "Creating ECR repository: $IMAGE_NAME"
    aws ecr create-repository --repository-name "$IMAGE_NAME" --region "$AWS_REGION" 2>/dev/null || true

    echo "Pulling from GCR: $IMAGE"
    docker pull "$IMAGE"

    echo "Tagging for ECR: $ECR_REGISTRY/$IMAGE_NAME:$IMAGE_TAG"
    docker tag "$IMAGE" "$ECR_REGISTRY/$IMAGE_NAME:$IMAGE_TAG"

    echo "Pushing to ECR..."
    aws ecr get-login-password --region "$AWS_REGION" | docker login --username AWS --password-stdin "$ECR_REGISTRY"
    docker push "$ECR_REGISTRY/$IMAGE_NAME:$IMAGE_TAG"
  fi
done
```

Elastic Beanstalk source deploy (**include ONLY if an EB environment is in `aws-design.json`**):

```bash
# EB builds the image from your Dockerfile at deploy time (Docker platform) or runs the app
# source directly (language platforms). No ECR push. One deploy per App Engine service → EB env.
# TODO: one entry per EB environment from aws-design.json (eb_application, eb_environment, source_service)
EB_APP="gcp-migration"            # aws_config.eb_application
EB_ENVS=(
  "default"                        # aws_config.eb_environment (one per source_service)
  # "worker"
)
EB_BUCKET="elasticbeanstalk-${AWS_REGION}-${AWS_ACCOUNT_ID}"

for EB_ENV in "${EB_ENVS[@]}"; do
  VERSION_LABEL="${EB_ENV}-$(date -u +%Y%m%d%H%M%S)"   # stamp at run time
  BUNDLE="/tmp/${EB_APP}-${EB_ENV}.zip"
  if [ "$DRY_RUN" = true ]; then
    echo "[DRY RUN] Would bundle ./${EB_ENV} (incl. Dockerfile), upload to s3://${EB_BUCKET}, and deploy version ${VERSION_LABEL} to ${EB_APP}/${EB_ENV}"
  else
    echo "Bundling source for ${EB_ENV} (must include Dockerfile for the Docker platform)..."
    ( cd "./${EB_ENV}" && zip -r "$BUNDLE" . -x '*.git*' )
    aws s3 cp "$BUNDLE" "s3://${EB_BUCKET}/${VERSION_LABEL}.zip" --region "$AWS_REGION"
    aws elasticbeanstalk create-application-version --application-name "$EB_APP" \
      --version-label "$VERSION_LABEL" \
      --source-bundle "S3Bucket=${EB_BUCKET},S3Key=${VERSION_LABEL}.zip" --region "$AWS_REGION"
    aws elasticbeanstalk update-environment --application-name "$EB_APP" \
      --environment-name "$EB_ENV" --version-label "$VERSION_LABEL" --region "$AWS_REGION"
  fi
done
```

Verification (always emitted; each line only reports on the sections you included):

```bash
echo "=== Verification ==="
# Include the next two lines only if the ECR section was emitted:
echo "Listing ECR repositories (Fargate/ECS/EKS)..."
if [ "$DRY_RUN" = false ]; then
  aws ecr describe-repositories --region "$AWS_REGION" --query 'repositories[].repositoryName' --output table
fi
# Include the next two lines only if the EB section was emitted:
echo "Listing Elastic Beanstalk environments..."
if [ "$DRY_RUN" = false ]; then
  aws elasticbeanstalk describe-environments --region "$AWS_REGION" --query 'Environments[].{Env:EnvironmentName,Status:Status,Health:Health}' --output table
fi
```
