# Quota Headroom Check

Shared rules for the three checks that read quota headroom before work starts:
`model-deployment/references/endpoint-quota.md` (a new endpoint),
`training-jobs/references/training-quota.md` (a training job), and
`model-evaluation/references/evaluation-quota.md` (an evaluation whose candidate the service hosts).
Each of those references gives its script, its command, and what to do with the result. This file
gives what the three have in common.

## What a Check Reads

Headroom is a quota minus what the account has in use against it. A quota of more than 0 that is all
in use has no headroom.

A quota is permission to launch. It is not capacity: work whose quotas fit can still wait or fail
for capacity. Never tell the user that the account has capacity, or that an instance type is
available.

## Run the Script

- Each command runs from the `aws-ai-ml/references/` directory.
- Each script is read-only. Its reference lists the actions that it calls.
- Each script imports `boto3`. Its reference gives the lowest release that can do the count. With an
  older release, a response can lack a field that the count reads. The script then stops the count
  and reads the usage metric instead.
- When `sdk-getting-started` ran in this conversation, run the script with `python` in place of
  `python3`. That environment has the `boto3` release that the SageMaker Python SDK installs. At
  the SDK baseline of that reference, that release is new enough for each count.

## Read a Row

Each quota of a result is one row. A row has these fields, or only the ones that its reference
names:

- `quota_name` and `quota_code`: the quota, as Service Quotas names it.
- `quota`: its value.
- `in_use`: what the account has in use against it.
- `headroom`: `quota` minus `in_use`, never less than 0.
- `fits`: true when the headroom covers what the work asks for.
- `increase_to`, only on a row that does not fit: the lowest quota value that fits.

A null field of a row is a value that the script could not read. It is never 0.

- **A null `fits`:** the script could not read the `quota` or the `in_use` of the row. The `detail`
  of the row, or of `usage`, quotes the error. Run the check one more time after a short wait. When
  `fits` is still null, report the row as could not check, with the error.
- **A false `fits` with a null `in_use`:** the quota alone is less than what the work asks for. Its
  `increase_to` is then the lowest value that can fit, not a value that is sure to fit.

If the script exits non-zero or prints no JSON, quote its error, and report each quota as could not
check.

## Where `in_use` Comes From

`usage` says where `in_use` came from. Its `source` names a count when the script counted the live
resources itself. A `source` of `usage_metric` means that the count failed, and that the script read
the CloudWatch usage metric of each quota instead. The newest value of that metric can be more than
an hour old, and `as_of` is its time. Tell the user that those numbers are from CloudWatch as of
`as_of`, and that they can lag. A null `as_of` means that the metric had no value in the window
that the script reads. The script then reports nothing in use.

A null `source` means that no source gave `in_use`, with the error in `detail`.
