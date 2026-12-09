# Portable Artifact Support

Generated criteria and monitoring code always needs an adjacent helper bundle, even when the skill is installed. A packaged command runs from the installed tree only when every skill module it imports is already beside it; one that imports across capability directories and any copied command need the bundle below.

## Prepare the bundle

1. Read the template/script and its literal skill-module imports, including imports in its helper modules. Generated criteria/monitoring templates need `directory-management/scripts/run_log.py` and, when imported, `model-deployment/scripts/criteria_validation.py` or `alarm_validation.py`. The alarm-delete bundle needs only `alarm_validation.py` and `run_log.py`.
2. Confirm the local artifact directory and files to copy. These local copies create no AWS resource or charge. New copies can be deleted; replacing an existing file is reversible only if its original is backed up. State which files will be replaced and whether a backup exists, then obtain approval or choose a new empty directory.
3. Copy each confirmed source unchanged with `cp -f <confirmed-source> <artifact-dir>/`. When the execution shell cannot see the installed path, read the source with the file tool and write it unchanged into the artifact directory instead.

For generated criteria and monitoring templates, `RUN_LOG_WRITER_DIR` names the absolute artifact directory containing all adjacent modules, e.g. `/work/projects/claims/notebooks` for a notebook. Other templates use it for the writer directory described in the directory-management overview's Run Log section. A **criteria file** holds the criterion; a **run-log entry** records an outcome; an **artifact bundle** holds generated executable code and its support modules.

For a packaged command copied outside the installation, preserve its skill-relative path under `<project-dir>/scripts/skill-support/references/<capability>/scripts/` and copy imported skill modules beside it. Preserve other relative resources it reads.

## Execute the artifact

A script imports modules from its own directory. Start a notebook kernel in the artifact directory and use absolute project/input/output paths.

Restart after changing module copies and retain the template's identity checks; a cached module can come from another project.
