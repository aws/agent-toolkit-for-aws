# Custom RL Workflow

## Required Design Decisions

Resolve these before treating generated code as runnable:

| Decision           | Required outcome                                                  |
| ------------------ | ----------------------------------------------------------------- |
| Prompt/task schema | Fields and validation rules are explicit                          |
| Environment        | `assign_problem`, `reset`, and `step` behavior is defined         |
| Reward             | Deterministic calculation or approved external grader             |
| Advantage mode     | Grouped or Monte Carlo                                            |
| Loss               | PPO, importance sampling, or CISPO                                |
| Sampling           | Temperature, maximum tokens, optional top-p/top-k/stop, seed      |
| Concurrency        | Rollout workers and in-flight request cap                         |
| Policy refresh     | Refresh cadence and explicit checkpoint binding                   |
| Staleness          | Maximum off-policy steps and drop/requeue behavior                |
| Tools              | Declarations, result rendering, sandbox, timeouts, and turn limit |
| Validation         | Held-out prompts and success metrics                              |

## Rollouts

Collect multiple responses per prompt when using grouped advantages. Each rollout must be stamped with the sampler policy version used to generate it.

Concurrent rollout workers must each receive a fresh environment instance. Bound in-flight requests so a large worker/group/staleness combination cannot exhaust client memory.

A sample-level failure may drop or requeue that rollout according to the configured policy. A terminal Training Session failure is fatal and must escape sample-level retry handling.

## Rewards

The reward belongs to the user environment. The generated skill must not substitute a generic reward because reward semantics define the optimization objective.

The environment and its reward live in `<project-dir>/scripts/user_environment.py` so the user can edit them in place before execution. Both the training rollouts and the validation runner import `UserEnvironment` from that file, so the reward defined there is the reward that is optimized.

Validate:

- Reward range and direction.
- Terminal versus per-turn rewards.
- Behavior for malformed outputs, grader failures, tool failures, and timeouts.
- Whether reward computation handles untrusted model output safely.

## Advantages

### Grouped

For K episodes from one prompt, compute each episode return, then center and scale within the group:

```text
advantage = (episode_return - group_mean) / (group_std + epsilon)
```

Broadcast the episode advantage to its trainable transitions.

### Monte Carlo

Walk each episode backward:

```text
G[t] = reward[t] + gamma * G[t + 1]
```

Optional batch normalization is allowed when explicitly selected.

## Losses

- **PPO** — use when clipping and the selected service configuration match the user's experiment.
- **Importance sampling** — use behavior log probabilities from the rollout policy.
- **CISPO** — use only when available in the verified SDK and configure absolute importance-ratio thresholds deliberately.

Do not invent unverified loss configuration fields. Preserve behavior log probabilities, advantages, and action-token masks in every RL datum.

## Policy Refresh and Staleness

Step zero samples the base policy. Later refreshes must save current LoRA weights, bind the sampling path to the saved model package, and use the resulting sampling client.

For overlapped rollout and training:

- Record the training step at rollout creation.
- Reject or requeue groups older than `max_steps_off_policy`.
- Use importance correction through the selected loss.
- Emit minimum, maximum, and mean staleness metrics.

## Multi-Turn Tools

A tool-enabled environment must define:

- Tool schema shown to the model.
- Parser for model tool calls.
- Approved execution boundary.
- Input validation and timeout.
- Tool-result rendering back into the conversation.
- Maximum turns and context/token limit.
- Reward behavior for invalid or failed calls.

Never execute user or model-generated code on the host by default. Require an approved sandbox implementation and explicit user confirmation.

## Metrics

Persist at least:

- Reward mean/min/max and validation reward.
- Episode and response lengths.
- Advantage mean/std.
- Training loss and optimizer metrics.
- Sampling and training latency.
- Sampler version and staleness.
- Dropped/requeued rollout counts.
- Checkpoint ARNs.
