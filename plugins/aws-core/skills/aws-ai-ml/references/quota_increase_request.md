# Quota Increase Request

Shared procedure for a request to AWS to raise one SageMaker quota. The reference that sends the
agent here gives the quota, the desired value, and the region. It gives the quota by its `QuotaCode`
or by its name.

## Prerequisites

- The procedure calls `servicequotas:ListRequestedServiceQuotaChangeHistoryByQuota`,
  `servicequotas:RequestServiceQuotaIncrease` and `servicequotas:GetRequestedServiceQuotaChange`.
  For a quota given by its name, it also calls `servicequotas:ListServiceQuotas` and
  `servicequotas:ListAWSDefaultServiceQuotas`.

## Step 1: Read the Open Requests

For a quota given by its name, read its `QuotaCode` and its value first:

`aws service-quotas list-service-quotas --service-code sagemaker --region <region> --query "Quotas[?QuotaName=='<quota-name>'].[QuotaCode, Value]"`

If the query returns nothing, run it on `aws service-quotas list-aws-default-service-quotas` instead.

Then read the open requests for the quota:

`aws service-quotas list-requested-service-quota-change-history-by-quota --service-code sagemaker --quota-code <quota-code> --region <region> --query "RequestedQuotas[?Status=='PENDING' || Status=='CASE_OPENED'].[Id, DesiredValue, Created, Status]"`

When a request is open, tell the user its `Id`, value and date, and do not send another. If the read
fails, quote the error, and say that the read did not rule out an open request.

## Step 2: Get the Approval

Each offer of the increase names the quota, its value at this time, and the desired value. It also
gives these facts:

- The request costs nothing by itself.
- AWS reviews the request, and the approval can take time.
- The user cannot withdraw a request after the agent sends it.
- After an increase, a launch can still wait or fail for capacity (§ What a Check Reads of
  `quota_headroom_check.md`).

⏸ Wait for the user to approve the request. A choice of the increase, in a question that gave these
facts, is that approval.

## Step 3: Send the Request

`aws service-quotas request-service-quota-increase --service-code sagemaker --quota-code <quota-code> --desired-value <desired-value> --region <region>`

Tell the user the request `Id` it returns and the time of the request. When the work has a project
directory, record the approval by running the writer (`directory-management/overview.md` § Run
Log). `<n>` is the loop iteration of the work, or 0 outside a loop:

`run_log.py write --project-dir <project-dir> --kind approval --step quota-increase-request --iteration <n> --status approved --field quota_code='"<quota-code>"' --field desired_value=<desired-value> --field region='"<region>"' --field request_id='"<request-id>"'`

Then end the turn. Check later with
`aws service-quotas get-requested-service-quota-change --request-id <request-id> --region <region> --query RequestedQuota.Status`.

- **`APPROVED`:** read the quota again before the work that waited for it. AWS can approve less
  than the requested value.
- **`DENIED`, `NOT_APPROVED` or `INVALID_REQUEST`:** tell the user that Service Quotas did not
  approve the request, and that AWS Support has the details.
- **`CASE_CLOSED`:** read the quota again. The support case of the request has its result.

If the request fails, quote the error. For `AccessDeniedException`, the user can send the request
from the Service Quotas console instead.
