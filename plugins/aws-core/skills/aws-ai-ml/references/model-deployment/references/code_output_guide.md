# Code Output Guide (Deployment)

The shared `../../code_output_guide.md` owns the common output rules: mode selection,
reading code templates, Notebook Mode and Script Mode formatting, and resumption after
interruption. Read it first. This file adds what is specific to deploying a model. It overrides
one shared rule: the shared guide's "install the packages" dependency rule does not apply to the
SageMaker SDK on a deployment pathway or in an optimization sub-workflow (see Dependencies below);
otherwise nothing here overrides it.

Every deployment reference supports both notebook mode and script mode.

## Deployment-Specific Rules

- Keep the template's Record the Deployment cell: Monitoring, Cleanup and a later `replace` read the run log it writes.

## Project Directory

Set up the project directory before the deploy step writes its first file. The directory is
`./<project-name>/` under the current working directory, never `~`, `/tmp`, or another path, and
the user confirms its name before anything is created in it (`../../directory-management/overview.md`,
Principle 1 and § _Directory Structure_). Every generated file, the deploy script or notebook
included, goes under it. Later steps (monitoring, cleanup, a replace) and the run log find the
deployment's files under the project directory, and `/tmp` may be cleared.

## Dependencies

- For a deployment pathway and for the optimization sub-workflows, the SageMaker SDK comes from `sdk-getting-started`; do not install or upgrade it, because that can change the SDK that `sdk-getting-started` checked, and a running kernel keeps the old one loaded. Otherwise install the packages the reference names before writing or running the script, not inside the script.

## Running a Deployment

Each deployment reference names the cell that waits on AWS. Ask the user to choose: you run it now
and report back, or it is submitted and the turn ends, telling the user what was submitted (the
names the reference lists) and when. If you cannot run cells here, tell the user to run them. In notebook mode that cell blocks until AWS
finishes, so submitting means the user runs it and comes back; in script mode, run the script in
the background. Check later with the reference's command, and
report a `Failed` status with its reason. In script mode the cells are one script: run it once (in
the background for a submit) and read its output; re-running it repeats every create call, and
each reference says what that does.
