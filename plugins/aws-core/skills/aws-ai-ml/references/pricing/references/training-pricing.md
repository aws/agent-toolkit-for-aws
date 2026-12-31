# Training Pricing

The cost of SageMaker serverless model customization for one JumpStart model: fine-tuning, evaluation, multi-turn RFT, and data generation. `pricing/scripts/get_training_prices.py` reads the rates from the AWS Price List Query API.

## Step 1: Gather the inputs

- **Model:** the SageMaker Hub model id that `model-selection` resolved. The Price List keys its training prices by the same id.
- **Technique and PEFT type:** from `finetuning-technique`, when chosen. Without them the script lists every technique and PEFT type the model is priced for.
- **Volume, for an estimate:**
  - SFT and DPO bill per training token: the dataset's tokens times the epochs. Use the token count and epochs the calling skill passes; without them, show the published rate without an estimate.
  - RLVR and RLAIF bill per hour of the job, including part of an hour (pass fractional hours, such as `2.5`). Use the hours the calling skill passes; without them, show the hourly price and say the cost depends on how long the job runs.
    - The Bedrock judge model an RLAIF job calls, or the reward Lambda function an RLVR job calls, may bill separately from the training hours: say so, and price a Bedrock judge with `references/inference-pricing.md`.
  - Evaluation and data generation bill per input and output token: use the token counts the calling skill passes.

## Step 2: Run the script

```bash
python pricing/scripts/get_training_prices.py --region <region> --model-id <hub-model-id> [--technique <SFT|DPO|RLVR|RLAIF>] [--peft <LORA|FULLRANK>] [--dataset-tokens <n> --epochs <n>] [--training-hours <n>]
```

For evaluation add `--eval-input-tokens <n> --eval-output-tokens <n>`; for data generation add `--generation-input-tokens <n> --generation-output-tokens <n>`, and `--contextual` when generation is grounded in context documents.

## Step 3: Read the output

- `status`:
  - `priced`: the Price List has a fine-tuning price for the model in this region. The status ignores `--technique` and `--peft`: when they select no priced recipe, `fine_tuning` is empty, so say that no published price was found for that technique and PEFT type, and run the script without them to show what is priced.
  - `not_priced_in_region`: no fine-tuning price for the model here. Say that no published price was found. `data_generation` is priced per region, not per model, so it can still hold rates.
- `fine_tuning`: one entry per technique and PEFT type, with `billing` (`per_token` or `per_hour`, read from the published unit) and its `rate` as published (`usd` and `unit`), and an `estimate` when Step 2 passed the volume.
- `evaluation`: the published `input` and `output` token rates for evaluating the model, or null when none is published. With the token counts from Step 2, `estimate` holds the tokens and their cost `usd`, to 8 decimal places so that a small job does not show as zero; `usd` of null with `missing_rate` means the Price List has no rate for that direction, so say the estimate could not be computed. An LLM-as-a-judge evaluation also calls a Bedrock judge model, billed separately per token; price the judge with `references/inference-pricing.md`. A Custom Scorer evaluation may also bill a judge model, depending on the scorer: `../model-evaluation/references/custom-scorer-evaluation.md` § Step 4, *Judge-model cost*, says which, and a scorer that calls no model has no judge cost to price.
- `multi_turn_rft`: the published token `rate` for each stage, PEFT type, and token type (Prefill, Sample, Train) of multi-turn reinforcement fine-tuning, in the stages the Price List publishes (`Evaluation`, `Finetuning`, `Session`); the `Evaluation` stage has no PEFT type and no Train rate. Empty when the model has none. These rates apply only to multi-turn reinforcement fine-tuning: never quote them for an RLVR or RLAIF job, which bills per hour in `fine_tuning`, and show them only when the user asks about multi-turn RFT.
- `data_generation`: the contextual and non-contextual published `input` and `output` token rates, or null when the region has none. With the token counts from Step 2, the entry `--contextual` selects carries an `estimate` of the same shape as `evaluation`'s.
