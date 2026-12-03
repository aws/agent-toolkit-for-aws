# Bedrock Latency Rank

Bedrock models ranked by time to the first token (TTFT), fastest first. A Bedrock model that is not in this list has no latency rank. `scripts/rank_by_proximity.py` reads this file for the per-token latency pick of a `latency` priority (Step 3B of `../overview.md`). It is the fastest-ranked model within 3 points of the highest per-token score.

The table holds a rank only. Never state a time to the first token, a latency figure, or a speed comparison for a Bedrock model from this file: the rank says which listed model answers sooner, not by how much. A Bedrock model that is not listed has no rank, so the latency pick never takes it. It can still reach the shortlist by score. Not being listed is not a measurement: never tell the user an unlisted model is slow.

The ranking is a snapshot. It can change as models launch and as Bedrock serving changes. Present a rank as the ordering of that snapshot, not a lasting property of a model. Confirm it on the user's own traffic before latency decides the choice. Bedrock publishes each model's `TimeToFirstToken` for streaming calls (`ConverseStream`, `InvokeModelWithResponseStream`) as a CloudWatch metric in the `AWS/Bedrock` namespace by `ModelId` ([Amazon Bedrock runtime metrics](https://docs.aws.amazon.com/bedrock/latest/userguide/monitoring-runtime-metrics.html)). A figure from that metric is the user's own measurement, and a reply can state it as such.

| Rank | Model | Bedrock model ID |
| --- | --- | --- |
| 1 | GPT-6 Luna | `openai.gpt-6-luna` |
| 2 | DeepSeek-R1 | `deepseek.r1-v1:0` |
| 3 | GPT-6.1 Terra | `openai.gpt-6.1-terra` |
| 4 | Kimi K2.5 | `moonshotai.kimi-k2.5` |
| 5 | GLM 5.3 | `zai.glm-5.3` |
| 6 | Claude Haiku 5.5 | `anthropic.claude-haiku-5-5` |
