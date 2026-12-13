# Model Name to Model ID

Each row of the benchmark tables in this directory names one model. This table maps that name to the SageMaker JumpStart hub id and the Amazon Bedrock model id of the same weights, `—` where the model is not offered there. A score attaches to a catalog record through an exact id alone, never through a similar name. A row that no benchmark table scores names a model offered on both, so the catalog shows its two ids as one model.

`scripts/rank_by_proximity.py`, `scripts/build_shortlist_table.py`, and the `--compact` index of `scripts/get_catalog.py` read this table; a hub id and a Bedrock id of one row are one model. The Bedrock column holds the model's base id (`meta.llama3-3-70b-instruct-v1:0`), not the id you call it with, which can carry a `us.` or `global.` prefix. A row says which model the ids name, not that the model is available: only a model the live catalog returns in the user's region is a candidate.

| Model name | JumpStart Hub Model ID | Bedrock model ID |
| --- | --- | --- |
| Claude Fable 5 | — | `anthropic.claude-fable-5` |
| Claude Fable 5.1 | — | `anthropic.claude-fable-5-1` |
| Claude Fable 5.2 | — | `anthropic.claude-fable-5-2` |
| Claude Haiku 4.5 | — | `anthropic.claude-haiku-4-5-20251001-v1:0` |
| Claude Haiku 5.5 | — | `anthropic.claude-haiku-5-5` |
| Claude Opus 4.5 | — | `anthropic.claude-opus-4-5-20251101-v1:0` |
| Claude Opus 4.6 | — | `anthropic.claude-opus-4-6-v1` |
| Claude Opus 5 | — | `anthropic.claude-opus-5` |
| Claude Opus 5.5 | — | `anthropic.claude-opus-5-5` |
| Claude Sonnet 4.5 | — | `anthropic.claude-sonnet-4-5-20250929-v1:0` |
| Claude Sonnet 4.6 | — | `anthropic.claude-sonnet-4-6` |
| Claude Sonnet 5 | — | `anthropic.claude-sonnet-5` |
| Claude Sonnet 5.5 | — | `anthropic.claude-sonnet-5-5` |
| DeepSeek-R1 | `deepseek-llm-r1` | `deepseek.r1-v1:0` |
| DeepSeek-R1-0528 | `deepseek-llm-r1-0528` | — |
| DeepSeek-V3.1 | `deepseek-llm-deepseek-v3-1` | `deepseek.v3-v1:0` |
| DeepSeek-V3.2 | `deepseek-llm-deepseek-v3-2` | `deepseek.v3.2` |
| DeepSeek-V4-Flash | `deepseek-llm-deepseek-v4-flash` | — |
| DeepSeek-V4-Pro | `deepseek-llm-deepseek-v4-pro` | — |
| DeepSeek-V4.1-Flash | `deepseek-reasoning-deepseek-v4-1-flash` | — |
| DiffusionGemma-26B-A4B-it | `huggingface-llm-diffusiongemma-26b-a4b-it` | — |
| Falcon-H1-34B-Instruct | `huggingface-llm-falcon-h1-34b-instruct` | — |
| Falcon3-10B-Instruct | `huggingface-llm-falcon-3-10B-Instruct` | — |
| Gemma-2-27B-it | `huggingface-llm-gemma-2-27b-instruct` | — |
| Gemma-2-2B-it | `huggingface-llm-gemma-2-2b-instruct` | — |
| Gemma-2-9B | `huggingface-llm-gemma-2-9b` | — |
| Gemma-2-9B-it | `huggingface-llm-gemma-2-9b-instruct` | — |
| Gemma-2B | `huggingface-llm-gemma-2b` | — |
| Gemma-3-12B-it | — | `google.gemma-3-12b-it` |
| Gemma-3-1B-it | `huggingface-llm-gemma-3-1b-instruct` | — |
| Gemma-3-27B-it | `huggingface-vlm-gemma-3-27b-instruct` | `google.gemma-3-27b-it` |
| Gemma-3-4B-it | `huggingface-vlm-gemma-3-4b-instruct` | `google.gemma-3-4b-it` |
| Gemma-4-12B-it | `huggingface-vlm-gemma-4-12b-it` | — |
| Gemma-4-26b-a4b-it | `huggingface-vlm-gemma-4-26b-a4b-it` | — |
| Gemma-4-31B-it | `huggingface-vlm-gemma-4-31b-it` | — |
| Gemma-4-31B-it-FP8-block | `huggingface-vlm-gemma-4-31b-it-fp8-block` | — |
| Gemma-4-31B-it-NVFP4 | `huggingface-llm-gemma-4-31b-it-nvfp4` | — |
| Gemma-4-e2b-it | `huggingface-vlm-gemma-4-e2b-instruct` | — |
| Gemma-4-e4b-it | `huggingface-vlm-gemma-4-e4b-it` | — |
| Gemma-7B | `huggingface-llm-gemma-7b` | — |
| GLM-4.7 | — | `zai.glm-4.7` |
| GLM-5 | — | `zai.glm-5` |
| GLM-5.3 | `huggingface-llm-glm-5-3` | `zai.glm-5.3` |
| GPT-5.4 | — | `openai.gpt-5.4` |
| GPT-5.6 Luna | — | `openai.gpt-5.6-luna` |
| GPT-5.6 Sol | — | `openai.gpt-5.6-sol` |
| GPT-5.6 Terra | — | `openai.gpt-5.6-terra` |
| GPT-6 Astra | — | `openai.gpt-6-astra` |
| GPT-6 Luna | — | `openai.gpt-6-luna` |
| GPT-6 Sol | — | `openai.gpt-6-sol` |
| GPT-6.1 Sol | — | `openai.gpt-6.1-sol` |
| GPT-OSS 120B | `openai-reasoning-gpt-oss-120b` | `openai.gpt-oss-120b-1:0` |
| GPT-OSS 20B | `openai-reasoning-gpt-oss-20b` | `openai.gpt-oss-20b-1:0` |
| Granite-4.0-h-small | `ibm-granite-4-0-h-small` | — |
| Grok 4.6 | — | `xai.grok-4.6` |
| Grok 4.7 | — | `xai.grok-4.7` |
| Kimi K3.1 | — | `moonshotai.kimi-k3.1` |
| Kimi-K2-Thinking | — | `moonshot.kimi-k2-thinking` |
| Kimi-K2.5 | `huggingface-llm-kimi-k2-5` | `moonshotai.kimi-k2.5` |
| Kimi-K3 | `huggingface-vlm-kimi-k3` | `moonshotai.kimi-k3` |
| Llama-2-13B | `meta-textgeneration-llama-2-13b` | — |
| Llama-2-70B | `meta-textgeneration-llama-2-70b` | — |
| Llama-2-7B | `meta-textgeneration-llama-2-7b` | — |
| Llama-3-70B-Instruct | `meta-textgeneration-llama-3-70b-instruct` | `meta.llama3-70b-instruct-v1:0` |
| Llama-3-8B-Instruct | `meta-textgeneration-llama-3-8b-instruct` | `meta.llama3-8b-instruct-v1:0` |
| Llama-3.1-70B | `meta-textgeneration-llama-3-1-70b` | — |
| Llama-3.1-70B-Instruct | `meta-textgeneration-llama-3-1-70b-instruct` | `meta.llama3-1-70b-instruct-v1:0` |
| Llama-3.1-8B | `meta-textgeneration-llama-3-1-8b` | — |
| Llama-3.1-8B-Instruct | `meta-textgeneration-llama-3-1-8b-instruct` | `meta.llama3-1-8b-instruct-v1:0` |
| Llama-3.2-1B | `meta-textgeneration-llama-3-2-1b` | — |
| Llama-3.2-3B | `meta-textgeneration-llama-3-2-3b` | — |
| Llama-3.3-70B-Instruct | `meta-textgeneration-llama-3-3-70b-instruct` | `meta.llama3-3-70b-instruct-v1:0` |
| Llama-3.3-Nemotron-Super-49B-v1.5 | `nvidia-nemotron-super-49b-nim-1-5` | — |
| Llama-4-Maverick-17B-128E-Instruct | `meta-vlm-llama-4-maverick-17b-128e-instruct` | `meta.llama4-maverick-17b-instruct-v1:0` |
| Llama-4-Scout-17B-16E-Instruct | `meta-vlm-llama-4-scout-17b-16e-instruct` | `meta.llama4-scout-17b-instruct-v1:0` |
| Meta-Llama-3-70B | `meta-textgeneration-llama-3-70b` | — |
| Meta-Llama-3-8B | `meta-textgeneration-llama-3-8b` | — |
| MiniCPM5-1B | `huggingface-llm-minicpm5-1b` | — |
| MiniCPM5-2B | `huggingface-reasoning-minicpm5-2b` | — |
| MiniMax-M2 | `huggingface-llm-minimax-m2` | `minimax.minimax-m2` |
| MiniMax-M2.1 | `huggingface-llm-minimax-m2-1` | `minimax.minimax-m2.1` |
| MiniMax-M2.5 | `huggingface-llm-minimax-m2-5` | `minimax.minimax-m2.5` |
| Ministral 3 14B | `huggingface-vlm-ministral-3-14b-instruct-2512-bf16` | `mistral.ministral-3-14b-instruct` |
| Ministral 3 3B | `huggingface-vlm-ministral-3-3b-instruct-2512-bf16` | `mistral.ministral-3-3b-instruct` |
| Ministral 3 8B | `huggingface-vlm-ministral-3-8b-instruct-2512-bf16` | `mistral.ministral-3-8b-instruct` |
| Mistral Large 3 | — | `mistral.mistral-large-3-675b-instruct` |
| Mistral-7B-Instruct-v0.2 | `huggingface-llm-mistral-7b-instruct` | `mistral.mistral-7b-instruct-v0:2` |
| Mistral-7B-v0.1 | `huggingface-llm-mistral-7b` | — |
| Mistral-Large-Instruct-2407 | — | `mistral.mistral-large-2407-v1:0` |
| Mistral-Nemo-Base-2407 | `huggingface-llm-mistral-nemo-base-2407` | — |
| Mistral-Nemo-Instruct-2407 | `huggingface-llm-mistral-nemo-instruct-2407` | — |
| Mistral-Small-24B-Instruct-2501 | `huggingface-llm-mistral-small-24B-Instruct-2501` | — |
| Mistral-Small-3.2-24B-Instruct-2506 | `huggingface-vlm-mistral-small-3-2-24b-instruct-2506` | — |
| Mixtral-8x22B-Instruct-v0.1 | `huggingface-llm-mistralai-mixtral-8x22B-instruct-v0-1` | — |
| Mixtral-8x7B-Instruct-v0.1 | `huggingface-llm-mixtral-8x7b-instruct` | `mistral.mixtral-8x7b-instruct-v0:1` |
| Mixtral-8x7B-v0.1 | `huggingface-llm-mixtral-8x7b` | — |
| Muse-Glimmer-30B | `huggingface-vlm-muse-glimmer-30b` | — |
| Muse-Spark-Open-816B-A42B | `meta-vlm-muse-spark-open-816b-a42b` | — |
| Nemotron-3-Nano-30B-A3B | `huggingface-reasoning-nvidia-nemotron-3-nano-30b-a3b-bf16` | `nvidia.nemotron-nano-3-30b` |
| Nemotron-3-Nano-Omni-30B-A3B-Reasoning | `huggingface-vlm-nemotron-3-nano-omni-30b-a3b-reasoning-bf16` | — |
| Nemotron-3-Super-120B-A12B | `huggingface-llm-nvidia-nemotron-3-super-120b-a12b-bf16` | `nvidia.nemotron-super-3-120b` |
| Nemotron-3-Super-120B-A12B-FP8 | `huggingface-reasoning-nvidia-nemotron-3-super-120b-a12b-fp8` | — |
| Nemotron-3-Ultra | `huggingface-reasoning-nvidia-nemotron-3-ultra-550b-a55b-nvfp4` | — |
| Nemotron-3.5-Lightning-30B-A3B | `huggingface-reasoning-nemotron-3-5-lightning-30b-a3b-bf16` | — |
| Nemotron-3.5-Lightning-30B-A3B-NVFP4 | `huggingface-reasoning-nemotron-3-5-lightning-30b-a3b-nvfp4` | — |
| Nova 2.0 Lite | `nova-textgeneration-lite-v2` | `amazon.nova-2-lite-v1:0` |
| Nova Lite | `nova-textgeneration-lite` | `amazon.nova-lite-v1:0` |
| Nova Micro | `nova-textgeneration-micro` | `amazon.nova-micro-v1:0` |
| Nova Pro | `nova-textgeneration-pro` | `amazon.nova-pro-v1:0` |
| Phi-3-mini-4k-instruct | `huggingface-llm-phi-3-mini-4k-instruct` | — |
| Phi-3.5-mini-instruct | `huggingface-llm-phi-3-5-mini-instruct` | — |
| Phi-4-mini-instruct | `huggingface-llm-phi-4-mini-instruct` | — |
| Qwen2-0.5B | `huggingface-llm-qwen2-0-5b` | — |
| Qwen2-0.5B-Instruct | `huggingface-llm-qwen2-0-5b-instruct` | — |
| Qwen2-1.5B | `huggingface-llm-qwen2-1-5b` | — |
| Qwen2-1.5B-Instruct | `huggingface-llm-qwen2-1-5b-instruct` | — |
| Qwen2-7B | `huggingface-llm-qwen2-7b` | — |
| Qwen2-7B-Instruct | `huggingface-llm-qwen2-7b-instruct` | — |
| Qwen2.5-14B-Instruct | `huggingface-llm-qwen2-5-14b-instruct` | — |
| Qwen2.5-32B-Instruct | `huggingface-llm-qwen2-5-32b-instruct` | — |
| Qwen2.5-72B-Instruct | `huggingface-llm-qwen2-5-72b-instruct` | — |
| Qwen2.5-7B-Instruct | `huggingface-llm-qwen2-5-7b-instruct` | — |
| Qwen3 32B | `huggingface-reasoning-qwen3-32b` | `qwen.qwen3-32b-v1:0` |
| Qwen3-235B-A22B-Instruct-2507 | — | `qwen.qwen3-235b-a22b-2507-v1:0` |
| Qwen3-30B-A3B | `huggingface-reasoning-qwen3-30b-a3b` | — |
| Qwen3-30B-A3B-Instruct-2507 | `huggingface-reasoning-qwen3-30b-a3b-instruct-2507` | — |
| Qwen3-30B-A3B-Thinking-2507 | `huggingface-reasoning-qwen3-30b-a3b-thinking-2507` | — |
| Qwen3-4B | `huggingface-reasoning-qwen3-4b` | — |
| Qwen3-4B-Instruct-2507 | `huggingface-reasoning-qwen3-4b-instruct-2507` | — |
| Qwen3-Coder-Next | `huggingface-reasoning-qwen3-coder-next` | `qwen.qwen3-coder-next` |
| Qwen3-Next-80B-A3B-Instruct | `huggingface-reasoning-qwen3-next-80b-a3b-instruct` | `qwen.qwen3-next-80b-a3b` |
| Qwen3-VL-8B-Instruct | `huggingface-vlm-qwen3-vl-8b-instruct` | — |
| Qwen3.5-0.8B | `huggingface-vlm-qwen3-5-0-8b` | — |
| Qwen3.5-122B-A10B | `huggingface-llm-qwen3-5-122b-a10b` | — |
| Qwen3.5-27B | `huggingface-vlm-qwen3-5-27b` | — |
| Qwen3.5-2B | `huggingface-vlm-qwen3-5-2b` | — |
| Qwen3.5-4B | `huggingface-vlm-qwen3-5-4b` | — |
| Qwen3.5-9B | `huggingface-vlm-qwen3-5-9b` | — |
| Qwen3.6-27B | `huggingface-vlm-qwen3-6-27b` | — |
| Qwen3.6-35B-A3B | `huggingface-vlm-qwen3-6-35b-a3b` | — |
| Qwen3.6-35B-A3B-NVFP4 | `huggingface-llm-qwen3-6-35b-a3b-nvfp4` | — |
| Qwen3.8-27B | `huggingface-vlm-qwen3-8-27b` | — |
| QwQ-32B | `huggingface-llm-qwq-32b` | — |
| Trinity-Large-Preview | `huggingface-llm-trinity-large-preview` | — |
| Zephyr-7B-Beta | `huggingface-llm-huggingfaceh4-zephyr-7b-beta` | — |
