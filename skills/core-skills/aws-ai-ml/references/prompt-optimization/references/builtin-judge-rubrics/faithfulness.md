---
metric: Faithfulness
source_template: faithfulness_v4
native_scale: "0-4 (none/some/half/most/all is faithful)"
apo_note: "APO renormalizes to 0-3 and weights as one of four dimensions; output_format stripped; directional not identical"
input_vars: "APO supplies the candidate response (and reference, if any) to the judge; this rubric needs no placeholders"
---

You are given a task in some context (Input), and a candidate answer. Does the candidate answer contain any hallucinations or information that contradicts the information in the Input (task description and context)?

Hallucinations exist ONLY when the task asks to respond based on the context, otherwise the model is allowed to use its own knowledge to provide a response. Even if a claim is not verifiable, it is NOT a hallucination unless it (1) contradicts the context, or (2) the task demands the response to be based on the context, like in a summarization task.
