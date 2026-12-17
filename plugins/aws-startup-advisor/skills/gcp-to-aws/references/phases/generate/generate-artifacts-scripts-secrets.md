# Generate Phase: 04-migrate-secrets.sh template

> Loaded by generate-artifacts-scripts.md Step 2 only when `has_secrets` is true. Step 1's flags and the Script Rules in that file apply here.

Migrate secrets from GCP Secret Manager to AWS Secrets Manager:

```bash
#!/usr/bin/env bash
set -euo pipefail

# Secrets migration: GCP Secret Manager → AWS Secrets Manager
# Usage: ./04-migrate-secrets.sh [--execute]

DRY_RUN=true
[ "$#" -le 1 ] || { echo "Usage: $0 [--execute]" >&2; exit 2; }
case "${1:-}" in
  "") ;;
  --execute) DRY_RUN=false ;;
  *) echo "Usage: $0 [--execute]" >&2; exit 2 ;;
esac

# TODO: List secrets to migrate
SECRETS=(
  "database-password"
  "api-key"
  # Add more secrets from your GCP project
)

for SECRET_NAME in "${SECRETS[@]}"; do
  if [ "$DRY_RUN" = true ]; then
    echo "[DRY RUN] Would migrate secret: $SECRET_NAME"
  else
    echo "Reading secret from GCP: $SECRET_NAME"
    # Write to a restricted temp file — avoids secret values appearing in shell
    # variables, process lists (ps aux), or shell history. Cleaned up on exit.
    TMPFILE=$(mktemp)
    chmod 600 "$TMPFILE"
    trap 'rm -f "$TMPFILE"' EXIT

    gcloud secrets versions access latest --secret="$SECRET_NAME" > "$TMPFILE"

    echo "Creating/updating secret in AWS: $SECRET_NAME"
    aws secretsmanager create-secret \
      --name "$SECRET_NAME" \
      --secret-string "file://$TMPFILE" \
      --tags Key=MigrationSource,Value=gcp-secret-manager 2>/dev/null || \
    aws secretsmanager put-secret-value \
      --secret-id "$SECRET_NAME" \
      --secret-string "file://$TMPFILE"

    rm -f "$TMPFILE"
    trap - EXIT
  fi
done

# Verification
echo "=== Verification ==="
if [ "$DRY_RUN" = false ]; then
  aws secretsmanager list-secrets --query 'SecretList[].Name' --output table
fi
```
