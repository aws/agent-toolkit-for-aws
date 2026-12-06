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

## Step 1: Choose the Region and the services, then resolve each service

Read the target Region and the services from these fields, and no others. In gcp-to-aws and
azure-to-aws the preference is an object and the Region is its `value`; in heroku-to-aws and
render-to-aws the preference is the Region string itself:

| Skill | Target Region | Services to check |
| --- | --- | --- |
| gcp-to-aws | `preferences.json` `design_constraints.target_region.value` | `aws_service` of every `services[]` entry in `aws-design.json` |
| azure-to-aws | `preferences.json` `global.target_region.value` | the same |
| heroku-to-aws | `preferences.json` `global.target_region` | the same |
| render-to-aws | `preferences.json` `global.aws_region` | `aws_service` of every `mappings[]` entry in `aws-design.json` whose `disposition` is `mapped` |

Only what the design selected is checked. Do not look up `deferred[]` entries, `mappings[]` entries
that are `consumed_topology` or `skipped_with_reason`, or anything under `decision.candidate_set`
or `decision.rejected_candidates[]`: a rejected alternative must never block Generate.

When that list is empty (every resource was deferred), there is nothing to check: write no
artifact, **delete any existing `region-availability.json`**, and say so. The contract requires at
least one service row. A file left from an earlier run of Design would otherwise keep Generate
stopped on a service that is no longer in the design.

Take each distinct `aws_service` string from that list. Look it up by exact alias in
`references/vendored/region/region-availability-catalog.json`:

| Found in the catalog under | Result |
| --- | --- |
| `services.<key>.aliases` | look it up (Step 2) |
| `regionless.aliases` | status `not_applicable`, reason `regionless`, no lookup |
| `excluded.aliases` or nowhere | status `unverified`, reason `no_catalog_row`, no lookup |

Never guess a name. The lookup rejects any spelling that is not exactly the catalog's, and it
fails the whole call when one name is wrong.

## Step 2: Look up the names

Collect the `product` names and the `cfn` names of every catalog row in use and remove duplicates.
Split each list into batches of at most 8 names (a call with 23 names was rejected), and make one
call per batch with `regions: [<target Region>]`: `resource_type: "product"` for the product
batches, `resource_type: "cfn"` for the cfn batches. A design with 12 product names makes two
product calls. `tools/region_availability.py` `lookup_plan` computes the same batches.

Record each answer exactly as returned in `signals[].raw_status`, with its `launch_date` when the
tool gives one. A name that a successful call omits is `Not Found`.

When a call fails, no answer exists for the names in that batch. Record the batch in
`failed_calls` (its `granularity` and its `names`), keep every answer the other batches gave, and
never retry with a different spelling or fill an answer in from memory. When the tool is not
available or no call succeeded, set `source` to `unavailable`, record no signals, and leave
`failed_calls` empty: every service with a catalog row is then `mcp_unavailable`.

A service's lookup failed when a batch in `failed_calls` holds one of its `product` names, or, for
a catalog row with no `product` name, one of its `cfn` names. A failed `cfn` batch on a service
that has a `product` name changes nothing, because a `cfn` signal is weak either way.

## Step 3: Derive each status

Count a service's signals: `product_available` (`product` with `isAvailableIn`),
`product_negative` (`product` with `isNotAvailableIn`, `isPlannedIn`, `isBeingPlannedIn` or
`isNotExpandingIn`) and `weak_available` (`cfn` with `isAvailableIn`). Then take the first line
that matches:

| Counts | `status` | `reason` |
| --- | --- | --- |
| `product_available` ≥ 1 and `product_negative` ≥ 1 | `unverified` | `conflicting_signals` |
| the service's lookup failed (Step 2) and `product_negative` = 0 | `unverified` | `mcp_unavailable` |
| `product_available` ≥ 1 | `available` | `product_available` |
| `product_negative` ≥ 1 | `blocked` | `product_negative` |
| `weak_available` ≥ 1 | `unverified` | `only_weak_signals` |
| nothing above | `unverified` | `no_answer` |

A failed lookup never lets a service be `available`: the answer that did not come back could have
been negative. It does not hide a negative answer that did come back, so `blocked` and
`conflicting_signals` still apply. The `cfn` signals that did answer stay recorded on the row.

Two product names for one service can disagree (`Amazon DocumentDB` and `Amazon DocumentDB (with
MongoDB compatibility)` in `ap-southeast-6`). That is `conflicting_signals`: the row blocks nothing
and passes nothing until a person reads the two answers.

## Step 4: Write `region-availability.json`

`target_region` is the Region from Step 1. One row per distinct `aws_service`, with its
`catalog_key`, `status`, `reason`, the three counts and the raw `signals`. Then `region_verdict`:
`blocked` when any row is `blocked`, else `unverified` when any row is `unverified`, else `ok`.
List the `blocked_services` and `unverified_services` by `aws_service`. `failed_calls` lists the
failed batches, and is left out when none failed. `checked_on` is today's date. The counts and
verdict are checked against the signals by the plugin's tests; a row that says `available` without
a `product` signal fails the contract.

The file belongs to one design. It is current only when its `target_region` equals the Region
from Step 1 and its `services[].aws_service` values are exactly the distinct strings from Step 1.
Design replaces a file that is not current, and Generate ignores one that is not current: it says
the Region check is out of date for this design and continues, because the file no longer
describes what Generate would build.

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
