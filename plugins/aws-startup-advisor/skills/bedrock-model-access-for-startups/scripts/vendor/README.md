# Bundled AWS SDK for JavaScript v3

`aws-sdk.js` is the part of the AWS SDK for JavaScript v3 the skill uses, bundled into one file for
Node.js 18 or later (295 KB, minified). The skill's scripts load it from here; founders never
download or install anything. It is generated: don't edit it by hand. Its SHA-256 is
`22d735cba6a162539018f74f94597e759ff2895572cc75e96e7c50497b97860c`.

The skill uses it to:

- find credentials through the standard AWS credential chain, the same one the AWS CLI, SDKs and CDK use:
  profiles in the shared config and credentials files (static keys, `credential_process`, IAM Identity
  Center with `sso_session` or `sso_start_url`, `aws login` sessions, `role_arn` with `source_profile` or
  `credential_source`, and web identity), and environment credentials (access keys, web identity and
  container credentials)
- call AWS STS GetCallerIdentity, which needs no permissions, to learn which account each one signs in to
- sign the Startup Advisor API call with SigV4 (`startup_advisor_api.js`)

Built from `@aws-sdk/credential-providers` 3.1164.0, `@aws-sdk/client-sts` 3.1164.0, `@smithy/shared-ini-file-loader` 4.7.2, with esbuild 0.28.2 (`--bundle --platform=node --target=node18 --format=cjs --minify --legal-comments=eof --main-fields=module,main`). The exact version of
every package in the bundle:

| Package | Version |
|---|---|
| `@aws-sdk/client-sts` | 3.1164.0 |
| `@aws-sdk/core` | 3.980.1 |
| `@aws-sdk/credential-provider-env` | 3.972.82 |
| `@aws-sdk/credential-provider-http` | 3.972.84 |
| `@aws-sdk/credential-provider-ini` | 3.973.27 |
| `@aws-sdk/credential-provider-login` | 3.972.89 |
| `@aws-sdk/credential-provider-node` | 3.972.94 |
| `@aws-sdk/credential-provider-process` | 3.972.82 |
| `@aws-sdk/credential-provider-sso` | 3.973.26 |
| `@aws-sdk/credential-provider-web-identity` | 3.972.88 |
| `@aws-sdk/credential-providers` | 3.1164.0 |
| `@aws-sdk/nested-clients` | 3.998.1 |
| `@aws-sdk/signature-v4-multi-region` | 3.996.51 |
| `@aws-sdk/token-providers` | 3.1164.0 |
| `@aws-sdk/xml-builder` | 3.972.42 |
| `@aws/lambda-invoke-store` | 0.3.0 |
| `@smithy/core` | 3.39.0 |
| `@smithy/credential-provider-imds` | 4.5.2 |
| `@smithy/node-http-handler` | 4.14.2 |
| `@smithy/shared-ini-file-loader` | 4.7.2 |
| `@smithy/signature-v4` | 5.7.5 |
| `@smithy/types` | 4.20.0 |

`versions.json` has the same versions, the whole dependency tree and the bundle's SHA-256.

## Rebuild

To check this file, rebuild it with Node.js and npm in a new, empty folder outside the repository. Copy
`versions.json` there first. This writes the folder's `package.json`, pinning every package in the bundle to
its version in `versions.json`, then installs them with no install scripts and checks their registry
signatures:

```bash
node -e "
const v = require('./versions.json');
const top = Object.assign({}, v.packages, v.tools);
const overrides = Object.fromEntries(Object.entries(v.resolved).filter(([name]) => !(name in top)));
require('fs').writeFileSync('package.json', JSON.stringify({ private: true, dependencies: v.packages, devDependencies: v.tools, overrides }, null, 2));
"
npm install --ignore-scripts
npm audit signatures
node node_modules/esbuild/install.js
```

Write this `entry.mjs`, which exports everything the skill uses and nothing else:

```js
export { STSClient, GetCallerIdentityCommand } from '@aws-sdk/client-sts';
export { fromEnv, fromIni, fromTokenFile, fromHttp } from '@aws-sdk/credential-providers';
export { parseKnownFiles } from '@smithy/shared-ini-file-loader';
export { SignatureV4 } from '@smithy/signature-v4';
export { Sha256 } from '@smithy/core/checksum';
export { HttpRequest } from '@smithy/core/protocols';
export { NodeHttpHandler, streamCollector } from '@smithy/node-http-handler';
```

Then bundle it. The SHA-256 must be the one at the top of this file:

```bash
npx esbuild entry.mjs --bundle --platform=node --target=node18 --format=cjs --minify --legal-comments=eof --main-fields=module,main --outfile=aws-sdk.js
shasum -a 256 aws-sdk.js
```

Without the pinned versions, npm installs the newest patch versions of the packages the three above depend
on, and the hash differs.

To update the bundle, raise the versions in `versions.json`, rebuild the same way, review every version that
changed, and replace `aws-sdk.js`, `versions.json`, the table above and the SHA-256 at the top of this file
together. Update at least once a quarter, and right away for a security fix in a bundled package.

## AWS CLI public key

`aws-cli-public-key.asc` is the AWS CLI team's PGP public key, which signs the AWS CLI's Linux installers. It's
copied exactly from AWS's guide "Installing or updating to the latest version of the AWS CLI" (Linux, "Using
Command line installer", step 2, "(Optional) Verifying the integrity of your downloaded zip file"):
https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html

| | |
|---|---|
| User ID | AWS CLI Team <aws-cli@amazon.com> |
| Key ID | `A6310ACC4672475C` |
| Fingerprint | `FB5D B77F D5C1 18B8 0511  ADA8 A631 0ACC 4672 475C` |
| Created | 2019-09-18 |
| Expires | 2027-07-01 |

On Linux, the skill's command to install or update the AWS CLI (`installCommand()` in `aws_signin.js`)
follows those steps: it downloads the installer and its `.sig`, imports this key into a new GnuPG home in
its temporary folder (never the founder's own keyring), and installs only if gpg reports a good signature
from this fingerprint. It stops, installing nothing, if gpg isn't installed or the check fails. AWS's
macOS (`.pkg`) and Windows (`.msi`) installers are signed too, and the operating system's installer checks
their signatures, so the skill adds no check there.

When AWS publishes a new key or extends this one's expiry, replace the file with the key from the guide and
update its expiry and fingerprint here and in `aws_signin.js`.

## License

The AWS SDK for JavaScript v3 and Smithy TypeScript are licensed under the Apache License, Version 2.0.
See `LICENSE` and `NOTICE`.
