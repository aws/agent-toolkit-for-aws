"""Check one endpoint for whether it can take a shadow test.

For starting a shadow test (references/shadow-test/start-workflow.md, Step 2).

Usage:
    python3 model-deployment/scripts/list_shadow_eligibility.py --region <region> --endpoint-name <name>

Run it with the Python that sdk-getting-started installed the SageMaker Python SDK into. It is read-only. It
prints one tab-separated line: the endpoint name, then "eligible", "shadow test running: <variant>",
"not eligible: <reason>" (a SageMaker limit), "no validated workflow: <reason>" (a limit of the
shadow-test workflow) or "not checked: <error code>". The first reasons are those of
ModelBuilder.shadow_ineligibility_reason(), the check deploy(shadow=True) makes before it creates
anything. For an endpoint that passes it, the endpoint, its configuration and its production Model
are then read for what the start workflow's Step 2 and template also refuse: data capture configured
(on or off), SSM access, instance pools, managed instance scaling, ml.inf1 instances, a Model with
other than one container or with a multi-model one, and a Model in a VPC or with network isolation.
An endpoint with none of these but a shadow variant runs a shadow test, which a new start would
replace: it is "shadow test running: <variant>", for Update the Test in
references/shadow-test/manage-workflow.md.
"""

import argparse
import os
import sys

os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")


# The refusals that are the shadow-test workflow's own limits, not SageMaker's.
WORKFLOW_LIMITS = ("has data capture configured", "has SSM access on", "its Model runs in a VPC")


def shadow_test_refusal(endpoint, config, model):
    """Return why the start workflow refuses an endpoint the SDK's check accepts, or None.

    endpoint, config and model: the endpoint, its current endpoint configuration and its production
    variant's Model, as sagemaker-core reads them (an unset field reads back as a falsy Unassigned).
    A shadow variant is not a refusal: shadow_status() reports a running test.
    """
    # Switched off too; Cell 3 of code_templates/shadow-start.py says why.
    data_capture = config.data_capture_config
    if data_capture:
        return "has data capture configured"
    variant = config.production_variants[0]
    # Cell 3 of code_templates/shadow-start.py says why.
    if getattr(variant, "enable_ssm_access", None):
        return "has SSM access on"
    if variant.instance_pools:
        return "uses instance pools"
    if variant.managed_instance_scaling:
        return "uses managed instance scaling"
    if str(variant.instance_type).startswith("ml.inf1."):
        return "runs on ml.inf1 instances"
    containers = _containers(model)
    if len(containers) != 1:
        return f"its Model has {len(containers)} containers"
    if str(containers[0].mode) == "MultiModel":
        return "its Model is a multi-model container"
    if model.vpc_config or model.enable_network_isolation:
        return "its Model runs in a VPC or with network isolation"
    return None


def shadow_status(endpoint, config, model):
    """The status of an endpoint the SDK's check accepts: a refusal, a running shadow test, or "eligible"."""
    refusal = shadow_test_refusal(endpoint, config, model)
    if refusal:
        label = "no validated workflow" if refusal.startswith(WORKFLOW_LIMITS) else "not eligible"
        return f"{label}: {refusal}"
    # A new start would replace it; Update the Test (references/shadow-test/manage-workflow.md) changes it.
    shadows = [v.variant_name for v in endpoint.shadow_production_variants or []]
    if shadows:
        return f"shadow test running: {', '.join(shadows)}"
    return "eligible"


def _containers(model):
    """A Model's PrimaryContainer, else its Containers list."""
    return [model.primary_container] if model.primary_container else list(model.containers or [])


def _error_code(error):
    """The service's error code, or the exception class for a client-side botocore error."""
    response = getattr(error, "response", None)
    return (response or {}).get("Error", {}).get("Code") or type(error).__name__


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--region", required=True)
    parser.add_argument("--endpoint-name", required=True, help="the endpoint to check")
    args = parser.parse_args(argv)

    # Set before the SDK imports: some of them build a boto3 client at import time.
    os.environ["AWS_DEFAULT_REGION"] = args.region
    from botocore.exceptions import BotoCoreError, ClientError
    from sagemaker.core import Attribution, set_attribution
    from sagemaker.core.resources import Endpoint, EndpointConfig, Model
    from sagemaker.serve import ModelBuilder

    set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)
    # A sagemaker-serve below the sdk-getting-started baseline has no shadow deployment.
    if not hasattr(ModelBuilder, "shadow_ineligibility_reason"):
        print("The installed sagemaker-serve cannot deploy a shadow variant.", file=sys.stderr)
        return 1
    try:
        reason = ModelBuilder.shadow_ineligibility_reason(args.endpoint_name)
    except (BotoCoreError, ClientError) as error:
        status = f"not checked: {_error_code(error)}"
    else:
        status = f"not eligible: {reason}" if reason else "eligible"
    if status == "eligible":
        try:
            endpoint = Endpoint.get(endpoint_name=args.endpoint_name)
            config = EndpointConfig.get(endpoint_config_name=endpoint.endpoint_config_name)
            model = Model.get(model_name=config.production_variants[0].model_name)
        except (BotoCoreError, ClientError) as error:
            status = f"not checked: {_error_code(error)}"
        else:
            status = shadow_status(endpoint, config, model)
    print(f"{args.endpoint_name}\t{status}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
