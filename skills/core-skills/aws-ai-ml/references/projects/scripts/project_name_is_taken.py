"""Report whether a SageMaker project name is taken in the account and region.

Usage:
    python references/projects/scripts/project_name_is_taken.py <project-name> [region]

Prints one JSON object: {"name": "<project-name>", "taken": true|false}.

One `DescribeProject` call answers it. It finds a project of any type by its name, matching
case-insensitively as `CreateProject` does, and it still finds a deleted project
(`ProjectStatus` `DeleteCompleted`), whose name `CreateProject` refuses with `Project already
exists`. A name no project holds fails with `ValidationException ... does not exist`, which
reads as free. This replaced paging `ListProjects NameContains` by hand: parallel sessions in
one account throttle `ListProjects`, and the paged check took 15-38 s under that load. The
client still retries adaptively up to ten attempts, and a throttle that outlasts them prints
one line on stderr and exits 2.
"""

import json
import os
import sys

import boto3
import botocore.config
import botocore.exceptions

os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")

USAGE = "Usage: python project_name_is_taken.py <project-name> [region]"
# Parallel sessions of one account can throttle SageMaker, so the client retries a throttled call.
RETRY_CONFIG = botocore.config.Config(retries={"mode": "adaptive", "max_attempts": 10})
THROTTLED = "DescribeProject is throttled in this account after 10 attempts: run this script once more, do not replace it. When the second run prints this line, report the throttle to the user."
THROTTLED_EXIT = 2
NOT_FOUND = "does not exist"


def name_is_taken(client, name):
    """Return True when a project named `name` exists, deleted projects included."""
    try:
        client.describe_project(ProjectName=name)
    except botocore.exceptions.ClientError as error:
        details = error.response.get("Error", {})
        if details.get("Code") == "ValidationException" and NOT_FOUND in details.get("Message", ""):
            return False
        raise
    return True


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    if not 1 <= len(args) <= 2 or any(arg.startswith("-") for arg in args):
        print(USAGE, file=sys.stderr)
        return 1
    name = args[0]
    session = boto3.Session(region_name=args[1] if len(args) == 2 else None)
    if not session.region_name:
        print(
            "Error: No AWS region configured. Pass a region or set AWS_DEFAULT_REGION.",
            file=sys.stderr,
        )
        return 1
    try:
        taken = name_is_taken(session.client("sagemaker", config=RETRY_CONFIG), name)
    except botocore.exceptions.ClientError as error:
        if error.response.get("Error", {}).get("Code") != "ThrottlingException":
            raise
        print(THROTTLED, file=sys.stderr)
        return THROTTLED_EXIT
    print(json.dumps({"name": name, "taken": taken}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
