"""List or check a model's hosting configurations, or check an instance type the user names.

For a fine-tuned model (deploy-oss-sagemaker.md, Step 2) or a JumpStart deployment
(deploy-jumpstart-sagemaker.md, Step 4).

Usage:
    python3 model-deployment/scripts/list_hosting_configs.py --region <region> --role-arn <role-arn> \
        (--training-job-name <name> | --model-package-arn <arn>) [--instance-type <instance-type-or-family>]
    python3 model-deployment/scripts/list_hosting_configs.py --region <region> \
        --base-instance-type <instance-type> [--published-instance-types <instance-type> ...] \
        --instance-type <instance-type-or-family>

Run it with the Python that sdk-getting-started installed the SageMaker Python SDK into. Prints one
line per configuration: name, instance type, the instance types it offers, tensor-parallel
degree, and whether it is the Default. A last line, RECOMMENDATION_JOB_INSTANCE_TYPES, lists
the configurations' instance types an AI Recommendation Job can size a LoRA adapter on, or
None when the installed SDK cannot pass adapters to the job.

With --instance-type, an instance type or family the user named (e.g. ml.g7.24xlarge or ml.g7),
it instead prints the INSTANCE_TYPE and INSTANCE_OVERRIDE values for Cell 2 and, when it read
the type from EC2, a comment with its GPUs, or exits non-zero with the reason. A published type, or a family with a
published size, needs no override. Any other type must be in the installed service model and
have at least the GPU count the Default configuration requires and its instance's per-GPU
memory and vCPUs; for a family, the smallest such size is chosen. The instance list and GPU specs come
from the SDK module sagemaker.core.instance_types: list_instance_types reads the service model and
describe_instance_types reads EC2 DescribeInstanceTypes.

With --base-instance-type (a JumpStart deployment), the base type stands in for the Default
configuration, and it prints CONFIG["instance_type"] and DEPLOY_INSTANCE_TYPE for Cell 2 instead.
"""

import argparse
import os
import re
import sys

# The caller's ARN in an access-denied message names the account and the role session.
_CALLER = re.compile(
    r"arn:aws[a-z-]*:(?:sts|iam)::\d{12}:(?:assumed-role|user|role|federated-user)/\S+"
)

# Not every SageMaker Python SDK release has the two instance_types functions; the deployment docs quote this start.
_SDK_LACKS = (
    "The SageMaker Python SDK in this environment lacks sagemaker.core.instance_types.{}; "
    "set it up again through sdk-getting-started."
)


def _ml(name):
    name = name.strip().lower()
    return name if name.startswith("ml.") else "ml." + name


def _in_family(name, instance_types):
    return sorted(t for t in instance_types if t == name or t.startswith(name + "."))


def _offered(deployment_args):
    return [
        t
        for t in deployment_args.get("SupportedInstanceTypes") or [deployment_args["InstanceType"]]
        if t
    ]


def choose_instance(named, configs, known_types, gpu_specs):
    """Return (instance_type, override) for the type or family the user named.

    configs: list_deployment_configs() output. known_types: the service model's instance types.
    gpu_specs: maps an ml. instance type to (gpu_count, per_gpu_memory_mib, vcpus); a type
    missing from it has no GPU. Raises ValueError with the reason when nothing fits.
    """
    named = _ml(named)
    default = next((c for c in configs if c.get("IsDefault")), configs[0])["DeploymentArgs"]

    def size(t):
        gpus, _, vcpus = gpu_specs.get(t, (float("inf"), 0, float("inf")))
        return gpus, vcpus

    offered = _in_family(named, {t for c in configs for t in _offered(c["DeploymentArgs"])})
    if offered:
        # The smallest by size; without EC2 data, by name length, so 2xlarge comes before 12xlarge.
        return (
            default["InstanceType"]
            if default["InstanceType"] in offered
            else min(offered, key=lambda t: (size(t), len(t), t))
        ), False
    candidates = _in_family(named, known_types)
    if not candidates:
        sizes = named.count(".") == 2 and sorted(
            _in_family(named.rsplit(".", 1)[0], known_types), key=lambda t: (len(t), t)
        )
        if sizes:
            raise ValueError(
                f"{named} is not a hosting instance type; its family has {', '.join(sizes)}."
            )
        raise ValueError(
            f"{named} is not an instance type or family in the installed service model."
        )
    if default["InstanceType"] not in gpu_specs:
        raise ValueError(
            f"{default['InstanceType']} has no GPU, or EC2 does not offer it in this Region."
        )
    if not any(t in gpu_specs for t in candidates):
        raise ValueError(f"{named} has no GPU, or EC2 does not offer it in this Region.")
    default_gpus, default_memory, default_vcpus = gpu_specs[default["InstanceType"]]
    needed = int(
        (default.get("ComputeResourceRequirements") or {}).get("NumberOfAcceleratorDevicesRequired")
        or default_gpus
    )
    fits = [
        t
        for t in candidates
        if t in gpu_specs
        and gpu_specs[t][0] >= needed
        and gpu_specs[t][1] >= default_memory
        and gpu_specs[t][2] >= default_vcpus
    ]
    if not fits:
        subject = f"{named} does not have" if candidates == [named] else f"No size of {named} has"
        raise ValueError(
            f"{subject} at least {needed} GPUs with {default_memory} MiB each and {default_vcpus} vCPUs, "
            f"which {default['InstanceType']} needs."
        )
    return min(fits, key=size), True


def _known_instance_types(region):
    try:
        from sagemaker.core.instance_types import list_instance_types
    except ImportError:
        sys.exit(_SDK_LACKS.format("list_instance_types"))

    return set(list_instance_types(region=region))


def _gpu_specs(instance_types, region):
    """Map each GPU instance type to (gpu_count, per_gpu_memory_mib, vcpus) from EC2, through the SDK.

    The SDK sums the GPU memory over the GPUs of a type, so the per-GPU value is the integer share.
    A type EC2 does not know, or a type without a GPU, is left out: choose_instance reads a missing
    type as no GPU.
    """
    try:
        from sagemaker.core.instance_types import describe_instance_types
    except ImportError:
        sys.exit(_SDK_LACKS.format("describe_instance_types"))

    specs = {}
    for name, spec in describe_instance_types(sorted(instance_types), region=region).items():
        if spec.gpu_count and spec.gpu_memory_mib is not None:
            specs[name] = (spec.gpu_count, spec.gpu_memory_mib // spec.gpu_count, spec.vcpus)
    return specs


def jumpstart_configs(base, published):
    """The one configuration a JumpStart check judges against: the base type, offering the published ones."""
    base = _ml(base)
    return [
        {
            "IsDefault": True,
            "DeploymentArgs": {
                "InstanceType": base,
                "SupportedInstanceTypes": sorted({base} | {_ml(t) for t in published}),
            },
        }
    ]


def recommendation_job_types(configs, accepted, takes_adapters):
    """The configurations' instance types an AI Recommendation Job can size a LoRA adapter on.

    accepted: the instance types the job accepts, or None when the service model has no such job.
    takes_adapters: whether the installed SDK passes adapters to the job. Without either the job
    cannot size an adapter, so the result is None, not an empty list.
    """
    if accepted is None or not takes_adapters:
        return None
    return [
        t
        for t in dict.fromkeys(c["DeploymentArgs"]["InstanceType"] for c in configs)
        if t in accepted
    ]


def _recommendation_job_support():
    """(the instance types an AI Recommendation Job accepts or None, whether the SDK's job call takes adapters)."""
    import inspect

    import botocore.session
    from sagemaker.serve import ModelBuilder

    service_model = botocore.session.get_session().get_service_model("sagemaker")
    accepted = None
    if "CreateAIRecommendationJob" in service_model.operation_names:
        spec = service_model.operation_model("CreateAIRecommendationJob").input_shape.members.get(
            "ComputeSpec"
        )
        types = spec.members.get("InstanceTypes") if spec is not None else None
        accepted = set(types.member.enum) if types is not None else None
    job_call = getattr(ModelBuilder, "generate_deployment_recommendations", None)
    return accepted, job_call is not None and "adapters" in inspect.signature(job_call).parameters


def _check(named, configs, region):
    """choose_instance with the service model and EC2 data it needs; exits non-zero with the reason."""
    from botocore.exceptions import BotoCoreError, ClientError

    published = {t for c in configs for t in _offered(c["DeploymentArgs"])}
    specs = {}
    try:
        known = _known_instance_types(region)
        family = _in_family(named, known)
        if named not in published and family:
            try:
                specs = _gpu_specs(published | set(family), region)
            except (BotoCoreError, ClientError):
                if not _in_family(named, published):
                    raise  # a published size needs no EC2 data; any other type does
        instance_type, override = choose_instance(named, configs, known, specs)
    except (ValueError, BotoCoreError, ClientError) as error:
        sys.exit(_CALLER.sub("<caller>", str(error)))
    return instance_type, override, specs


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--training-job-name")
    source.add_argument("--model-package-arn")
    source.add_argument("--base-instance-type")
    parser.add_argument("--published-instance-types", nargs="*", default=[])
    parser.add_argument("--role-arn")
    parser.add_argument("--region", required=True)
    parser.add_argument("--instance-type")
    args = parser.parse_args(argv)

    # Set before the SDK imports: some of them build a boto3 client at import time.
    os.environ["AWS_DEFAULT_REGION"] = args.region
    from sagemaker.core import Attribution, set_attribution

    set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)
    if args.base_instance_type:
        if not args.instance_type:
            parser.error("--base-instance-type needs --instance-type")
        base = _ml(args.base_instance_type)
        instance_type, override, _ = _check(
            _ml(args.instance_type),
            jumpstart_configs(base, args.published_instance_types),
            args.region,
        )
        print(f'CONFIG["instance_type"] = "{base if override else instance_type}"')
        print(
            f'DEPLOY_INSTANCE_TYPE = "{instance_type}"'
            if override
            else "DEPLOY_INSTANCE_TYPE = None"
        )
        return
    if not args.role_arn:
        parser.error("--role-arn is required with --training-job-name or --model-package-arn")

    from sagemaker.core.resources import ModelPackage, TrainingJob
    from sagemaker.serve import ModelBuilder

    if args.model_package_arn:
        model = ModelPackage.get(model_package_name=args.model_package_arn)
    else:
        model = TrainingJob.get(training_job_name=args.training_job_name)
    builder = ModelBuilder(model=model, role_arn=args.role_arn)
    configs = builder.list_deployment_configs()
    if args.instance_type is not None:
        instance_type, override, specs = _check(_ml(args.instance_type), configs, args.region)
        print(f'INSTANCE_TYPE = "{instance_type}"')
        print(f"INSTANCE_OVERRIDE = {override}")
        if instance_type in specs:
            print(
                f"# {instance_type}: {specs[instance_type][0]} GPUs, {specs[instance_type][1]} MiB each"
            )
        return
    for config in configs:
        deployment_args = config["DeploymentArgs"]
        print(
            config["DeploymentConfigName"],
            deployment_args["InstanceType"],
            "offers=" + ",".join(_offered(deployment_args)),
            "TP=%s"
            % deployment_args.get("Environment", {}).get("OPTION_TENSOR_PARALLEL_DEGREE", "?"),
            "Default" if config.get("IsDefault") else "",
        )
    print(
        f"RECOMMENDATION_JOB_INSTANCE_TYPES = {recommendation_job_types(configs, *_recommendation_job_support())!r}"
    )


if __name__ == "__main__":
    main()
