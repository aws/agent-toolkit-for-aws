# SageMaker Training Sessions Custom RL Template

# Cell 0 [markdown]: SageMaker Training Sessions — Custom Reinforcement Learning

# Cell 1: Install reviewed dependencies

# The pinned cookbook source is a non-AWS network dependency. It is used because
# no released cookbook package is available; keep the exact commit until replaced
# by an approved release artifact.
%pip install --upgrade "[SAGEMAKER_TRAIN_INSTALL_SPEC]" "training-sessions-cookbook @ git+https://github.com/aws/sagemaker-training-sessions-cookbook.git@6801edd4d39ecd6357e5710d4721f23b196410cb" -q  # NOTEBOOK_ONLY

# Cell 2: Configure the run

from pathlib import Path
import asyncio
import json
import os
import re
import time
import sys

from sagemaker.core import Attribution, set_attribution
from training_sessions_cookbook.rl import envs
from training_sessions_cookbook.rl.dataset import load_dataset
from training_sessions_cookbook.rl.train import (
    build_parser,
    parse_with_config,
    run,
    run_async,
)

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

REGION = "[REGION]"
BASE_MODEL = "[BASE_MODEL_NAME]"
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

LORA_RANK = 32
LORA_ALPHA = 64
BATCH_SIZE = 8
MAX_STEPS = 100
LEARNING_RATE = 4e-5
LOSS = "importance_sampling"  # ppo | importance_sampling | cispo
ADVANTAGE_MODE = "grouped"  # grouped | monte_carlo
RESPONSES_PER_PROMPT = 4
ROLLOUT_WORKERS = 4
MAX_INFLIGHT_ROLLOUTS = 4
MAX_TURNS = 5
MAX_TOKENS = 2048
TEMPLATE = "[CHAT_TEMPLATE]"  # qwen3_general | gpt_oss | gemma | hf | auto
REASONING = "auto"  # off | low | medium | high | auto
TEMPERATURE = 1.0
TOP_P = 1.0
TOP_K = -1
STOP = None
REFRESH_EVERY = 1
MAX_STEPS_OFF_POLICY = 0
STALE_POLICY = "drop"  # drop | requeue
CLIP_LOW_THRESHOLD = None
CLIP_HIGH_THRESHOLD = None
SAVE_EVERY = 20
ROLLING_SAVE_EVERY = 5
SAMPLING_SEED = 0
VALIDATION_DATASET_PATH = "[VALIDATION_DATASET_PATH]"
VALIDATE_EVERY = 10
VALIDATION_MAX_PROMPTS = 50
RECORD_TRAJECTORIES = False
RECORD_VALIDATION_EXAMPLES = False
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

if MODEL_LICENSE_ACCEPTED is not True:
    raise ValueError("Review and explicitly accept the model license before execution")
if TRAINING_SESSIONS_ACCESS_VERIFIED is not True:
    raise ValueError("Verify current Training Sessions account access before execution")
if TRAINING_SESSIONS_REGION_VERIFIED is not True:
    raise ValueError("Verify current Region, model, and technique availability before execution")

# The user reward environment is written here so it can be edited in place
# before execution. Containment is validated to reject symlink escape.
SCRIPTS_DIR = validated_project_directory(PROJECT_DIR, "scripts")
SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)


# Cell 3: Write the user reward environment  # NOTEBOOK_ONLY_SECTION
%%writefile [PROJECT_DIR]/scripts/user_environment.py
class UserEnvironment:
    """Replace this example with the reviewed user reward environment.

    Edit this file in place before running the training cell. Both the training
    rollouts and the validation runner import this class, so the reward defined
    here is the reward that is optimized.
    """

    def __init__(self) -> None:
        self.problem = None
        self.turn = 0

    def assign_problem(self, question: str, answer: str) -> None:
        self.problem = {"question": question, "answer": answer}

    def reset(self, seed=None):
        del seed
        if self.problem is None:
            raise RuntimeError("assign_problem must be called before reset")
        self.turn = 0
        return self.problem["question"], {"env_type": "user_rl"}

    def step(self, action: str):
        self.turn += 1
        expected = self.problem["answer"]
        reward = 1.0 if action.strip() == expected.strip() else 0.0
        terminated = True
        truncated = False
        info = {"expected": expected}
        return "", reward, terminated, truncated, info


# Cell 4: Register the user environment and validation runner

sys.path.insert(0, str(SCRIPTS_DIR))

from user_environment import UserEnvironment


def user_env_factory_builder(args):
    del args

    def factory():
        return UserEnvironment()

    return factory


envs.register_env("user_rl", user_env_factory_builder)


class UserValidationRunner:
    """Evaluate held-out prompts with the same environment and reward as training."""

    def __init__(
        self,
        output_dir: Path,
        val_dataset: list[dict],
        record_examples: bool,
    ) -> None:
        self.output_path = output_dir / "validation_examples.jsonl"
        self.val_dataset = val_dataset
        self.record_examples = record_examples

    async def run_validation(
        self,
        step,
        sampling_client,
        tokenizer,
        template_fn,
        args,
        backend,
    ):
        sampling_seed = getattr(args, "sampling_seed", None)
        semaphore = asyncio.Semaphore(args.num_rollout_workers)

        async def evaluate_one(index, item):
            environment = UserEnvironment()
            environment.assign_problem(item["question"], item["answer"])
            observation, info = environment.reset(
                None if sampling_seed is None else sampling_seed + index
            )
            tools = info.get("tools")
            rendered = template_fn(observation, tools=tools) if tools else template_fn(observation)
            running_tokens = list(rendered) if isinstance(rendered, list) else list(tokenizer.encode(rendered))
            total_reward = 0.0
            responses = []

            for turn in range(args.max_turns):
                params = backend.make_sampling_params(
                    max_tokens=args.max_tokens,
                    temperature=args.temperature,
                    seed=None if sampling_seed is None else sampling_seed + index + turn,
                )
                async with semaphore:
                    result = await backend.sample_async(
                        sampling_client,
                        backend.wrap_prompt(running_tokens),
                        num_samples=1,
                        sampling_params=params,
                    )
                sequence = result.sequences[0]
                action_tokens = list(sequence.tokens)
                action = tokenizer.decode(action_tokens)
                responses.append(action)
                next_observation, reward, terminated, truncated, _ = environment.step(action)
                total_reward += float(reward)
                if terminated or truncated:
                    break
                running_tokens.extend(action_tokens)
                running_tokens.extend(tokenizer.encode(next_observation))

            return {
                "step": step,
                "question": item["question"],
                "response": "\n".join(responses),
                "reward": total_reward,
            }

        results = await asyncio.gather(
            *(evaluate_one(index, item) for index, item in enumerate(self.val_dataset))
        )
        rewards = [result["reward"] for result in results]
        mean = sum(rewards) / len(rewards) if rewards else 0.0
        variance = (
            sum((reward - mean) ** 2 for reward in rewards) / len(rewards)
            if rewards
            else 0.0
        )
        if self.record_examples:
            self.output_path.parent.mkdir(parents=True, exist_ok=True)
            with self.output_path.open("a") as output:
                for result in results:
                    output.write(json.dumps(result) + "\n")
        return {
            "val/reward_mean": mean,
            "val/reward_std": variance ** 0.5,
        }


# Cell 5: Build the run configuration

RUN_DIR = validated_run_dir(PROJECT_DIR, TRAINING_SESSION_NAME)

argv = [
    "--env_type", "user_rl",
    "--backend", "service",
    "--region", REGION,
    "--base_model", BASE_MODEL,
    "--base_model_arn", BASE_MODEL_ARN,
    "--role_arn", ROLE_ARN,
    "--model_package_group_arn", MODEL_PACKAGE_GROUP_ARN,
    "--output_s3_path", OUTPUT_S3_PATH,
    "--dataset_path", DATASET_PATH,
    "--training_session_name", TRAINING_SESSION_NAME,
    "--output_dir", str(RUN_DIR),
    "--run_name", TRAINING_SESSION_NAME,
    "--lora_rank", str(LORA_RANK),
    "--lora_alpha", str(LORA_ALPHA),
    "--batch_size", str(BATCH_SIZE),
    "--max_steps", str(MAX_STEPS),
    "--learning_rate", str(LEARNING_RATE),
    "--loss", LOSS,
    "--advantage_mode", ADVANTAGE_MODE,
    "--responses_per_prompt", str(RESPONSES_PER_PROMPT),
    "--num_rollout_workers", str(ROLLOUT_WORKERS),
    "--max_inflight_rollouts", str(MAX_INFLIGHT_ROLLOUTS),
    "--max_turns", str(MAX_TURNS),
    "--max_tokens", str(MAX_TOKENS),
    "--template", TEMPLATE,
    "--reasoning", REASONING,
    "--temperature", str(TEMPERATURE),
    "--top_p", str(TOP_P),
    "--top_k", str(TOP_K),
    "--refresh_every", str(REFRESH_EVERY),
    "--max_steps_off_policy", str(MAX_STEPS_OFF_POLICY),
    "--stale_policy", STALE_POLICY,
    "--save_every", str(SAVE_EVERY),
    "--rolling_save_every", str(ROLLING_SAVE_EVERY),
    "--sampling_seed", str(SAMPLING_SEED),
    "--val_dataset_path", VALIDATION_DATASET_PATH,
    "--val_every", str(VALIDATE_EVERY),
    "--val_max_prompts", str(VALIDATION_MAX_PROMPTS),
    "--save_weights_at_end",
]
if STOP:
    argv.extend(["--stop", STOP])
if CLIP_LOW_THRESHOLD is not None:
    argv.extend(["--clip_low_threshold", str(CLIP_LOW_THRESHOLD)])
if CLIP_HIGH_THRESHOLD is not None:
    argv.extend(["--clip_high_threshold", str(CLIP_HIGH_THRESHOLD)])
if RECORD_TRAJECTORIES:
    argv.append("--record_trajectories")

# The prompts are loaded client-side, so a large local file is refused before anything is read.
for local_path in (DATASET_PATH, VALIDATION_DATASET_PATH):
    if os.path.isfile(local_path) and os.path.getsize(local_path) > MAX_LOCAL_DATASET_MB * 1024 * 1024:
        raise ValueError(
            f"{local_path} is over {MAX_LOCAL_DATASET_MB} MB; confirm with the user before raising MAX_LOCAL_DATASET_MB"
        )

args = parse_with_config(build_parser(envs=("user_rl",)), argv=argv)
validation_runner = UserValidationRunner(
    RUN_DIR,
    load_dataset(VALIDATION_DATASET_PATH, VALIDATION_MAX_PROMPTS),
    record_examples=RECORD_VALIDATION_EXAMPLES,
)

# Cell 6: Review before execution

print("Training Session:", TRAINING_SESSION_NAME)
print("Region:", REGION)
print("Base model:", BASE_MODEL_ARN)
print("Dataset:", DATASET_PATH)
print("Loss / advantages:", LOSS, "/", ADVANTAGE_MODE)
print("Run artifacts:", RUN_DIR)
print("No paid operation has started. Review the environment, reward, and configuration before running the next cell.")

# Cell 7: Run custom RL after explicit confirmation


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
        "base_model": BASE_MODEL,
        "base_model_arn": BASE_MODEL_ARN,
        "model_package_group_arn": MODEL_PACKAGE_GROUP_ARN,
        "output_s3_path": OUTPUT_S3_PATH,
        "dataset_path": DATASET_PATH,
        "validation_dataset_path": VALIDATION_DATASET_PATH,
        "sagemaker_train_install_spec": SAGEMAKER_TRAIN_INSTALL_SPEC,
        "cookbook_revision": COOKBOOK_REVISION,
        "lora_rank": LORA_RANK,
        "lora_alpha": LORA_ALPHA,
        "batch_size": BATCH_SIZE,
        "max_steps": MAX_STEPS,
        "learning_rate": LEARNING_RATE,
        "loss": LOSS,
        "advantage_mode": ADVANTAGE_MODE,
        "responses_per_prompt": RESPONSES_PER_PROMPT,
        "rollout_workers": ROLLOUT_WORKERS,
        "max_inflight_rollouts": MAX_INFLIGHT_ROLLOUTS,
        "max_turns": MAX_TURNS,
        "max_tokens": MAX_TOKENS,
        "template": TEMPLATE,
        "reasoning": REASONING,
        "temperature": TEMPERATURE,
        "top_p": TOP_P,
        "top_k": TOP_K,
        "stop": STOP,
        "refresh_every": REFRESH_EVERY,
        "max_steps_off_policy": MAX_STEPS_OFF_POLICY,
        "stale_policy": STALE_POLICY,
        "clip_low_threshold": CLIP_LOW_THRESHOLD,
        "clip_high_threshold": CLIP_HIGH_THRESHOLD,
        "save_every": SAVE_EVERY,
        "rolling_save_every": ROLLING_SAVE_EVERY,
        "sampling_seed": SAMPLING_SEED,
        "validate_every": VALIDATE_EVERY,
        "validation_max_prompts": VALIDATION_MAX_PROMPTS,
        "record_trajectories": RECORD_TRAJECTORIES,
        "record_validation_examples": RECORD_VALIDATION_EXAMPLES,
    }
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
    checkpoint_path = RUN_DIR / "checkpoints.jsonl"
    checkpoint_error = None
    try:
        checkpoints = read_checkpoint_records(checkpoint_path)
    except RuntimeError as error:
        checkpoints = []
        checkpoint_error = error
    final = checkpoints[-1] if checkpoints else {}
    last_completed_step = final.get("step", final.get("training_step"))
    cleanup_verified, cleanup_outcome = read_cleanup_evidence(RUN_DIR, status)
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
        "run_dir": str(RUN_DIR),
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
        (RUN_DIR / "cleanup.json").write_text(json.dumps(evidence, indent=2))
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
        await run_async(args, validation_runner=validation_runner)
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
        run(args, validation_runner=validation_runner)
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

# Cell 8: Inspect Run Artifacts  # NOTEBOOK_ONLY_SECTION

print("Metrics:", RUN_DIR / "metrics.jsonl")
print("Checkpoints:", RUN_DIR / "checkpoints.jsonl")
print("Validation:", RUN_DIR / "validation_examples.jsonl")
