# Inference Pricing

The cost of serving a model: a model Bedrock hosts, priced per token, and a SageMaker real-time endpoint, priced per instance-hour. `pricing/scripts/get_inference_prices.py` reads both from the AWS Price List Query API.

## How to show an inference price

Show inference prices in the user's unit of work, so every model compares in the unit the user counts (a recipe, an article, a support ticket; `request` when the use case names none):

- A Bedrock model: what one unit costs (`estimate.usd_per_unit`, Bedrock Step 3), "about $0.004 per recipe".
- A SageMaker endpoint: the hourly price of its instance type and, when the user's volume is known and the instance's speed was measured, the estimated cost per unit at that volume (`at_volume.usd_per_unit`, SageMaker Step 3), with the instances it assumes. Without a volume or a measured speed, the hourly price alone, and say why: an endpoint's cost per unit depends on how many units share its hours.
- One model on both routes: the break-even between them in units a day (`compare`).
- A Bedrock rate that is not for text tokens (`other_rates`, such as per second of video): in the unit the Price List publishes it in, next to the cost per unit.

When the Price List gives no price, link the public pricing page the entry names (`pricing_page`: the [Bedrock pricing page](https://aws.amazon.com/bedrock/pricing/) or the [SageMaker AI pricing page](https://aws.amazon.com/sagemaker/ai/pricing/)), so the user can read the rate there; when the script cannot run or the Price List call fails (`AccessDeniedException` on `pricing:GetProducts`), say so, name the call, and link the same page for each route. The link stands in for a price that was not found, never for one the script returned.

State the tokens of one unit the cost rests on ("about 6,000 input and 800 output tokens an article"), so the user can correct them. Do not show a price per token, and do not total a cost per day or per month: the script's totals (`usd_per_month` and `at_volume.usd_per_month`) and its token rates (`per_1k_tokens`) are not shown. The volume is the user's stated traffic, never one you assumed.

## Choosing between per-token and per-hour

When the user asks how to choose between a model Bedrock hosts (per token) and a SageMaker JumpStart endpoint (per hour), state each consideration as a direction, which option it favors and when ("per-token costs less while the volume leaves an instance idle"), never as an adjective per option ("higher at low volume" next to each), which says nothing about which to pick:

- Low, uneven, or unknown volume favors per-token: Bedrock bills only the tokens sent, and an endpoint bills every hour it runs, idle or busy.
- Steady volume that keeps an instance busy can favor the endpoint: its hourly price is spread over every unit it serves. Where the two cross for one model is its break-even (`compare` below), in the user's units a day; give it for a model offered both ways rather than a general claim.
- Not cost: fine-tuning on SageMaker serves the tuned model on an endpoint (the per-hour route); the two catalogs hold different models; an endpoint is the user's to size, scale, and shut down.

Price both sides with this reference for the region, in the user's unit, before comparing figures, and say which way the volume they gave points.

## Bedrock: pay per token

### Step 1: Name the models

Price each model by the `invocation_id` the calling skill gives (the id `model-selection` resolved for the region), because that id carries the route the call takes, and the route sets the price. A model called on the `bedrock-mantle` endpoint, including one that runs only there and is not in `model-selection`'s catalog, is priced by the model id that endpoint lists (the id on the model's card), which for some models differs from the `bedrock-runtime` id (`qwen.qwen3-32b` there, `qwen.qwen3-32b-v1:0` on bedrock-runtime). AWS documents that per-token pricing for a model is the same on both endpoints ([Inference endpoints](https://docs.aws.amazon.com/bedrock/latest/userguide/endpoints.html)), and the Price List agrees wherever it publishes a rate for both.

### Step 2: Run the script

```bash
python pricing/scripts/get_inference_prices.py bedrock --region <region> --model-id <id>[,<id>...] [--input-tokens <n> --output-tokens <n>] [--unit <name>] [--units-per-month <n>]
```

Count the tokens in the user's unit of work, the one their use case counts: an article, a scan, a recipe, a conversation. The SageMaker part and `compare` take these figures as here:

- `--unit`: the unit's name, a singular noun or a noun phrase that ends in its noun (`article`, `support ticket`). The default is `request`.
- `--input-tokens` and `--output-tokens`: the tokens one unit sends and receives. A unit that takes several model calls counts the tokens of all of them. A model that reasons before it answers bills its reasoning as output tokens; when the output figure counts only the visible answer, say that such a model's output tokens include its reasoning, so its cost is higher than the visible answer alone suggests.
- `--units-per-month`: the units a month. When the user gives traffic per minute, hour, or day, convert it with the same month the endpoint estimate uses (the `--hours-per-month` default below), and state the converted figure.

Each model then gets its cost per unit, and with `--units-per-month` per month, in `estimate`. Show the cost per unit, as "How to show an inference price" above says, with the token figures it rests on ("about 6,000 input and 800 output tokens an article"), so the user can correct them. The tokens of one unit come from the user or the conversation; when the user gave none, estimate them from the use case and say they are your estimate.

### Step 3: Read the output

Each entry in `models` has a `status`:

- `priced`: `rates` holds the model's published rates (`input`, `output`, each an `usd` amount and its `unit`) on the route its id is billed on, which `pricing_scope` names, and `per_1k_tokens` the same rates in USD per 1,000 tokens, whatever unit each is published in (`input`, `output`, and the long-context rates below when published), which are not shown. Price the id the calling skill passed; do not price or compare another route.
  - `regional`: a bare model id or a geographic inference profile (`us.`, `eu.`, `apac.`, ...), billed at the rate of the region the call is made from, wherever the profile routes it.
  - `global`: a `global.` inference profile, billed at the global rate.
  - `long_context_input` and `long_context_output` are the rates for prompts above the model's long-context threshold; the Price List does not publish the threshold. When the unit's input is above it, say the cost per unit is higher there; the estimate uses the standard rates.
  - `estimate` is the cost at the volume passed in Step 2, in its `unit`: `usd_per_unit`, the figure shown, and, with `--units-per-month`, `usd_per_month`, which is not shown ("How to show an inference price"). A `usd_per_unit` of null with `missing_rate` means the Price List has no rate for that direction: say that direction has no published rate, never treat it as zero.
  - `other_rates` lists the route's rates that are not text tokens, such as per second of input video, each with its `inference_type`, `usd`, and `unit`. When the user's input is video, images, or audio, show each `other_rates` entry with its unit next to the cost per unit, and say that the cost per unit covers the text tokens only.
- `no_price_name`: the script found no Price List name for the model, so it has no name to look its price up by. It reads the name from its name table (`assets/bedrock-price-names.json`, which the script reads; do not load it), and for a model the table does not hold, from the names the Price List publishes that match the model id or its Bedrock model name (`price_name_source` on a priced entry says which). Say that no published price was found for the model, and link its `pricing_page`, the [Bedrock pricing page](https://aws.amazon.com/bedrock/pricing/). When the entry has `price_name_candidates`, say instead that several Price List names match the model with different rates, so no price is shown, and name them.
- `not_priced_in_region`: the Price List has no standard on-demand price for the model in this region. Say that no published on-demand price was found for it in this region, and link its `pricing_page`.
- `no_price_for_scope`: the Price List prices the model in this region, but not on the route this id is billed on. Say that no published price was found for this id, and link its `pricing_page`.

An entry that is not `priced` may also carry `price_name_errors`: the calls the script made to find the model's Price List name that failed (`pricing:GetAttributeValues` or `bedrock:GetFoundationModel`). Say that the lookup could not run and name the call, since a missing permission may be why no price was found.

## SageMaker endpoint: pay per hour

### Step 1: Name the instance types

Price the instance types the calling skill gives, every one of them. The calling skill chooses which types are candidates; with `--benchmark`, the script recommends one of them (Step 3).

### Step 2: Run the script

```bash
python pricing/scripts/get_inference_prices.py sagemaker --region <region> --instance-types <type>[,<type>...] [--hours-per-month <n>] [--benchmark <type>=<concurrency>,<throughput-per-user>,<ttft-seconds> ... [--input-tokens <n>] --output-tokens <n> [--unit <name>] [--units-per-month <n>] [--max-ttft-seconds <s>]]
```

`--hours-per-month` defaults to 730, a month of round-the-clock use. To size the endpoint for the user's volume, also pass:

- `--benchmark`, once per measured instance type: its concurrency, output tokens a second for each user, and time to the first token, from one SageMaker Hub benchmark entry of that type. Pass only types in `--instance-types`.
- `--input-tokens` and `--output-tokens`: the tokens one unit sends and receives, and `--unit`, the unit's name, as in the Bedrock Step 2.
- `--units-per-month`: the user's volume, when known.
- `--max-ttft-seconds`: the time to the first token the user can accept, when they stated one.

### Step 3: Read the output

Each entry in `instance_types` has a `status`:

- `priced`: `rate`, the published price per instance-hour (`usd` and its `unit`, `Hrs`), and `usd_per_month`, the cost of one instance for `hours_per_month` hours, with the instance's GPU count, GPU memory, vCPUs, and memory as the Price List gives them (a GPU memory value without a unit is in GB). Trainium and Inferentia instances (`ml.trn*`, `ml.inf*`) report `gpu` as `N/A` and `gpu_memory` as `NA` because their accelerators are AWS Neuron devices, not GPUs; do not describe them as having no accelerator. An endpoint bills for every hour it is in service, whether or not it receives requests.
  - With `--benchmark`: `benchmark` echoes the measured speed, and `units_per_month_per_instance` is what one instance serves a month at it: concurrency ÷ (time to the first token + output tokens ÷ throughput per user), over the month's hours.
  - With `--units-per-month` too: `at_volume` holds the `instances` the volume needs (the volume ÷ one instance's capacity, rounded up), their `usd_per_month`, and `usd_per_unit`, that cost per unit of the user's work (`unit`) at the volume, the figure shown. It is an estimate at the user's volume: a lower volume on the same instances costs more per unit. (`per_1k_tokens`, with `--input-tokens`, splits the same cost by token direction; it is not shown.)
- `not_priced_in_region`: the Price List has no hosting price for the instance type in this region. Say that no published price was found there, and link its `pricing_page`, the [SageMaker AI pricing page](https://aws.amazon.com/sagemaker/ai/pricing/).

With `--benchmark`, `recommendation` names the type to recommend and its `basis`: `lowest_cost_at_volume` (the measured type whose `at_volume` cost is lowest), `lowest_hourly_measured` (no volume given), or `lowest_hourly_unmeasured` (no priced type was measured; a benchmark for a type with no price in the region is not used). `recommendation.over_max_ttft` lists the measured types left out for a slower first token than `--max-ttft-seconds`, and `recommendation.serves_under_one_unit` those whose measured speed serves less than one unit a month. An `instance_type` of null means one of two things: every measured type was left out, and no unmeasured type is recommended in their place (say so, and, when `recommendation.fastest_measured` is present, name it and its time to the first token); or no listed type has a price in the region (every entry is `not_priced_in_region`).

### Step 4: Show the instance types

Show one row per priced instance type, the recommended one marked with its basis, with:

- the hourly price;
- the measured concurrency, throughput per user, and time to the first token, or that the type was not measured;
- what one instance serves, in the user's unit;
- with a volume, the instances it needs and the cost per unit (`at_volume.usd_per_unit`).

Say that the capacity, the instance counts, and the cost per unit are estimates from the Hub's measured load, not quotes, and what they assume: the benchmark's concurrency (an instance that takes more requests at once serves more, so the count is likely high), a steady load at the monthly average (peak hours need more), prompts about the length of the benchmark's, and median (P50) speeds. The Hub does not publish the benchmark's prompt length, so say that prompts shorter than the benchmark's make the measured time to the first token, and the count, pessimistic, and longer ones optimistic. A `--max-ttft-seconds` limit is checked against measured types only: say that it was not checked for a type that was not measured, nor for Bedrock, whose latency this reference does not measure. A type that was not measured is priced for one instance, and whether one serves the volume is not known.

## Compare per-token and per-hour for one model

When the same model is offered on both routes, a Bedrock model id and a SageMaker endpoint of the same weights, the `compare` subcommand gives the daily volume, in units of the user's work, at which they cost the same. Below it, per-token pricing costs less; a lightly used model is cheaper per token: say so. Compare only the same model on its two routes: the calling skill decides which records are the same model, and two different models differ in quality as well as price.

```bash
python pricing/scripts/get_inference_prices.py compare --region <region> --model-id <invocation-id> --instance-type <type> --input-tokens <n> --output-tokens <n> --unit <name> [--concurrency <n> --throughput-per-user <tokens/s> --ttft-seconds <s> | --requests-per-second <n>]
```

Pass the input and output tokens of one unit of the user's work and the unit's name (`--input-tokens`, `--output-tokens`, `--unit`, as in the Bedrock Step 2; the capacity below takes a unit as one request, so for a unit that takes several model calls it is high); one instance type the calling skill gives; and, when the calling skill has them, the instance's measured serving speed: `--concurrency`, `--throughput-per-user`, and `--ttft-seconds` from one SageMaker Hub benchmark entry of that instance type, or `--requests-per-second`, one instance's requests a second, from a benchmark run of the endpoint. Run it once per instance type. The comparison covers text tokens only: for video, image, or audio input, pass `--input-tokens 0`, handle `other_rates` as Step 3 of the Bedrock part says, and say that Bedrock costs more than the summary says.

`comparison` holds the two route entries (`bedrock`, `endpoint`, as above) and a `status`:

- `compared`:
  - `breakeven_units_per_day`: the units a day at which one instance, running all day, costs what Bedrock does, at the tokens in `tokens_per_unit`; `bedrock_usd_per_unit` is one unit's Bedrock cost.
  - `units_per_day_per_instance`, with the measured speed: the units one instance serves a day at the measured load (`capacity_basis`), at the benchmark's prompt sizes. It is an estimate: it understates the capacity when the endpoint takes more concurrent requests than the benchmark ran, and overstates it when requests take longer prompts than the benchmark. Say which applies.
  - `endpoint_cheaper_from_units_per_day`, with a capacity, unless `cheaper` is `per_token_at_every_volume`: an endpoint adds cost one whole instance at a time, so above one instance's capacity per-token can cost less again until this volume; from it, the endpoint costs less at every volume.
  - `cheaper`, which route costs less at which volume:
    - Without a measured speed: per-token below the break-even, the endpoint from it (`below_breakeven`, `from_breakeven`).
    - `per_token_at_every_volume`: one instance's daily cost is at least what Bedrock charges for the tokens it serves, so the endpoint never costs less.
    - Otherwise: per-token below the break-even (`below_breakeven`), the endpoint from it up to one instance's capacity (`breakeven_to_capacity`), and the endpoint at every volume from `endpoint_cheaper_from_units_per_day` (`from_endpoint_cheaper_from`).
  - `summary`: the thresholds in units a day, at the measured load. Give its thresholds with the tokens of one unit and the benchmark entry they rest on, and say which way the capacity estimate above is off.
- `not_comparable`: a route has no price (each route entry's status says which), Bedrock has no rate for a direction the request uses (`missing_rate`), the unit has no tokens (`reason`), or at the measured speed one instance serves less than one unit a day (`reason`). Say that the two routes could not be compared, and why.
