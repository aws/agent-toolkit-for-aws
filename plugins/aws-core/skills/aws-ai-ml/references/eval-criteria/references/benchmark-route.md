# Benchmark Route

Author a metric plan whose evaluator is a standard benchmark. The benchmark dataset must be in S3
before the evaluation can run, and the criterion must be registered in Hub in the same account and
region the job runs in.

## Step 1: Pick one benchmark

Choose from `../../model-evaluation/references/benchmark-evaluation.md`, matching the benchmark to
the capability this use case depends on. The evaluation job supports `mmlu_pro` and
`gpqa_diamond` only (also listed in `evaluator-resolution.md` § Public Benchmark); if the
capability needs another benchmark, tell the user it has no validated workflow in this reference
and offer a custom scorer instead.

Present the choice and say what the benchmark measures: performance on the benchmark's own
records, not on the user's.

⏸ Wait for the user.

## Step 2: Get the benchmark dataset into S3

Ask the user to download it:

> "Running [benchmark] needs its dataset in S3. Please download it and tell me the local path —
> I'll upload it from there."

If they ask where to get it, point them at the benchmark's public dataset page. Search for the
benchmark by name to confirm the source rather than guessing a URL.

The records must be in the shape the benchmark-evaluation reference's *Available Benchmarks* table
gives: `mmlu_pro` takes the standard TIGER-Lab/MMLU-Pro records as downloaded; `gpqa_diamond` takes
pre-rendered `prompt`/`target` rows, so convert the raw GPQA columns before uploading. The upload may
be a single `.jsonl` object or a prefix.

⏸ Wait for the user.

Upload the file and keep the URI:

```bash
aws s3 cp <local-path> s3://<bucket>/<prefix>/
```

Confirm the object is there before continuing:

```bash
aws s3 ls s3://<bucket>/<prefix>/
```

## Step 3: Ask whether the user wants a pass/fail bar

A benchmark criteria is a `PublicBenchmark`; its bar, when it has one, is a
`BenchmarkPassConditions` entry (`evaluation-criteria-schema.md` § *Fields*). The two ways to run:

- **With a bar** — gate `benchmark_accuracy` (the mean of the benchmark's `accuracy`), and the run reports
  a `PASS`/`FAIL` verdict against it (Steps 4a–4b below).
- **Without a bar** — omit `BenchmarkPassConditions`; the benchmark still scores every sample and
  the run reports the **raw benchmark score** (the mean of `accuracy`) with the verdict `NONE`.

Ask the user which they want:

> "Do you want a pass/fail bar on this benchmark (an accuracy the model must reach), or just the
> raw benchmark score?"

⏸ Wait for the user. If they want only the raw score, **skip Steps 4a and 4b** and go to Step 5.

## Step 4a: Take the benchmark's metric (only if a bar was requested)

A benchmark emits a primary per-sample metric; for `mmlu_pro` and `gpqa_diamond` it is `accuracy`
(1 for a correct answer, 0 otherwise). Aggregate that metric into the benchmark's overall score
with one `MetricAggregations` entry that takes its `mean` under the name `benchmark_accuracy`,
then make the bar one `BenchmarkPassConditions` condition on that name, such as
`benchmark_accuracy >= 0.70`. Naming the overall score this way keeps the same shape as a custom
benchmark and gives a leaderboard one value to read.

```json
"MetricAggregations": [
  {"MetricName": "accuracy", "Name": "benchmark_accuracy", "AggregationType": "mean", "Direction": "higher_is_better"}
]
```

A `PublicBenchmark` needs no `PerSamplePassConditions`.

## Step 4b: Set the threshold (only if a bar was requested)

Pick an absolute accuracy, for example 0.70. Derive it from the sources in `metric-derivation.md`
Step 6 and record which one you used. Keep it above the benchmark's random baseline, the accuracy
of guessing one option at random — 0.25 for a four-option benchmark such as `gpqa_diamond`, lower
for a benchmark with more options:

| Benchmark | Options per question | Random baseline |
|---|---|---|
| `mmlu_pro` | 10 | 0.10 |
| `gpqa_diamond` | 4 | 0.25 |

Record it in the metric plan as the accuracy bar.

Present the threshold and its basis.

⏸ Wait for the user.

## Step 5: Save the plan

Write `specs/metric_plan.md` holding the benchmark, its metric, the S3 URI from Step 2. When a
bar was requested, also record the benchmark condition (for example `benchmark_accuracy >= 0.70`) and its
basis; when it was not, record that the criteria has no `BenchmarkPassConditions` and the run
reports the raw benchmark score only.

The evaluation job does not read a dataset from the criteria, so the S3 URI is passed to the job
as its dataset (`../../model-evaluation/references/benchmark-evaluation.md`).

Return to `../overview.md` Step 2, then continue through Steps 3–6. The pauses above
approved the benchmark, the dataset location, and the threshold — they do **not** cover
Step 5. Its save-and-register approval is still due before writing the criteria file or running the Step 6 Hub import.
