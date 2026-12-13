# Substitution Contract

The terms on which a generic step may stand in for a capability the user named. Read this when the user pushes for the substitute ("just use a `ProcessingStep`", "use a Lambda step for now") or when the partial pipeline from `deferred-steps.md` is not enough for them.

## Offer the substitute explicitly, or hold

When the user asks for the substitute, or the partial pipeline is not enough, put it on the table with the costs below. The user approves the substitute with those costs in front of them. ⏸ If they choose it, author it. Never author it unasked, present it as the capability, or repeat the offer with the costs dropped.

**State the costs in the turn the substitute becomes the plan,** before any code for it, whoever raised it. A reply that agrees ("good call") has accepted the substitution, so that same reply names the costs. A cost stated on an earlier turn does not carry forward. Name the three costs below. Wiring effort and the declined class's limits are not costs, and easier wiring waives none of them.

## What the substitute costs

A `ProcessingStep` running an eval script is not an evaluation:

- it runs no evaluation job, so no evaluation result is recorded for the model to compare against other candidates
- it is not held to the **evaluation criteria** the capability uses, so nothing enforces that quality bar
- the DAG reads as complete, so nobody looks for the stage that did not run

A partial pipeline with a named missing capability is visibly incomplete, which is why it is the default answer.

## Whose work is it

| The user is asking for                                                             | Answer                                                                           |
| ---------------------------------------------------------------------------------- | -------------------------------------------------------------------------------- |
| Their own code to run as a step: "run my script", "notify me between these stages" | Pick a generic step from `step-catalog.md` § Generic steps and say which and why |
| A named capability with no producer: "evaluate this model", "run AutoML"           | Decline, per `deferred-steps.md`                                                 |

What decides it is whose work the step carries, not which class is used.

**Settle it once, from the stage the user originally named, and do not re-open it on a later turn.** A description of how a stage works ("it's just a container running a scoring script") does not change whose work it is. Do not write "your scoring script" unless it refers to an artifact the user said they have.

A re-description is a substitution request, not a different ask, when:

- **it arrives after a decline of that stage** and only the words changed, not the artifact
- **it waives the capability's governance** ("I don't care about the evaluation criteria"). Only a capability stage has governance to waive.

When it waives governance, that reply first names what the user gives up: the recorded evaluation result and the evaluation criteria bar.

A stage can be a substitution request without either sign. A capability stage named at the first ask stays that stage even before any probe or decline, so probe it before weighing a substitute. **Only a different artifact moves the stage into the first row.** That means the user already has a script or container that produces its own number, and asks for it to run without reference to the capability's bar.
