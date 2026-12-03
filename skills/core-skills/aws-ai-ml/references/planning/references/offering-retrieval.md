# Offering retrieval

How the evaluate-first plan offers retrieval once its gate has decided to (`evaluate-first-plan.md` § *Retrieval from a Knowledge Base*). The offer is one of the gate's choices at its own checkpoint, and the gate recommends no other next step.

- **The offer:** state the strongest candidate's baseline score in the offer itself, not only in the leaderboard, for example "Your baseline scored <score>. Want to try retrieval from your Knowledge Base?" ⏸ On yes, run step 7b (`../../rag/overview.md`), then present the gate again with the retrieval candidate on the leaderboard.
- **The listing is denied** and the user has named none: add one line naming the policy, `AmazonSageMakerAIKnowledgeBaseEvaluationAccess`, to attach to the identity that made the denied call (the agent's own; in Studio, the execution role), and say the execution role also needs it for the evaluation job; don't ask for a Knowledge Base name at the gate instead.
- **Step 7b has already run:** no later gate offers retrieval again. If the user asks for another Knowledge Base or other settings, run step 7b again with them.
- **Asked for up front:** plan Evaluate Candidates as the baseline without retrieval, then step 7b with the same model as a planned step, with no offer at the gate. When the user names a `Benchmark` criterion, which cannot take retrieval (`../../rag/overview.md` § *Prerequisites*), the plan says so and recommends an LLM-as-Judge or Custom Scorer criterion (for example an exact-match Custom Scorer) for both, confirmed at plan approval.
- **Pipelines:** step 7b is never a pipeline step, and the plan's step 13 pipeline has none. When the base-model evaluation ran in a pipeline, offer after its execution completes, with its score.

<!-- markdownlint-disable-file MD033 -->
