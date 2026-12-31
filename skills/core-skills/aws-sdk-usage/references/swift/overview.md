# Swift References

## Overview

Topic index for the AWS SDK for Swift (`aws-sdk-swift`). Before writing or changing SDK code, read every file whose condition applies. The paths in the second column are relative to the skill root; when the skill was loaded through `retrieve_skill`, pass that path as the `file` parameter.

| Read when | File |
|---|---|
| creating any service client or client config, choosing config parameters (region, FIPS, dual-stack, retries, endpoint, HTTP settings), or seeing a deprecation warning for a `<Service>ClientConfiguration` class | [`references/swift/clients.md`](clients.md) |
| giving a client credentials other than the default ones: static credentials obtained at runtime, or assuming an IAM role | [`references/swift/credentials.md`](credentials.md) |
| writing the async entry point, building request or model types, reading results that span several pages, or waiting for a resource to reach a state | [`references/swift/operations.md`](operations.md) |
| putting or getting S3 objects, listing buckets, or creating presigned S3 URLs | [`references/swift/s3.md`](s3.md) |
