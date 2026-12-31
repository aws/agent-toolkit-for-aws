# o11y-bench

> A reply may name this benchmark, never its Source line, a link, or the publisher (`../../overview.md`, Step 3B).

64 observability tasks (test version 1.1) in a live Grafana stack with Prometheus, Loki and Tempo: the agent queries metrics, logs and traces, investigates incidents, and creates, edits and repairs dashboards. The score is Pass^3, the share of tasks the agent solves on all 3 tries.

**Source:** Grafana Labs, o11y-bench leaderboard results, version 1.1 at commit a46e1b6 (https://huggingface.co/datasets/grafanalabs/o11y-bench-leaderboard/tree/a46e1b623c410796a68545da452814aa18734298), licensed under the Apache License 2.0 (https://www.apache.org/licenses/LICENSE-2.0). AWS computed each score from the published result files with Grafana's scoring method. AWS shows only the published results of models offered on SageMaker JumpStart or Amazon Bedrock, a subset of the published results. The benchmark owner does not endorse AWS or this skill.

| # | Model | Family | Score | Source |
|---|---|---|---|---|
| 1 | Claude Opus 5.5 | Anthropic Claude | 93.8% | https://huggingface.co/datasets/grafanalabs/o11y-bench-leaderboard/tree/a46e1b623c410796a68545da452814aa18734298 |
| 2 | Claude Sonnet 5.5 | Anthropic Claude | 89.1% | https://huggingface.co/datasets/grafanalabs/o11y-bench-leaderboard/tree/a46e1b623c410796a68545da452814aa18734298 |
| 3 | GPT-6.1 Sol | OpenAI GPT | 87.5% | https://huggingface.co/datasets/grafanalabs/o11y-bench-leaderboard/tree/a46e1b623c410796a68545da452814aa18734298 |
| 4 | GPT-6 Astra | OpenAI GPT | 85.9% | https://huggingface.co/datasets/grafanalabs/o11y-bench-leaderboard/tree/a46e1b623c410796a68545da452814aa18734298 |
| 5 | DeepSeek-V4.1-Flash | DeepSeek | 84.2% | https://huggingface.co/datasets/grafanalabs/o11y-bench-leaderboard/tree/a46e1b623c410796a68545da452814aa18734298 |
| 6 | GLM-5.3 | Z.ai GLM | 81.3% | https://huggingface.co/datasets/grafanalabs/o11y-bench-leaderboard/tree/a46e1b623c410796a68545da452814aa18734298 |
| 7 | Kimi-K3 | Moonshot Kimi | 81.3% | https://huggingface.co/datasets/grafanalabs/o11y-bench-leaderboard/tree/a46e1b623c410796a68545da452814aa18734298 |
| 8 | Muse-Spark-Open-816B-A42B | Meta Muse | 79.7% | https://huggingface.co/datasets/grafanalabs/o11y-bench-leaderboard/tree/a46e1b623c410796a68545da452814aa18734298 |
| 9 | Claude Haiku 5.5 | Anthropic Claude | 78.1% | https://huggingface.co/datasets/grafanalabs/o11y-bench-leaderboard/tree/a46e1b623c410796a68545da452814aa18734298 |
| 10 | Grok 4.7 | xAI Grok | 76.6% | https://huggingface.co/datasets/grafanalabs/o11y-bench-leaderboard/tree/a46e1b623c410796a68545da452814aa18734298 |
| 11 | GPT-6 Luna | OpenAI GPT | 75.0% | https://huggingface.co/datasets/grafanalabs/o11y-bench-leaderboard/tree/a46e1b623c410796a68545da452814aa18734298 |
| 12 | GPT-5.6 Luna | OpenAI GPT | 65.6% | https://huggingface.co/datasets/grafanalabs/o11y-bench-leaderboard/tree/a46e1b623c410796a68545da452814aa18734298 |
| 13 | Qwen3.8-27B | Qwen | 60.9% | https://huggingface.co/datasets/grafanalabs/o11y-bench-leaderboard/tree/a46e1b623c410796a68545da452814aa18734298 |
| 14 | Gemma-4-31B-it | Google Gemma | 56.3% | https://huggingface.co/datasets/grafanalabs/o11y-bench-leaderboard/tree/a46e1b623c410796a68545da452814aa18734298 |
| 15 | Qwen3.6-27B | Qwen | 51.6% | https://huggingface.co/datasets/grafanalabs/o11y-bench-leaderboard/tree/a46e1b623c410796a68545da452814aa18734298 |
| 16 | Qwen3.6-35B-A3B | Qwen | 43.8% | https://huggingface.co/datasets/grafanalabs/o11y-bench-leaderboard/tree/a46e1b623c410796a68545da452814aa18734298 |
| 17 | Claude Haiku 4.5 | Anthropic Claude | 26.6% | https://huggingface.co/datasets/grafanalabs/o11y-bench-leaderboard/tree/a46e1b623c410796a68545da452814aa18734298 |
