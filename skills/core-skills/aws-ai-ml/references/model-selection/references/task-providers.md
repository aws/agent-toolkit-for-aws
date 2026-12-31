# Task Providers

The providers this skill lists for each generation and speech use case of `use-case-benchmarks.md`:
makers that build their own open models for the task. No bundled benchmark measures these models, so
`scripts/rank_by_proximity.py` uses the list in place of one, as `use-case-benchmarks.md` § *A list
no benchmark orders* describes. The list names providers, never models, and does not rank them. The
agent never adds, drops, or reorders a provider.

A model is for a use case when one of its hub task tags is one of the row's hub tasks. The spelling
in backticks is the provider's name in the catalog.

| Key | Hub tasks | Providers |
| --- | --- | --- |
| `image_generation` | text-to-image, text to image, image-text-to-image | Black Forest Labs (`black-forest-labs`), Stability AI (`stabilityai`), Qwen (`qwen`), Tencent (`tencent`) |
| `video_generation` | text-to-video | Wan (`wan-ai`), Tencent (`tencent`), Lightricks (`lightricks`) |
| `speech_synthesis` | text-to-speech, text to speech | Qwen (`qwen`), OpenBMB (`openbmb`), Mistral AI (`mistralai`) |
| `speech_recognition` | automatic speech recognition | NVIDIA (`nvidia`), OpenAI (`openai`), Qwen (`qwen`), IBM Granite (`ibm-granite`), Mistral AI (`mistralai`) |
