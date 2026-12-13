# Region rates: measured prices for a signed-in user

> Canonical procedure, vendored into each migration skill
> (`references/vendored/pricing/region-rates.md`). The Estimate phase runs it before any row is
> priced, when the design's target Region is a commercial AWS Region, us-east-1 included. Run it in the main window: it
> asks the user a question and calls an AWS MCP Server tool. It never blocks the estimate:
> every path that does not end in measured rates continues on the cached rates (adjusted by
> the Region factors when the Region is not us-east-1).

The pricing cache holds us-east-1 rates. For another Region, Estimate multiplies them by the
Region's factors, which are averages of a few rates. A user who signs in to AWS can have the
current rates of that Region read from the AWS Price List instead. For us-east-1 there is no
factor: the cached rates are already us-east-1, and the lookup checks them against the current
price list. This file is the offer, the sign-in help, the lookup and the record of the answer.

## When to run it

Read the target Region from the key the skill's Estimate phase names. Then take the first line
that matches:

1. The target Region is not a commercial AWS Region: do nothing, and write no file. A commercial Region code has exactly three parts and does not start with `cn-`
   (`eu-south-2`, `ap-southeast-1`). `us-gov-west-1`, `us-iso-east-1`, `us-isob-east-1`,
   `eu-isoe-west-1` and `cn-north-1` are not commercial. The Price List lookup and the Region
   factors cover commercial Regions only; any other target is priced at us-east-1 rates with
   the mismatch stated, as before. us-east-1 itself is commercial and gets the offer.
2. This is a what-if workshop reprice: do not offer. Use `$MIGRATION_DIR/region-rates.json` only
   when it is current for the scenario's Region (line 3); otherwise price with the factors.
3. `$MIGRATION_DIR/region-rates.json` exists, its `region` equals the target Region, and either
   its `status` is `measured` and `measured_on` is at most 30 days old, or its `status` is
   `declined`: it is current. Do not ask again. A user who asks for measured prices later gets
   Step 2 onward.
4. Otherwise (no file, another Region, an old measurement, or `status` `unavailable`): run
   Steps 1 to 4.

## Step 1: Offer it, once

Ask one question. For a Region other than us-east-1, fill in the Region and its family factors
from the pricing cache. When the Region has no factors there, replace the factor sentence with
"This estimate prices it at us-east-1 rates, because I have no factors for `<region>`":

> Your target Region is `<region>`. This estimate prices it from us-east-1 rates multiplied by
> Region factors (for `<region>`: compute ×N, database ×N, cache ×N, networking ×N). The factors
> are averages, so a single line can be off. If you sign in to AWS, I can read the current
> `<region>` prices for these services from the AWS Price List instead. It takes about a minute,
> reads public prices only, and changes nothing in your account.
>
> A) Sign in and use measured `<region>` prices
> B) Continue with the adjusted us-east-1 prices

For `us-east-1`, ask this instead, and read "adjusted us-east-1 prices" in the rest of this file
as "the cached us-east-1 prices":

> Your target Region is `us-east-1`. This estimate prices it from the pricing file's cached
> us-east-1 rates. If you sign in to AWS, I can check them against the current AWS Price List,
> use the current price for any that have changed, and name them. It takes about a minute, reads public prices only, and changes
> nothing in your account.
>
> A) Sign in and check the prices against the current AWS Price List
> B) Continue with the cached prices

On **B**, or when the user does not want to sign in: write the `declined` record (Step 4) and
continue with the estimate.

## Step 2: Check the sign-in, and help with it

Call the AWS MCP Server tool `aws___run_script` with this `code`:

```python
result = {"signed_in": True}
result
```

- It returns `{"signed_in": true}`: the user is signed in. Go to Step 3.
- It fails with `Authentication failed`: the user is not signed in. Ask them to run this in a
  terminal, then tell you when it is done:

  ```bash
  aws login
  ```

  It opens a browser to sign in and needs AWS CLI 2.32.0 or later. The plugin's AWS MCP Server
  connection signs the next request with the new credentials, so no restart is needed. A user
  whose organization uses IAM Identity Center runs `aws sso login --profile <name>` instead. A
  user with no AWS account can create one with `aws signup` (AWS CLI 2.41.0 or later), or choose **B**. In Claude Code
  the user can type `! aws login` to run it in this session.
- The tool does not exist: the host has not connected the plugin's `aws-mcp` server. Write the
  `unavailable` record with reason `aws_mcp_not_connected` and continue.

When the user says they signed in, run the check again, once. If it still fails, write the
`unavailable` record with reason `not_signed_in` and continue. Never ask for an access key or a
password in the chat, and never write credentials to a file.

The signed-in identity needs one permission, `pricing:GetProducts`. The lookup reads public
price data only: nothing from the account, and no change to it.

## Step 3: Measure

1. Read `references/vendored/pricing/region-rates-lookup.py`.
2. Call `aws___run_script` with that file's whole text as `code`, unchanged except for one line:
   replace `TARGET_REGION = "SET_TARGET_REGION"` with the target Region, for example
   `TARGET_REGION = "eu-south-2"`. Do not shorten, reformat or rewrite the script. It checks
   itself. For another Region a row is returned only when its query also reproduces the pricing
   cache's us-east-1 rate, so a changed script loses rows and cannot return a wrong rate there.
   For us-east-1 there is no second Region to compare, so the check is weaker: a row is accepted
   when the query finds one live price within 0.5 to 2 times the cached rate, and a query that
   matches the wrong product, or an altered script, can still return a wrong rate inside that
   band. That is why Step 4 names every row that is priced differently from the cache.
3. When the tool answers with a `task_id` and status `working`, call `aws___get_tasks` with that
   id (`poll_iteration` 1, then 2, …) until it completes. A run takes under a minute.
4. Accept the result only when all of these hold: the tool's `status` is `success`; the
   returned object's `status` is `measured`; its `region` is the target Region; and its
   `rows_total` is 167. Otherwise write the `unavailable` record with reason `lookup_failed` and
   continue. Its `detail` is the returned object's `error` when its `status` is `lookup_failed`
   (a request failed, or no row was measured: the script returns no rates then), and the tool's
   own error text otherwise.

A lookup that failed is never recorded as measured, so it is offered again on the next Estimate
run. When the `detail` names `pricing:GetProducts` or says access is denied, tell the user that
permission is missing and continue; do not ask them to change IAM policies during the estimate.

## Step 4: Record the answer

Write `$MIGRATION_DIR/region-rates.json`, replacing any earlier one:

- **Measured**: the object the script returned, as is. Its `rates` are keyed by the pricing
  cache's own paths (`fargate.per_vcpu_hour`, `rds_postgresql.instances.db.t4g.medium`), and
  its `unresolved` names each row that has no measured rate, with the reason.
- **Declined**: `{"status": "declined", "region": "<region>", "basis_region": "us-east-1", "asked_on": "<YYYY-MM-DD>"}`.
- **Unavailable**: `{"status": "unavailable", "region": "<region>", "basis_region": "us-east-1", "asked_on": "<YYYY-MM-DD>", "reason": "<aws_mcp_not_connected | not_signed_in | lookup_failed>", "detail": "<the error text, when there is one>"}`.

Then tell the user in one line what happened, by status and reason:

- `measured`, a Region other than us-east-1: "Measured N of 167 price rows in `<region>`. The
  other M are not on the `<region>` price list and use the Region factor."
- `measured`, us-east-1: "Checked N of 167 cached price rows against the current us-east-1
  price list. The other M keep their cached rate." Name each row under `price_changes` and give
  its live and cached price: that row is priced at the live rate, and the user may want the
  pricing file refreshed. With no `price_changes`, say that every checked rate matched.
- `declined`: "Continuing with the adjusted us-east-1 prices."
- `unavailable`, `not_signed_in`: "I could not confirm an AWS sign-in, so this estimate uses the
  adjusted us-east-1 prices. Sign in and ask for measured prices to try again."
- `unavailable`, `lookup_failed`: "The price lookup failed (`<detail>`), so this estimate uses
  the adjusted us-east-1 prices." Name the missing permission when that is the cause.
- `unavailable`, `aws_mcp_not_connected`: "The AWS MCP Server is not connected in this agent, so
  this estimate uses the adjusted us-east-1 prices."

## How Estimate uses the file

The skill's target-Region rule (`pricing-mode.md` Step 0c, rule 1; in gcp-to-aws,
`estimate-infra.md` § Target-Region pricing): a row found in `rates` of a `measured` file for the
target Region is priced at that rate, with no factor (in us-east-1 a row that matched equals the
cached rate, and a row under `price_changes` is priced at its live rate, so the total moves
only by those rows). Every other row takes the line factor, the
family factor, or the us-east-1 rate, as before. The estimate records how many rows were
measured (`pricing_source.region_factor.measured_rows`) and the measurement date. For us-east-1
there is no `region_factor`: it records `pricing_source.live_check = { checked_rows, measured_rows, measured_on,
price_changes }` instead: `checked_rows` counts this file's `rates`, `measured_rows` the rows the
estimate prices from them, and `price_changes` holds only this file's entries for those priced
rows (`{}` when none moved).

Estimate's completion check requires this file for any commercial target Region, us-east-1
included, with any of the three statuses. It applies to the outer Estimate run only: a what-if
workshop reprice is not checked, because this procedure makes no offer there. When that check
fails, the offer was skipped: run this procedure, then re-run Estimate so the rows are priced
from the answer.

## What it does not cover

- Rows the pricing cache does not have, and the sections the lookup does not query (WAF,
  Step Functions, EventBridge Scheduler, Cloud Map, SSM Parameter Store, ElastiCache Serverless,
  Cognito, RDS Proxy and the fast-path services). They keep their factor or us-east-1 rate.
- The six storage and transfer lines that have their own line factor (EBS gp3, RDS and Aurora
  storage, Aurora I/O, NAT per GB, S3 Standard storage).
- Amazon Bedrock model prices. Those come from the Bedrock pricing cache.
