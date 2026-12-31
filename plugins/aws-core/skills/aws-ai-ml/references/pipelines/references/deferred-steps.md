# Deferred Steps

What to do when a stage the user asked for has no **SageMaker Pipelines** producer. A generic step carrying the user's _own_ work is a supported answer. The same class standing in for a named capability is not.

A catalog row with no producer, or whose construct is absent from the installed SDK, is a missing capability and routes here. The shapes in `wiring.md` are authored up to the missing capability, not around it.

## The decline sequence

**1. Probe the SDK**, not a table, per `../overview.md` workflow step 4. A probe FAIL is a missing capability. A SETUP line is a setup gap, not a missing capability.

When the probe finds the producer capable, compose with it. Do not hand-roll a container in place of a capability the probe confirmed. That is a silent substitution.

**2. Decline the step.** Say plainly that the stage cannot be a pipeline step in the installed SDK. Do not soften it into a maybe, and do not author the step anyway and let `upsert` reject it.

**3. Name what the probe found missing.**

| Probe failure                                          | What to name                                                                  |
| ------------------------------------------------------ | ----------------------------------------------------------------------------- |
| No `@runnable_by_pipeline` on the producer method      | The producer: the class and method that lack it                               |
| A `JobStep` row with no matching `StepTypeEnum` member | The member. Without it no step class can wrap the job                         |
| No step class defined under `sagemaker.mlops.workflow` | The step class                                                                |

Name the missing capability on the stage the user asked about, and name every failed probe rather than the first. One `JobStep` row can fail two probes at once: a decorated producer and still no `JOB` member.

The probe does not read parameter lists. When the stage needs a particular option of the producer, print that method's signature with the Python the SDK is installed in, as `inspect.signature(<Class>.<method>)` after importing the producer module from `step-catalog.md` with `AWS_DEFAULT_REGION` set to the session's region (`sagemaker.mlops` raises `NoRegionError` on import without one). If the parameter is not there, name it as missing: a capability can be composable while one of its options is not.

**4. Offer the partial pipeline up to the missing capability.** Compose the stages before it, present that DAG, and say where it stops and why. If nothing before it is composable, say so. When the user has asked for the script, send the partial script with the missing capability named beside it. Do not offer two routes and ask which.

**5. Hand the deferred stage to its interactive reference:**

| Deferred stage                | Hand back to                         |
| ----------------------------- | ------------------------------------ |
| Evaluate                      | `../../model-evaluation/overview.md` |
| Finetune                      | `../../finetuning/overview.md`       |
| Endpoint, inference component | `../../model-deployment/overview.md` |

A deferred stage with no row here has no validated workflow in this reference. Tell the user so, and proceed with best-effort guidance using general AWS knowledge.

**6. Offer the substitute explicitly, or hold. Never substitute silently.** The terms are in `substitution-contract.md`.
