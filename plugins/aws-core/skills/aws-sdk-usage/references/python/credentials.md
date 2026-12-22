# Python: Credentials, Profiles, and Sessions

## Contents

- [Overview](#overview)
- [Default credential chain](#default-credential-chain)
- [Sessions](#sessions)
- [Named profiles](#named-profiles)
- [Assume role with STS](#assume-role-with-sts)
- [Chained role assumption](#chained-role-assumption)
- [Environment variables](#environment-variables)
- [Check which identity is in use](#check-which-identity-is-in-use)

## Overview

How Boto3 finds credentials, and how to use profiles, sessions, and assumed roles. In most cases, let the default chain resolve credentials rather than passing them in code.

## Default credential chain

Boto3 resolves credentials in this order:

1. Explicit `aws_access_key_id` and `aws_secret_access_key` passed to `Session()` or `client()`
2. `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and `AWS_SESSION_TOKEN` environment variables
3. Assume role (`role_arn` with `source_profile` or `credential_source` in the active profile)
4. Web identity token (EKS IRSA through `AWS_WEB_IDENTITY_TOKEN_FILE` and `AWS_ROLE_ARN`, or `web_identity_token_file` in the profile)
5. SSO credentials (IAM Identity Center profile; token from `aws sso login`)
6. `~/.aws/credentials` file (default or named profile)
7. Login session (`login_session` in the profile); requires installing `botocore[crt]`
8. Credential process (`credential_process` in the profile)
9. `~/.aws/config` file (static keys in the profile)
10. Legacy boto config (`BOTO_CONFIG`, `~/.boto`, `/etc/boto.cfg`)
11. Container credentials: ECS task role or EKS Pod Identity (`AWS_CONTAINER_CREDENTIALS_RELATIVE_URI` or `AWS_CONTAINER_CREDENTIALS_FULL_URI`)
12. EC2 instance metadata (IMDS)

## Sessions

`boto3.client()` and `boto3.resource()` share one default session. An explicit `boto3.Session` isolates credentials and config. Use explicit sessions when you need several credential sets or profiles in the same process:

```python
import boto3

# Multiple sessions for cross-account access
dev = boto3.Session(profile_name="dev")
prod = boto3.Session(profile_name="prod")
dev_s3 = dev.client("s3")
prod_s3 = prod.client("s3")
```

## Named profiles

```python
# Use a profile from ~/.aws/credentials or ~/.aws/config
session = boto3.Session(profile_name="my-profile")
client = session.client("s3")

# Or set it through the environment
# AWS_PROFILE=my-profile
```

## Assume role with STS

```python
import boto3

# Assume a role and create a client with the temporary credentials
sts = boto3.client("sts")
response = sts.assume_role(
    RoleArn="arn:aws:iam::123456789012:role/MyRole",
    RoleSessionName="my-session",
    DurationSeconds=3600,
)
creds = response["Credentials"]

client = boto3.client(
    "s3",
    aws_access_key_id=creds["AccessKeyId"],
    aws_secret_access_key=creds["SecretAccessKey"],
    aws_session_token=creds["SessionToken"],
)
```

These credentials do not refresh. For automatic refresh when the assumed role expires, use a profile with `role_arn` in `~/.aws/config`:

```ini
[profile cross-account]
role_arn = arn:aws:iam::123456789012:role/MyRole
source_profile = default
```

```python
session = boto3.Session(profile_name="cross-account")
client = session.client("s3")  # credentials refresh automatically
```

## Chained role assumption

```ini
# ~/.aws/config
[profile role-a]
role_arn = arn:aws:iam::111111111111:role/RoleA
source_profile = default

[profile role-b]
role_arn = arn:aws:iam::222222222222:role/RoleB
source_profile = role-a
```

## Environment variables

| Variable | Purpose |
|---|---|
| `AWS_ACCESS_KEY_ID` | Access key |
| `AWS_SECRET_ACCESS_KEY` | Secret key |
| `AWS_SESSION_TOKEN` | Session token (temporary credentials) |
| `AWS_DEFAULT_REGION` | Default region |
| `AWS_PROFILE` | Named profile |
| `AWS_ROLE_ARN` | Role ARN for web identity |
| `AWS_WEB_IDENTITY_TOKEN_FILE` | Path to the OIDC token file (EKS) |
| `AWS_CONFIG_FILE` | Override the config file path |
| `AWS_SHARED_CREDENTIALS_FILE` | Override the credentials file path |

## Check which identity is in use

```python
sts = boto3.client("sts")
identity = sts.get_caller_identity()
print(identity["Account"], identity["Arn"])
```
