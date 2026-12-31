---
key: s3control
name: Amazon S3 account-level settings
kind: other
modes: not_available
---

Not usable for a preview. In the check below, the request put the account ID in the host name, which did not resolve against the emulator's address.

Verified by hand: v1.0.1325: `aws_s3_account_public_access_block` failed with "no such host".

## Limits

- Almost every published test fails. Expect these Terraform resources not to apply; the rehearsal reports the status it actually observed.
