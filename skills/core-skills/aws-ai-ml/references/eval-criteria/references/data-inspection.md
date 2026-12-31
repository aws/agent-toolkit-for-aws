# Data Inspection

## Step 1: Establish whether there is an evaluation dataset

Get the path from context, or ask.

- **No evaluation dataset**, or the user only wants general capability → the evaluator has to be a
  standard benchmark. Read `benchmark-route.md` and follow it instead of the steps below, it
  produces the metric plan on its own.
- **Has one** → continue.

## Step 2: Read the head of the file to get its shape

The read transfers a few kilobytes of the dataset the user named in Step 1 and costs nothing.
Never load the whole dataset. Skip the read only if you already examined **this** dataset
earlier in the conversation and can describe it as Step 4 requires. Never sample twice from the same dataset in the same project.

- **S3:** `aws s3api get-object --bucket <bucket> --key <key> --range bytes=0-8191 /dev/stdout`
  transfers only the first 8 KB whatever the object size. Discard the final line (usually
  truncated mid-record); widen to `bytes=0-65535` if fewer than ~5 complete rows survive.
- **Local:** `head -n 10 <path>`

From these rows and the use-case spec, extract the following:

- **the target field**: the field that holds the gold answer, as a dotted path;
- **its item key**, when the target is a list of objects: the key holding each object's category;
- **a group field**, when rows belong to distinct sub-populations (a task, a source, a domain).

## Step 3: Get the sample and the label distribution from a Data Quality job

- Present the fields the job will count: the target field, its item key if any, and the group field
  or that there is none.
- Tell the user that it is one billed job whose cost scales with the row count, that it runs code
  only with no per-row model calls, and that it registers the dataset in SageMaker Hub as a pointer
  to the S3 object (nothing is copied, and the entry can be deleted).
- Name the output prefix the job writes under: the S3 prefix the project's earlier SageMaker jobs
  used, from the run log or `SageMakerConfig`, otherwise `s3://<default bucket>/<project name>`,
  with the default bucket from PySDK's `Session().default_bucket()`.
- For a local file, add that it is first uploaded to S3 under that prefix, where it stays until
  deleted.

⏸ Wait for the user to approve the job or correct a field or the prefix.

1. **Put the dataset in S3.** A dataset already in S3 stays where it is. For a local file, upload it
   once with `aws s3 cp <path> <output prefix>/datasets/<file name>` and use that URI from here on. If the environment is not
   verified, activate `sdk-getting-started` first.
2. **Register it** with `../../dataset-quality/references/dataset-service-api.md` § _Dataset Import_,
   `DatasetFileFormat` `Custom` unless the dataset matches a named format.
3. **Create a label distribution spec.** Copy the with-group or no-group template from `label-distribution-spec.md` to
   `specs/label_distribution_spec.md` and fill its placeholders from the information you extracted in Step 2.
4. **Run it** through `../../dataset-quality/references/bring-your-own-spec.md` on its skill-caller
   lane: caller `eval-criteria`, spec kind `characterization`, the output prefix above, run-log
   step `derive-evaluation-criteria`, iteration 0, waiting for the result. Its gate
   `byo-spec-run-or-review` is waived by name for this job, because every criterion is `code!` and
   user permission given in calling skill.
5. **Convert the report** with the `metadata.json` URI the job returned:

```bash
python3 <skill-root>/references/eval-criteria/scripts/dq_to_data_profile.py \
    --metadata <metadata.json URI> \
    --sample specs/data_sample.jsonl --profile manifests/data_profile.json
```

**If the user declines, or the upload, registration, job, or conversion fails:** report the error, then sample
the head and tail instead (`head -n 10 <path>; tail -n 10 <path>` locally; for S3, the Step 2 head rows
plus a tail read with `--range bytes=-8192`, discarding its first, partial line), and record the label
distribution as `unknown`. Never estimate it from the sample.

## Step 4: Describe what you observed

Describe the label distribution only from `manifests/data_profile.json`, or as `unknown` when
the Step 3 conversion did not succeed or the profile records it as `unknown`: never from the sample, and never as
skewed or balanced without its counts. When there is a group field, describe it per group. Take the
row count from the profile.

Present a short description covering generalizable aspects across the full sample, covering: structure and schema, field lengths, answer and section delimiters,
content sections, label inventory, stylistic conventions, preambles or commentary, reasoning
traces, PII handling, row count, and whether a `system` field is present and, if so, whether its
content is identical across every record or varies. For example:

> "Context–query–response triplets averaging 800/40/200 words; queries solicit 2–3 pieces of
> information; responses carry untagged reasoning followed by a final answer delimited by
> `Answer: ###`; ~1,400 rows."

**Mark each property `invariant` or `variable`.** Invariant means it held in _every_ record you
sampled; variable means it differed across them.

## Step 5: Save the sample and record it

When the Step 3 conversion succeeded, it already wrote `specs/data_sample.jsonl`. Otherwise write the
sampled records to `specs/data_sample.jsonl` under the project directory, one record per
line, exactly as they came back from the fallback read — no reformatting, no paraphrasing, no added fields, truncated records
dropped.

Write the description to `specs/data_description.md`: the prose from Step 4, then one line per
property as `<property>: <invariant|variable> — <what you observed>`.

Then record the sample: run the writer (`../../directory-management/overview.md` § _Run Log_) with
`--kind artifact --step derive-evaluation-criteria --iteration 0 --status created` and these fields:

| Field                       | Value                                                                                                                                                   |
| --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `source`                    | the dataset path from Step 1, as given                                                                                                                  |
| `sample_file`               | path to the saved records, relative to the project directory                                                                                            |
| `description_file`          | path to the description                                                                                                                                 |
| `sampled_records`           | how many complete records the sample holds                                                                                                              |
| `approximate_total_records` | the profile's `row_count`; when the Step 3 conversion did not succeed, or the count is `unknown`, S3 object size ÷ average row size, or `wc -l` locally |
| `profile_file`              | `manifests/data_profile.json` when the Step 3 conversion succeeded, otherwise `unknown`                                                                 |
| `dataset_s3_uri`            | the S3 URI Step 3 used, when it uploaded a local file                                                                                                   |

Then return to `../overview.md` Step 1b.
