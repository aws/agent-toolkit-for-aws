# Asynchronous Inference on a SageMaker Endpoint

The endpoint configuration sets the one mode of an endpoint: real-time (`InvokeEndpoint`) or asynchronous (`InvokeEndpointAsync`). This reference gives the mode that a request fits and the mode that an endpoint has. It gives the request and result steps of an asynchronous endpoint. It also deploys a JumpStart base model to an asynchronous endpoint.

The S3 names of this reference:

- **Input location:** the S3 URI of the request object, which holds one request (`InputLocation`).
- **Output location** and **failure location:** the S3 URI of the result object of that request, and of its failure object (`OutputLocation`, `FailureLocation`). SageMaker writes one of the two objects.
- **Output path** and **failure path:** the prefixes of the endpoint configuration that get those objects (`S3OutputPath`, `S3FailurePath`).
- **Input prefix:** the bucket or prefix that gets the request objects.
- **S3 prefix** (`<s3_uri>`): the prefix of a deployment from this reference. It holds the input prefix, the output path, and the failure path.

## Prerequisites

- The code templates run in the `sdk-getting-started` environment.
- The caller has `sagemaker:DescribeEndpoint` and `sagemaker:InvokeEndpointAsync` on the endpoint, and `s3:PutObject` on the input prefix. The endpoint list of Step 1 uses `sagemaker:ListEndpoints`, and the request lookup of Step 3 uses `logs:FilterLogEvents`.
- The caller has `s3:ListBucket` and `s3:GetObject` on the output path and the failure path.
- The execution role of the endpoint has `s3:GetObject` on the input prefix. It has `s3:PutObject` on the output path and the failure path.

## Real-Time or Asynchronous

|                      | Real-time endpoint                                   | Asynchronous endpoint                             |
| -------------------- | ---------------------------------------------------- | ------------------------------------------------- |
| API                  | `InvokeEndpoint`, `InvokeEndpointWithResponseStream` | `InvokeEndpointAsync`                             |
| Time for one request | 60 seconds, and more for a streamed response         | 1 hour maximum                                    |
| Request body         | In the API call                                      | An object in S3 (`InputLocation`)                 |
| Result               | In the API response                                  | An object in S3 (`OutputLocation`), after a queue |

[Inference options](https://docs.aws.amazon.com/sagemaker/latest/dg/deploy-model-options.html) gives the time and size limits of each mode, and they can change.

The agent determines the mode from the request, not from the model family:

- **Asynchronous is necessary** when one request can run for more than 60 seconds and its response does not stream. It is also necessary when the request body is larger than the real-time limit. Protein structure prediction, video generation, and long audio are such requests.
- **The real-time error** for such a request is `ModelError` (`Your invocation timed out while waiting for a response from container`). No setting extends that limit.
- **Asynchronous fits** when no caller waits for the answer: work in a queue, or bursts with idle time between them.
- **Real-time is correct** when a caller waits for the answer (a chat reply) or the response streams.
- **Real-time is the only mode** for a request to an inference component (a Multi-Adapter Endpoint) or to one named variant. `InvokeEndpointAsync` has no `InferenceComponentName` and no `TargetVariant`. A shadow test runs only on a real-time endpoint: [Shadow tests](https://docs.aws.amazon.com/sagemaker/latest/dg/shadow-tests.html) lists asynchronous inference as incompatible.
- **A chat reply that stops at 60 seconds** stays real-time. Use a streamed response (`InvokeEndpointWithResponseStream`) or a lower output-token limit.
- **A real-time endpoint that gets such requests** keeps its mode, because the endpoint configuration holds it. For a JumpStart base model, offer a new asynchronous endpoint (§ _Deploy a JumpStart Base Model to an Asynchronous Endpoint_). A change of the existing endpoint is in Out of Scope.

`model-selection/scripts/get_model_details.py` reports `async_inference_recommended` for a JumpStart model. The value is `true` when a demo notebook title of the model names an asynchronous deployment. It is also `true` when the model card names the asynchronous API. The Hub document has no field for the mode, so the value is a hint. `true` does not show that a request runs for more than 60 seconds. `false` does not show that each request finishes in 60 seconds.

## Step 1: Read the Mode of the Endpoint

The endpoint name comes from the conversation, or from the deployment's run-log entry. The region is the session region (the Region rule of `../../../SKILL.md`). When the endpoint name is still unknown, run `aws sagemaker list-endpoints --region <region> --query "Endpoints[].EndpointName"`, and ask the user to choose one name.

⏸ Wait for the user to choose the endpoint, when the list was necessary.

Run `aws sagemaker describe-endpoint --endpoint-name <endpoint-name> --region <region> --query "[EndpointStatus, AsyncInferenceConfig]"`.

- `AsyncInferenceConfig` is `null`: the endpoint is real-time. Send it `InvokeEndpoint` requests, as the pathway reference that deployed it shows.
- `AsyncInferenceConfig` is set: the endpoint is asynchronous. Continue at Step 2.

On an asynchronous endpoint, `OutputConfig` holds `S3OutputPath` (the output path) and `S3FailurePath` (the failure path, absent on some endpoints). It also holds `NotificationConfig` (its Amazon SNS topics, if it has them).

Do not take the mode from the endpoint name or the model. The endpoint configuration holds the mode, and no request setting changes it.

A request through the API of the other mode fails with `ValidationError`. The message is `Endpoint <endpoint-name> does not support this inference type.` Read the mode, then use its API.

## Step 2: Send a Request

A request of this reference has its body in an S3 object, the input location. A request has these values:

- **Request body, content type, and `CustomAttributes`:** from the user. They are the values of a real-time request to the same container. For a JumpStart model, `example_payload` in the `get_model_details.py` output is an example of the three.
- **Input prefix:** a bucket or prefix that the execution role of the endpoint can read. The input location is a new key below it for each request. Thus a later request does not replace one that waits in the queue. The default has `input` in place of the last part of the output path of the endpoint. For `s3://<bucket>/<prefix>/output`, the default is `s3://<bucket>/<prefix>/input`. For a path with no prefix, it is `s3://<bucket>/input`.
- **Invocation timeout:** `InvocationTimeoutSeconds`, the time that the container has for the request. The default here is 3600, the maximum. A request that sets none gets 900 seconds. [`InvokeEndpointAsync`](https://docs.aws.amazon.com/sagemaker/latest/APIReference/API_runtime_InvokeEndpointAsync.html) gives that value, and it can change.
- **Wait:** a request can run for one hour, so the wait for the result is a choice of the user. Recommend the submission only, and confirm it in the summary below. Step 3 then reads the result on a later turn. In the same summary, offer the wait for the result as the alternative.

**The user asks how to call the endpoint.** Give the two commands of § _Commands_. Give the result steps of Step 3 too. Send no request. For Python code, § _Confirm the Request_ applies.

### Confirm the Request

The user wants code, or asks the agent to send the request. Show one summary, and get the approval of the user, before the code and before the upload. Do this also when the user asks for the code outright: the code uses each value below, and the wait is a choice of the user. The summary states:

- The endpoint, and the content type and the size of the request.
- The input prefix and the invocation timeout.
- The wait: the submission only, with the wait for the result as the alternative.
- The cost: the request runs on a billed endpoint. The request and result objects stay in S3, and bill as storage, until the user deletes them.
- For code: the output mode, and who runs the code. These are the mode question and the run question of `code_output_guide.md`. The summary holds the two, so do not ask them again after the code.

⏸ Wait for the user to approve the summary before the code and before the upload.

### Code

After the approval, generate the code from `../code_templates/invoke-async-endpoint.py`, in notebook mode or script mode. `code_output_guide.md` gives the output rules. The code goes in the project directory. When no project directory exists, set one up as `../../directory-management/overview.md` § _Project Setup_ says.

The cells of the template:

- **Cell 1**: Setup (installs nothing, because the SDK comes from `sdk-getting-started`)
- **Cell 2**: Configuration and validation
- **Cell 3**: Send the Request (reads the mode again, copies the request file to S3, calls `Endpoint.invoke_async`, and records the request in the run log)
- **Cell 4**: Wait for the Result (Step 3).

Cell 3 prints the input location, the inference ID, the output location, and the failure location. It also prints the `id` of the run-log entry of the request. With the submission only, Cell 4 does not wait. With `WAIT_FOR_ASYNC_RESULT = True`, Cell 4 waits for the result, for `WAIT_SECONDS` at most.

Its placeholders:

- `[REGION]` → the region of the endpoint (for example `us-west-2`)
- `[ENDPOINT_NAME]` → the name of the asynchronous endpoint (for example `protein-folding-async`)
- `[REQUEST_FILE]` → the local file that holds the request body in the form the container reads (for example `<project-dir>/request.json`). When the user gives the body as text, write it to this file first. In notebook mode, also add a `%%writefile` cell for this file, with that body, before Cell 2. The user can then read and change the body before Cell 3 uploads it.
- `[CONTENT_TYPE]` → the MIME type of that body (for example `application/json`)
- `[INPUT_S3_PREFIX]` → the input prefix, with no trailing slash (for example `s3://amzn-s3-demo-bucket/async-inference/input`)
- `[RESULT_DIR]` → the local directory for the result file (for example `<project-dir>/async-results`)
- `[PROJECT_DIR]` → the project directory, whose run log records the request (for example `/work/projects/protein-folding`)
- `[RUN_LOG_WRITER_DIR]` → the directory of the run-log writer, as `../../directory-management/overview.md` § _Run Log_ gives it (for example `<skill-root>/references/directory-management/scripts`)
- `[RUN_LOG_ITERATION]` → the loop iteration as an integer, which is 0 outside a loop (for example `0`)
- `CUSTOM_ATTRIBUTES` (a setting, not a placeholder) → `None`, or the `CustomAttributes` value that the container reads (for example `"route=/v1/videos/sync"`)
- `INVOCATION_TIMEOUT_SECONDS` (a setting) → the invocation timeout, 1 to 3600
- `WAIT_FOR_ASYNC_RESULT` (a setting) → `False` (the default) for the submission only, or `True` when the user chose the wait
- `WAIT_SECONDS` (a setting) → the longest wait of Cell 4 in seconds, or `None` (the default) for the invocation timeout plus 300 seconds
- `POLL_SECONDS` (a setting) → the seconds between two reads of the output location and the failure location (15 by default).

Cell 3 puts each request below its own prefix in the input prefix.

### Commands

After the approval, the agent sends the request with these two commands:

1. `aws s3 cp <request-file> <input-location>`
2. `aws sagemaker-runtime invoke-endpoint-async --endpoint-name <endpoint-name> --input-location <input-location> --content-type <content-type> --invocation-timeout-seconds <seconds> --region <region>`.

Add `--custom-attributes <value>` when the container reads `CustomAttributes`.

## Step 3: Get the Result

`InvokeEndpointAsync` answers at once with HTTP 202. The answer is not the result. It holds `InferenceId`, `OutputLocation` (the output location), and `FailureLocation` (the failure location). An endpoint with no failure path gives no `FailureLocation`.

- **Record the request.** Cell 3 of the template records the request. After the two commands of Step 2, when a project directory exists, run the writer (`../../directory-management/overview.md` § _Run Log_): `python3 <skill-root>/references/directory-management/scripts/run_log.py write --project-dir <project-dir> --kind artifact --step async-inference-request --iteration <n> --status submitted --field endpoint_name='"<endpoint-name>"' --field inference_id='"<inference-id>"' --field input_location='"<input-location>"' --field output_location='"<output-location>"' --field failure_location='"<failure-location>"'`. The command prints the `id` of the entry. When the answer has no `FailureLocation`, give the field as `--field failure_location=null`.
- **Wait for one of two objects.** SageMaker writes the result to the output location, or the error of the model to the failure location. A wait on the output location alone does not end when the request fails. When the answer has no `FailureLocation`, stop the wait at the invocation timeout plus the expected time in the queue. Then find the request in the endpoint log group (**Find such a request** below).
- **With the template and the wait,** Cell 4 reads the output location and the failure location at the interval of `POLL_SECONDS`, and stops at `WAIT_SECONDS`. It records the result as a `completed` entry or a `failed` entry. The entry names the entry of the request in `request_entry`.
- **From a shell,** `aws s3 ls <output-location>` and `aws s3 ls <failure-location>` show which object exists. Leave the second command out when the answer has no `FailureLocation`. `aws s3 cp <output-location> <local-file>` copies the result.
- **Read the result before you report success.** The result object holds the response of the container, in its format (JSON text, an image, a video). A container can write an error document as its result.
- **Failure text.** The failure object can hold content of the request, because a container can copy the request into its error. Thus each template names the failure object and shows no text of it, and the run log does not hold the text. Report a failure with the failure location. When the user asks for the cause, say that the text can hold content of the request. Then read it with `aws s3 cp <failure-location> -`.
- **Result from a shell.** For a request with an entry, run the writer again when one object shows: `python3 <skill-root>/references/directory-management/scripts/run_log.py write --project-dir <project-dir> --kind artifact --step async-inference-request --iteration <n> --status <completed|failed> --field request_entry='"<entry-id>"'`. `<entry-id>` is the `id` of the entry of the request. For a `completed` entry, add `--field result_files='["<local-file>"]'`, with the file that `aws s3 cp` wrote.
- **Neither object.** A request can leave the output location and the failure location empty when it expires in the queue (`RequestTTLSeconds`). The same applies when SageMaker cannot read the request object or write the result. The last row of § _Queue and Health of an Asynchronous Endpoint_ gives the metric for each case.
- **Time in the queue.** A request that sets no `RequestTTLSeconds` expires after 6 hours in the queue. [`InvokeEndpointAsync`](https://docs.aws.amazon.com/sagemaker/latest/APIReference/API_runtime_InvokeEndpointAsync.html) gives that value, and it can change.
- **Find such a request** by its inference ID in the endpoint log group: `aws logs filter-log-events --log-group-name /aws/sagemaker/Endpoints/<endpoint-name> --filter-pattern '"<inference-id>"' --region <region>`. The request log is the log stream `<variant-name>/<instance-id>/data-log` ([Alarms and logs for asynchronous endpoints](https://docs.aws.amazon.com/sagemaker/latest/dg/async-inference-monitor.html)).
- **First request.** The first request after an instance starts can take minutes longer than later requests. The container loads the model in that time.
- **Notifications.** An endpoint with `NotificationConfig` topics also publishes each result to Amazon SNS.

When the user chose the submission only, stop after it. Tell the user the inference ID, the output location, the failure location, and the submission time.

To read the result later, take the output location and the failure location from the entry of the request. `python3 <skill-root>/references/directory-management/scripts/run_log.py list --project-dir <project-dir> --step async-inference-request` prints the entries of each request. A request has a `submitted` entry. A request with a known result also has a `completed` entry or a `failed` entry. That entry names the `submitted` entry in `request_entry`. For a request with no such entry, read the output location and the failure location again. Do not take a result from the conversation. Without an entry, list the output path and the failure path of the endpoint (Step 1).

## Queue and Health of an Asynchronous Endpoint

An asynchronous endpoint does not publish `Invocations`, `InvocationsPerInstance`, or `OverheadLatency`: [Alarms and logs for asynchronous endpoints](https://docs.aws.amazon.com/sagemaker/latest/dg/async-inference-monitor.html) names the three, and it lists each metric that such an endpoint publishes. An empty series for the three is not a defect. `endpoint-diagnostics` reads the metric series of a real-time endpoint. For the queue, read these `AWS/SageMaker` metrics. For example: `aws cloudwatch get-metric-statistics --namespace AWS/SageMaker --metric-name ApproximateBacklogSize --dimensions Name=EndpointName,Value=<endpoint-name> --start-time <start> --end-time <end> --period 60 --statistics Maximum --region <region>`.

| Question                                         | Metric (dimensions)                                                                                                          |
| ------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------- |
| How many requests wait or run?                   | `ApproximateBacklogSize` (`EndpointName`)                                                                                    |
| How old is the oldest request?                   | `ApproximateAgeOfOldestRequest` (`EndpointName`)                                                                             |
| Does a queue wait with no instance?              | `HasBacklogWithoutCapacity` (`EndpointName`)                                                                                 |
| How long does a request wait, and take in total? | `TimeInBacklog`, `TotalProcessingTime` (`EndpointName`, `VariantName`)                                                       |
| How many requests failed or expired?             | `InvocationFailures`, `ExpiredRequests`, `RequestDownloadFailures`, `ResponseUploadFailures` (`EndpointName`, `VariantName`) |

## Deploy a JumpStart Base Model to an Asynchronous Endpoint

Step 4 of `deploy-jumpstart-sagemaker.md` enters here when one of its conditions for an asynchronous endpoint holds. The pathway, its template, and its cells stay the same. The `async_inference` block of `CONFIG` selects the mode.

1. **Recommend the mode.** Recommend an asynchronous endpoint. The reason is the condition of Step 4 that holds. Confirm the mode in the Step 4 summary.
2. **Choose the S3 prefix.** `<s3_uri>/input` is the input prefix, `<s3_uri>/output` the output path, and `<s3_uri>/failure` the failure path. `<s3_uri>` is a prefix in a bucket, and never a bucket alone: the cleanup below deletes the objects of these three prefixes. Use a prefix that the user names. When the user names a bucket alone, add the prefix `async-inference/<endpoint-name>` to it. If the user names none, recommend `s3://sagemaker-<region>-<account-id>/async-inference/<endpoint-name>`. Confirm the S3 prefix in the Step 4 summary. The account ID comes from `aws sts get-caller-identity --query Account --output text`.
3. **Do the checks below.** Report the bucket check as in place or missing. Report the role check as likely in place or missing. Report a check whose command fails as could not check, and quote the error.
4. **Give the fix for a missing item** to the user to run themselves. Do not create the bucket, and do not change IAM.
5. **Set the block.** `CONFIG["async_inference"]` is `{"s3_uri": "<s3_uri>", "invocation_timeout_seconds": <seconds>}`. `s3_uri` has no trailing slash. `invocation_timeout_seconds` is the invocation timeout of the first request (Step 2). Recommend 3600, the maximum, and confirm it in the Step 4 summary.
6. **Set the wait of the first request.** A first request can run for one hour. Cell 6 sends the request and records it. Recommend the submission only (`WAIT_FOR_ASYNC_RESULT = False`, the default), and confirm it in the Step 4 summary. Cell 8 then does not wait, and Step 3 reads the result on a later turn. In the same summary, offer the wait as the alternative. With `WAIT_FOR_ASYNC_RESULT = True`, Cell 8 waits for the result, for `WAIT_SECONDS` at most (Step 2).
7. **Add the summary lines below** to the Step 4 summary.
8. **After the deployment,** tell the user what Cell 6 submitted: the inference ID, the output location, the failure location, and the submission time (`created_at` of the run-log entry of the request). With the submission only, say that the request is in the queue. Do not say that the endpoint answered before Step 3 reads a result. Give Steps 2 and 3, with the S3 prefix, as the way to call the endpoint and read that result.

If the user keeps a real-time endpoint, say that a request longer than the real-time limit fails. Then deploy what the user confirms.

When `async_inference_recommended` is `false`, say that the container keeps its own request timeout and payload limit. The asynchronous mode does not change them (Troubleshooting in Links).

With a reservation that `reserved-capacity.md` recorded, an asynchronous endpoint has no validated workflow (Out of Scope). Say so in the Step 4 summary.

Autoscaling of an asynchronous endpoint has no validated workflow (Out of Scope), and `../code_templates/endpoint-autoscaling.py` stops for such an endpoint. Thus add no autoscaling cells to the deployment. When the Step 4 summary has an autoscaling line, say so in that line. After the deployment, say so in place of the autoscaling offer of the Post-Deployment Summary.

The checks of item 3:

| Check                                                     | Command                                                                                                                                                                                                                                                                                 | Result                                                                                                |
| --------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| The bucket exists in this account                         | `aws s3api head-bucket --bucket <bucket> --expected-bucket-owner <account-id>`                                                                                                                                                                                                          | In place when the command exits 0                                                                     |
| The bucket policy, for the role check                     | `aws s3api get-bucket-policy --bucket <bucket> --query Policy --output text > <policy-file>`                                                                                                                                                                                            | No result of its own                                                                                  |
| The execution role can read and write below the S3 prefix | `aws iam simulate-principal-policy --policy-source-arn <role-arn> --action-names s3:GetObject s3:PutObject --resource-arns "arn:<partition>:s3:::<bucket>/<prefix>/*" --resource-policy file://<policy-file> --query "EvaluationResults[].[EvalActionName,EvalDecision]" --output text` | Likely in place when the two actions read `allowed`, and missing for `implicitDeny` or `explicitDeny` |

`<partition>` is the partition of the role ARN (`aws` in most regions). `<policy-file>` is a new temporary file (for example the path that `mktemp` prints). Delete it after the check.

The second command fails with `NoSuchBucketPolicy` for a bucket that has no policy. Then leave `--resource-policy` out of the third command. If the second command fails with a different error, leave the option out too. Then say that the role check did not read the bucket policy.

The role check reads the identity policies of the role and the bucket policy. It does not read the key policy of a bucket that encrypts with AWS KMS, and it sends no request context. Thus `allowed` reads as likely in place, not as in place. `implicitDeny` shows that no statement allows the action. `explicitDeny` shows that a statement denies it, in the bucket policy or in a policy of the role. A statement with a condition can deny the action in this check and allow the real request. Thus quote the decision with the result.

When the role cannot read a request or write a result, the request can leave no result object and no failure object. The last row of § _Queue and Health of an Asynchronous Endpoint_ gives the metrics that count those requests.

The first check also fails for a bucket that another account owns. Say so in the Step 4 summary, where the user confirms that bucket or names another prefix. The role check reads the bucket as a bucket of this account. Thus report the role check as could not check for a bucket that another account owns.

The fixes of item 4:

- For the bucket: `aws s3 mb s3://<bucket> --region <region>`.
- For the role: the S3 statement in [Complete the prerequisites](https://docs.aws.amazon.com/sagemaker/latest/dg/async-inference-create-endpoint-prerequisites.html), with its `Resource` set to the S3 prefix. That statement is the fix for `implicitDeny`. It does not undo an `explicitDeny`: for that result, the user changes the statement that denies, or names another prefix.

The summary lines of item 7:

- The target is an asynchronous endpoint, with the reason.
- Requests and results go through the S3 prefix. The objects there bill as storage, and they stay after the endpoint is deleted.
- The cleanup offer deletes each object below `<s3_uri>/input/`, `<s3_uri>/output/`, and `<s3_uri>/failure/`. That includes an object that other work puts there.
- The S3 checks, as item 3 reported them.
- The first request goes through S3. Cell 6 sends it, and Cell 8 does not wait for its result. Step 3 reads the result on a later turn. The alternative is the wait of item 6.
- The endpoint bills per instance-hour between requests too, until it is deleted.
- The prices that Step 4c of `../overview.md` shows are real-time hosting rates. The Price List publishes asynchronous inference apart from them.

After the deployment, model-quality monitoring of an asynchronous endpoint has no validated workflow (Out of Scope). Say so in place of the monitoring offer of Step 6b of `../overview.md`.

With the Cleanup of `deploy-jumpstart-sagemaker.md`, offer to delete the objects below the three prefixes that the deployment writes. Never offer a deletion of `<s3_uri>/` or of the bucket. Objects that the endpoint did not write can be there.

First run these three listings, which delete nothing:

1. `aws s3 ls <s3_uri>/input/ --recursive --summarize`
2. `aws s3 ls <s3_uri>/output/ --recursive --summarize`
3. `aws s3 ls <s3_uri>/failure/ --recursive --summarize`.

Show the user the object count and the total size of each listing. Destructive confirmation: the deletion removes each object that the three listings show. That includes an object that was below one of the prefixes before the deployment. The deletion is permanent, unless the bucket has versioning. The bucket and each object outside the three prefixes stay.

⏸ Wait for the user to confirm the deletion before a deletion command runs.

Then run these three commands:

1. `aws s3 rm <s3_uri>/input/ --recursive`
2. `aws s3 rm <s3_uri>/output/ --recursive`
3. `aws s3 rm <s3_uri>/failure/ --recursive`.

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- An asynchronous endpoint for a fine-tuned OSS or Nova model
- A change of an existing endpoint from real-time to asynchronous, or back
- Autoscaling of an asynchronous endpoint, which includes a scale to zero instances between requests
- Amazon SNS notifications for results (`NotificationConfig`), a KMS key for the result objects, and `MaxConcurrentInvocationsPerInstance`
- An inline request body (`Body` of `InvokeEndpointAsync`) in place of `InputLocation`
- An asynchronous endpoint on reserved capacity, or in another region after a capacity error
- Model-quality monitoring, alarms on the queue metrics, benchmarking, or an evaluation job on an asynchronous endpoint
- The price of an asynchronous endpoint (`../../pricing/overview.md` reads real-time hosting rates alone)
- Batch Transform and Serverless Inference.

## Links

- Asynchronous inference: https://docs.aws.amazon.com/sagemaker/latest/dg/async-inference.html
- `InvokeEndpointAsync`: https://docs.aws.amazon.com/sagemaker/latest/APIReference/API_runtime_InvokeEndpointAsync.html
- Autoscaling of an asynchronous endpoint: https://docs.aws.amazon.com/sagemaker/latest/dg/async-inference-autoscale.html
- Troubleshooting: https://docs.aws.amazon.com/sagemaker/latest/dg/async-inference-troubleshooting.html.
