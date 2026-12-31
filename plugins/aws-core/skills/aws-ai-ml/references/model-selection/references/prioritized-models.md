# Prioritized Models

The models the Step 3B shortlist adds beside its regular picks, so that they reach the list even when no benchmark of the use case scores them. `scripts/rank_by_proximity.py` reads this file and places the rows; the agent never adds, drops, or reorders them. The lists are hand-maintained and can be older than a new model launch: a row puts a model on the shortlist only when the live catalog returns that model in the user's region.

- **Bedrock:** the script takes up to two of the prioritized Bedrock models in the user's filtered pool, each from another provider. Group 1 comes first: a group 2 model takes a row only when group 1 fills no more than one provider in the pool, so the other providers' models show when the user's filters remove group 1. Within a group the order is the Humanity's Last Exam (no tools) score in `benchmarks/hle.md`, then the GPQA Diamond score in `benchmarks/gpqa-diamond.md`, then relevance to the user's words. The two reasoning tables hold rows for these models only, so they never order a regular pick and no use case names them. The rows follow the first regular pick of the per-token table, or lead it when it has none.
- **SageMaker:** pinned, two models SageMaker can fine-tune, so every shortlist offers them as starting points, the fine-tuning path's included. Every model here that is in the user's filtered pool is shown, in the `Order` below, where the shortlist's fine-tunable pick would stand: after the first picks the user's priority puts first (the strongest model at 10B or fewer, for a cost or latency priority), and ahead of the other rows. None of them needs a score. They are the two fine-tunable models every shortlist keeps, so the shortlist takes no other pick only for being fine-tunable, and a user who ruled fine-tuning out (`--no-fine-tune`) still gets them, since they are also the two models the evaluation is known to work with; the flag only drops the fine-tunable pick. A pin names one exact model: version removal never drops it, and a newer version of the same family and size is held back, because it is not known to work yet. Changing a pin is an edit to this table.

The regular picks keep their places. When all prioritized rows together would take the shortlist past eight models (or past `--cut-size`, when that is larger), the regular picks give up their last places. The user's filters still apply: a prioritized model the pool does not hold (another region, a constraint, or, for the Bedrock rows, the fine-tuning path) is not shown.

With a `cost` priority, the places of the bullets above do not apply in the tables. A prioritized row stands in each table where its price puts it (`overview.md` Step 3B). The cut file keeps the places of the bullets.

## Bedrock

| Model | Bedrock model ID | Provider | Group |
| --- | --- | --- | --- |
| Claude Opus 5.5 | `anthropic.claude-opus-5-5` | Anthropic | 1 |
| Claude Sonnet 5.5 | `anthropic.claude-sonnet-5-5` | Anthropic | 1 |
| Claude Haiku 5.5 | `anthropic.claude-haiku-5-5` | Anthropic | 1 |
| Claude Fable 5.2 | `anthropic.claude-fable-5-2` | Anthropic | 1 |
| GPT-6 Astra | `openai.gpt-6-astra` | OpenAI | 1 |
| GPT-6.1 Sol | `openai.gpt-6.1-sol` | OpenAI | 1 |
| GPT-6.1 Terra | `openai.gpt-6.1-terra` | OpenAI | 1 |
| Grok 4.7 | `xai.grok-4.7` | xAI | 1 |
| Kimi K3.1 | `moonshotai.kimi-k3.1` | Moonshot AI | 1 |
| Kimi K3 | `moonshotai.kimi-k3` | Moonshot AI | 2 |
| GLM 5.3 | `zai.glm-5.3` | Z.ai | 1 |
| Mistral Large 3 | `mistral.mistral-large-3-675b-instruct` | Mistral AI | 1 |
| Nova 2 Lite | `amazon.nova-2-lite-v1:0` | Amazon | 2 |
| Nova Pro | `amazon.nova-pro-v1:0` | Amazon | 2 |
| DeepSeek V3.2 | `deepseek.v3.2` | DeepSeek | 2 |
| Qwen3 235B A22B 2507 | `qwen.qwen3-235b-a22b-2507-v1:0` | Qwen | 2 |
| Qwen3 Coder 480B A35B Instruct | `qwen.qwen3-coder-480b-a35b-v1:0` | Qwen | 2 |
| Qwen3 Next 80B A3B | `qwen.qwen3-next-80b-a3b` | Qwen | 2 |
| Gemma 3 27B | `google.gemma-3-27b-it` | Google | 2 |
| Llama 4 Maverick 17B Instruct | `meta.llama4-maverick-17b-instruct-v1:0` | Meta | 2 |
| NVIDIA Nemotron 3 Super 120B A12B | `nvidia.nemotron-super-3-120b` | NVIDIA | 2 |
| MiniMax M2.5 | `minimax.minimax-m2.5` | MiniMax | 2 |
| gpt-oss-120b | `openai.gpt-oss-120b-1:0` | OpenAI | 2 |

## SageMaker

| Order | Model | JumpStart Hub Model ID | Provider |
| --- | --- | --- | --- |
| 1 | Gemma-4-31B-it | `huggingface-vlm-gemma-4-31b-it` | Google |
| 2 | Qwen3.8 27B | `huggingface-vlm-qwen3-8-27b` | Qwen |
