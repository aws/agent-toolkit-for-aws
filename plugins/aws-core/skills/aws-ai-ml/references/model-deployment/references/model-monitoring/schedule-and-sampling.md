# Schedule and Sampling

Two fields of a monitoring configuration set when it scores and how much: `ScheduleConfig.ScheduleExpression` and `EvaluationConfig.EvalCriteria.Sampling`. The service enforces every rule and range below itself; when it rejects a value, the create or update call fails with a `ValidationException` whose message names the rule and the current limit, so relay that message verbatim rather than restating a number from here.

## Schedule

`ScheduleExpression` is a string of 1–256 characters in one of two forms. Each time the schedule fires, one run scores a sample of the endpoint's captured traces. Both forms are held to a 5-minute floor, the scheduler's minimum cadence.

| Form                                   | Meaning                                                                 | Rules                                                                                                                                                                                                                  |
| -------------------------------------- | ----------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `rate(N unit)`                         | Fire every N units                                                      | N is a positive integer; unit is `minute`, `hour`, or `day`, singular for N = 1 and plural for N > 1                                                                                                                   |
| `cron(min hr day-of-month mon dow yr)` | Fire on a six-field cron schedule (the EventBridge Scheduler cron form) | Exactly six space-separated fields, with `?` in either day-of-month or day-of-week; a minute field of `*`, or a step below 5 such as `*/2` or `0/4`, is rejected because it would fire more often than every 5 minutes |

| Accepted                                  | Rejected, and why                                           |
| ----------------------------------------- | ----------------------------------------------------------- |
| `rate(5 minutes)`                         | `rate(4 minutes)`: below the 5-minute floor                 |
| `rate(1 hour)`                            | `rate(1 minutes)`, `rate(2 hour)`: singular/plural mismatch |
| `rate(1 day)`                             | `rate(15)`: no unit                                         |
| `cron(0 * * * ? *)` (every hour at :00)   | `cron(* 9 * * ? *)`: fires every minute                     |
| `cron(0 9 * * ? *)` (once a day at 09:00) | `every 5 minutes`: neither form                             |

Give configurations that are compared, such as one per variant in a shadow test, the same `cron()` expression: it fires at fixed clock times, so they score the same trace window. A `rate()` schedule counts from the creation of its configuration, so two `rate(1 hour)` configurations created at different times fire at different minutes. For a single configuration, either form works.

Explaining a schedule to the user: say how often it runs, in the user's words. `rate(1 hour)` is "runs every hour"; `cron(0 9 * * ? *)` is "runs once a day at 09:00".

## Sampling

`Sampling` sits inside `EvaluationConfig.EvalCriteria` next to the criteria reference (`EvalCriteriaArn`, plus an optional `EvalCriteriaVersion` that pins one version of the criteria). It has two members:

| Member               | Required | Type and range      | Meaning                                                                 |
| -------------------- | -------- | ------------------- | ----------------------------------------------------------------------- |
| `SamplingPercentage` | Yes      | Number, 0.01 to 100 | The share of a run's traces that is scored                              |
| `MaxRecords`         | No       | Integer, 1 to 5000  | A cap on the number of traces scored per run. Leave it unset for no cap |

Explaining sampling to the user: state the percentage and the cap together, and what they mean for cost and coverage. `SamplingPercentage: 10, MaxRecords: 50` is "scores 10% of traces, at most 50 per run" (which traces land in the sample is not something the user chooses); `SamplingPercentage: 100` with no `MaxRecords` is "scores every trace". A small percentage keeps evaluation cost down; a cap bounds it on busy endpoints; both reduce how much of the traffic the scores describe.
