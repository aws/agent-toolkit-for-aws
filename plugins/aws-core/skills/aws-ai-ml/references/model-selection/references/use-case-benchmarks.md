# Use Cases and Their Benchmarks

Maps the user's use case to the bundled benchmarks that measure it. Step 3B passes the key to
`scripts/rank_by_proximity.py --use-case <key>`, and Step 3A passes it to
`scripts/order_fine_tuning_models.py --use-case <key>`.

## Pick the key

1. Read the use case in `use_case_spec.md`.
2. The model itself takes in or produces something other than text: use the generation or speech
   row that fits its task, else `non_text`, whatever its domain. A model whose input and output are
   both text is a text use case, even when the text is about such data.
3. One row fits: use its key.
4. Two rows fit: the use case is an open value. Confirm it where the step confirms open values
   (the Step 3B mapping checkpoint, the Step 3A question before the ordering run), with the two rows as options.
5. No row clearly fits: use `none`.

Examples:

- "On-call assistant that finds the root cause of incidents from our logs and metrics" → `it_operations`
- "Agent that fixes bugs and adds features in our Python monorepo" → `coding`
- "Assistant that audits insurance claim payments against our ledgers" → `finance` or `healthcare`: confirm
- "Tool that translates our support articles" → `none`
- "Model that predicts protein structures from sequences", "describe our product photos" → `non_text`
- "Model that finds tumors in our CT scans" → `non_text`: the model reads the scans, and `healthcare` is for models that read and write clinical text
- "Generate lifestyle photos of our furniture from a description" → `image_generation`
- "Make short product videos from a prompt" → `video_generation`
- "Read our help articles aloud in a natural voice" → `speech_synthesis`
- "Transcribe our support calls" → `speech_recognition`
- "Assistant that explains our protein-folding predictions to the lab" → `knowledge_reasoning`: it reads and writes text

## How a benchmark orders the list

A benchmark orders a list only for a use case whose row names it, never because a model happens to
have a score on it. When a row names more than one, a later one orders the list only when the ones
before it do not cover it, and their scores are never combined. MMLU-Pro closes each task row but the rows that name no benchmark: it
measures general knowledge and reasoning, not the task, but it still separates strong models from
weak ones better than relevance to the user's words. No benchmark measures the `none` use case, so its row
names the general-knowledge benchmark, which stands in for one and orders the list by the same rule. When no benchmark covers the list, none orders it.
A text benchmark says nothing about a model that takes in or produces something other than text,
and no bundled benchmark measures one. So the `non_text` row and the generation and speech rows name
no benchmark, and no benchmark orders their lists.

| Use case | Key | Benchmarks |
| --- | --- | --- |
| Coding: writing, fixing and extending software, coding agents | `coding` | `swe_bench_pro_v2`, `swe_clar`, `mmlu_pro` |
| IT operations and observability: incident investigation, monitoring queries, dashboards, SRE and DevOps work | `it_operations` | `o11y_bench`, `mmlu_pro` |
| Finance: valuation, credit, treasury, audit, work from financial documents | `finance` | `dayjob_finance`, `mmlu_pro` |
| Healthcare: clinical decision support, pharmacy, insurance claims, compliance | `healthcare` | `dayjob_healthcare`, `mmlu_pro` |
| Knowledge and reasoning: questions and answers, tutoring, analysis, a general assistant | `knowledge_reasoning` | `mmlu_pro` |
| Image generation: the model creates an image from a prompt, or edits one as a prompt describes | `image_generation` | — |
| Video generation: the model creates video from a prompt or an image | `video_generation` | — |
| Speech synthesis: the model turns text into speech | `speech_synthesis` | — |
| Speech recognition: the model transcribes speech into text | `speech_recognition` | — |
| Not text: the model itself takes in or produces images, audio, video, tables, time series, embeddings, point clouds, or molecular structures, for a task the rows above do not name | `non_text` | — |
| Default: anything else, such as summarization, translation, classification, extraction, SQL, retrieval-augmented QA, creative writing | `none` | `mmlu_pro` |

## A list no benchmark orders

In the Step 3B shortlist, a row that names no benchmark gets the recency order, because a card that
mentions the user's words can be an old model's. Within each source the models go newest first by
the catalog's date, then by name; a model the catalog gives no date goes by name. The list takes
one model per provider in turn, a family's representative before its smallest, so it shows several
providers rather than several sizes of one, and SageMaker and Bedrock are interleaved.

A generation or speech row also orders by task and provider, from its row in `task-providers.md`:
first the models for the task from the providers listed for it, then the task's models from other
providers, then the rest of the filtered pool, each part in the recency order. The task comes first
because a model for another task can share the modality: an image segmentation model also outputs
images.
