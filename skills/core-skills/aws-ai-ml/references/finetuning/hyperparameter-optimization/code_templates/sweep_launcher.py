# Hyperparameter Sweep Launcher

# Cell 0 [markdown]: Launch the Hyperparameter Sweep

# Starts the sweep as a SageMaker Processing job through the SDK's
# HyperparameterOptimizer and returns at once; the sweep keeps going after this
# notebook or terminal is closed. Check on it later with sweep_status.py; nothing
# here waits or polls.
#
# Every setting comes from <project>/sweep_config.json and <project>/sweep_target.json;
# nothing in this file is edited. Run it from <project>/scripts/, beside
# check_sweep_config.py and the wheels/ dir.
#
# Billing: you pay for the Processing job (one small CPU instance, for as long as
# the sweep runs, up to 5 days) plus every fine-tune, evaluation and retry it starts.

# Cell 1: Check the Approval and Load the Config

# ---------------------------------------------------------------------------
# LAUNCH GATE: nothing is submitted unless <project>/launch_approval.json names
# the SHA-256 that check_sweep_config.py printed for the exact bytes of
# sweep_config.json and sweep_target.json read below.
#
# The agent writes that file ONLY after the user has explicitly confirmed, in
# conversation, that they want the sweep to run and to spend. Any edit to either
# file, whitespace included, needs a new confirmation; so does extending the sweep
# with a higher budget.n_trials. Approvals do not expire.
#
# The check and the load stay in this one cell, so an edit made after it cannot
# reach the job: the optimizer built here is the one Cell 3 launches.
# ---------------------------------------------------------------------------

import glob
import os

import check_sweep_config as sweep_files

# Derived, never configured: the parent of the scripts/ dir holding
# check_sweep_config.py, so a copied project cannot point at another one.
# sweep_files.__file__ rather than this file's, which a notebook does not define.
CODE_DIR = os.path.dirname(os.path.realpath(sweep_files.__file__))
PROJECT = os.path.dirname(CODE_DIR)
LOADED = sweep_files.load(PROJECT)
sweep_files.check_launch_approval(LOADED)
sweep_files.require_target(LOADED)

from sagemaker.core import Attribution, set_attribution  # noqa: E402
from sagemaker.train.hyperparameter_optimization import HyperparameterOptimizer  # noqa: E402

# Before the session is built: its client reads the attribution once, and
# optimize() forwards it to the sweep job and its trials.
set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

HPO = HyperparameterOptimizer.from_config_file(
    LOADED.config_path, sagemaker_session=sweep_files.session_for(LOADED.target)
)

# Cell 2: SDK Wheels

# Every wheel copied from sdk-getting-started/beta-artifacts/. The job checks each
# one's SHA-256 before it installs anything. None when wheels/ is empty: sagemaker
# 3.31.0 came from PyPI, so the job installs this environment's SDK versions from PyPI.
SDK_WHEELS = sorted(glob.glob(os.path.join(CODE_DIR, "wheels", "*.whl"))) or None

# Cell 3: Launch

RUN = HPO.optimize(sdk_wheels=SDK_WHEELS)
print(f"Started sweep job {RUN.job_name} in {RUN.region}.")
print(f"Job ARN {RUN.job_arn}")
print(f"Approved sha256={LOADED.sha256}")
print("Check on it later with sweep_status.py; this launcher does not wait.")
print("You are billed for this job plus every fine-tune, evaluation and retry it starts.")
