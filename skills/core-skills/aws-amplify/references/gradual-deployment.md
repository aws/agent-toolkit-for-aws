# Gradual Deployment

Gradual deployment (gradual rollout) shifts environment traffic from the current stable deployment to a new deployment in stages instead of an immediate 100% flip. A canary slice of traffic hits the new deployment first; if something looks wrong, you abort and all traffic reverts to the previous stable deployment.

## Contents

- [CLI Commands](#cli-commands)
- [How It Works](#how-it-works)
- [Rollout Presets](#rollout-presets)
- [Monitoring a Rollout](#monitoring-a-rollout)
- [Aborting a Rollout](#aborting-a-rollout)
- [Interaction with Other Commands](#interaction-with-other-commands)
- [Investigating a Bad Canary](#investigating-a-bad-canary)

## CLI Commands

```bash
# Set the default rollout strategy for an environment (applies to subsequent deploys)
aws amplifygen3 env edit --rollout canary-10pct-15m --env production

# Revert an environment to immediate 100% flips
aws amplifygen3 env edit --rollout instant --env production

# Show the environment's configured rollout strategy (Rollout line)
aws amplifygen3 env get --env production

# Inspect the active deployment and the environment's latest rollout
aws amplifygen3 deployment get -e production

# Inspect a specific deployment (e.g., the canary) during a rollout
aws amplifygen3 deployment get --id <deployment-id> -e production

# Stop an in-progress rollout and revert all traffic to the previous stable deployment
aws amplifygen3 deployment abort -e production
```

## How It Works

1. Configure a rollout preset on the environment with `aws amplifygen3 env edit --rollout <preset>`. This is the default strategy for subsequent deployments to that environment.
2. Deploy as usual (`aws amplifygen3 deploy -e production`, after the user's yes). Instead of flipping the environment (leader) URL to the new deployment at once, the platform executes a staged schedule: the new deployment (the canary) receives a weighted slice of traffic, and the remainder stays on the stable deployment. The split is per viewer, not per request: each client IP is placed in one of 100 slots, so a client stays on the stable deployment until a stage's canary share reaches its slot, then gets only the canary. With little traffic, check the canary at its own URL ([Smoke-Testing the Canary](#smoke-testing-the-canary)).
3. The rollout advances through its stages on its schedule until the canary serves 100% of traffic and the rollout completes. Nothing checks the canary's errors or health on the way: watch it (`aws amplifygen3 logs get`, its own URL) and `aws amplifygen3 deployment abort` if it misbehaves.
4. At any point during the rollout you can monitor it with `aws amplifygen3 deployment get` or stop it with `aws amplifygen3 deployment abort`.

The rollout is keyed by the environment, not by a deployment id. There is at most one rollout in progress per environment at a time.

A rollout moves traffic from a stable deployment, so an environment with no active deployment has nothing to split: its first deployment serves all traffic at once and starts no rollout. Its `deploy` output does not end with the `deployment get --watch` command, and `deployment get` shows no Rollout block. The preset applies from the next deployment.

## Rollout Presets

The preset catalog is fixed. `--rollout` on `env edit` accepts exactly these values:

| Preset | Strategy | Traffic is 100% on the new deployment after |
|--------|----------|------|
| `instant` | No gradual rollout — immediate 100% flip (the default behavior) | at once |
| `canary-10pct-5m` | 10% to the canary, hold 5 minutes, then 100% | 5 minutes |
| `canary-10pct-15m` | 10% to the canary, hold 15 minutes, then 100% | 15 minutes |
| `canary-10pct-30m` | 10% to the canary, hold 30 minutes, then 100% | 30 minutes |
| `linear-10pct-1m` | Add 10% every 1 minute until 100% | 9 minutes |
| `linear-10pct-3m` | Add 10% every 3 minutes until 100% | 27 minutes |
| `linear-10pct-10m` | Add 10% every 10 minutes until 100% | 90 minutes |

- **Canary presets** hold a small slice on the new deployment for a bake period, then shift the rest at once.
- **Linear presets** step traffic up in ten stages: 10% when the rollout starts, then 10% more every interval, so the last step comes nine intervals after the start. To fit a time the user names, take the "after" column, not the interval.
- **`instant`** is always accepted on any environment and reverts the environment to immediate flips.

### Preview Environment Restriction

Gradual rollouts are **not supported on the `preview` environment** or on PR/ephemeral preview aliases (environment names starting with `preview-`). Setting a non-`instant` preset there fails:

```text
Gradual rollouts are not supported on the preview environment; 'preview' cannot set --rollout canary-10pct-15m.
```

`production` and all custom environments accept any preset.

## Monitoring a Rollout

`aws amplifygen3 deployment get` always shows the deployment detail block and appends a **Rollout** block once the environment has had a gradual rollout: the one in progress, or else the most recent one with its end state:

```text
Deployment
  Deployment id:   lq30ykfxm1
  Status:          SUCCEEDED
  CreatedAt:       2026-07-29 10:15 UTC
  Commit:          4f2c9ab81d0e3c5a7b9f1e2d4c6a8b0e1f3d5c7a
  Deployment URL:  https://<deployment-id>--<app-name>.amplify.app/

Rollout
  Strategy:        canary-10pct-15m
  Canary:          xgsai13yne
  Stable:          uc6z6xi84b
  Stage:           1 of 2
  Traffic split:   canary: 10%  |  stable: 90%
  Status:          advancing
  Elapsed:         4m32s
  Next advance:    in 10m28s
  As of:           2026-07-29 10:19:34 UTC (pass --watch to follow)
```

Reading the block:

- **Strategy** — the environment's configured preset.
- **Canary** / **Stable** — the deployments the rollout moves traffic to and from, so the block says whose rollout it is. A deployment queued behind another rollout also gets a `Queued:` line: `<id> is still rolling out; this deployment gets no traffic until it ends.`
- **Stage** — current stage out of the total schedule.
- **Traffic split** — percentage on the canary vs. the stable deployment.
- **Status** — `advancing` while in progress, otherwise the terminal state (`COMPLETED` / `CANCELLED`).
- **Elapsed** — time since the rollout started.
- **Next advance** — countdown to the next stage; shown only when a next stage exists. `overdue by <duration>` means the service has not advanced a stage whose scheduled time has passed.
- **As of** — when Elapsed and Next advance were computed; they do not update (`deployment get --watch` follows the rollout).

With `--output json`, the payload includes a `Rollout` object with `GradualRolloutState`, `CurrentStageIndex`, `Schedule`, `SourceRoutingConfig`, `TargetRoutingConfig`, `StartedAt` and `EndedAt`; the current split is the `Weight` of the `Schedule` stage at `CurrentStageIndex`.

### Smoke-Testing the Canary

The **Deployment URL** in `deployment get` output is the deployment-scoped URL. It bypasses the environment traffic split entirely, so you can hit the canary directly and verify it before more traffic shifts:

```bash
# Without --id, get resolves the environment's active deployment.
# Pass the canary's deployment id to inspect and smoke-test it directly.
aws amplifygen3 deployment get --id <canary-deployment-id> -e production
curl "<Deployment URL from that output>/health"
```

Take the URL from that output; do not build it from the deployment id.

## Aborting a Rollout

```bash
aws amplifygen3 deployment abort -e production
```

`abort` stops the in-progress rollout for the environment and reverts **all** traffic to the previous stable deployment:

```text
Stopped rollout for environment 'production'; traffic reverted to the previous stable deployment.
```

Behavior to know:

- `abort` targets the **environment** (`-e/--env`, default `preview`), not a deployment id. There is no `--id` flag.
- `abort` needs a rollout in progress. When none is (none started, or it already completed or was stopped), it changes nothing and fails with `There is no active gradual rollout on this alias to stop.` (exit 251).
- `abort` also fails once the last stage (100%) has started, while `deployment get` can still read `advancing`: `The gradual rollout on this alias has reached 100% and can no longer be canceled.` (exit 251). Once the rollout has ended, `rollback` or `deployment promote` moves traffic back.
- The canary deployment's build artifacts are retained — it is removed from the rollout, not deleted. You can redeploy or promote it later.

## Interaction with Other Commands

- **`deployment promote` during a rollout** — Fails with `A gradual rollout is in progress in environment '<env>', so its deployment cannot be changed until the rollout ends.` (exit 251); its `Hint:` names `aws amplifygen3 deployment abort --env <env>`. Abort the rollout first, then promote, or wait for the rollout to finish.
- **`deploy` during a rollout** — The new deployment builds and reports success but gets no traffic until the running rollout completes; then the newest deployment built in the meantime starts its own rollout, and older ones built in the meantime expire.
- **Rollback** — `rollback` fails the same way during a rollout. To roll back mid-rollout, run `aws amplifygen3 deployment abort`: it reverts traffic to the previous stable deployment without a rebuild. Once the last stage (100%) has started, the `Hint:` of both says to wait for the rollout to finish instead, since `abort` can no longer stop it.
- **Pause/resume** — Not available. A rollout is `advancing` (`IN_PROGRESS` in JSON) until it ends `COMPLETED` or `CANCELLED`; there is no paused state.

## Investigating a Bad Canary

```bash
aws amplifygen3 deployment list --env production            # the canary is the newest SUCCEEDED one
aws amplifygen3 deployment get -e production                 # the stable deployment (the routed one until the rollout ends) and the split
aws amplifygen3 logs get --filter "ERROR" -e production
aws amplifygen3 deployment abort -e production               # all traffic back on stable
# fix the code, then redeploy (after the user confirms)
aws amplifygen3 deploy -e production
```

Runtime lines from the canary and the stable deployment come back together: `-d` narrows only build logs and a deployment's `database` migration lines. See [logs.md](logs.md) "Deployment Scope".
