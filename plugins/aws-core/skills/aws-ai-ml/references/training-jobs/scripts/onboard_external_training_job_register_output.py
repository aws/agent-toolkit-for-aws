"""Register a training job's Hugging Face output as a Logged model package (references/onboard-external-training-job.md).

Usage:
    python3 training-jobs/scripts/onboard_external_training_job_register_output.py --region <region> \
        --model-s3-uri <s3://.../output/model> --model-package-group <name> \
        --base-model <hub-model-id or the name the customer gave> --technique SFT|DPO|RLVR|RLAIF \
        --peft LORA|FULLRANK [--hub-version <x.y.z>] [--recipe-name <hub recipe>] \
        [--recipe-family verl|llmft] [--no-recipe] \
        [--weights merged|adapter] [--training-job-name <name>] [--project-id <id>] \
        [--apply]

Without --apply it only reads (DescribeHubContent, DescribeModelPackageGroup) and prints the
request it would send, so the customer can confirm it. With --apply it creates the model package
group when it is missing (tagged with the project) and the package, and prints the package ARN.

The package has the shape of a serverful package the agent registers itself: a Logged package whose
container points at the uncompressed output prefix with IsCheckpoint false and BaseModel set to the
Hub model, version and a matching fine-tuning recipe, and CustomerMetadataProperties holding
customization_technique and peft (the keys model-evaluation and model-deployment read when the job
has no ServerlessJobConfig), plus training_job_name and trainingJobArn when a job is given.

--weights adapter registers an output that has only a LoRA adapter (checkpoints/hf/) in the layout
the SDK's LoRA deploy path reads: IsCheckpoint true, a lora recipe, and the container pointing at the
parent of the model/ prefix, so the adapter is at <S3Uri>/model/checkpoints/hf/. It needs --peft
LORA and a --model-s3-uri that ends in /model.

The recipe is the Hub recipe for the base model whose technique and PEFT type match, preferring
--recipe-family; it names the hosting configurations model-deployment uses. When several families
match and none is preferred, the script exits 4 and lists the candidates.

Any base model name is accepted (a BYO job can use any model). A name that is not a
SageMakerPublicHub model, a Hub model with no matching recipe, and --no-recipe all register without
a recipe: BaseModel carries only HubContentName (the name sanitized to the service's pattern; the
name as the customer gave it is kept in the base_model_name metadata), and model-deployment then has
no hosting configuration to read, so the customer chooses the instance and container (best effort).
The service accepts such a package: CreateModelPackage with a BaseModel that is not in the Hub
returns Completed.
Exits 0 on success, 2 on bad arguments, 3 on an AWS error, 4 when the recipe choice is ambiguous.
"""

import argparse
import json
import re
import sys

HUB = "SageMakerPublicHub"
TECHNIQUES = ("SFT", "DPO", "RLVR", "RLAIF")
PEFTS = ("LORA", "FULLRANK")
PROJECT_TAG = "sagemaker:project-id"


class RecipeError(Exception):
    """``no_match`` is True when the base model has no recipe for the technique and PEFT at all.

    The package then registers without a recipe. Every other error (several families, a named recipe
    or family with no match while another family has one) lists the candidates for the customer.
    """

    def __init__(self, message, candidates, no_match=False):
        super().__init__(message)
        self.candidates = candidates
        self.no_match = no_match


def sanitize_hub_name(name):
    """The service's HubContentName pattern is [a-zA-Z0-9](-*[a-zA-Z0-9]){0,62}: no dots, slashes or
    underscores. Lower-case, turn every other run of characters into one hyphen, cap at 63."""
    cleaned = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:63].strip("-")
    return cleaned or "custom-model"


def hub_model(sm, base_model, version=None):
    """(version, document) of a SageMakerPublicHub model, or (None, None) when the name is not one."""
    kw = {"HubName": HUB, "HubContentType": "Model", "HubContentName": base_model}
    if version:
        kw["HubContentVersion"] = version
    if not re.match(r"^[a-zA-Z0-9](-*[a-zA-Z0-9]){0,62}$", base_model):
        return None, None  # a name with dots or slashes cannot be a Hub content name
    try:
        resp = sm.describe_hub_content(**kw)
    except Exception as e:  # noqa: BLE001
        code = getattr(e, "response", {}).get("Error", {}).get("Code", "")
        not_found = (
            code in ("ResourceNotFound", "ValidationException")
            or "does not exist" in str(e)
            or "not found" in str(e).lower()
        )
        if not_found and not version:
            return None, None  # the name is not a Hub content name
        raise  # a requested version that does not exist is a real error, not a non-Hub model
    return resp["HubContentVersion"], json.loads(resp["HubContentDocument"])


def recipe_family(name):
    """The family token of a recipe name: verl names use hyphens, llmft names underscores."""
    return re.split(r"[-_]", name, maxsplit=1)[0]


def pick_recipe(doc, technique, peft, family=None, name=None):
    recipes = [
        r
        for r in doc.get("RecipeCollection", [])
        if r.get("Type", "FineTuning") == "FineTuning" and r.get("CustomizationTechnique")
    ]
    want_lora = peft == "LORA"
    if name:
        for r in recipes:
            if r["Name"] != name:
                continue
            # A named recipe meets the same conditions as a picked one: the package records it so that
            # deployment can read its hosting configuration.
            if (
                r["CustomizationTechnique"].upper() == technique
                and ((r.get("Peft") or "").upper() == "LORA") == want_lora
                and r.get("HostingConfigs")
            ):
                return r["Name"]
            raise RecipeError(
                f"recipe {name} does not match {technique} {peft} or has no hosting configurations",
                [r["Name"] for r in recipes],
            )
        raise RecipeError(
            f"recipe {name} is not in the base model's RecipeCollection",
            [r["Name"] for r in recipes],
        )
    hits = [
        r
        for r in recipes
        if r["CustomizationTechnique"].upper() == technique
        and ((r.get("Peft") or "").upper() == "LORA") == want_lora
        and r.get("HostingConfigs")
    ]
    if family:
        fam = [r for r in hits if recipe_family(r["Name"]) == family]
        if hits and not fam:
            # Another family has a recipe, so registering without one would lose its hosting
            # configuration: the candidates go to the customer instead (exit 4).
            raise RecipeError(
                f"the {family} family has no {technique} {peft} recipe with hosting configurations "
                "for this base model",
                [r["Name"] for r in hits],
            )
        hits = fam
    families = {recipe_family(r["Name"]) for r in hits}
    if not hits:
        raise RecipeError(
            f"no {technique} {peft} recipe with hosting configurations for this base model",
            [r["Name"] for r in recipes],
            no_match=True,
        )
    if len(families) > 1:
        raise RecipeError(
            "recipes from several families match; pass --recipe-family or --recipe-name",
            [r["Name"] for r in hits],
        )
    return hits[0]["Name"]


def build_request(args, hub_version, recipe):
    uri = args.model_s3_uri.rstrip("/") + "/"
    if args.weights == "adapter":
        uri = uri[: -len("model/")]
    meta = {"customization_technique": args.technique, "peft": args.peft}
    base = {
        "HubContentName": args.base_model if hub_version else sanitize_hub_name(args.base_model)
    }
    if hub_version:
        base["HubContentVersion"] = hub_version
    else:
        meta["base_model_name"] = args.base_model
    if recipe:
        base["RecipeName"] = recipe
    if args.training_job_name:
        meta["training_job_name"] = args.training_job_name
        meta["trainingJobArn"] = args.training_job_arn
    return {
        "ModelPackageGroupName": args.model_package_group,
        "ModelPackageRegistrationType": "Logged",
        "InferenceSpecification": {
            "Containers": [
                {
                    "ModelDataSource": {
                        "S3DataSource": {
                            "S3Uri": uri,
                            "S3DataType": "S3Prefix",
                            "CompressionType": "None",
                        }
                    },
                    "IsCheckpoint": args.weights == "adapter",
                    "BaseModel": base,
                }
            ]
        },
        "CustomerMetadataProperties": meta,
    }


def group_exists(sm, name):
    try:
        sm.describe_model_package_group(ModelPackageGroupName=name)
        return True
    except Exception as e:  # noqa: BLE001
        if "ValidationException" in str(
            getattr(e, "response", {}).get("Error", {}).get("Code", "")
        ) or "does not exist" in str(e):
            return False
        raise


def parse(argv):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--region", required=True)
    p.add_argument("--model-s3-uri", required=True)
    p.add_argument("--model-package-group", required=True)
    p.add_argument("--base-model", required=True)
    p.add_argument("--technique", required=True, type=str.upper, choices=TECHNIQUES)
    p.add_argument("--peft", required=True, type=str.upper, choices=PEFTS)
    p.add_argument("--hub-version")
    p.add_argument("--recipe-name")
    p.add_argument("--recipe-family", choices=("verl", "llmft"))
    p.add_argument("--no-recipe", action="store_true", help="register without a Hub recipe")
    p.add_argument("--weights", choices=("merged", "adapter"), default="merged")
    p.add_argument("--training-job-name")
    p.add_argument("--project-id")
    p.add_argument("--apply", action="store_true")
    a = p.parse_args(argv)
    if not re.match(r"^s3://[^/]+/.+", a.model_s3_uri) or a.model_s3_uri.endswith(
        (".tar.gz", ".tgz")
    ):
        p.error("--model-s3-uri must be the uncompressed output prefix, not an archive")
    if a.weights == "adapter" and (
        a.peft != "LORA" or not a.model_s3_uri.rstrip("/").endswith("/model")
    ):
        p.error("--weights adapter needs --peft LORA and a --model-s3-uri ending in /model")
    if not re.match(r"^[a-zA-Z0-9](-*[a-zA-Z0-9]){0,62}$", a.model_package_group):
        p.error("--model-package-group must be 1-63 letters, digits and hyphens")
    return a


def main(argv=None, session=None):
    args = parse(argv if argv is not None else sys.argv[1:])
    if session is None:
        import boto3

        session = boto3.Session(region_name=args.region)
    sm = session.client("sagemaker", region_name=args.region)
    try:
        args.training_job_arn = None
        if args.training_job_name:
            args.training_job_arn = sm.describe_training_job(
                TrainingJobName=args.training_job_name
            )["TrainingJobArn"]
        version, doc = hub_model(sm, args.base_model, args.hub_version)
        recipe, note = None, None
        if doc is None and args.recipe_name:
            print(
                json.dumps(
                    {
                        "error": f"recipe {args.recipe_name} needs a SageMaker Hub base model; "
                        f"{args.base_model} is not one",
                        "candidates": [],
                    },
                    indent=2,
                )
            )
            return 4
        if doc is None:
            note = (
                "the base model is not a SageMaker Hub model: registered under its sanitized name, with the name as given "
                "in the base_model_name metadata and no recipe, so deploy has no hosting configuration to read"
            )
        elif args.no_recipe:
            note = "registered without a recipe (--no-recipe): deploy has no hosting configuration to read"
        else:
            try:
                recipe = pick_recipe(
                    doc, args.technique, args.peft, args.recipe_family, args.recipe_name
                )
            except RecipeError as e:
                if e.no_match and not args.recipe_name:
                    note = f"{e}: registered without a recipe, so deploy has no hosting configuration to read"
                else:
                    print(json.dumps({"error": str(e), "candidates": e.candidates}, indent=2))
                    return 4
        if args.weights == "adapter" and recipe is None:
            print(
                json.dumps(
                    {
                        "error": "--weights adapter needs a lora recipe: the base model is not a SageMaker Hub "
                        "model or has no matching lora recipe, so the adapter layout cannot deploy; "
                        "register the merged weights instead",
                        "candidates": [],
                    },
                    indent=2,
                )
            )
            return 4
        request = build_request(args, version, recipe)
        exists = group_exists(sm, args.model_package_group)
        out = {"request": request, "model_package_group_exists": exists, "applied": False}
        if note:
            out["note"] = note
        if args.apply:
            if not exists:
                kw = {
                    "ModelPackageGroupName": args.model_package_group,
                    "ModelPackageGroupDescription": f"Onboarded output of {args.training_job_name or args.model_s3_uri}",
                }
                if args.project_id:
                    kw["Tags"] = [{"Key": PROJECT_TAG, "Value": args.project_id}]
                sm.create_model_package_group(**kw)
            out["model_package_arn"] = sm.create_model_package(**request)["ModelPackageArn"]
            out["applied"] = True
    except Exception as e:  # noqa: BLE001
        code = getattr(e, "response", {}).get("Error", {}).get("Code", type(e).__name__)
        print(json.dumps({"error": f"{code}: {e}"}))
        return 3
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
