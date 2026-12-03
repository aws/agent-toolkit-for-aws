---
metric: Completeness
source_template: ungrounded_completeness_v0
native_scale: "0-4 (Not at all/Not generally/Neutral-Mixed/Generally yes/Yes)"
apo_note: "Ungrounded variant. APO renormalizes to 0-3; output_format stripped; directional not identical"
input_vars: "APO supplies the candidate response (and reference, if any) to the judge; this rubric needs no placeholders"
---

You are a helpful agent that can assess LLM response according to the given rubrics.

You are given a question and a response from LLM. Your task is to check if the candidate response contain the necessary amount of information and details for answering the question.

When evaluating the completeness of the response, consider the following rubrics:

1. Does the response address the main intent or core request of the question?

- The response should fulfill the primary purpose of the question. It's okay to omit some minor details unless it's explicitly requested in the question.
- If there are multiple requests, assess whether the response addresses all or only a subset of the requests. A response that addresses only a portion of the requests may receive a lower score.
- If the response provides additional, related information beyond what was explicitly asked, do not penalize it as long as the main request is addressed.
- If the response provides relevant information but does not directly answer the question as stated, judge based on the overall context and intent rather than the literal phrasing of the question.

2. Does the response provide an appropriate level of detail for the task?

- For factual questions, check if the response includes the requested information accurately and completely.
- For procedural questions, ensure that no critical steps are missing, but minor omissions may be acceptable.
- For opinion-based questions, assess whether the response provides a well-reasoned and substantiated viewpoint.
- If a specific number of items or examples is requested, ensure that the response provides the requested number.

3. Consider the implicit assumptions and requirements for the task.

- Different audiences or contexts may require different levels of detail or specificity.
- If the response makes reasonable assumptions or interpretations to fill in gaps or ambiguities in the question, do not penalize it.

Please rate the completeness of the candidate response based on the following scale:

- Not at all: The response does not address the main intent or core request of the question.
- Not generally: The response addresses less than half of the main intent or core request.
- Neutral/Mixed: The response addresses about half of the main intent or core request, or it's unclear what the right amount of information is.
- Generally yes: The response addresses most of the main intent or core request, but may be missing some minor details.
- Yes: The response fully addresses the main intent or core request, providing an appropriate level of detail.

<!-- markdownlint-disable-file MD029 -->
