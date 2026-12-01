# CloudWatch Omni: Experiments (agent quality gates)

> **Tool capability:** the CloudWatch Omni Experiments operations in the AWS CLI and SDKs, called with the caller's own AWS credentials: `aws cloudwatchomni <operation>` or `boto3.client("cloudwatchomni")`. The operations are `CreateExperiment`, `GetExperiment`, `ListExperiments`, `UpdateExperiment`, `DeleteExperiment`, `StartExperimentRun`, `GetExperimentRun`, `ListExperimentRuns`, `PutExperimentRunResults`, `CompleteExperimentRun`, `StopExperimentRun` and `DeleteExperimentRun`. Scoring one-off traces, online evaluation, evaluators and datasets themselves live in [agent-evaluation.md](agent-evaluation.md); this file adds the experiment, the run, the rule and the verdict.
>
> **If the operations aren't available** (the AWS CLI or SDK reports an unknown `cloudwatchomni` operation such as `list-experiments`): the customer's AWS CLI or SDK predates Experiments, which is not evidence that Experiments is unavailable. Give it **one or two lines at the end of the answer**: the call that failed, and the AWS CLI/SDK upgrade from [programmatic-access.md](programmatic-access.md) as a command for the customer to run. It never replaces the answer. Answer the user's question in full from this file and from the data, names and ids they gave you, exactly as you would with the operations available, including every "tell the user ALL of this" item and every confirmation step a write needs. Don't try more live calls after the first unknown-operation error, and never run an installer or upgrade on the host yourself.

Use when the user asks to:

- "Which experiments do I have for this agent?" / "show the runs of this experiment" / "what did the last run score?"
- "Why did this run fail?" / "why did the quality gate fail on my PR?" / "explain this verdict"
- "Compare these two experiment runs" / "did the new agent version pass the gate the old one failed?"
- "Stop this run" / "a run has been RUNNING for hours" / "delete this experiment" / "delete this run"
- "Gate my pull request on agent quality" / "fail the CI build when the agent gets worse"
- "Create an experiment for my agent" / "point my experiment at a different runtime"

A prompt or agent change measured without an experiment (re-score a dataset after an edit, A/B two prompts, open a CR with before and after) is "Change, re-run, compare" in [agent-evaluation.md](agent-evaluation.md), Section 8. Use this file only when the request involves an experiment, a run, a verdict or a CI quality gate.

---

## 1. What an experiment is

An **experiment** fixes what is tested: one agent, its `target` (`serviceName`, `environment` and a `definition`: an AgentCore Runtime's `runtimeArn`, an https endpoint, or `custom` for anything else). It also holds an **execution role**, a **results log group** under `/aws/cloudwatch/experiments/` and its trace log groups (`experimentConfig.dataset`), which `update-experiment` can change (section 5). A different agent or runtime is a different experiment. Each run names the dataset it tests and declares the evaluators it is scored with, so runs of one experiment can test different datasets (a smoke set and a full set, say). **Neither belongs to the experiment:** a request that starts from a dataset ("run this dataset against my agent") or from an evaluator ("also score it for faithfulness") still creates the experiment from the agent, and names the dataset and evaluators on the run. Creating or versioning a dataset, and choosing or building an evaluator, are in [agent-evaluation.md](agent-evaluation.md), sections 6 and 3.

A **run** tests one version of the agent against one version of a dataset, scores every case, and stores a summary. **A run is immutable once reported:** there is no update operation for a run, and none of the twelve operations changes one. A different dataset, evaluator set, rule, agent version or `metadata` is a new run, with a new run id. A run reported with a mistake is corrected by reporting a new run; the wrong one can then be deleted with `delete-experiment-run` if the user wants it gone (a confirmed write; the records it wrote to the results log group stay, section 5). A stricter or different rule is a new run too, and its pass rate answers a different question from the old run's: their `ruleContentHash` differs, so the two pass rates aren't like for like. The hash covers the rule's **content** — its `caseCriteria` and `gates` together — and not its `name`: renaming a rule without changing a threshold or a gate leaves the hash the same, so the two runs still compare like for like. Treat the hash, never the name, as the answer to "same rule?". (A `latestPassed` control is unaffected either way: it matches on dataset, dataset version and evaluators, never on the rule.) What `update-experiment` can change is the experiment's name, description, configuration and **baseline run** (`--baseline-run-id`, section 5), never a run. A run that carries a **rule** also gets a **verdict** (`PASSED`, `FAILED` or `DID_NOT_FINISH`); a run without a rule gets scores only. CI gates on the verdict.

| | Reported run | Hosted run |
|---|---|---|
| Who runs the cases | The caller's own code, on a laptop or in CI | The service, on AgentCore batch evaluation |
| Starts with | The first `put-experiment-run-results` for a new run id | `start-experiment-run` |
| Ends with | `complete-experiment-run`, which returns the verdict | The service, when it has ingested the results |
| Run id | Chosen by the caller (for example the CI build id); never starts with `run-` | Generated by the service (`run-…`) |
| Needs | Any agent and dataset | An AgentCore Runtime agent and a published AgentCore dataset version |

Run statuses: `RUNNING`, then `COMPLETED` or `DID_NOT_FINISH` (both final). `STOPPING` occurs only for hosted runs. A run that did not finish always carries a `statusReason`: `STOPPED`, `RUNNER_FAILED`, `RESULTS_WRITE_DENIED`, `RESULTS_WRITE_FAILED` or `INTERNAL_ERROR`.

The experiment ARN is `arn:aws:cloudwatch:<region>:<account>:experiment/<experimentId>`. Runs have no ARN; run operations are authorized on the parent experiment.

### Operating contract

- **The service owns the verdict.** Report the verdict, the decisive check and `verdictReason` exactly as the service returns them. Never compute a pass rate, a verdict or a check yourself, and never re-derive one from case scores. `GetExperimentRun` is authoritative. A run's pass rate is the one pass rate you may show, because the service computed it against the user's own rule; this is the exception to the "no pass rate" rule in [agent-evaluation.md](agent-evaluation.md).
- **A run's numbers mean nothing until its status is `COMPLETED`.** A `RUNNING` run already carries `summary.passRate` and a full `checks[]` with `passed` on each, computed over the cases reported **so far** — a run that has reported 1 of 3 cases shows `passRate` 1.0 and every check passing. Those figures are not a result and not a prediction, and stopping the run freezes them rather than correcting them, so a `DID_NOT_FINISH` run keeps the same misleading numbers. Check `status` first; while it is `RUNNING` or `STOPPING`, say the run isn't finished and give `summary.casesReported` against `summary.casesTotal` as progress instead of a pass rate, and never read `verdict` or `checks` as the outcome.
- **A verdict only ever comes from the service.** Don't turn case scores into a pass or fail yourself, in any form: not from scores the user lists, a partial summary, or as an estimate or sanity check ("looks like it would fail" is a verdict too). Your count would not match the service's. A rule can carry checks the user didn't mention, such as the not-scored bar with its default; a case passes only when it passes every evaluator in the rule; and the pass rate is over the run's declared cases, not the ones in front of you. Instead, read the run with `aws cloudwatchomni get-experiment-run --experiment-id <experimentId> --run-id <runId>` and report its verdict, or ask for the ids so you can.
- **Report each evaluator separately.** A run's per-evaluator `metrics` are never averaged into one score.
- **Creating an experiment, starting a hosted run, reporting results, completing a run, stopping a run, deleting an experiment or a run, and updating an experiment are writes.** Reporting is one of them: the first `put-experiment-run-results` for a new run id **creates a run**, and `complete-experiment-run` ends it — a run is immutable once reported, so a wrong report stays in the experiment's history and can only be removed with `delete-experiment-run`. Show the user what you would report (the run id, the dataset and version, the evaluators, the rule, and how many cases) and get their answer first; "report these scores" is the request, not the confirmation. Name the experiment (and run) and its current state, say what will happen, then ask the user to confirm and end your reply there. Showing the command you would run is fine; running it, or saying it has been done, before the user answers is not. **A direct request ("delete my experiment X", "stop that run") is the request, not the confirmation:** it still gets the confirmation step, and the write runs only after the user answers it.
- **Ask for what the user didn't give; never fill it in.** `create-experiment` needs the agent's `service.name`, its `environment`, the target (for example the AgentCore runtime ARN), the execution role and the results log group. When any is missing, ask for it or find it with a read-only call (the `service.name` from `aws/spans`, the runtime from `list-agent-runtimes`) and show what you found; never invent a value such as `prod` for `environment`.
- **An experiment's target and type are fixed.** `update-experiment` changes only the name, description, configuration and baseline run. A different agent, runtime or kind of target is a new experiment: offer to create one, and leave the existing experiment alone. Never delete an experiment to recreate it, and never delete one the user didn't ask to delete.
- **Answer from the data the user gives you.** When the request includes run fields (scores, evaluators, `datasetId`, verdicts, metadata), answer from them in full. Don't hold the answer back because you can't read the run live; say what you'd confirm by reading it, then answer.
- **Never invent scores, cases or verdicts.** If a run has no rule, say it has no verdict; if case records can't be read, say so.

---

## 2. Finding experiments and runs

```bash
aws cloudwatchomni list-experiments                                   # experiments in the account and Region, newest first
aws cloudwatchomni list-experiments --target-service-name <serviceName>  # one agent's experiments
aws cloudwatchomni list-experiment-runs --experiment-id <experimentId>   # one experiment's runs, newest first
aws cloudwatchomni get-experiment --experiment-id <experimentId>         # the experiment, its run count and latest run
aws cloudwatchomni get-experiment-run --experiment-id <experimentId> --run-id <runId>  # one run: status, summary, metrics, checks, verdict
```

- `list-experiments` also filters by `--experiment-type DATASET`, `--created-after` and `--created-before`, and pages with `--max-results` (1 to 100) and `--next-token`; `list-experiment-runs` pages the same way.
- **Both list operations return `items` and `nextToken`** — not `experiments` or `runs`. Read `items[]`, and project with `--query 'items[].{…}'`.
- **Page to the end before you answer a question about all of them.** `--max-results` caps one page, so an answer built from the first page is wrong whenever the account has more: follow `nextToken` until the response has none, or set no page cap at all and let the AWS CLI page for you. `--max-items` is not that: it caps the **total** returned and hands back a `NextToken` when it cuts the list off, so it stops short exactly like a first-page answer unless you set it above a count you don't know yet. A page can come back with **no items and a `nextToken`**, which is not "nothing found" — keep going. This matters most for "is this name free?" and "is anything running?": a name check that reads one page can call a taken name free, so say how many experiments you read.
- Every other operation takes the experiment's **id** (`exp-` and 26 characters). To act on an experiment by **name**, find it with `list-experiments` (narrow it with `--target-service-name`) and use its `experimentId`. Names are not unique: when more than one experiment has the name, show the matches (id, `target.serviceName`, `createdAt`) and ask the user which one.
- `latestRun` on an experiment is the most recently started run, with its verdict when it has a rule.
- **"Is anything running?"** There is no filter for active runs, and `latestRun` shows only each experiment's newest run. List the experiments (narrowed with `--target-service-name` when the user names the agent), then `list-experiment-runs` for each, and report every run whose `status` is `RUNNING` or `STOPPING`, with its experiment. Say how many experiments you read. A reported run whose CI job was killed or lost is one of these: it stays `RUNNING` until it is completed or stopped, since nothing times it out, and stopping it is a write that needs the user's confirmation first (section 5).
- **"The run for PR 1234", "commit e0aa913", "deploy v42", "the last failed run":** list the experiment's runs and match the words against each run's `metadata` and `description`, or its `verdict`. Without the experiment, ask which one, or read the runs of the agent's experiments. When more than one run fits, show them and ask; never pick one.
- The dataset is on each run, not on the experiment: `list-experiment-runs` shows each run's `datasetId` and `datasetVersion`, and `get-experiment-run` has it as `run.dataset` (`source`, `id`, `name`, `version`). A hosted run always has a version, because starting one without it is refused (`FIELD_REQUIRED`, section 8); only a reported run can omit it.
- Each run summary carries `targetVersion` (the version of the agent the run tested), `datasetId`, `datasetName`, `datasetVersion`, `description`, `ruleName`, `ruleContentHash`, `metadata` (for example `gitCommit`, `promptVersion`, `modelId`), `verdict`, `passRate`, `casesTotal` and `passed`.
- **Visibility:** any caller whose IAM policy allows the action on the experiment's ARN can read the experiment and its runs. Case records in the results log group are filtered separately, so a user may see a run but not all of its cases. Report what was returned; never assume cases you could not read.

---

## 3. Explaining a run's verdict

> **When you explain a run's outcome, tell the user ALL of this:** the run's `status` and, for a run with a rule, its `verdict` and `verdictReason` as the service wrote them; for a `FAILED` run, the **decisive** check with its observed value and threshold, and on a `SCORE_REGRESSED` verdict the per-evaluator counts from that check's `observedByEvaluator`; when the decisive check is on an evaluator the run declared `LOWER_IS_BETTER`, that a **higher** score is the worse result for it, which is why its bound is a `max` — say this whenever the number looks small in absolute terms, because a score well under 1 can still be over the bar; which evaluator(s) drove it, from the run's per-evaluator `metrics`, each reported separately; the failing cases split into *quality* failures (`FAILED`) and *did not run or was not scored* (`TARGET_ERROR`, `TIMED_OUT`, `NOT_RUN`, `NOT_SCORED`), because they need different fixes; for `NOT_SCORED` cases, the cause from the evaluator's error code (most often `SPANS_MISSING`: the agent isn't instrumented or its `service.name` doesn't match), and that instrumenting the agent is setup, handled by the **`setting-up-cloudwatch-observability`** skill; and, for a run that did not finish, its `statusReason` and `statusDetail` instead of a verdict reason. Never recompute the verdict.

Read the run with `aws cloudwatchomni get-experiment-run --experiment-id <experimentId> --run-id <runId>`, then:

1. **Status first.** `DID_NOT_FINISH` means the run never reached a verdict on its cases. Read `statusReason`:
   - `STOPPED`: someone stopped it. `statusDetail` carries the detail.
   - `RUNNER_FAILED`: the hosted runner failed; `statusDetail` carries AgentCore's error. When that error is a denial, the permission belongs to the experiment's execution role (section 7).
   - `RESULTS_WRITE_DENIED`: the service could not write records to the results log group with the experiment's execution role (section 7).
   - `RESULTS_WRITE_FAILED`: a write to the results log group failed for another reason: the group or the run's stream was deleted, or CloudWatch Logs rejected a record (for example as too large). `statusDetail` names the group and the error, and the run has no run record. Fix the group, then run again with a new run id.
   - `INTERNAL_ERROR`: a service error; re-run.
2. **The checks.** Each gate in the rule is a check in `checks[]`, with its `metric`, `bound`, `observed`, `passed` and `decisive`. The service checks the gates in the rule's order, and when no `min` or `max` gate names `notScoredRate` it checks `notScoredRate` max 0.05 first. The first that fails is **decisive** and sets `verdictReasonCode`:

   | Check (`metric`) | `bound` | Fails when | `verdictReasonCode` |
   |---|---|---|---|
   | `notScoredRate` | `max` | Too many cases were not scored | `NOT_SCORED_RATE_ABOVE_MAX` |
   | `passRate` | `min` | Too few cases passed every case criterion | `PASS_RATE_BELOW_MIN` |
   | `evaluatorAverage` (with its `evaluatorId`) | `min` | One evaluator's average score is below the bound | `AVERAGE_BELOW_MIN` |
   | `evaluatorAverage` on a `LOWER_IS_BETTER` evaluator | `max` | Its average score is above the bound | `AVERAGE_ABOVE_MAX` |
   | `regressedScores` | none | Any case scored worse than the control (see below) | `SCORE_REGRESSED` |

   Rates are compared exactly: a rate equal to its bar passes. An `evaluatorAverage` bound is on the
   evaluator's own scale, not 0 to 1: a `max` of 2.5 on a 0-to-5 evaluator is accepted.

   A run with a **control** (`controlRunId`: an earlier completed run of the experiment on the same dataset) can also gate on it: a `vsControl` bound on `passRate`, `notScoredRate` or `evaluatorAverage` (`BELOW_CONTROL` when the run is worse than the bound allows), or the paired metrics `regressedCases` (`REGRESSED_CASES_ABOVE_MAX`), `fixedCases` (`FIXED_CASES_BELOW_MIN`), `regressedScores` (`SCORE_REGRESSED`, below) and `unpairedCaseRate` (`UNPAIRED_CASE_RATE_ABOVE_MAX`; when a rule has a control gate and doesn't name it, the service checks `unpairedCaseRate` max 0.05 right after the not-scored default, before the rule's own gates). Those checks also carry `controlObserved` and `delta` (positive is better). The control's pass rate under **this** run's `caseCriteria` is also on the run as `controlPassRate`, but only in the run **summary** that `list-experiment-runs` returns (and the experiment's `latestRun`): `get-experiment-run` does not return it, so from there take the control's value off the check's `controlObserved` instead of looking for a member that isn't in the response. It is absent on a run with no control. Name the control run when you report one.

   **`regressedScores`**, the one metric that takes **no** `bound`: it fails the run when, on any case both runs scored and any evaluator both runs have, the target scored **worse** than the control — lower, or *higher* for an evaluator whose `scoreDirection` is `LOWER_IS_BETTER`. Its check's `observed` is the number of regressed cases, and `observedByEvaluator` attributes them: one `{"evaluatorId", "count"}` per shared evaluator that regressed, `[]` when nothing did, and absent on every other check. Read it to name which evaluator regressed and on how many cases. Sending a `bound` with it is refused (`RULE_BOUND_INVALID`), and it needs a control like the other paired metrics (`RULE_CONTROL_REQUIRED`).

   **A control that didn't finish** gives the run the verdict `DID_NOT_FINISH` with `verdictReasonCode` `CONTROL_DID_NOT_FINISH`, though the run itself is `COMPLETED`: the comparison is inconclusive. Say so, and never report it as the run failing its rule; running both again is the fix. A **live control's run** (`role` `CONTROL`, section 6) never has a verdict or checks of its own: it is what its run (`targetRunId`) is compared with.
3. **The evaluators behind it.** From `metrics[]`, name the evaluator whose `passedCount` or `average` is low; for a categorical evaluator the answer is its `labelCounts` (how many cases got each label), not an average. A case passes an evaluator when its score is at least the case criterion's `minScore`, at most its `maxScore`, or its label is one of `passLabels`; a case passes the run when it passes every case criterion in the rule.
4. **The cases.** The case statuses:

   | Case status | Meaning | Usual fix |
   |---|---|---|
   | `FAILED` | Scored, and missed at least one rule threshold | The agent's behaviour: prompt, tools, model |
   | `COMPLETED` | Scored, in a run without a rule (no pass or fail) | None; add a rule for a verdict |
   | `NOT_SCORED` | A rule evaluator returned nothing (`SPANS_MISSING`, `SCORING_ERROR`, `SCORING_THROTTLED`, `EVALUATOR_ERROR`) | Instrumentation or scoring, not the agent's answers |
   | `TARGET_ERROR` / `TIMED_OUT` | The agent failed or ran out of time (`TARGET_INVOKE_ERROR`, `TARGET_RESPONSE_INVALID`, `TURN_TIME_LIMIT`) | The agent's availability or endpoint |
   | `NOT_RUN` | Never run (the run was stopped, `RUN_STOPPED`, or the case was never reported) | Re-run |

   A `COMPLETED` case can also have no score at all, when every evaluator call for it errored: the run's `metrics` then show a `scoredCount` of 0, and for a run with no rule `notScoredRate` can still read 0.0. Before calling a run scored, check each evaluator's `scoredCount` and the errors on the case entries.

   `SPANS_MISSING` is the common `NOT_SCORED` cause: the agent is not instrumented, or its spans had not reached CloudWatch when scoring ran. The platform's `AgentCore.Runtime.Invoke` span alone is not scoreable; the agent must emit its own OpenTelemetry spans with `session.id` set.

   **Always name the skill for the fix.** Instrumenting the agent is setup, not an Experiments change: say that the **`setting-up-cloudwatch-observability`** skill handles it, in every answer where a case was `NOT_SCORED` for `SPANS_MISSING` or the experiment's `serviceName` doesn't match the agent's spans. Don't give instrumentation steps from here.
5. **Drill into a quality failure.** Each case's turns carry a `traceId`. Open that trace ([query/trace-exploration.md](query/trace-exploration.md)) and read the evaluator's `explanation` on the case. To go from there to a change in the agent, see section 9. A trace- or tool-level evaluator is rolled up to one value per case, by default the lowest (`MIN`), so the worst turn decides.

If `NOT_SCORED_RATE_ABOVE_MAX` decided the verdict, say so first: the gate failed on scoring coverage, and the agent's answers may be fine.

> **When the user gives you scores and asks whether a run passed, tell the user ALL of this:** that you won't decide it from the scores, because only the service's verdict counts; why your count could differ from the service's (the rule's other checks, such as the default `notScoredRate` max 0.05; every case criterion, not just the evaluator in front of you; and the run's declared `caseCount`, where cases not reported count as not run); the command that reads the verdict, `aws cloudwatchomni get-experiment-run --experiment-id <experimentId> --run-id <runId>`; and an offer to read it for them if they give the experiment and run ids. Don't give a pass rate or a "likely" outcome either.

---

## 4. Comparing runs

> **When you compare runs, tell the user ALL of this:** that the runs belong to the same experiment (so the same agent), and when they belong to **different** experiments, that their numbers can't be compared at all (a different experiment can be a different agent, target or environment), so you don't give a winner: say which experiment each run is in, and offer instead to run both versions in one experiment on the same dataset with the same rule; whether they used the same rule (`ruleContentHash`), the same dataset (`datasetId`) and the same dataset version, and that a pass-rate comparison across different rules, datasets or dataset versions is not like for like; each evaluator's result for each run, separately (each run declares its evaluators, so compare an evaluator only between runs that both declared it); what differs between the runs (`targetVersion` and `metadata`); and each run's verdict. Make no improvement claim the numbers don't show, and say plainly when the newer run is not better.

**Which runs, when the user doesn't give run ids:**

- A run with a control (`controlRunId`) is compared with that control unless the user names another run: lead with its checks against the control.
- "The last two runs" are the newest two runs whose **status** is `COMPLETED`. Skip runs whose status is `RUNNING`, `STOPPING` or `DID_NOT_FINISH` and say you skipped them, and skip runs whose `role` is `CONTROL` (another run's live control). A `COMPLETED` run whose verdict is `DID_NOT_FINISH` (`CONTROL_DID_NOT_FINISH`) still has its own scores to compare; say its verdict was inconclusive.
- "Against the baseline" is the experiment's `baselineRunId` (section 5), which can differ from the last passing run and from a run's own control. Name the run you compared with; with no baseline set, say so and offer to set one.
- "Against the last passing run" is the newest `COMPLETED` run with verdict `PASSED` on the same dataset and rule (`datasetId`, `ruleContentHash`).
- With fewer than two completed runs, say so instead of comparing.

**"I deployed v42, did it regress?"** Find the agent's experiment (`list-experiments --target-service-name`; several: ask, none: offer to create one). Find the run for the deploy (section 2). With none, offer a hosted run on the endpoint the deploy went to as a re-run of the previous completed run (section 6), with `metadata` `deploy=v42`, confirmed like any start. While it is `RUNNING` there is no answer yet: say so and when to ask again. Once it is `COMPLETED`, compare it with the previous comparable run, as below.

1. List the runs: `aws cloudwatchomni list-experiment-runs --experiment-id <experimentId>` (find the id with `list-experiments`, section 2).
2. Read each run to compare with `get-experiment-run`.

   > **When the runs declared different evaluators, tell the user ALL of these, one by one, from the numbers the user gave you:**
   >
   > 1. **The evaluator only one run declared, with that run's number**, reported on its own: it has no comparison.
   > 2. Each evaluator both runs declared, compared one at a time with both runs' numbers.
   > 3. Whether the evaluator only one run declared improved can't be known: the other run can't be re-scored for it, because a run is immutable, so trending it needs later runs that keep declaring it.

3. **Check which evaluators each run declared.** Compare an evaluator only between runs that both declared it. An evaluator only one run declared is reported for that run alone, with no comparison, and its change can't be known: the other run can't be re-scored for it, because a run is immutable (section 1), so trending it needs later runs that keep declaring it. Compare the evaluators both runs declared, one at a time. Work from the run data the user gave you; you don't need to read the runs again to answer this.
4. Check `ruleContentHash`, `datasetId` and `datasetVersion` match: runs of one experiment can test different datasets. A run with no `datasetVersion` (a reported run that didn't record one): say the version isn't recorded rather than treating it as a mismatch. If they don't match, the answer to "did it improve?" is that these runs can't show it: lead with that and which one differs, give the numbers only as context, and recommend re-running both versions with the same rule on the same dataset and version. Never open with yes or no.
5. Give, per run: `targetVersion`, the `metadata` that changed, the verdict, the pass rate, and each evaluator's `average` and `passedCount` from `metrics` — or its `labelCounts` for a categorical evaluator, which has no average.

Runs of **different** experiments can test a different agent: don't compare their numbers. To compare two prompt or agent versions properly, run both against the same experiment on the same dataset and version, with the same rule (section 6; a run's `metadata` records what changed).

Case-by-case comparison (which cases flipped between runs) reads the case records in the experiment's results log group, one log stream per run (`<experimentId>/<runId>`).

---

## 5. Stopping, deleting and updating

> **When you stop a run or delete an experiment, tell the user ALL of this:** which run or experiment, and its current status (when the user didn't name the run, find it with `list-experiment-runs` and name it; never confirm with a placeholder run id); for a stop, that the run ends `DID_NOT_FINISH` / `STOPPED`, keeps the cases already reported and counts the rest as not run, that any caller allowed `StopExperimentRun` on the experiment can stop it (not only whoever started it), and that running the job again needs a new run id; for a delete, that it fails while a run is `RUNNING` or `STOPPING`, and that the records in the results log group are kept. Then ask for confirmation and end your reply; don't run it in the same turn.

**Stop** (`aws cloudwatchomni stop-experiment-run --experiment-id <experimentId> --run-id <runId> --detail "<why>"`; `--detail` up to 1,024 characters): the run ends `DID_NOT_FINISH` / `STOPPED`. Cases already reported are kept; the rest count as not run. Any caller allowed `StopExperimentRun` on the experiment can stop any of its runs, not only the one that started it. A hosted run moves to `STOPPING` first, while AgentCore stops. Stopping a run that has already ended returns its current state. Stopping either run of a live pair (a run and its live control, section 6) stops both.

A reported run stays `RUNNING` until it is completed or stopped. Nothing times it out: a killed process or lost CI runner leaves it `RUNNING`, which is the usual "run stuck for hours" case. Ask the user to confirm, then stop it. To run the job again, give the new run a new run id: a run id can't be reused once its run has ended (`RUN_TERMINAL`), and that includes a stopped run.

**Delete** (`aws cloudwatchomni delete-experiment --experiment-id <experimentId>`): deletes the experiment and its runs. Confirm with the user first, even when they asked for the delete directly, and run it only after they answer: a delete can't be undone. It fails with `ConflictException` (`EXPERIMENT_HAS_ACTIVE_RUNS`) while any run is `RUNNING` or `STOPPING`; stop those first. Records already written to the results log group are **kept**; deleting them is a separate CloudWatch Logs action. Deleting an experiment that doesn't exist succeeds. A large experiment's delete can take more than one call: `ConflictException` (`DELETE_IN_PROGRESS`) means repeat it to continue.

### Deleting a run, updating an experiment

> **When the user asks to change, correct or update a run, tell the user ALL of these, one by one:**
>
> 1. A run can't be changed: there is no operation that updates a run.
> 2. The fix is a new run with a new run id, carrying the corrected values.
> 3. The wrong run can then be removed with `delete-experiment-run`, a separate confirmed write; the records it wrote to the results log group stay.
> 4. **What `update-experiment` can change is the experiment, not a run: its name, description, configuration and baseline run.**
>
> **When you delete one run, tell the user ALL of this:** that only an ended run can be deleted, so a `RUNNING` or `STOPPING` run is stopped first; that its stored results and cases go with it, while the records it wrote to the results log group stay; and that its run id can't be reused. Confirm each write with the user first.

**Delete one run** (`aws cloudwatchomni delete-experiment-run --experiment-id <experimentId> --run-id <runId>`): deletes an ended run with its stored results and cases, and its run id can't be reused. Deleting a run deletes its live control's run too; a live control's run can't be deleted on its own. **The case and run records it already wrote to the results log group stay**, as they do when a whole experiment is deleted: say so every time, because the records are the customer's data in their own log group and deleting them is a separate CloudWatch Logs action. It is refused while the run is `RUNNING` or `STOPPING` (stop it first), and a run that doesn't exist succeeds. A very large run may need the call repeated (`DELETE_IN_PROGRESS`).

**Update** (`aws cloudwatchomni update-experiment --experiment-id <experimentId>` with `--name`, `--description`, `--experiment-config` and/or `--baseline-run-id`): changes only the members you pass. The target and the experiment type can't be changed; for another agent, runtime or kind of target, create a new experiment (and keep the old one unless the user asks to delete it).

**The configuration** (`--experiment-config`) is replaced in full: give `dataset.executionRoleArn` and `dataset.resultsLogGroup`, every trace log group you want in `dataset.traceLogGroups`, and `dataset.collectTraceStats` if it is on, because leaving any of them out clears them. **This is the trap worth saying out loud:** an `update-experiment` sent to change only the description, built by copying the role and log group but not `collectTraceStats`, turns trace stats off silently — the call succeeds and nothing reports the loss. Read the current configuration with `get-experiment` and send it back whole with your one change applied. A new role needs `iam:PassRole` on it. A configuration change is refused while a run is `RUNNING` or `STOPPING` (`EXPERIMENT_HAS_ACTIVE_RUNS`), so that no run sees two configurations; a rename or a new description is allowed at any time.

> **When you set or clear an experiment's baseline run, tell the user ALL of these, one by one:**
>
> 1. The call: `update-experiment --baseline-run-id <runId>`; `get-experiment` returns it as `baselineRunId`.
> 2. What qualifies: a `COMPLETED` target run of **this** experiment. A run of another experiment, a run not `COMPLETED` (for example still `RUNNING`) and a live control's run are refused.
> 3. Clearing it: an empty `--baseline-run-id` clears it, and deleting the baseline run clears it too.
> 4. Timing: it can be set while other runs are `RUNNING` or `STOPPING`, unlike a configuration change.
> 5. Effect: it changes no verdict; it records the reference point, and each run is gated only by its own rule.
>
> Then confirm with the user before running it.

**The baseline run** (`--baseline-run-id <runId>`) marks one of the experiment's runs as its reference point, the run its later runs are read against; `get-experiment` returns it as `baselineRunId`. It must be a **`COMPLETED` target run of this experiment**, and the service refuses anything else: `BASELINE_RUN_NOT_FOUND` (not a run of this experiment), `BASELINE_RUN_IS_CONTROL` (a live control's run, whether or not it has ended) or `BASELINE_RUN_NOT_COMPLETED`. A run that served as another run's historical control is itself a target run and can be the baseline. Pass an empty string to clear it, and deleting the baseline run clears it too. Unlike a configuration change, setting or clearing the baseline is allowed while runs are `RUNNING` or `STOPPING`, because it isn't configuration. It records the reference; it does not gate anything by itself: a run is still only gated by the rule it carries, whose `control` is chosen per run (section 6).

Before any of these, state the experiment (and run), its current status, and the effect above, and wait for the user to confirm.

---

## 6. Gating CI on agent quality

> **When you set up a CI gate, tell the user ALL of this:** each attempt needs a fresh run id: a reported run's `runId` matches `^[a-zA-Z0-9_.-]+$` (up to 128 characters), doesn't start with `run-`, and is never reused once its run has ended (`RUN_TERMINAL`), so use the CI build id plus the retry attempt; the experiment's `target.serviceName` must equal the `service.name` on the agent's own spans (`resource.attributes.service.name` in `aws/spans`), or every case is `NOT_SCORED`; every `evaluatorId` in the rule comes from `aws bedrock-agentcore-control list-evaluators`, never from memory; and how the job turns the verdict into an exit code, as in the table below.

There are two paths. Recommend the **hosted run** when the agent is an AgentCore Runtime agent and the dataset is a published AgentCore dataset version; otherwise, **report a run from your own evaluation code**. Either way the job maps the service's verdict to its own exit code; the customer owns that step:

| Exit code | When |
|---|---|
| `0` | `verdict` is `PASSED`, or `status` is `COMPLETED` with no `verdict` (a run with no rule: scores only) |
| `1` | `verdict` is `FAILED` |
| `2` | The run did not finish (`status` or `verdict` `DID_NOT_FINISH`), or any other `status` or `verdict` |
| `3` | An API error (a call failed, including a configuration the service rejects) |

**Before wiring either path, check:**

- the agent's runtime is `READY` (`aws bedrock-agentcore-control get-agent-runtime --agent-runtime-id <runtimeId>`);
- for a hosted run, the dataset has a published version (AgentCore runs hosted runs only on one);
- `aws/spans` has recent sessions for the agent's `service.name` (query `resource.attributes.service.name` in `aws/spans`, as in [query/sql-logs-traces.md](query/sql-logs-traces.md)). For an AgentCore Runtime agent it often carries the endpoint suffix, `<runtime-name>.<endpoint-name>`.

### The rule

A rule is the bar a run must clear. The service applies it; you send it as an `ExperimentRule`:

```json
{
  "source": "INLINE",
  "name": "pr-quality-gate",
  "caseCriteria": [
    {"evaluator": {"evaluatorId": "Builtin.Correctness", "threshold": {"minScore": 0.6}}},
    {"evaluator": {"evaluatorId": "<inverted-evaluator-id>", "threshold": {"maxScore": 0.3}}},
    {"evaluator": {"evaluatorId": "<categorical-evaluator-id>", "threshold": {"passLabels": ["<passing-label>"]}}}
  ],
  "gates": [
    {"metric": {"notScoredRate": {}}, "bound": {"max": 0.05}},
    {"metric": {"passRate": {}}, "bound": {"min": 0.85}}
  ]
}
```

- **`caseCriteria`** (0 to 20): each is `{"evaluator": {"evaluatorId", "threshold"}}`, and `threshold` is exactly one of `{"minScore": <number>}`, `{"maxScore": <number>}` (both numeric) or `{"passLabels": [...]}` (1 to 16 labels, for a label evaluator such as `Builtin.GoalSuccessRate`). A case passes when it meets every criterion. **The threshold must match the evaluator's `scoreDirection`** — `minScore` for `HIGHER_IS_BETTER`, `maxScore` for `LOWER_IS_BETTER` — or the run is refused with `RULE_THRESHOLD_MISMATCH`, which names the evaluator and the member to use.
- **`gates`** (1 to 20): each is `{"metric": ..., "bound": ...}`. `metric` is one of `passRate`, `notScoredRate`, `evaluatorAverage` (`{"evaluatorId": ...}`), `regressedCases`, `fixedCases`, `regressedScores` or `unpairedCaseRate`; `bound` is one of `{"min": n}`, `{"max": n}` or `{"vsControl": {"minDelta": n, "mode": "ABSOLUTE" | "RATIO"}}`. Rates are 0 to 1, while an `evaluatorAverage` bound is on the evaluator's own scale. **`regressedScores` is the one metric that takes no `bound`** (`RULE_BOUND_INVALID` if you send one); every other metric requires one (`FIELD_REQUIRED` without it). An `evaluatorAverage` gate takes `min` for a `HIGHER_IS_BETTER` evaluator and `max` for a `LOWER_IS_BETTER` one.
- **Evaluators:** every run also declares `evaluators` (1 to 20; at most 10 for a hosted run), each `{"evaluatorId", "ratingScale": "NUMERIC" | "CATEGORICAL"}` and optionally `"scoreDirection": "HIGHER_IS_BETTER" | "LOWER_IS_BETTER"`. A rule names only evaluators the run declares.
  **`scoreDirection` is how you declare an inverted evaluator** — Toxicity, Bias, Refusal, PII-leakage, where a higher score is worse ([agent-evaluation.md](agent-evaluation.md), Section 7). Absent means `HIGHER_IS_BETTER`, so an inverted evaluator left undeclared is judged backwards. It is not valid with `ratingScale: "CATEGORICAL"` (`FIELD_INVALID`): judge a categorical evaluator by its `passLabels`. Setting it changes three things together — the criterion takes `maxScore`, an `evaluatorAverage` gate takes `max` and reports `AVERAGE_ABOVE_MAX`, and against a control a **rise** is the regression. Discover evaluator ids with **`aws bedrock-agentcore-control list-evaluators`** ([agent-evaluation.md](agent-evaluation.md), Section 3) — it is an AgentCore operation, and `cloudwatchomni` has no `list-evaluators` of its own, so reaching for one under `aws cloudwatchomni` fails as an unknown operation. Never write an evaluator id from memory. If that call is denied in the caller's account, say the ids can't be listed and ask the user which evaluator to use rather than guessing one; `aws bedrock-agentcore-control get-evaluator --evaluator-id <id>` confirms a single id the user names.
- **A control** (`control`: `{"runId": "<earlier run>"}` or `{"latestPassed": {}}`, an earlier completed run on the same dataset; or, for a hosted run only, a live control, `{"target": ...}`, below) lets the rule gate on it, for example `{"metric": {"passRate": {}}, "bound": {"vsControl": {"minDelta": -0.02, "mode": "ABSOLUTE"}}}` (at most 0.02 worse than the control), `{"metric": {"regressedCases": {}}, "bound": {"max": 0}}` (no case that passed on the control fails) or `{"metric": {"regressedScores": {}}}` (no score worse than the control's, the stricter per-score form). A rule with a control gate and no control is refused (`RULE_CONTROL_REQUIRED`).
  **`control` goes on the run, not in the rule:** `run.control` in a reported run's `run` block, or `--control` on `start-experiment-run`. Nesting it inside the rule is rejected by the client before any call (`Unknown parameter in run.rule: "control"`), because a rule carries only `source`, `name`, `caseCriteria`, `gates` and `contentHash`.
  **`{"latestPassed": {}}` needs a run to match, and the match is narrow:** an earlier run of this experiment with verdict `PASSED`, on the **same dataset and dataset version**, declaring the **same evaluators**. With none, the start is refused — `ValidationException: CONTROL_RUN_NOT_FOUND: run.control.latestPassed found no earlier run of this experiment with verdict PASSED on this run's dataset and dataset version, with the same evaluators` — so the first run of an experiment, or the first after a dataset version bump or an evaluator change, can never use it. Tell the user that before they put it in a CI job, and offer an explicit `{"runId": ...}` control or a first run with no control gate.
  **A named `{"runId": ...}` control fails differently:** the run is found, so a mismatch is refused as `CONTROL_RUN_INVALID`, which names what differs (for example `whose evaluators differ from the run's (missing: Builtin.Faithfulness; extra: none)`). Read the code to tell the two apart — `CONTROL_RUN_NOT_FOUND` means nothing matched the search, `CONTROL_RUN_INVALID` means the run you named doesn't qualify.

### Path 1: a hosted run (AgentCore Runtime agent, published AgentCore dataset)

> **When you set up an experiment, including when the user starts from a dataset or an evaluator, tell the user ALL of these, one by one:**
>
> 1. **A dataset is not needed to create the experiment** and never blocks it: the experiment fixes the agent, and the dataset (and the evaluators) go on each run.
> 2. What `create-experiment` needs: the target (the agent's `serviceName`, its `environment` and its definition, for example the runtime ARN), the execution role and the results log group (a name under `/aws/cloudwatch/experiments/`; the service creates a missing one, but without a KMS key or retention period, so recommend creating it first, encrypted, as its records hold the agent's prompts and answers).
> 3. Which of those the request doesn't give, asked for or found with a read-only call, never invented.
> 4. Where the dataset goes next: on `start-experiment-run` for a hosted run (a published version; a draft is refused), or in a reported run's `run` block. The run also declares its evaluators and **carries a rule, which is what gives it a verdict**; without one it produces scores only.
>
> Then confirm before creating it.

1. **Create the experiment once** (`create-experiment`). Its target is the agent's runtime, and its configuration names the execution role (required for every experiment, section 7), the results log group and the trace log groups. **The dataset is not a create parameter:** even when the user starts from a dataset, it goes on each run (step 2), never on the experiment. Ask for any of these the user didn't give, and confirm before you create it (section 1, operating contract):

   ```bash
   aws cloudwatchomni create-experiment --name <experiment-name> --experiment-type DATASET \
     --target '{"serviceName": "<service.name>", "environment": "<environment>",
                "definition": {"agentCoreRuntime": {"runtimeArn": "<agentcore-runtime-arn>"}}}' \
     --experiment-config '{"dataset": {"executionRoleArn": "<role-arn>",
                           "resultsLogGroup": "/aws/cloudwatch/experiments/<name>",
                           "traceLogGroups": ["aws/spans"]}}'
   ```

   The service checks the runtime exists, with the role (`TARGET_RUNTIME_NOT_FOUND`), and creates the results log group with the role if it doesn't exist (a Standard-class group; an existing group in another class is refused, `RESULTS_LOG_GROUP_CLASS_UNSUPPORTED`). A group the service creates has no KMS key and no retention period, and its records hold the agent's prompts and answers, so create it yourself first, encrypted and with a retention period (section 7). A hosted run also needs 1 to 5 trace log groups on the experiment (`HOSTED_TRACE_LOG_GROUPS`), where AgentCore reads the agent's sessions. Keep the returned `experimentId` for the job.

   **Per-run trace statistics** (`dataset.collectTraceStats`, a boolean, off when absent) answer "what did this run actually do?" from the agent's own spans. With it on, the service reads the run's cases after the run ends and puts the result on the run as `traceStats`: the distinct `MODEL`, `TOOL_NAME` and `SYSTEM_INSTRUCTIONS` values it saw with the case count for each, and `MODEL_CALLS`, `TOOL_CALLS`, `INPUT_TOKENS`, `OUTPUT_TOKENS`, `TURN_LATENCY_MS` and `FAILED` as `count` with `mean`, `p50` and `p90`, plus `casesRead`, `casesWithSpans` and `sampled`. Use it when the user asks which model or tools a run used, or how its tokens or latency compare with an earlier run — it is the only place the run records that.
   Two things to tell the user before turning it on: the **execution role needs telemetry query permissions** on the trace log groups, and the queries are **billed to the caller's account**. The service checks the role when the flag is set, so `create-experiment` or `update-experiment` fails there rather than later — `TRACE_STATS_ACCESS_DENIED` when access is denied, `TRACE_STATS_CHECK_FAILED` when the check itself fails, `TRACE_STATS_UNAVAILABLE` where trace stats aren't offered yet. Afterwards `traceStats.status` is `PENDING`, `AVAILABLE` or `UNAVAILABLE`, with a `statusReason` of `NO_TRACES`, `SPANS_NOT_FOUND`, `ACCESS_DENIED`, `SCAN_LIMIT`, `QUERY_FAILED` or `INTERNAL_ERROR`; report that reason rather than treating missing stats as a run problem.

   > **When you start a hosted run, tell the user ALL of these, one by one:**
   >
   > 1. Cost, before starting: AgentCore invokes the agent for every case in the dataset, and the evaluators are called for every session it scores, which on a busy service can be more sessions than the dataset holds. **A live control doubles it:** a second hosted run on the same cases, billed the same way.
   > 2. It runs on the existing experiment, with the dataset named on the run; no new experiment is needed.
   > 3. The dataset must name an explicit **published** version. The service does not resolve one for you: a start with no `dataset.version` is refused (`FIELD_REQUIRED`) rather than falling back to the latest published version, and a draft is refused too (`HOSTED_DATASET_DRAFT`). When the user says "the newest data" or names no version, **ask which published version** or offer to look it up read-only; never send a guessed version such as `1` or `LATEST`.
   > 4. The run declares its evaluators (`evaluatorId`s from `aws bedrock-agentcore-control list-evaluators`).
   > 5. For a verdict the run carries a rule; **without a rule it produces scores only**, with no pass or fail.
   > 6. The service generates the run id (`run-…`); read the outcome with `get-experiment-run`, polling until the run ends.
   >
   > Then ask the user to confirm, and end your reply.

2. **Start a run** per CI attempt (`start-experiment-run`), naming the endpoint of the experiment's runtime and the dataset version. The service generates the run id:

   ```bash
   aws cloudwatchomni start-experiment-run --experiment-id <experimentId> \
     --target '{"agentCoreRuntime": {"endpointArn": "<agentcore-runtime-endpoint-arn>"}}' \
     --dataset '{"source": "AGENTCORE", "id": "<datasetId>", "version": "<published-version>"}' \
     --evaluators '[{"evaluatorId": "Builtin.Correctness", "ratingScale": "NUMERIC"},
                    {"evaluatorId": "<inverted-evaluator-id>", "ratingScale": "NUMERIC", "scoreDirection": "LOWER_IS_BETTER"},
                    {"evaluatorId": "<categorical-evaluator-id>", "ratingScale": "CATEGORICAL"}]' \
     --rule file://rule.json --metadata gitCommit=$GIT_SHA --description "<what the run is for>"
   ```

   The endpoint must belong to the experiment's runtime (`TARGET_MISMATCH` otherwise). An optional `requestTemplate` in the target sets the JSON sent to the agent per turn, with exactly one `{{turn.input}}`.

   **Which control to suggest**, from what the user asks: a request to confirm one endpoint is no worse than another (a staging endpoint against production, say) is a **live control**, another endpoint run alongside; "did it regress since the last good run" is `{"latestPassed": {}}`; "against the release run" is that run's `{"runId": ...}`. A control with only absolute gates in the rule is information only: the run shows the change, and only the gates decide.

   **A live control** runs another endpoint of the same runtime over the same cases, alongside the run: add `--control '{"target": {"agentCoreRuntime": {"endpointArn": "<other-endpoint-arn>"}}}'`, with the run's `requestTemplate` in it too when the run has one. Give the run a rule that gates on the control (for example `passRate` with `vsControl` `minDelta` 0, or `regressedCases` max 0); without one the control is information only. The service creates a second run, `<runId>-control`, with `role` `CONTROL` and the run's dataset version, evaluators and rule, and starts both together. It is a second AgentCore batch evaluation, billed the same way, and it counts toward the experiment's runs. The run's verdict is against the control's run; the control's run gets no verdict, and one that doesn't finish makes the run's verdict `DID_NOT_FINISH` (`CONTROL_DID_NOT_FINISH`, section 3). The control endpoint must be an endpoint of the experiment's runtime; use a different one from the run's, or there is nothing to compare. A reported run can't have a live control (`CONTROL_TARGET_UNSUPPORTED`); give it a `runId` or `latestPassed` control instead.

   **Running it again** ("run it again", "re-run last week's run against the new endpoint"): read the run to repeat with `get-experiment-run` and start a new run with its endpoint (or the one the user names), its dataset, evaluators, rule and `requestTemplate`, and its `metadata` keys with the new values. Keep the same dataset version when the user wants like for like, and say what changed from the earlier run. A run whose dataset or version no longer exists can't be repeated as is: say so. The experiment's environment is fixed, so a run against another environment's endpoint is still recorded under the experiment's; say so, and offer a new experiment for a separate history. A re-run is a new hosted run: confirm it like any start.
3. **Poll and exit on the verdict.** A hosted run takes minutes; poll `get-experiment-run` until it ends:

   ```bash
   while :; do
     r=$(aws cloudwatchomni get-experiment-run --experiment-id "$EXP" --run-id "$RUN" --output json) || exit 3
     status=$(jq -r .run.status <<<"$r"); verdict=$(jq -r '.run.verdict // empty' <<<"$r")
     case "$status" in RUNNING|STOPPING) sleep 30; continue ;; DID_NOT_FINISH) exit 2 ;; esac
     case "$verdict" in PASSED) exit 0 ;; FAILED) exit 1 ;; "") [ "$status" = COMPLETED ] && exit 0 ;; esac
     exit 2
   done
   ```

A hosted run scores the sessions already in CloudWatch for the experiment's service name, not the dataset's rows, so on a busy service it scores many more sessions (and makes more evaluator calls) than the dataset holds.

### Path 2: report a run from your own evaluation code (any agent)

Your code runs the dataset against the agent and scores each case itself (for example with AgentCore `Evaluate`), then reports the results; the service stores them and computes the verdict. This path is for a gate with a rule and a verdict. Re-scoring a dataset after a prompt or agent change and comparing the scores, with no experiment or gate, is "Change, re-run, compare" in [agent-evaluation.md](agent-evaluation.md), Section 8.

1. **Create the experiment once**, as in path 1, with the target that fits the agent: `agentCoreRuntime` (`runtimeArn`), `httpsEndpoint` (`baseUrl`) or `custom` (`{}`) for anything else (the service refuses a `lambda` target).
2. **Report the cases** with `put-experiment-run-results`, at most 25 cases per call. The first call for a new `runId` creates the run and carries `run`: the `producer` (`{"kind": "CUSTOM", "name": "<your tool>"}`), the `rule`, the `evaluators`, the `target` the run tested, the same kind as the experiment's target (`TARGET_MISMATCH` otherwise): for an `agentCoreRuntime` experiment, `{"agentCoreRuntime": {"endpointArn": "<runtime-endpoint-arn>", "version": "<agent version>"}}`, with an endpoint of the experiment's runtime (required, `TARGET_REQUIRED` without it); `{"custom": {"version": "<agent version>"}}` only for a `custom` experiment; the `dataset` (`source` `AGENTCORE`, `FILE` or `OTHER`, with `id` or `name`, `version`, and `caseCount`, the number of cases the run will report: cases never reported count as not run), and `metadata`. Every call carries `results[]`: per case, `caseId`, `executionStatus` (`COMPLETED`, `TARGET_ERROR`, `TIMED_OUT` or `NOT_RUN`) with a `statusReason` when it isn't `COMPLETED` (a case whose agent call failed is still reported, as `TARGET_ERROR` with `TARGET_INVOKE_ERROR` or `TARGET_RESPONSE_INVALID`: it counts as did-not-run-or-score, in the summary's `targetError`, separate from the quality failures `FAILED`; never drop it, and never report it as `NOT_RUN`, `COMPLETED` or `FAILED`. The summary counts each outcome separately — `passed`, `failed`, `completed`, `targetError`, `timedOut`, `notScored` and `notRun` — over `casesDone` and `casesReported` of `casesTotal`), its `turns[]` (`traceId`, `input`, `output` and `truncated`, the only four members a turn has — a turn carries no index, status or expected response, and sending one is rejected with `Unknown parameter in results[0].turns[0]`; turns are ordered by their position in the list; up to 50 turns; `traceId`, the 32-hex-digit id of the trace the turn produced, is required on every turn except in a case whose `executionStatus` is `NOT_RUN`, or `TARGET_ERROR` with case reason `TARGET_INVOKE_ERROR`, or the call fails with `TRACE_ID_REQUIRED`) and its `evaluators[]` (`evaluatorId`, `score` or `label`, `explanation`, or `error` with a `code` such as `SPANS_MISSING`).
3. **Complete the run** with `complete-experiment-run`, which returns the verdict; then exit as in the table above.

```python
import sys
import boto3
from botocore.exceptions import BotoCoreError, ClientError

def exit_code(run):
    if run["status"] == "DID_NOT_FINISH":
        return 2
    verdict = run.get("verdict")
    if verdict == "PASSED" or (verdict is None and run["status"] == "COMPLETED"):
        return 0
    return 1 if verdict == "FAILED" else 2

omni = boto3.client("cloudwatchomni")
run = {"producer": {"kind": "CUSTOM", "name": "ci-eval"}, "rule": rule, "evaluators": evaluators,
       # The experiment's kind of target; a custom-target experiment sends {"custom": {"version": agent_version}}
       "target": {"agentCoreRuntime": {"endpointArn": endpoint_arn, "version": agent_version}},
       "dataset": {"source": "AGENTCORE", "id": dataset_id, "version": dataset_version, "caseCount": len(results)},
       "metadata": {"gitCommit": git_sha}}
try:
    for i in range(0, len(results), 25):                  # results: one dict per case, scored or not
        omni.put_experiment_run_results(experimentId=exp_id, runId=run_id, results=results[i:i + 25],
                                        **({"run": run} if i == 0 else {}))
    done = omni.complete_experiment_run(experimentId=exp_id, runId=run_id)["run"]
except (BotoCoreError, ClientError) as err:              # a call failed, for example TRACE_ID_REQUIRED
    print(err, file=sys.stderr)
    try:                                                  # don't leave the run RUNNING
        omni.stop_experiment_run(experimentId=exp_id, runId=run_id, detail="CI job failed before completing")
    except (BotoCoreError, ClientError):
        pass                                              # no run yet, or it already ended
    sys.exit(3)
sys.exit(exit_code(done))
```

- **`runId`** must match `^[a-zA-Z0-9_.-]+$` (up to 128 characters), must not start with `run-`, and can't be reused once its run has ended (`RUN_TERMINAL`). Use the CI build id plus the retry attempt.
- **Only the principal that started a reported run can report to it or complete it**; any caller allowed `StopExperimentRun` can stop it.
- **Report with IAM credentials** (an assumed IAM role in CI, section 7); Omni Space credentials (an IAM Identity Center user, or the console's IAM sign-in) can't report or complete a run.
- **A killed job leaves the run `RUNNING`** until it is completed or stopped (section 5); have the job stop its own run when it fails before completing.

**An execution role** (`experimentConfig.dataset.executionRoleArn`) is an IAM role in the experiment's account that the service assumes for the experiment's hosted runs and record writes. Every experiment needs one, whatever credentials create it; change it with `update-experiment` (section 5). An experiment created before roles were required may have none; every run operation on it, including a stop, is refused (`EXECUTION_ROLE_REQUIRED`), so create a new experiment for new runs. Omni Space credentials can create an experiment with a role, start hosted runs, stop runs, and read experiments and runs. Its trust and permissions policies are in section 7.

---

## 7. Permissions and the results log group

The execution role's permissions below ran a hosted run to its verdict as written; `GetAgentRuntime` and `GetAgentRuntimeEndpoint`, for the runtime checks on create and start, were added after that run. Nothing was removed from them to find the least that works, so they are enough, not the required minimum. Replace every `<placeholder>`; the AgentCore resources use the shape `arn:aws:bedrock-agentcore:<region>:<account>:<type>/<id>`.

**The results log group, for every run.** The service checks it when the experiment is created, with the execution role's `logs:DescribeLogGroups` on `*`, and creates it with the role (`logs:CreateLogGroup` on the group) if it doesn't exist; an existing group must be in the Standard log class (`RESULTS_LOG_GROUP_CLASS_UNSUPPORTED`). A group the service creates has no KMS key or retention period, so create it yourself first, encrypted with a customer managed KMS key and with a retention period (`aws logs create-log-group --log-group-name /aws/cloudwatch/experiments/<name> --kms-key-id <key-arn>`, then `aws logs put-retention-policy`). The name must start with `/aws/cloudwatch/experiments/`, or the experiment is rejected with `RESULTS_LOG_GROUP_INVALID`. The key policy must allow the CloudWatch Logs service principal (`logs.<region>.amazonaws.com`) to use the key, with the condition `kms:EncryptionContext:aws:logs:arn` set to the group's ARN. The execution role writes to it with `logs:CreateLogStream` and `logs:PutLogEvents` on that group; without them reporting fails and the run ends `RESULTS_WRITE_DENIED` (a stop still succeeds but writes no record).

**The execution role, for every experiment.** It must be in the experiment's account and trust the CloudWatch service principal, scoped to this account's experiments, and the caller needs `iam:PassRole` on it, which the service checks when it creates the experiment:

```json
{"Effect": "Allow", "Principal": {"Service": "cloudwatch.amazonaws.com"}, "Action": "sts:AssumeRole",
 "Condition": {"StringEquals": {"aws:SourceAccount": "<account>"},
               "ArnLike": {"aws:SourceArn": "arn:aws:cloudwatch:<region>:<account>:experiment/*"}}}
```

For an AgentCore Runtime target, the role also needs `bedrock-agentcore:GetAgentRuntime` on `runtime/<runtimeId>`: creating an experiment checks the runtime with the role for every Runtime target, reported or hosted, so without it the create is denied and nothing is created.

**A reported run** (path 2) is reported with the caller's own IAM credentials:

- **Experiments:** `cloudwatch:CreateExperiment`, `GetExperiment`, `ListExperiments`, `PutExperimentRunResults`, `CompleteExperimentRun`, `StopExperimentRun`, plus `GetExperimentRun` and `ListExperimentRuns` to read. Scope them to `arn:aws:cloudwatch:<region>:<account>:experiment/*` where the action allows a resource; `ListExperiments` is not resource-scoped. Add `iam:PassRole` on the execution role to create the experiment.
- **The results log group** goes under `/aws/cloudwatch/experiments/`; create it first, encrypted with a customer managed KMS key and with a retention period (above), rather than letting the service create it without either. The execution role checks it and writes the records, so the caller needs no Logs permissions for it.
- **Running and scoring the agent** is your own code's work, with whatever permissions it already uses (for example `bedrock-agentcore:InvokeAgentRuntime` and `Evaluate`); the Experiments operations don't need them. Scoring with AgentCore's on-demand runner also needs `bedrock-agentcore:GetEvaluator` (it reads each evaluator's level first), built-in evaluators included: without it every case fails to score after the agent has run.

**A hosted run** (path 1) is run by the service and AgentCore with the experiment's execution role.

- **The caller** needs only the Experiments actions (including `cloudwatch:StartExperimentRun`) and `iam:PassRole` on the role.
- **The role** holds the run's permissions: `bedrock-agentcore:StartBatchEvaluation` on `batch-evaluate/*` and on `dataset/<datasetId>` for each dataset the experiment's runs use (`batch-evaluate/*` alone is denied); `GetBatchEvaluation` and `StopBatchEvaluation` on `batch-evaluate/*`; `GetDataset` on the datasets its runs may use and `InvokeAgentRuntime` on the agent's runtime and its endpoints; `GetAgentRuntime` on the runtime; `GetAgentRuntimeEndpoint` on `runtime/<runtimeId>/runtime-endpoint/*` (the service resolves the endpoint with the role when a run starts; without it the start fails); `logs:DescribeLogGroups` on `*`; `logs:CreateLogGroup` on `/aws/cloudwatch/evaluations/results/<service-name>` (AgentCore creates that group the first time a service name is evaluated, so without it the first run for a new service name is refused at start); `logs:CreateLogStream`, `PutLogEvents` and `GetLogEvents` on that group and on the results log group; and `logs:StartQuery`, `GetQueryResults`, `GetLogEvents` and `FilterLogEvents` on `aws/spans` and the agent's event log group (add any other trace log group).
- **The role also needs** `kms:DescribeKey` and `kms:Decrypt` on the dataset's key and any custom evaluator's key when they have one; `lambda:InvokeFunction` for a custom code-based evaluator, or the model invoke permission for a custom LLM-judge evaluator. Built-in evaluators need nothing more.

Some of these are checked when the run starts (`start-experiment-run` fails with `AccessDeniedException`, naming the action when IAM's message does) and others later, inside AgentCore's workflow (the run ends `DID_NOT_FINISH` / `RUNNER_FAILED`, with AgentCore's error in `statusDetail`). Name the permission and whose it is (the caller's, or the role's) when you report either.

Reading and comparing runs (sections 2–4) needs only `GetExperiment`, `ListExperiments`, `GetExperimentRun` and `ListExperimentRuns`, plus Logs read access for case records.

Managing experiments and runs (section 5) needs, on the experiment's ARN: `cloudwatch:UpdateExperiment` for `update-experiment`, plus `iam:PassRole` on a new execution role (the service also checks it can assume the role); `cloudwatch:StopExperimentRun` for `stop-experiment-run` (any caller with it can stop any of the experiment's runs, not only whoever started the run); `cloudwatch:DeleteExperimentRun` for `delete-experiment-run`; and `cloudwatch:DeleteExperiment` for `delete-experiment`.

### Security considerations

- **Case records hold the agent's prompts and answers.** Each case record carries every turn's input and output (each truncated at 16 KB) and the evaluators' explanations. Treat the results log group like the agent's own logs: encrypt it with a customer managed KMS key, set a retention period, and grant read access only to the people who review agent quality. Tell the user this before the first run if the dataset holds customer data.
- **Run CI with a role, not access keys.** Give the CI job an IAM role it assumes for each run (for example GitHub Actions OIDC federation), scoped to the actions above, and never store long-lived access keys in the pipeline. For hosted runs, the CI role holds only the Experiments actions and `iam:PassRole` on the experiment's execution role, which holds the run's permissions.
- **Least privilege.** Scope the Experiments actions to `experiment/*` in the account; the AgentCore actions to the agent's runtime, its endpoints, `batch-evaluate/*` and the datasets the experiment's runs use (`dataset/<datasetId>`); and the Logs actions to the named log groups. `logs:DescribeLogGroups` is the one action needed on `*`. Grant `iam:PassRole` on the one execution role, not on `*`. Never use `cloudwatch:*`, `logs:*`, `bedrock-agentcore:*` or a `*FullAccess` policy for the gate.
- **The execution role decides which datasets a run can read.** Whoever starts a run names its dataset, and the service reads it with the execution role, not with the caller's credentials. Scope the role's `bedrock-agentcore:GetDataset`, and `StartBatchEvaluation`'s `dataset/<datasetId>` resources, to the datasets the experiment is meant to run, not `dataset/*`.
- **Run labels are visible to every reader.** A run's `metadata` and `description`, an experiment's description and a stop's `detail` are stored and shown to everyone who can read them. Never put secrets, tokens or customer data in them.
- **Visibility.** An experiment and its runs are visible to every caller allowed the read actions on its ARN, with no per-team filter. Keep experiments for sensitive agents in an account whose IAM limits who can read them.

---

## 8. Errors

| Error | Cause | Fix |
|---|---|---|
| `ValidationException: HOSTED_DATASET_UNSUPPORTED` on `start-experiment-run` | The run's dataset isn't an AgentCore dataset (a file or another source) | A hosted run needs `{"source": "AGENTCORE", "id": ..., "version": ...}`; report other datasets from your own code (path 2) |
| `ValidationException: DATASET_ID_REQUIRED` on `start-experiment-run` | The run's dataset has no `id` | Name the dataset by its id |
| `ValidationException: FIELD_REQUIRED: dataset.version is required` on `start-experiment-run` | A hosted run's dataset has no `version`. The service does not fall back to the latest published version | Name the published version. Only a reported run may omit it |
| `ValidationException: HOSTED_DATASET_DRAFT` on `start-experiment-run` | The run names the dataset's draft | Use a published version |
| `ValidationException: RULE_THRESHOLD_MISMATCH` | A case criterion's threshold doesn't match the evaluator's `scoreDirection` (`minScore` on a `LOWER_IS_BETTER` evaluator, or `maxScore` on a `HIGHER_IS_BETTER` one). The message names the evaluator and the member to use | Use `maxScore` for `LOWER_IS_BETTER` and `minScore` for `HIGHER_IS_BETTER`, or fix the evaluator's declared direction |
| `ValidationException: FIELD_INVALID: run.evaluators[N].scoreDirection is not a valid value` | `scoreDirection` was set on an evaluator whose `ratingScale` is `CATEGORICAL` | Drop `scoreDirection`; judge a categorical evaluator by its `passLabels` |
| `ValidationException: RULE_BOUND_INVALID` | A `bound` was sent with `regressedScores`, which takes none; or a bound against a metric's fixed direction, or `vsControl` on a metric that already compares with the control | Leave the bound off `regressedScores`; otherwise use the metric's own direction |
| `ValidationException: RULE_CONTROL_REQUIRED` | The rule has a control-relative gate (`vsControl`, `regressedCases`, `fixedCases`, `regressedScores`, `unpairedCaseRate`) but the run has no `control` | Give the run a `control` (on the run, not in the rule), or drop the gate |
| `ValidationException: HOSTED_START_REJECTED` on `start-experiment-run`, "the specified Dataset has no published version" | AgentCore runs hosted runs only on a published dataset version | Publish a version of the dataset (with the user's go-ahead: it's a change to their dataset), then start again with that version |
| `AccessDeniedException: Unable to determine service/operation name to be authorized` from a call that lists an AgentCore dataset's versions or examples | The caller's `boto3`/`botocore` or `bedrock-agentcore` predates AgentCore's dataset API change that moved `ListDatasetVersions` and `ListDatasetExamples` to POST requests. It isn't a missing IAM permission | Have the user upgrade `boto3`, `botocore` and `bedrock-agentcore`, then run again; adding IAM permissions won't fix it |
| `ValidationException: TRACE_ID_REQUIRED` on `put-experiment-run-results` | A reported turn has no `traceId` | Send each turn's trace id (32 hex digits); only the turns of a case whose `executionStatus` is `NOT_RUN`, or `TARGET_ERROR` with case reason `TARGET_INVOKE_ERROR`, can leave it out |
| `ValidationException: RESULTS_LOG_GROUP_INVALID` | The results log group isn't under `/aws/cloudwatch/experiments/` | Use a name under `/aws/cloudwatch/experiments/` |
| `ValidationException: RESULTS_LOG_GROUP_CLASS_UNSUPPORTED` | The results log group exists in another log class | Use a group in the Standard log class |
| `ValidationException: HOSTED_TRACE_LOG_GROUPS` on `start-experiment-run` | The experiment has no trace log groups, or more than 5 | Set 1 to 5 `traceLogGroups` with `update-experiment` (for example `aws/spans`) |
| `ServiceQuotaExceededException` on `start-experiment-run` (also declared on `create-experiment` and `put-experiment-run-results`) | An account-level quota is full, not anything wrong with the request. On a hosted run it is usually AgentCore's limit on **evaluations running at once**, which the whole account shares, so other people's runs consume it; a live control takes a second slot, so a paired run needs two | Report the message's own numbers rather than a figure from memory, say the limit is per account and shared, and **ask the user whether to wait or start fewer runs — do not write a retry loop**. The run was not created, so there is nothing to clean up, and starting again later needs no new run id for a hosted run |
| `ConflictException: RUN_TERMINAL` | The run id has already ended, or the run was stopped while reporting | Use a new run id |
| `RESULTS_WRITE_FAILED` (`ResourceNotFoundException` or `ConflictException`), or a run `DID_NOT_FINISH` / `RESULTS_WRITE_FAILED` | The results log group or the run's stream is gone, or CloudWatch Logs rejected a record | Recreate the group (section 7) or fix the record, then use a new run id |
| `ConflictException: RUN_DEFINITION_MISMATCH` | A later `put-experiment-run-results` call carried a `run` block that differs from the one that created the run | Repeat the creating call's `run` block exactly, or leave it out after the first call; a different run needs a new run id |
| `ConflictException: RUN_SOURCE_NOT_SUPPORTED` | Reporting results to, or completing, a hosted run | Hosted runs are completed by the service; read them with `get-experiment-run` |
| `ConflictException: EXPERIMENT_HAS_ACTIVE_RUNS` | Deleting an experiment, or changing its configuration, while a run is `RUNNING` or `STOPPING` | Stop the runs first (section 5) |
| `ConflictException: CLIENT_TOKEN_REUSED` | The same client token came with a different request | Retry with the original request, or a new token |
| Every case `NOT_SCORED` / `SPANS_MISSING` | The agent isn't instrumented, the experiment's `serviceName` doesn't match its spans, or the spans arrived after scoring | Section 3, step 4; section 6 |
| `AccessDeniedException` on `start-experiment-run`, naming a missing action | The caller (or the execution role) lacks a permission checked at start | Add it (section 7) and start again |
| `DID_NOT_FINISH` / `RUNNER_FAILED`, with a denial in `statusDetail` | A permission AgentCore checks later, inside its workflow | Add it to the execution role (section 7); re-run |
| `is not authorized to perform: iam:PassRole` on create | The caller can't pass the execution role | Grant `iam:PassRole` on that role |
| `EXECUTION_ROLE_NOT_ASSUMABLE` | The role's trust policy doesn't let the service assume it | Fix the trust policy (section 7) |
| `EXECUTION_ROLE_REQUIRED` | Any run operation (start, report, complete or stop) on an experiment created without an execution role | Create a new experiment with an execution role (section 6). A reported run also needs IAM credentials, not Omni Space credentials |
| `TARGET_RUNTIME_NOT_FOUND` on create | The AgentCore runtime in `target.definition` isn't in the experiment's account and Region | Use a runtime in that account and Region. A create denied `bedrock-agentcore:GetAgentRuntime` instead needs that permission on the runtime in the execution role |
| `TARGET_ENDPOINT_DENIED: AgentCore denied GetAgentRuntimeEndpoint on <endpoint>` on `start-experiment-run` | The execution role can't resolve the run's endpoint, or the endpoint doesn't exist in this account and Region | Check the endpoint ARN is right; if it is, add `bedrock-agentcore:GetAgentRuntimeEndpoint` on `runtime/<runtimeId>/runtime-endpoint/*` to the execution role (section 7); start again |
| `TARGET_MISMATCH` on `start-experiment-run` or `put-experiment-run-results` | The target (a reported run's `run.target`) isn't the experiment's kind, or the endpoint isn't one of the experiment's runtime's endpoints | Send the experiment's kind of target, with an endpoint of the experiment's runtime (`get-experiment` shows both), or use a new experiment for the other runtime or kind |

---

## 9. From a failed run to a change in the agent

> **When you propose a change from a run's results, tell the user ALL of this:** which cases and which evaluator the change comes from, named individually, with the evaluator's own `explanation` for them rather than your reading of the output; that the change is a proposal for them to review, with the file or prompt it would touch; that you read the failing cases' traces (by each case's `traceId`: the prompt, the tool definitions and the tool calls) **before** proposing a change, and if you can't read them, you say so and give the change only as a hypothesis to check against those traces; and that nothing is verified until a **new run** of the same experiment, on the same dataset and rule, passes, because only the service's verdict decides. Never say the problem is fixed, or that the gate will pass now, on the strength of the change alone.
>
> **When the user asks whether a change worked, tell the user ALL of these, one by one:**
>
> 1. Only a new run's verdict answers it, read with `get-experiment-run`; it needs a new run id (the old one can't be reused or re-run).
> 2. Like for like: the two runs share the rule (`ruleContentHash`), the dataset (`datasetId`) and its version.
> 3. Each evaluator's result for both runs, separately.
> 4. The outcome of each case that failed before, by `caseId`.
> 5. **Record what changed in the new run's `metadata`** (for example `promptVersion` and `gitCommit`), so the difference is attributable to the change.

Use when the user asks why the agent got a case wrong and what to change, or asks you to fix it. The general evaluation workflows (trend an evaluator, root-cause a regression, drill one evaluator into a fix) are in [agent-evaluation.md](agent-evaluation.md), section 8; this section is the experiment-specific loop.

1. **Start from the run, not the code.** Read the run (section 3) and take the failing cases from it. Work from the cases the rule failed, split from the ones that were never scored (`NOT_SCORED`, `TARGET_ERROR`): a `SPANS_MISSING` case is an instrumentation fix, not an agent fix.
2. **Read each failing case's evidence.** Each case's turns carry a `traceId`: open the trace ([query/trace-exploration.md](query/trace-exploration.md)) for the prompt, the retrieved context, the tool calls and the answer, and read the evaluator's `explanation` on the case. Quote the explanation; don't substitute your own judgement of the answer for the evaluator's.
3. **Group the failures before proposing anything.** Several cases failing for one reason (a tool chosen wrongly, context missing, an instruction the prompt never gave) is one change; one case failing alone may be the dataset's expected response, not the agent. Say which group each proposed change answers, and how many cases it covers.
4. **Propose the change as a diff the user reviews.** Name the file, prompt or tool definition and what you would change in it. A code or prompt change is a write: show it and ask, per the operating contract. Keep the agent's own evaluation code and its credentials out of it.
5. **Verify with a new run, not with your own judgement.** After the change, start a new run of the same experiment on the same dataset with the same rule (sections 6 and 4) and compare the two runs' verdicts and per-evaluator metrics. A new run id is required: a run id can't be reused (section 5). Only when the new run's verdict is `PASSED` is the gate passing, and say plainly when it still isn't.
6. **Show your reasoning.** Report what changed between the runs (`targetVersion`, the `metadata` you set, for example `gitCommit` and `promptVersion`), so the comparison is attributable to the change.

**Don't:** re-score the same run (a run is immutable, section 1), lower the rule's thresholds to make a gate pass unless the user asks for that explicitly and you say what it weakens, or set the failing run as the experiment's baseline to make later runs look better.

---

## After analysis — offer follow-up actions

```markdown
**What would you like to do next?**
1. **Open a failing case's trace** — see where the agent went wrong
2. **Compare with the previous run** — same experiment, same rule
3. **Stop a stuck run** — end a run left RUNNING by a lost CI job
4. **Add a quality gate to your pipeline** — a hosted run or a reported run, with a rule
5. **Propose a fix from the failing cases** — read their traces, then a change you review
```

Wait for the user to pick an action before proceeding.
