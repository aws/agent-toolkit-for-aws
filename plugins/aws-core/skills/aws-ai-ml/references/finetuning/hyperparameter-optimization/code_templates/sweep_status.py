# Hyperparameter Sweep Status

# Cell 0 [markdown]: Hyperparameter Sweep Status

# Reports where a sweep stands, once, and exits, from its Processing job and the
# manifests it syncs to S3. Never waits, polls, or writes. Run it when the user
# asks, not on a timer.
#
# Settings come from <project>/sweep_target.json and, for the newest sweep,
# <project>/sweep_config.json; nothing in this file is edited except JOB_NAME. Run
# it from <project>/scripts/, beside check_sweep_config.py. Reading needs no
# launch approval.

# Cell 1: Configuration

# None = the project's newest sweep job. Set a job name to report on another one.
JOB_NAME = None

import os  # noqa: E402

import check_sweep_config as sweep_files  # noqa: E402

# The same project dir the launcher derives, so this finds the same job and
# manifests. sweep_files.__file__ rather than this file's, which a notebook does
# not define.
PROJECT = os.path.dirname(os.path.dirname(os.path.realpath(sweep_files.__file__)))
LOADED = sweep_files.load(PROJECT)
sweep_files.require_target(LOADED)

# Cell 2: Find the Sweep

from sagemaker.core import Attribution, set_attribution  # noqa: E402

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

from sagemaker.train.hyperparameter_optimization import (  # noqa: E402
    HyperparameterOptimizationRun,
    HyperparameterOptimizer,
)

if JOB_NAME:
    # A named job needs only the target; the config may have changed since.
    sweep_files.apply_target(LOADED.target)
    RUN = HyperparameterOptimizationRun(job_name=JOB_NAME, region=LOADED.target["region"])
else:
    RUN = HyperparameterOptimizer.from_config_file(
        LOADED.config_path, sagemaker_session=sweep_files.session_for(LOADED.target)
    ).latest_run()

# Cell 3: Report

if RUN is None:
    print("No sweep job found for this project. Launch one with sweep_launcher.py.")
else:
    print(RUN.report())
