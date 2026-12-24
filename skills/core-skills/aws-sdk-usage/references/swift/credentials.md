# Swift: Credential Identity Resolvers

## Overview

A client gets its credentials from a credential identity resolver, passed as `awsCredentialIdentityResolver:` in the client config (see the Swift clients reference for the parameter order). The resolver types are in `AWSSDKIdentity`; `import AWSSDKIdentity` is enough, and `SmithyIdentity` does not need to be imported.

## Static credentials

Use a static resolver only for credentials the application obtains at runtime. Never write access keys or secret keys in source.

```swift
import AWSSDKIdentity

// accessKey and secret come from where the app obtained them at runtime, never from literals in source
func staticResolver(accessKey: String, secret: String) -> StaticAWSCredentialIdentityResolver {
    let creds = AWSCredentialIdentity(accessKey: accessKey, secret: secret)
    return StaticAWSCredentialIdentityResolver(creds)
}
```

## Assume a role

`STSAssumeRoleAWSCredentialIdentityResolver` requires an underlying resolver, which supplies the credentials used to call STS. `DefaultAWSCredentialIdentityResolverChain()` does not throw, so it needs no `try`.

```swift
import AWSSDKIdentity

let underlying = DefaultAWSCredentialIdentityResolverChain()
let resolver = try STSAssumeRoleAWSCredentialIdentityResolver(
    awsCredentialIdentityResolver: underlying,
    roleArn: "arn:aws:iam::123456789012:role/MyRole",
    sessionName: "session-name"
)
```

## Use a resolver in a config

```swift
let config = try await S3Client.S3ClientConfig(
    awsCredentialIdentityResolver: resolver,
    region: "us-west-2"
)
let client = S3Client(config: config)
```
