# Spec Refinement Workflow

Changes an existing synthetic dataset generation spec, for any task type and output format, so
that it produces the data the change asks for without guidance the change no longer needs. The
user's requested change, or a standalone next-step record's `data.sdg` block, defines what changes.

Edit the spec when the change fits its structure. Otherwise rewrite it with
[spec-authoring-workflow.md](spec-authoring-workflow.md), keeping what still holds: the Output
Schema's evaluation contract, checks that held, field definitions that still apply.

## Inputs

- **The current spec** and **the change**: the user's requested change, or a standalone next-step
  record's `data.sdg` block (State C in `../overview.md`): `targeting`, `input_data`,
  `output_format`, `verification_mode`, and `rewrite_reason` for a rewrite
  ([next-step-recommender/references/next-step-record.md](../../next-step-recommender/references/next-step-record.md)
  defines the fields).
- **The input file's actual keys**, when the job has input data.
- **Observed samples and their service verification feedback, and job logs**, when the change
  fixes a failed sample or job.

A record's `data.sdg` block already carries the diagnosis and its evidence: apply its targeting as
given and do not re-diagnose from gap-analysis output.

## Applying the Change

- Whenever the input files or their keys change, regenerate the Input Data section from the
  files' actual keys ([spec-format-guide.md](spec-format-guide.md#input-data)), and if the spec
  has an [Input Data Preparation](spec-format-guide.md#input-data-preparation) section, make it
  load only the files Input Data declares and use only their current keys. Otherwise the generated
  code can read the wrong file or miss fields.
- Update the [record validity contract](spec-format-guide.md#record-validity-contract) for the
  changed fields and any failure evidence, including their correctness checks and verification
  mode. Keep unaffected checks.
- Write the new version to a new path, never over the previous version.
- A changed spec needs fresh sample code: run a new sample from it before full generation.

## Approval

Show the user the changed sections and the reason for each. ⏸ Get approval before writing. The
previous version is kept, so the change is reversible.
