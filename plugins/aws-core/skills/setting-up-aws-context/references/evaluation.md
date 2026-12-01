# One evaluation run

## Contents

- What a run does
- Before you start
- The caller's permissions
- Start one run
- Read the scores
- What breaks

## What a run does

An evaluation creates a run on the agent context. The run asks each scenario's question, scores the answers, and writes the questions, the answers and the retrieved material to CloudWatch Logs in the caller's account. The run record also carries a presigned link to download the scenarios. A scenario is a question, an optional expected answer and optional assertions: the facts or entities the answer must include.

## Before you start

- Approve the questions, expected answers and assertions for both the log readers and the principals who can obtain the scenario download link for this run. Get the user's yes before starting.
- Confirm that the calling principal is authorized for this evaluation.

## The caller's permissions

The grading phase is an Amazon Bedrock AgentCore batch evaluation, and it runs under the credentials of whoever starts the run. The caller needs these actions:

- `context:StartEvaluation`, `context:GetEvaluation` and `context:ListEvaluations`, plus the action that `aws context agentic-retrieve` uses (the non-streaming form of `context:AgenticRetrieveStream`) and `context:SearchAgentContext`, because the run asks each scenario's question as the caller. A refused start names the missing action. A table scenario can require `context:SearchAgentContext`. A run can complete despite a denied search. Report the denied action and the scores actually returned for each scored scenario;
- `bedrock-agentcore:StartBatchEvaluation`, `bedrock-agentcore:GetBatchEvaluation`, `bedrock-agentcore:ListBatchEvaluations` and `bedrock-agentcore:StopBatchEvaluation`. Per the AWS service authorization reference, StartBatchEvaluation and ListBatchEvaluations take no resource-level scope;
- `logs:CreateLogGroup`, `logs:CreateLogStream`, `logs:PutLogEvents`, `logs:PutRetentionPolicy`, `logs:DescribeLogGroups`, `logs:DescribeLogStreams`, `logs:FilterLogEvents`, `logs:GetLogEvents`, `logs:StartQuery`, `logs:GetQueryResults` and `logs:StopQuery`.

The account's administrator decides how to scope them, and confirms the calling principal, the log groups and their retention. On a denial, give the owner the action, the resource and the request ID.

## Start one run

1. Write the three questions from step 1 as scenarios. Give each one its expected answer and its assertions, the facts the answer must include. For the question the data cannot answer, state the expected decline and its assertions before the run.
2. After the user's yes, start the run on the agent context's Evaluation tab with "Create evaluation" and "Run evaluation", or with the command below. The run names the agent context and carries a run name and a client token. It also carries the scenarios and at least one judge. Goal success rate judges the assertions, and the console blocks a run without them.

   ```bash
   aws context start-evaluation --region <region> --agent-context-id <id> --name <run name> --client-token <token> \
     --scenario-source '{"inline": {"scenarios": [{"scenarioId": "q1", "query": "<question>",
       "groundTruth": {"expectedResponse": {"text": "<expected answer>"}, "assertions": [{"text": "<a fact the answer must include>"}]}}]}}' \
     --evaluators evaluatorId=Builtin.Correctness evaluatorId=Builtin.GoalSuccessRate
   ```

   - The judges are named by fixed ids: `Builtin.Correctness`, `Builtin.GoalSuccessRate` and `Builtin.Faithfulness`.
   - Add one entry to `scenarios` for each question.
3. Poll the run with `aws context get-evaluation --region <region> --agent-context-id <id> --evaluation-id <run id> --query status --output text` until it reads `COMPLETED`, `COMPLETED_WITH_ERRORS` or `FAILED`. Never print the full response: it carries a presigned scenario download link.

- One run is active at a time. A second start answers HTTP 402 `The account has reached its active evaluation run quota (1).` If the active-run quota is reached, wait or ask the account owner about the active run.

## Read the scores

| Score | Judges against | Scale |
|---|---|---|
| Goal success rate | The assertions | 0 or 1 |
| Correctness | The expected answer | 0, 0.5 or 1 |
| Faithfulness | The retrieved context logged for the scenario | 0 to 1 in quarters |

- Report the observed evaluator score for each scored scenario. Mark failed or unscored scenarios accordingly. If only aggregate scores are available, report only those aggregates. Lead with Correctness and Goal success rate, and read them in the console's Evaluation tab or with a `--query` that selects only the scores.
- The answers, the retrieved context and each judge's explanation stay in CloudWatch Logs in the caller's account. The sessions log group holds presigned links, so never copy its entries into a report. The run record's scenario download link is presigned too: leave it out of every report.

## What breaks

| Symptom | First check | Who fixes it |
|---|---|---|
| The run ends `FAILED` after answering every scenario | The caller's batch evaluation and log actions above | The account's administrator, given the action, the resource and the request ID |
| Every scenario fails before it is judged | The caller's log write actions above | The account's administrator, given the action, the resource and the request ID |
| HTTP 402 on start | Another run is active | Wait for it to end |
