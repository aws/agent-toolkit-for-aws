# Generate Phase: 03-migrate-containers.sh template

> Loaded by generate-artifacts-scripts.md Step 2 only when `has_containers` is true. Step 1's flags and the Script Rules in that file apply here.

Copies images from Azure Container Registry to Amazon ECR. The operator lists the images; a
script does not guess them.

```bash
# App migration: container images (ACR → ECR)
# Usage: ./03-migrate-containers.sh [--execute]
# Inputs: ACR_NAME, IMAGE_LIST (space-separated repository:tag), AWS_REGION, optional AWS_ACCOUNT_ID,
#         optional ACR_LOGIN_SERVER, optional IMAGE_PLATFORM (default linux/amd64)
set -f # A * in IMAGE_LIST must never expand to file names in the caller's directory.
AWS_REGION="${AWS_REGION:-us-east-1}" # Replace the default with design_constraints.target_region.value.
IMAGE_PLATFORM="${IMAGE_PLATFORM:-linux/amd64}"
ACR_NAME="${ACR_NAME:-}"
IMAGE_LIST="${IMAGE_LIST:-}"
AWS_ACCOUNT_ID="${AWS_ACCOUNT_ID:-}"
if [ "$DRY_RUN" = false ]; then
  missing=()
  for v in ACR_NAME IMAGE_LIST; do
    [ -n "${!v:-}" ] || missing+=("$v")
  done
  if [ "${#missing[@]}" -gt 0 ]; then
    echo "Cannot execute — set these first (see MIGRATION_GUIDE.md): ${missing[*]}" >&2
    exit 1
  fi
  case "$ACR_NAME" in
    *[!a-zA-Z0-9]*) echo "ACR_NAME must be the registry name only (letters and digits)." >&2; exit 1 ;;
  esac
  case "$AWS_REGION" in
    ""|*[!a-z0-9-]*) echo "AWS_REGION must look like us-east-1." >&2; exit 1 ;;
  esac
else
  AWS_ACCOUNT_ID="${AWS_ACCOUNT_ID:-<AWS_ACCOUNT_ID>}"
  ACR_NAME="${ACR_NAME:-<ACR_NAME>}"
  IMAGE_LIST="${IMAGE_LIST:-example/app:latest}" # preview value only
fi
# Validate the whole list before any login or copy, so a bad entry leaves nothing half copied.
failures=0
for IMAGE in $IMAGE_LIST; do
  case "$IMAGE" in
    *@*) echo "FAILED: $IMAGE uses a digest; use repository:tag." >&2; failures=$((failures + 1)) ;;
    *:*) ;;
    *) echo "FAILED: $IMAGE needs an explicit repository:tag." >&2; failures=$((failures + 1)) ;;
  esac
done
if [ "$failures" -gt 0 ]; then
  echo "Image list errors: $failures. Fix IMAGE_LIST and rerun." >&2
  exit 1
fi
if [ "$DRY_RUN" = false ] && [ -z "$AWS_ACCOUNT_ID" ]; then
  AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
fi
ACR_LOGIN_SERVER="${ACR_LOGIN_SERVER:-$ACR_NAME.azurecr.io}"
ECR_REGISTRY="${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"
if [ "$DRY_RUN" = false ]; then
  case "$AWS_ACCOUNT_ID" in
    ""|*[!0-9]*) echo "AWS_ACCOUNT_ID must be the 12-digit account ID." >&2; exit 1 ;;
  esac
  [ "${#AWS_ACCOUNT_ID}" -eq 12 ] || { echo "AWS_ACCOUNT_ID must be the 12-digit account ID." >&2; exit 1; }
  case "$ACR_LOGIN_SERVER" in
    ""|-*|*[!a-zA-Z0-9.-]*) echo "ACR_LOGIN_SERVER must be a registry host name such as myregistry.azurecr.io." >&2; exit 1 ;;
  esac
  case "$ACR_LOGIN_SERVER" in
    "$ACR_NAME".*) ;;
    *) echo "ACR_LOGIN_SERVER must start with $ACR_NAME. (the registry that az acr login signs in to)." >&2; exit 1 ;;
  esac
  case "$IMAGE_PLATFORM" in
    ""|-*|*[!a-z0-9/._-]*) echo "IMAGE_PLATFORM must look like linux/amd64." >&2; exit 1 ;;
  esac
fi
LOGGED_IN=false
cleanup() {
  if [ "$LOGGED_IN" = true ]; then
    docker logout "$ACR_LOGIN_SERVER" >/dev/null 2>&1 || true
    docker logout "$ECR_REGISTRY" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT
if [ "$DRY_RUN" = false ]; then
  LOGGED_IN=true
  az acr login --name "$ACR_NAME"
  aws ecr get-login-password --region "$AWS_REGION" | docker login --username AWS --password-stdin "$ECR_REGISTRY"
fi
for IMAGE in $IMAGE_LIST; do
  REPO="${IMAGE%:*}"
  TAG="${IMAGE##*:}"
  if [ "$DRY_RUN" = true ]; then
    log "[DRY RUN] Would copy $ACR_LOGIN_SERVER/$IMAGE to $ECR_REGISTRY/$REPO:$TAG"
  else
    if ! aws ecr describe-repositories --region "$AWS_REGION" --repository-names "$REPO" >/dev/null 2>&1; then
      aws ecr create-repository --region "$AWS_REGION" --repository-name "$REPO" \
        --image-scanning-configuration scanOnPush=true >/dev/null
    fi
    log "Copying $IMAGE"
    docker pull --platform "$IMAGE_PLATFORM" "$ACR_LOGIN_SERVER/$IMAGE"
    docker tag "$ACR_LOGIN_SERVER/$IMAGE" "$ECR_REGISTRY/$REPO:$TAG"
    docker push "$ECR_REGISTRY/$REPO:$TAG"
  fi
done
echo "=== Verification ==="
if [ "$DRY_RUN" = false ]; then
  for IMAGE in $IMAGE_LIST; do
    aws ecr describe-images --region "$AWS_REGION" --repository-name "${IMAGE%:*}" --image-ids "imageTag=${IMAGE##*:}" >/dev/null
  done
  log "All listed image tags are present in ECR (presence only; digests were not compared)."
fi
```

The script copies one platform of each image (`IMAGE_PLATFORM`, default `linux/amd64`, the
x86_64 default of this skill). It does not copy a multi-architecture manifest list: for that
the operator chooses a registry-to-registry copy tool that preserves the manifest list (for
example `skopeo copy --all` or `docker buildx imagetools create`; confirm the options in the
tool's current documentation). The script does not rewrite image references in the
application or in Terraform. Say all of this in the guide.

**Ordering with Terraform.** Run `terraform apply` first, then `03`. The script creates a
repository only when Terraform did not already create it. It signs out of both registries
when it exits.
