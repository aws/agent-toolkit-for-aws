# Region availability: check the design's services in its target Region

> Canonical procedure, vendored into each skill (`references/vendored/region/`) and kept
> byte-identical by hand and by `lint:vendored-parity`. A skill's Design phase runs it once the
> design is final; it writes `region-availability.json`, a contract-checked artifact
> (`scripts/contracts/region-availability.schema.json`). It does not change `aws-design.json`.

## Why this is not "is the service available?"

`aws___get_regional_availability` answers at three levels, and they disagree:

- A **`cfn`** answer says the CloudFormation resource type exists. It returned `isAvailableIn` in
  every Region tried, including `ap-southeast-6`, where the product "Amazon DocumentDB" is
  `isBeingPlannedIn`. It never confirms a feature, so it is recorded as a weak signal.
- A **`product`** answer is the only one that can say no.
- **`Not Found`** means the name was accepted and this level has no row for it. AWS Fargate returns
  it in `ap-southeast-1`. It is no answer, never "not available".

So a green result must come from a `product` signal, and a service with only weak signals is
`unverified`, which is a finding the user sees and not a pass.

## Step 1: Resolve each service
When `aws-design.json` has no services (every resource was deferred), there is nothing to check:
write no artifact and say so. The contract requires at least one service row.

Take every distinct `aws_service` string in `aws-design.json`, wherever it appears. Look each up by
exact alias in `references/vendored/region/region-availability-catalog.json`:

| Found in the catalog under | Result |
| --- | --- |
| `services.<key>.aliases` | look it up (Step 2) |
| `regionless.aliases` | status `not_applicable`, reason `regionless`, no lookup |
| `excluded.aliases` or nowhere | status `unverified`, reason `no_catalog_row`, no lookup |

Never guess a name. The lookup rejects any spelling that is not exactly the catalog's, and it
fails the whole call when one name is wrong.

## Step 2: Look up the names

The target Region is the design's Region, the same field `pricing-mode.md` Step 0c reads. Make one
call per granularity and keep each to at most 8 names (a call with 23 names was rejected):

- `resource_type: "product"`, `regions: [<target Region>]`, `filters:` the `product` names of every
  catalog row in use.
- `resource_type: "cfn"`, the same Region, `filters:` the `cfn` names.

Record each answer exactly as returned in `signals[].raw_status`, with its `launch_date` when the
tool gives one. A name the response omits is `Not Found`. If a call fails, or the tool is not
available, no signal from it exists: the services that depended on it are `unverified` with
reason `mcp_unavailable`, and `source` is `unavailable` when no call succeeded. Never retry with a
different spelling, and never fill a missing answer in from memory.

## Step 3: Derive each status

Count a service's signals: `product_available` (`product` with `isAvailableIn`),
`product_negative` (`product` with `isNotAvailableIn`, `isPlannedIn`, `isBeingPlannedIn` or
`isNotExpandingIn`) and `weak_available` (`cfn` with `isAvailableIn`). Then take the first line
that matches:

| Counts | `status` | `reason` |
| --- | --- | --- |
| `product_available` ≥ 1 and `product_negative` ≥ 1 | `unverified` | `conflicting_signals` |
| `product_available` ≥ 1 | `available` | `product_available` |
| `product_negative` ≥ 1 | `blocked` | `product_negative` |
| `weak_available` ≥ 1 | `unverified` | `only_weak_signals` |
| nothing above | `unverified` | `no_answer` |

Two product names for one service can disagree (`Amazon DocumentDB` and `Amazon DocumentDB (with
MongoDB compatibility)` in `ap-southeast-6`). That is `conflicting_signals`: the row blocks nothing
and passes nothing until a person reads the two answers.

## Step 4: Write `region-availability.json`

One row per distinct `aws_service`, with its `catalog_key`, `status`, `reason`, the three counts
and the raw `signals`. Then `region_verdict`: `blocked` when any row is `blocked`, else
`unverified` when any row is `unverified`, else `ok`. List the `blocked_services` and
`unverified_services` by `aws_service`. `checked_on` is today's date. The counts and verdict are
checked against the signals by the plugin's tests; a row that says `available` without a
`product` signal fails the contract.

## Step 5: Tell the user

State the Region and the verdict in the Design summary, then:

- `blocked`: name each service and the raw status that blocked it, and offer the two ways out:
  choose another Region (Design runs again for it) or remove the service from the design.
  Generate does not run while the verdict is `blocked`.
- `unverified`: name each service and its `reason` in plain words ("Fargate has no product-level
  availability answer; only the resource types were confirmed"), and say it was not confirmed. Do
  not call it available and do not block on it.
- `ok`: one line, with the Region and the date.

Do not pick a different Region for the user, and do not drop a service from the design yourself.
