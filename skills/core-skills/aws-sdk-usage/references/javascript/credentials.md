# JavaScript v3: Credentials

## Contents

- [Overview](#overview)
- [Provider quick reference](#provider-quick-reference)
- [Assume role (STS)](#assume-role-sts)
- [Named profile](#named-profile)
- [Web identity and OIDC](#web-identity-and-oidc)
- [Cognito Identity Pool (browser and mobile)](#cognito-identity-pool-browser-and-mobile)
- [Custom chain](#custom-chain)
- [STS region priority](#sts-region-priority)

## Overview

All credential providers come from `@aws-sdk/credential-providers`. Credentials are resolved lazily and cached per client until about 5 minutes before they expire.

```js
// Default chain (environment, then shared ini files, then IMDS or ECS): use in most Node.js apps
const client = new S3Client({ credentials: fromNodeProviderChain() });
```

To share credentials between clients in several regions, see [`references/javascript/clients.md`](clients.md) ("Multiple regions").

## Provider quick reference

| Provider | Use case |
|---|---|
| `fromNodeProviderChain()` | Default Node.js chain (environment, shared ini files, IMDS or ECS) |
| `fromEnv()` | `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` environment variables |
| `fromIni()` | Profiles in `~/.aws/credentials` and `~/.aws/config` |
| `fromTemporaryCredentials()` | STS AssumeRole |
| `fromWebToken()` | STS AssumeRoleWithWebIdentity (OIDC) |
| `fromTokenFile()` | OIDC token file (EKS IRSA); reads `AWS_WEB_IDENTITY_TOKEN_FILE` and `AWS_ROLE_ARN` |
| `fromSSO()` | AWS IAM Identity Center (SSO) |
| `fromCognitoIdentityPool()` | Browser or mobile: Cognito Identity Pool |
| `fromInstanceMetadata()` | EC2 instance profile (IMDSv1 or IMDSv2) |
| `fromContainerMetadata()` | ECS task role |
| `fromHttp()` | Custom HTTP credential endpoint |
| `createCredentialChain()` | Custom fallback chain |

## Assume role (STS)

`fromTemporaryCredentials` is the provider for STS AssumeRole:

```js
import { fromTemporaryCredentials } from "@aws-sdk/credential-providers";

const client = new S3Client({
  credentials: fromTemporaryCredentials({
    params: {
      RoleArn: "arn:aws:iam::123456789012:role/MyRole",
      RoleSessionName: "my-session", // optional, generated if omitted
      DurationSeconds: 3600,         // optional
    },
    // clientConfig: { region: "us-east-1" } // override the STS region if needed
  }),
});
```

Chained role assumption:

```js
credentials: fromTemporaryCredentials({
  masterCredentials: fromTemporaryCredentials({
    params: { RoleArn: "arn:aws:iam::123456789012:role/RoleA" },
  }),
  params: { RoleArn: "arn:aws:iam::123456789012:role/RoleB" },
})
```

## Named profile

```js
// Simplest: sets the profile for both client config and credentials
const client = new S3Client({ profile: "my-profile" });

// Explicit: credentials only
import { fromIni } from "@aws-sdk/credential-providers";
const client = new S3Client({ credentials: fromIni({ profile: "my-profile" }) });
```

## Web identity and OIDC

```js
import { fromWebToken } from "@aws-sdk/credential-providers";

const client = new S3Client({
  credentials: fromWebToken({
    roleArn: "arn:aws:iam::123456789012:role/MyRole",
    webIdentityToken: await getTokenFromIdP(),
    roleSessionName: "session", // optional
  }),
});
```

## Cognito Identity Pool (browser and mobile)

```js
import { fromCognitoIdentityPool } from "@aws-sdk/credential-providers";

const client = new S3Client({
  region: "us-east-1",
  credentials: fromCognitoIdentityPool({
    identityPoolId: "us-east-1:1699ebc0-7900-4099-b910-2df94f52a030",
    logins: { "accounts.google.com": googleIdToken }, // optional, for authenticated identities
  }),
});
```

## Custom chain

```js
import { createCredentialChain, fromEnv, fromIni } from "@aws-sdk/credential-providers";

const client = new S3Client({
  credentials: createCredentialChain(fromEnv(), fromIni({ profile: "fallback" })),
});
```

## STS region priority

When a credential provider calls STS internally, it resolves the STS region in this order:

1. `clientConfig.region` passed to the provider.
2. The profile region, if the provider is resolving from the config file. This beats `AWS_REGION`.
3. The region of the outer client (the client the credentials are attached to).
4. The `AWS_REGION` environment variable.
5. The profile region, if the provider is not resolving from the config file. This is lower than `AWS_REGION`.
6. `us-east-1` as the fallback.

To pin the STS region explicitly:

```js
fromTemporaryCredentials({
  params: { RoleArn: "..." },
  clientConfig: { region: "us-east-1" },
})
```
