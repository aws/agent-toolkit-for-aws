"""Find an endpoint that the SageMaker Python SDK deployed for a model.

For "does this model already run on an endpoint?" (references/shadow-test/start-workflow.md).

Usage:
    python3 model-deployment/scripts/find_model_endpoint.py --region <region>
        --model-source <model-package-arn | jumpstart-model-id>

Run it with the Python that sdk-getting-started installed the SageMaker Python SDK into. It is read-only. It
calls the SDK's sagemaker.serve.model_reuse.find_existing_sagemaker_endpoint(), which looks for an
endpoint whose sagemaker.amazonaws.com/model-source tag is the model source, with one Resource Groups
Tagging API call (tag:GetResources). If that call is denied or fails, the SDK lists the endpoints and
reads the tags of each one instead (sagemaker:ListEndpoints, sagemaker:ListTags). The SDK's deploy()
puts this tag on the endpoints it creates, so the lookup finds only endpoints that the SDK deployed.
The SDK then reads the status of the first endpoint it finds (sagemaker:DescribeEndpoint). It prints
one line:

- "endpoint: <name>": that endpoint serves the model. It is InService, or Updating, SystemUpdating or
  RollingBack, which still serve it. The SDK counts only InService, so the script reads the other
  three from the SDK's DescribeEndpoint call.
- "creating: <name>": that endpoint is Creating. The lookup does not wait for it.
- "none": no endpoint has the tag.
- "none: first tagged endpoint <name> is <status>": the first endpoint found has the tag but does not
  serve the model (for example, it is Failed or OutOfService). The lookup does not check other tagged
  endpoints.
- "not checked: <error code>": a call failed, so the answer is not known.
"""

import argparse
import os
import sys

os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")

# The statuses in which an endpoint still serves its model, other than InService: an update keeps the
# old configuration serving until it switches, maintenance changes no model, and a rollback returns
# to the previous configuration (DescribeEndpoint's EndpointStatus). The SDK reuses none of them.
_SERVING_STATUSES = ("Updating", "SystemUpdating", "RollingBack")


class _RecordingClient:
    """Passes each call to the SageMaker client, and keeps the errors that the calls raise and the last
    DescribeEndpoint response.

    find_existing_sagemaker_endpoint() logs the error of a failed call and returns None, as it does when
    no endpoint has the tag: the kept errors tell the two apart. DescribeEndpoint returns the endpoint's
    name as SageMaker keeps it; its ARN can have the name in lowercase.
    """

    def __init__(self, client):
        self._client = client
        self.errors = []
        self.described = None

    def __getattr__(self, name):
        attribute = getattr(self._client, name)
        if not callable(attribute):
            return attribute

        def call(*args, **kwargs):
            try:
                response = attribute(*args, **kwargs)
            except Exception as error:
                self.errors.append(error)
                raise
            if name == "describe_endpoint":
                self.described = response
            return response

        return call


def _endpoint_name(client, arn=None):
    """The endpoint's name as DescribeEndpoint returned it, else the last segment of its ARN."""
    return (client.described or {}).get("EndpointName") or (arn or "").rsplit("/", 1)[-1]


def _error_code(error):
    """The service's error code, or the exception class for a client-side botocore error."""
    response = getattr(error, "response", None)
    return (response or {}).get("Error", {}).get("Code") or type(error).__name__


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--region", required=True)
    parser.add_argument(
        "--model-source",
        required=True,
        metavar="MODEL_PACKAGE_ARN_OR_JUMPSTART_MODEL_ID",
        help="the model package ARN of a fine-tuned model, or the model ID of a JumpStart model",
    )
    args = parser.parse_args(argv)

    # Set before the SDK imports: some of them build a boto3 client at import time.
    os.environ["AWS_DEFAULT_REGION"] = args.region
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError
    from sagemaker.core import Attribution, set_attribution

    set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)
    try:
        from sagemaker.serve.model_reuse import find_existing_sagemaker_endpoint
    except ImportError as error:
        print(
            f"The installed sagemaker-serve has no model-source lookup ({error}).", file=sys.stderr
        )
        return 1
    client = _RecordingClient(boto3.client("sagemaker", region_name=args.region))
    try:
        # With max_wait=0, an endpoint that is Creating raises TimeoutError at once: the SDK's default waits up to
        # 900 seconds for it.
        arn = find_existing_sagemaker_endpoint(client, args.model_source, max_wait=0)
    except TimeoutError:
        # Raised only after DescribeEndpoint read the endpoint as Creating.
        status = f"creating: {_endpoint_name(client)}"
    except PermissionError as error:
        # The SDK raises it in place of an AccessDeniedException.
        status = f"not checked: {_error_code(error.__cause__ or error)}"
    except (BotoCoreError, ClientError) as error:
        # An error the SDK let through instead of dropping.
        status = f"not checked: {_error_code(error)}"
    else:
        endpoint_status = (client.described or {}).get("EndpointStatus")
        if arn:
            status = f"endpoint: {_endpoint_name(client, arn)}"
        elif endpoint_status in _SERVING_STATUSES:
            status = f"endpoint: {_endpoint_name(client)}"
        elif client.errors:
            status = f"not checked: {_error_code(client.errors[-1])}"
        elif endpoint_status:
            # The SDK describes an endpoint only after it finds one with the tag.
            status = f"none: first tagged endpoint {_endpoint_name(client)} is {endpoint_status}"
        else:
            status = "none"
    print(status)
    return 0


if __name__ == "__main__":
    sys.exit(main())
