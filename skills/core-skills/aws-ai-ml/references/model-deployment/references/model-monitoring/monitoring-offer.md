# Offer Monitoring After a Deployment

Sub-workflow of the deployment reference, entered from its Step 6b once the deployment is InService. It reads whether the endpoint captures what model-quality monitoring scores, hands the user the hand-off fields when it does, makes the monitoring offer (or the status check), and tells Step 6b whether Step 7 is entered.

## Prerequisites

- The deployment's `REGION`.
- AWS credentials with the permissions in [minimum_iam_policy.md](minimum_iam_policy.md) § Reading monitoring configurations, for the list command below; describing the endpoint needs nothing the deployment did not.

## Principles

1. **The service, not the template, says what is captured.** The deployment may have run without the generated capture setting, so read `TracingConfig` from the endpoint.
2. **The reads here need no confirmation.** Run the reads below without asking, and report a failed one as its row says. Nothing is created here: a yes to the offer only enters Step 7B of the deployment overview, whose own confirmation stands.

## Step 1: Read the Endpoint's Trace Capture

For `new`, run `aws sagemaker describe-endpoint --endpoint-name <endpoint-name> --region <region> --query TracingConfig` after the deployment. For `add` or `replace`, use the `TracingConfig` that Step 3 of the deployment overview read for this endpoint (it cannot have changed), and run the same command now when Step 3 has no reading for it.

## Step 2: Hand Over the Fields and Make the Offer

When `EnableTracing` is true and `InitialSamplingPercentage` is above 0, give the user the hand-off fields: the `id` of the deployment's run-log entry from the pathway reference's Post-Deployment Summary, the endpoint name, and, where this deployment has them, the inference component name (a Multi-Adapter Endpoint), the model package ARN (a fine-tuned model), and the eval criteria ARN (Step 1 of the deployment overview). Step 7 of the deployment overview says which of them a configuration uses. Then, by `DEPLOY_MODE`:

- `new`: make the **monitoring offer**: offer to turn model-quality monitoring on for the endpoint, naming it.
- `add` or `replace`: the endpoint existed before and may already be monitored, so first run the list command of Step 2 of [status-workflow.md](status-workflow.md) for the endpoint. Configurations listed: state each one's name and status from the summaries and offer the **status check** of Step 7A of the deployment overview, with no monitoring offer, because a configuration on the endpoint covers the new component (Step 7 of the deployment overview says why). None listed: make the monitoring offer.

Every other reading, and a failed call, is a row here; only the path above hands over the fields:

| Outcome                                                       | Meaning                                                                                                                            | What to do                                                                                                                                                                                                                                                                                                                                                   |
| ------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `TracingConfig` is null                                       | Either the endpoint has no trace capture, or the installed CLI predates trace capture, and so also lacks the monitoring operations | Run the tooling check of the invalid-choice row of the Step 2 table of [status-workflow.md](status-workflow.md). Absent: give that row's guidance and make no offer. Present: the endpoint has no trace capture; the row below applies. Could not tell: say so, and make no offer                                                                            |
| Trace capture is off, or its `InitialSamplingPercentage` is 0 | Model-quality monitoring has nothing to score, as Step 4b of the deployment overview says                                          | Say which, and that changing an existing endpoint's capture is listed under Out of Scope in the deployment overview. After an `add` or `replace`, also run the list command above and state any configuration found, with that reason. Make no offer                                                                                                         |
| The `describe-endpoint` read failed                           | The capture state is unknown, so monitoring may have nothing to score                                                              | Give the **capture caveat**: say the state could not be read from the service, and quote the error. For `new`, take the verification cell's on-or-off reading in place of the read (the create template re-reads capture before anything is created), say so, and continue; for `add` or `replace`, offer the status check and make no monitoring offer here |
| The list command failed (`add`, `replace`)                    | As the Step 2 table of [status-workflow.md](status-workflow.md) says                                                               | Handle it as that table says, with two outcomes of this step's own: after `AccessDeniedException`, offer the status check (a yes re-runs the list once the policy is granted); when the operation is absent from the installed tooling, or the service does not serve it, end as that row says, without an offer                                             |

## Step 3: Route

When an offer was made, wait for the answer. Then:

- A yes to the monitoring offer, or a request to turn monitoring on without checking first: Step 7B of the deployment overview.
- A yes to the status check, or a question about whether the endpoint is already monitored: Step 7A of the deployment overview.
- Anything else: the deployment ends here.
