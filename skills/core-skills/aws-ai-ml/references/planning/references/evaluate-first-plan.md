# Evaluate-First Plan

Keep `PLAN.md` current: you MUST re-read it at the start of EVERY step, then record each step's status (⬜ not started, 🔄 in progress, ✅ completed) and, under the step, the `id` of every `run-log.jsonl` entry it produced. Mark a step ✅ the moment it is done, before you read anything for the next step.

**Recommended for:** Users who want to check if finetuning is necessary to solving their problem, users who want to check which base model is best for their use case, users who don't want to commit to finetuning yet, and users who are open to suggestions

**No evaluation dataset.** When the user has none for steps 3-6, offer to build one first through the eval dataset construction gate, as *No evaluation dataset* in `../overview.md` says.

1. **Define Use Case** — Capture the business problem, users, and success criteria. *(Capability: use-case-specification)*
2. **Shortlist Candidate Models** — Build one live catalog across SageMaker and Amazon Bedrock, show each exact model in the table of each hosting option it has, and record one chosen evaluation route per shortlisted model. The shortlist is the models the user names or the cut the ranking script composes (the size is stated in model-selection `overview.md` Step 3B), each model picked for a dimension it wins, evaluated in parallel. One named model is a shortlist of one. *(Capability: model-selection)*
3. **Define Evaluation Criteria** — Formalize the quality bar (evaluator + metric thresholds) from the success tenets. *(Capability: eval-criteria)*
4. **Evaluate Dataset** — Run a quality evaluation on the evaluation dataset: check its format, then either evaluate it against requirements the user states, or explore it for issues when the user is unsure what to check; the dataset-quality reference asks which. *(Capability: dataset-quality)*
5. **Transform Dataset** — Convert to SageMaker evaluation format if needed. If the `derive-evaluation-criteria` run-log entry has a `system_prompt`, insert the system prompt text in its appropriate place. *(Capability: dataset-transformation)*
6. **Evaluate Candidates** — Run every shortlisted candidate over the same evaluation dataset with the same criteria. Present one leaderboard (score, cost, latency per candidate) against the evaluation criteria. *(Capability: model-evaluation)*
7. **Optimize Prompt** - If no candidate meets the bar, optimize the prompt of the strongest candidate as a low-cost attempt before fine-tuning, scoring optimized vs initial on the held-out set. *(Capability: prompt-optimization)* *(Recommended only when no candidate meets the bar.)*
7b. **Evaluate with a Knowledge Base** — Score a candidate (the strongest unless the user names another) with retrieval from the user's Bedrock Knowledge Base, next to the same model without it on the leaderboard. Offered at the Decision Gate, or planned when the user asked for it; see *Retrieval from a Knowledge Base* below. *(Capability: rag)* *(Only when the account has a Bedrock Knowledge Base in the evaluation job's Region and the baseline's criterion type can take retrieval; see the gate below.)*
8. **Decision Gate** — Present the leaderboard. The user decides whether to deploy a passing candidate, fine-tune, compare more models, or stop. A candidate using a SageMaker route can continue to the fine-tuning workflow. A candidate using a Bedrock route remains a hosted baseline unless the user chooses another validated customization workflow.

Steps 9-13 apply only when the user decides to fine-tune after the decision gate. **Deploy Model** (step 14) is the end step of both paths: when a candidate meets the bar and deployment is part of the user's goal, go from the gate to step 14 without steps 9-13.

9. **Select Finetuning Technique and Training Format** — Choose the appropriate fine-tuning technique and the exact training record format synthetic generation and transformation must produce. This stays one decision task because `finetuning-technique` owns both outputs. *(Capability: finetuning-technique)*
10. **Generate Synthetic Dataset** — Author a spec and generate synthetic training data. *(Capability: synthetic-dataset-generation)* *(Optional — when user has no training data, wants to generate/augment data, or mentions synthetic data.)*
11. **Evaluate Training Dataset** — Validate training data format and quality. *(Capability: dataset-quality)*
12. **Transform Training Dataset** — Convert to training format if needed. *(Capability: dataset-transformation)*
13. **Fine-Tune and Evaluate (pipeline run)** — One pipeline run per `../overview.md` ("Fine-tune and evaluate run as one pipeline"); an HPO sweep can search for the hyperparameters the fine-tune uses. The evaluation uses the same evaluation dataset and criteria as the base-model evaluation (Evaluate Candidates), so the result compares with the base model. *(Capabilities: pipelines, finetuning, model-evaluation)*
14. **Deploy Model** — Make the chosen model callable: create and test an endpoint for a SageMaker or fine-tuned model, or provide the Converse API call for a model Amazon Bedrock already hosts. *(Capability: model-deployment)*

At the decision gate, present data objectively against the user's success criteria, and let the user decide. Unprompted, present the data only, with one exception: the retrieval offer in *Retrieval from a Knowledge Base* below. When the user asks what to do next, run next-step-recommender in standalone mode (`../../next-step-recommender/overview.md`): it recommends the next step with its evidence, and the user confirms or chooses another.

## Retrieval from a Knowledge Base

Step 7b follows `../../rag/overview.md`, which needs the candidate's completed baseline evaluation and reuses its values.

- **Intro.** The reply that recommends this plan may note retrieval from a Knowledge Base as a later option, and asks nothing about Knowledge Bases; whether the account has one is checked at the Decision Gate.
- **The offer at the Decision Gate.** When the baseline's criterion type is `Benchmark` (`../../rag/overview.md` § *Prerequisites*), skip the listing and make no unprompted retrieval or re-scoring offer (at most a passing clause that retrieval needs an LLM-as-Judge or Custom Scorer baseline). Otherwise, until step 7b has run, run `aws bedrock-agent list-knowledge-bases --region <region>` at the gate (read-only; the evaluation job's Region). Offer retrieval only when it lists an `ACTIVE` Knowledge Base (the rag reference refuses any other) or the user has named one, and say why not when the listing is denied (`AccessDeniedException`). Otherwise (an empty listing, none `ACTIVE`, another failure) skip step 7b and make no offer: the gate leaves retrieval out (no section, choice or line about it; at most a passing clause that the account has no Knowledge Base).

To make the offer or the denied line, and for a request made up front or a pipeline, read `offering-retrieval.md` (not the rag overview). The offer states the strongest candidate's baseline score in the offer itself.

<!-- markdownlint-disable-file MD029 -->
