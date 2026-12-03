# Change the Criteria

Change the project's evaluation criteria into a new version: a new criteria file and a new Hub
version under the same content name. Earlier versions and their files stay in place, and an
evaluation already run keeps the version it ran with. A running iterative training plan keeps the
version its `register-evaluation-criteria` entry recorded.

For criteria named by a monitoring configuration, or registered by another project, follow
`registered-criteria-route.md` instead.

## Step 1: Read the current bar

Read the highest `specs/evaluation_criteria_v*.json`, `specs/metric_plan.md`, and the criteria's
latest `register-evaluation-criteria` entry in the run log
(`../../directory-management/overview.md` § *Run Log*). Read the registered version that entry names
through `registered-criteria-route.md` § *Read the registered version*: the Hub copy is the bar.

## Step 2: Settle the change

Take the change from the user's request, and ask only for what it leaves open. Show the current
scorers, metrics, aggregations, conditions and thresholds by `Name`.

- **A threshold:** check the new number with the sources and sanity checks of
  `metric-derivation.md` Step 6.
- **A metric, its aggregation, or a per-sample condition:** follow `metric-derivation.md` from
  Step 4 with the plan's other rows unchanged.
- **A scorer added, removed or replaced:** follow `metric-derivation.md` from Step 3 with the
  plan's other rows unchanged. A Lambda whose metrics change is registered again as a new
  evaluator version (`evaluator-resolution.md`).

Each of these ends at `metric-derivation.md` Step 7, which saves the changed plan.

## Step 3: Write and register the new version

Continue at `../overview.md` Step 2 as an update. Keep the criteria's `HubContentName` and
`DisplayName`, and take a version above every Hub version of the name and every criteria file
(`registered-criteria-route.md` § *List the Hub criteria versions*). The Step 5 card shows the
current and new versions, each changed value with its old value, and what is retained.
