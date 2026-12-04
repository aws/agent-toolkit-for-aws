# SageMaker Training Sessions SFT Template

# Cell 0 [markdown]: SageMaker Training Sessions — Supervised Fine-Tuning

# Cell 1: Install reviewed dependencies

# The pinned cookbook source is a non-AWS network dependency. It is used because
# no released cookbook package is available; keep the exact commit until replaced
# by an approved release artifact.
%pip install --upgrade "[SAGEMAKER_TRAIN_INSTALL_SPEC]" "datasets==5.2.0" "training-sessions-cookbook @ git+https://github.com/aws/sagemaker-training-sessions-cookbook.git@6801edd4d39ecd6357e5710d4721f23b196410cb" -q  # NOTEBOOK_ONLY

# Cell 2: Configure the run

import json
import os
import re
import time
from pathlib import Path

from sagemaker.core import Attribution, set_attribution
from training_sessions_cookbook.service import make_datum
from training_sessions_cookbook.sft.data import load_conversations
from training_sessions_cookbook.sft.train import build_parser, run, run_async

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

REGION = "[REGION]"
BASE_MODEL_ARN = "[BASE_MODEL_ARN]"
ROLE_ARN = "[ROLE_ARN]"
MODEL_PACKAGE_GROUP_ARN = "[MODEL_PACKAGE_GROUP_ARN]"
OUTPUT_S3_PATH = "[OUTPUT_S3_PATH]"
DATASET_PATH = "[DATASET_PATH]"
SAGEMAKER_TRAIN_INSTALL_SPEC = "[SAGEMAKER_TRAIN_INSTALL_SPEC]"
COOKBOOK_REVISION = "6801edd4d39ecd6357e5710d4721f23b196410cb"
TRAINING_SESSION_NAME = "[TRAINING_SESSION_NAME]"
PROJECT_DIR = Path("[PROJECT_DIR]")
MODEL_LICENSE_ACCEPTED = [MODEL_LICENSE_ACCEPTED]
TRAINING_SESSIONS_ACCESS_VERIFIED = [TRAINING_SESSIONS_ACCESS_VERIFIED]
TRAINING_SESSIONS_REGION_VERIFIED = [TRAINING_SESSIONS_REGION_VERIFIED]

LORA_RANK = 64
LORA_ALPHA = 64
BATCH_SIZE = 8
MAX_LENGTH = 16384
MAX_STEPS = 100
NUM_EPOCHS = 1
LEARNING_RATE = 5e-5
EVAL_EVERY = 10
SAVE_EVERY = 20
ROLLING_SAVE_EVERY = 5
MAX_LOCAL_DATASET_MB = 50

# Derived values and gates (no edits needed below this line)

SESSION_NAME_PATTERN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")


def validated_project_directory(project_dir: Path, directory_name: str) -> Path:
    project_root = project_dir.resolve()
    directory = (project_root / directory_name).resolve()
    if directory.parent != project_root:
        raise ValueError(f"{directory_name} directory must stay under the project root")
    return directory


def validated_run_dir(project_dir: Path, session_name: str) -> Path:
    if not isinstance(session_name, str) or not SESSION_NAME_PATTERN.fullmatch(session_name):
        raise ValueError("Training Session name must be 1-63 alphanumeric or hyphen characters")
    run_root = validated_project_directory(project_dir, "training-sessions")
    run_dir = (run_root / session_name).resolve()
    if run_dir.parent != run_root:
        raise ValueError("Training Session run directory must stay under the project run root")
    return run_dir


def account_id_from_role_arn(role_arn: str) -> str:
    parts = role_arn.split(":") if isinstance(role_arn, str) else []
    if (
        len(parts) < 6
        or parts[0] != "arn"
        or parts[2] != "iam"
        or re.fullmatch(r"\d{12}", parts[4]) is None
    ):
        raise ValueError("Execution role must be an IAM role ARN with a 12-digit account ID")
    return parts[4]


ACCOUNT_ID = account_id_from_role_arn(ROLE_ARN)
RUN_DIR = validated_run_dir(PROJECT_DIR, TRAINING_SESSION_NAME)
LOG_PATH = RUN_DIR

if MODEL_LICENSE_ACCEPTED is not True:
    raise ValueError("Review and explicitly accept the model license before execution")
if TRAINING_SESSIONS_ACCESS_VERIFIED is not True:
    raise ValueError("Verify current Training Sessions account access before execution")
if TRAINING_SESSIONS_REGION_VERIFIED is not True:
    raise ValueError("Verify current Region, model, and technique availability before execution")

# Resume is a separate template (training_sessions_resume_sft.py); this one always starts a new run.

argv = [
    "--region", REGION,
    "--base_model_arn", BASE_MODEL_ARN,
    "--role_arn", ROLE_ARN,
    "--model_package_group_arn", MODEL_PACKAGE_GROUP_ARN,
    "--output_s3_path", OUTPUT_S3_PATH,
    "--dataset_path", DATASET_PATH,
    "--training_session_name", TRAINING_SESSION_NAME,
    "--log_path", str(LOG_PATH),
    "--lora_rank", str(LORA_RANK),
    "--lora_alpha", str(LORA_ALPHA),
    "--batch_size", str(BATCH_SIZE),
    "--max_length", str(MAX_LENGTH),
    "--max_steps", str(MAX_STEPS),
    "--num_epochs", str(NUM_EPOCHS),
    "--learning_rate", str(LEARNING_RATE),
    "--eval_every", str(EVAL_EVERY),
    "--save_every", str(SAVE_EVERY),
    "--rolling_save_every", str(ROLLING_SAVE_EVERY),
]
args = build_parser().parse_args(argv)

EVAL_RATIO = 0.1
_conversations = {}


def conversations_for(split: str):
    # The dataset is tokenized client-side, so a large file is refused here and loaded once per split.
    if split not in _conversations:
        if os.path.isfile(DATASET_PATH) and os.path.getsize(DATASET_PATH) > MAX_LOCAL_DATASET_MB * 1024 * 1024:
            raise ValueError(
                f"{DATASET_PATH} is over {MAX_LOCAL_DATASET_MB} MB; confirm with the user before raising MAX_LOCAL_DATASET_MB"
            )
        _conversations[split] = load_conversations(DATASET_PATH, split=split, eval_ratio=EVAL_RATIO)
    return _conversations[split]


def chat_template_tokens(tokenizer, messages, **kwargs) -> list[int]:
    rendered = tokenizer.apply_chat_template(messages, tokenize=True, **kwargs)
    if isinstance(rendered, dict) or hasattr(rendered, "input_ids"):
        rendered = rendered["input_ids"]
    return [int(token) for token in rendered]


def conversation_to_model_datum(messages, tokenizer):
    # Render with the base model's own chat template; train only on the final assistant reply.
    if not getattr(tokenizer, "chat_template", None):
        raise ValueError("The session tokenizer has no chat template; this model has no validated Training Sessions SFT workflow here")
    if not messages or messages[-1].get("role") != "assistant":
        return None
    if any(not isinstance(message.get("content"), str) for message in messages):
        return None  # only string content is supported; the row is skipped and counted
    prompt = chat_template_tokens(tokenizer, messages[:-1], add_generation_prompt=True)
    full = chat_template_tokens(tokenizer, messages)
    if full[: len(prompt)] != prompt or len(full) <= len(prompt):
        raise ValueError("The model's chat template does not extend the prompt with the reply")
    if len(full) > MAX_LENGTH:
        return None
    weights = [0.0] * len(prompt) + [1.0] * (len(full) - len(prompt))
    targets = weights[1:]
    total = sum(targets)
    return make_datum(full[:-1], full[1:], [weight / total for weight in targets])


def model_template_batches(split: str):
    def build(tokenizer):
        conversations = conversations_for(split)
        datums = [conversation_to_model_datum(messages, tokenizer) for messages in conversations]
        kept = [datum for datum in datums if datum is not None]
        print(f"{split}: {len(kept)} of {len(conversations)} conversations kept")
        if not kept:
            raise ValueError(f"No usable {split} conversations after chat-template rendering")
        batches = [kept[i : i + BATCH_SIZE] for i in range(0, len(kept), BATCH_SIZE)]
        if split == "train" and MAX_STEPS > len(batches) * NUM_EPOCHS:
            # Checked again on the kept rows; this runs before the first training step.
            raise ValueError("MAX_STEPS exceeds usable batches x NUM_EPOCHS after filtering")
        return batches

    return build


train_batches = model_template_batches("train")
eval_batches = model_template_batches("eval") if EVAL_EVERY > 0 else None

# Cell 3: Review before execution

print("Training Session:", TRAINING_SESSION_NAME)
print("Region:", REGION)
print("Base model:", BASE_MODEL_ARN)
print("Dataset:", DATASET_PATH)
print("Run artifacts:", LOG_PATH)
train_rows = len(conversations_for("train"))
available_steps = -(-train_rows // BATCH_SIZE) * NUM_EPOCHS
print(f"Training rows: {train_rows}; steps available before filtering: {available_steps}; MAX_STEPS: {MAX_STEPS}")
if MAX_STEPS > available_steps:
    raise ValueError("MAX_STEPS exceeds batches x NUM_EPOCHS; raise NUM_EPOCHS or lower MAX_STEPS")
if EVAL_EVERY > 0 and not conversations_for("eval"):
    raise ValueError("The eval split is empty; set EVAL_EVERY = 0 or use a larger dataset")
print("No paid operation has started. Review the configuration before running the next cell.")

# Cell 4: Run SFT after explicit confirmation


def is_non_empty_string(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def is_non_negative_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def consume_live_approval() -> None:
    if os.environ.pop("TRAINING_SESSIONS_LIVE_APPROVED", None) != "YES":
        raise PermissionError(
            "Set TRAINING_SESSIONS_LIVE_APPROVED=YES only after immediate paid-execution confirmation"
        )


def reserve_run_dir_after_approval() -> None:
    # Consume the one-shot approval first, so a failed reservation cannot leave it set.
    consume_live_approval()
    if RUN_DIR.exists():
        raise ValueError(f"Run directory already exists: {RUN_DIR}")
    try:
        RUN_DIR.mkdir(parents=True, exist_ok=False)
    except FileExistsError as error:
        raise ValueError(f"Run directory already exists: {RUN_DIR}") from error

    config = {
        "training_session_name": TRAINING_SESSION_NAME,
        "region": REGION,
        "account_id": ACCOUNT_ID,
        "role_arn": ROLE_ARN,
        "base_model_arn": BASE_MODEL_ARN,
        "model_package_group_arn": MODEL_PACKAGE_GROUP_ARN,
        "output_s3_path": OUTPUT_S3_PATH,
        "dataset_path": DATASET_PATH,
        "sagemaker_train_install_spec": SAGEMAKER_TRAIN_INSTALL_SPEC,
        "cookbook_revision": COOKBOOK_REVISION,
        "lora_rank": LORA_RANK,
        "lora_alpha": LORA_ALPHA,
        "batch_size": BATCH_SIZE,
        "max_length": MAX_LENGTH,
        "max_steps": MAX_STEPS,
        "learning_rate": LEARNING_RATE,
        "eval_every": EVAL_EVERY,
        "save_every": SAVE_EVERY,
        "rolling_save_every": ROLLING_SAVE_EVERY,
    }
    vars(args).update(config)
    config = vars(args).copy()
    temporary_config_path = RUN_DIR / ".config.json.tmp"
    try:
        temporary_config_path.write_text(json.dumps(config, indent=2))
        temporary_config_path.replace(RUN_DIR / "config.json")
    except BaseException:
        temporary_config_path.unlink(missing_ok=True)
        try:
            RUN_DIR.rmdir()
        except OSError:
            pass
        raise


def read_cleanup_evidence(run_dir: Path, status: str) -> tuple[bool, str]:
    path = run_dir / "cleanup.json"
    expected_action = "deleted" if status == "Succeeded" else "stopped"
    expected_outcome = "Deleted" if status == "Succeeded" else "Stopped"
    if not path.exists():
        return False, "cleanup_evidence_missing"
    try:
        evidence = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return False, "cleanup_evidence_invalid"
    verified = (
        evidence.get("verified") is True
        and evidence.get("training_session_name") == TRAINING_SESSION_NAME
        and evidence.get("action") == expected_action
        and evidence.get("outcome") == expected_outcome
    )
    if not verified:
        return False, "cleanup_evidence_mismatch"
    return True, (
        "session_deleted_after_verified_success"
        if status == "Succeeded"
        else "session_stopped_after_failure"
    )


def read_checkpoint_records(checkpoint_path: Path) -> list[dict]:
    if not checkpoint_path.exists():
        return []
    try:
        lines = [line for line in checkpoint_path.read_text().splitlines() if line]
    except OSError as error:
        raise RuntimeError("Checkpoint history is unreadable") from error
    checkpoints = []
    for index, line in enumerate(lines):
        try:
            record = json.loads(line)
        except json.JSONDecodeError as error:
            if index == len(lines) - 1:
                continue
            raise RuntimeError("Checkpoint history contains a corrupt non-trailing record") from error
        if not isinstance(record, dict):
            raise RuntimeError("Checkpoint history records must be JSON objects")
        checkpoints.append(record)
    return checkpoints


def write_manifest(status: str) -> None:
    checkpoint_path = LOG_PATH / "checkpoints.jsonl"
    checkpoint_error = None
    try:
        checkpoints = read_checkpoint_records(checkpoint_path)
    except RuntimeError as error:
        checkpoints = []
        checkpoint_error = error
    final = checkpoints[-1] if checkpoints else {}
    last_completed_step = final.get("step", final.get("training_step"))
    cleanup_verified, cleanup_outcome = read_cleanup_evidence(LOG_PATH, status)
    manifest_error = checkpoint_error
    if status == "Succeeded" and manifest_error is None:
        missing = []
        if "status" in final and final["status"] not in {"Completed", "Succeeded"}:
            missing.append("completed final checkpoint status")
        if final.get("final") is not True:
            missing.append("final checkpoint")
        if not is_non_empty_string(final.get("state_path")):
            missing.append("state_path")
        if not is_non_empty_string(final.get("sampler_path")):
            missing.append("sampler_path")
        if not is_non_negative_int(last_completed_step):
            missing.append("last_completed_step")
        if missing:
            manifest_error = RuntimeError(
                "Cannot record Succeeded manifest; missing " + ", ".join(missing)
            )
    if manifest_error is not None:
        manifest_status = f"{status}ManifestIncomplete"
        if not cleanup_verified:
            manifest_status += "CleanupUnverified"
    else:
        manifest_status = status if cleanup_verified else f"{status}CleanupUnverified"
    manifest_dir = validated_project_directory(PROJECT_DIR, "manifests")
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "manifest_version": 1,
        "training_session_name": TRAINING_SESSION_NAME,
        "region": REGION,
        "status": manifest_status,
        "training_status": status,
        "run_dir": str(LOG_PATH),
        "base_model_arn": BASE_MODEL_ARN,
        "role_arn": ROLE_ARN,
        "model_package_group_arn": MODEL_PACKAGE_GROUP_ARN,
        "output_s3_path": OUTPUT_S3_PATH,
        "dataset_path": DATASET_PATH,
        "final_checkpoint": bool(final.get("final")),
        "last_completed_step": last_completed_step,
        "state_path": final.get("state_path"),
        "sampler_path": final.get("sampler_path"),
        "cleanup_verified": cleanup_verified,
        "cleanup_outcome": cleanup_outcome,
        "manifest_error": str(manifest_error) if manifest_error is not None else None,
    }
    path = manifest_dir / f"training-session-{TRAINING_SESSION_NAME}.json"
    path.write_text(json.dumps(manifest, indent=2))
    print("Manifest saved:", path)
    if manifest_error is not None:
        raise manifest_error


def record_cleanup_evidence(status: str) -> None:
    # The cookbook deletes a successful session and stops a failed one; confirm that here.
    expected = "Deleted" if status == "Succeeded" else "Stopped"
    observed = "Unknown"
    try:
        import boto3

        os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")
        client = boto3.client("sagemaker", region_name=REGION)
    except Exception as error:
        client = None
        print("Cleanup check failed:", error)
    def poll(targets: set[str], seen: str) -> str:
        for _ in range(24):
            try:
                detail = client.describe_training_session(TrainingSessionName=TRAINING_SESSION_NAME)
                seen = detail["TrainingSessionDetail"]["TrainingSessionStatus"]
            except Exception as error:
                code = getattr(error, "response", {}).get("Error", {}).get("Code")
                if code in {"ResourceNotFound", "ResourceNotFoundException"}:
                    seen = "Deleted"
                else:
                    # A throttle or network error leaves the status unknown for this poll only.
                    print("Cleanup check retrying after:", error)
            if seen in targets:
                break
            time.sleep(5)
        return seen

    if client is not None:
        observed = poll({expected}, observed)
    if client is not None and observed not in {"Stopped", "Deleted"}:
        # The cookbook left the session billing; stop it so the record and checkpoints stay.
        try:
            client.stop_training_session(TrainingSessionName=TRAINING_SESSION_NAME)
        except Exception as error:
            print("Fallback stop failed:", error)
        observed = poll({"Stopped", "Deleted"}, observed)
    if client is not None and status == "Succeeded" and observed == "Stopped":
        # A succeeded run's final checkpoints are saved, so finish the delete the cookbook skipped.
        try:
            client.delete_training_session(TrainingSessionName=TRAINING_SESSION_NAME)
        except Exception as error:
            print("Fallback delete failed:", error)
        observed = poll({"Deleted"}, observed)
    evidence = {
        "verified": observed == expected,
        "training_session_name": TRAINING_SESSION_NAME,
        "action": "deleted" if status == "Succeeded" else "stopped",
        "outcome": observed,
    }
    try:
        (LOG_PATH / "cleanup.json").write_text(json.dumps(evidence, indent=2))
    except OSError as error:
        print("Cleanup evidence write failed:", error)
    if observed not in {"Stopped", "Deleted"}:
        # The session may still be billing; tell the user how to stop it.
        print(
            f"WARNING: could not confirm Training Session {TRAINING_SESSION_NAME} is stopped. Run: "
            f"aws sagemaker stop-training-session --training-session-name {TRAINING_SESSION_NAME} --region {REGION}"
        )


async def run_notebook_mode() -> None:
    reserve_run_dir_after_approval()
    try:
        await run_async(args, train_batches=train_batches, eval_batches=eval_batches)
    except BaseException:
        try:
            record_cleanup_evidence("Failed")
            write_manifest("Failed")
        except Exception as manifest_error:
            print("Manifest write failed after training error:", manifest_error)
        raise
    record_cleanup_evidence("Succeeded")
    write_manifest("Succeeded")


def run_script_mode() -> None:
    reserve_run_dir_after_approval()
    try:
        run(args, train_batches=train_batches, eval_batches=eval_batches)
    except BaseException:
        try:
            record_cleanup_evidence("Failed")
            write_manifest("Failed")
        except Exception as manifest_error:
            print("Manifest write failed after training error:", manifest_error)
        raise
    record_cleanup_evidence("Succeeded")
    write_manifest("Succeeded")


[RUN_ENTRYPOINT]

# Cell 5: Inspect Run Artifacts  # NOTEBOOK_ONLY_SECTION

print("Metrics:", LOG_PATH / "metrics.jsonl")
print("Checkpoints:", LOG_PATH / "checkpoints.jsonl")
