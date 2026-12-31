# Generate Phase: 04-migrate-secrets.sh template

> Loaded by generate-artifacts-scripts.md Step 2 only when `has_secrets` is true. Step 1's flags and the Script Rules in that file apply here.

Copies named Key Vault secrets into AWS Secrets Manager. Dry-run must not read any secret
value or call `az`. At `--execute`, each value goes through a restricted file and never into
a shell variable, an argument, the log or the screen.

```bash
# Secrets migration: Azure Key Vault → AWS Secrets Manager
# Usage: ./04-migrate-secrets.sh [--execute]
# Inputs: KEY_VAULT_NAME, SECRET_NAMES (space-separated), AWS_REGION
# Run terraform apply first. Each SECRET_NAMES entry is both the Key Vault secret name and the
# AWS secret name: the infra fragment names each Secrets Manager secret exactly as its Key
# Vault secret (see the secret_names terraform output).
set -f # A * in SECRET_NAMES must never expand to file names in the caller's directory.
AWS_REGION="${AWS_REGION:-us-east-1}" # Replace the default with design_constraints.target_region.value.
KEY_VAULT_NAME="${KEY_VAULT_NAME:-}"
SECRET_NAMES="${SECRET_NAMES:-}"
SECRET_DIR=""
cleanup() { [ -z "$SECRET_DIR" ] || rm -rf "$SECRET_DIR"; }
trap cleanup EXIT
if [ "$DRY_RUN" = false ]; then
  missing=()
  for v in KEY_VAULT_NAME SECRET_NAMES; do
    [ -n "${!v:-}" ] || missing+=("$v")
  done
  if [ "${#missing[@]}" -gt 0 ]; then
    echo "Cannot execute — set these first (see MIGRATION_GUIDE.md): ${missing[*]}" >&2
    exit 1
  fi
  case "$AWS_REGION" in
    ""|*[!a-z0-9-]*) echo "AWS_REGION must look like us-east-1." >&2; exit 1 ;;
  esac
  for SECRET_NAME in $SECRET_NAMES; do
    case "$SECRET_NAME" in
      ""|-*|*[!a-zA-Z0-9/_+=.@-]*) echo "Unsupported secret name: $SECRET_NAME" >&2; exit 1 ;;
    esac
    # Secrets Manager adds a hyphen and six random characters to the ARN of a secret.
    case "$SECRET_NAME" in
      *-??????) echo "WARNING: $SECRET_NAME ends with a hyphen and six characters; searching for it by partial ARN can match the wrong secret." >&2 ;;
    esac
  done
fi
for SECRET_NAME in ${SECRET_NAMES:-<secret-name>}; do
  if [ "$DRY_RUN" = true ]; then
    log "[DRY RUN] Would copy Key Vault secret $SECRET_NAME to AWS Secrets Manager (value not read)."
  else
    SECRET_DIR=$(mktemp -d "${TMPDIR:-/tmp}/azure-migration-secret.XXXXXX")
    chmod 700 "$SECRET_DIR"
    SECRET_FILE="$SECRET_DIR/value"
    az keyvault secret download --vault-name "$KEY_VAULT_NAME" --name "$SECRET_NAME" --file "$SECRET_FILE" --encoding utf-8 >/dev/null
    chmod 600 "$SECRET_FILE"
    if aws secretsmanager describe-secret --region "$AWS_REGION" --secret-id "$SECRET_NAME" >/dev/null 2>&1; then
      aws secretsmanager put-secret-value --region "$AWS_REGION" --secret-id "$SECRET_NAME" \
        --secret-string "file://$SECRET_FILE" >/dev/null
    else
      aws secretsmanager create-secret --region "$AWS_REGION" --name "$SECRET_NAME" \
        --secret-string "file://$SECRET_FILE" \
        --tags Key=MigrationSource,Value=azure-key-vault >/dev/null
    fi
    rm -rf "$SECRET_DIR"
    SECRET_DIR=""
    log "Copied secret $SECRET_NAME"
  fi
done
echo "=== Verification ==="
if [ "$DRY_RUN" = false ]; then
  for SECRET_NAME in $SECRET_NAMES; do
    aws secretsmanager describe-secret --region "$AWS_REGION" --secret-id "$SECRET_NAME" >/dev/null
  done
  log "All listed secrets exist in Secrets Manager. Values were not compared."
fi
```

The operator must still check that each application reads the new secret by name. Key Vault
keys and certificates are not copied by this script; list them in the guide as manual work.

**Ordering with Terraform.** Run `terraform apply` first. Set each `SECRET_NAMES` entry to the
secret name from `terraform output secret_names`. The infra fragment names each Secrets
Manager secret exactly as its Key Vault secret, so one name serves both sides, and the script
writes a new version of that existing secret. The infra fragment's `aws_secretsmanager_secret_version` carries
`lifecycle { ignore_changes = [secret_string] }`, so the next `terraform apply` does not
restore the placeholder. Say so in the guide.

A secret name uses letters, digits and `/_+=.@-` (up to 512 characters), cannot start with
`-`, and should not end with a hyphen followed by six characters (for example `db-secret`):
Secrets Manager appends a hyphen and six random characters to a secret's ARN, so a name that
ends that way is confusing to find by partial ARN. The script rejects a leading `-` and warns
about the hyphen-and-six ending without stopping.
