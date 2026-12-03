# Resume and Failure

Detail behind `overview.md` §7 and §7a. Each failure is retried with the same
candidate up to `budget.max_retries_per_trial` times.

| Outcome | Result |
|---------|--------|
| Fine-tune fails | Retried; recorded with the job's failure reason. |
| Fine-tune succeeds, evaluation fails | Retried; recorded with the evaluation's or failing step's reason. |
| Evaluation succeeds but the objective cannot be read | Retried, but this is a wiring problem, not a bad candidate: see `metric_sources.md`. |
| Nothing could be submitted | Retried; recorded with the submission error. |
| Early stopping pruned the trial | **Not a failure.** See below. |

Every attempt is appended to the manifest before the next decision. `status` is the
trial rollup; `ft_status` and `eval_status` are the jobs' own statuses. Known gap: a
trial whose job the sweep lost sight of is still recorded `Failed`, even if its
fine-tune completed and billed in full, so check the job itself before calling it a
failure.

## When the sweep halts

Once running trials finish and are recorded, the job ends Failed, with the reason,
when:

- a trial fails `1 + budget.max_retries_per_trial` times in one launch;
- `budget.n_trials * (1 + budget.max_retries_per_trial)` attempts have started
  over the whole sweep, counting retries, failures and prunes (the attempt cap,
  which cannot be set);
- three times `budget.n_trials` attempts in a row fail to score (with the
  defaults, the attempt cap is usually reached first).

## What relaunching does

`sweep_launcher.py` refuses while a sweep job on the same prefix is running or
stopping, because two jobs would overwrite each other's manifests. Otherwise the new
job:

1. Downloads the manifests from S3 and reads the `sweep_id` pointer.
2. **Adopts** any trial whose last record is `Started`: its job may still be running,
   so it is watched, not resubmitted; if nothing is running, it takes the retry path.
3. Re-attempts any trial whose last record is `Failed`, with the same candidate.
4. Replays the scored trials into a fresh searcher; searcher state is in memory only.
5. Continues until `budget.n_trials` trials have finished (scored or stopped
   early), with at least one scored.

A re-attempt **appends** and never overwrites the earlier, still-billed record, so
one trial index can have several records. Failed trials are never shown to the
searcher.

## Stopped, timed out, or killed

`aws sagemaker stop-processing-job --processing-job-name <name> --region <region>` or the job's runtime limit (fixed at 5 days)
sends a stop signal; the
sweep stops its in-flight fine-tunes and evaluations and writes their records. If the
job is killed first, those trials stay `Started` and the next launch adopts or
re-attempts them. The manifest is fsynced after every record and skips a torn final
line. It syncs to S3 every minute and at exit, so S3 can trail by up to a minute
after a hard kill.

## Pruned trials are not failures

A `Pruned` trial is not retried and does not halt the sweep, because the decision was
deliberate. It is not told to the searcher (no objective), and counts toward the
attempt cap, the spend and `budget.n_trials`. Early stopping is always on (see
`metric_sources.md`).

Nothing is pruned until a rung has at least `min_history` readings **and** enough
that the keep-fraction admits more than one. With `eta = 3` that is six readings, so
the first several trials always run in full. Readings count by the **fine-tune's**
status, not the trial's: a completed fine-tune produced a real loss even if its
evaluation failed, and gating on the rollup could stop pruning altogether.

`StopTrainingJob` is issued as soon as a trial fails a rung, but a job close to
finishing can complete anyway and bill in full. That trial is **scored, not pruned**,
with a warning, because discarding a paid-for result is the worst outcome.

Early stopping pays on **long** fine-tunes. The rungs are fixed optimizer-step counts
(25, 75, 150), so on a small dataset a short trial can finish before the first rung
and simply runs in full. MLflow also publishes nothing for the first minutes of
training, so a four-minute fine-tune leaves almost nothing to reclaim. Neither case
costs more than running without early stopping.

## The manifest is the irreplaceable part

It is the only place a trial's fine-tune is paired with the evaluation that scored
it, and nothing rebuilds it from the account. Deleting it from S3 loses paid-for
results; only do so to start a genuinely fresh sweep.
