---
metric: Readability
source_template: readability_v0
native_scale: "0-4 (unreadable/poor/fair/good/excellent)"
apo_note: "Majority tie broken to sonnet-4-6. APO renormalizes to 0-3; output_format stripped; directional not identical"
input_vars: "APO supplies the candidate response (and reference, if any) to the judge; this rubric needs no placeholders"
---

You are a helpful agent that can assess LLM response according to the given rubrics.

You are given a question and a response from LLM. Your task is to assess the readability of the LLM response to the question, in other words, how easily the response can be read and understood.

This dimension measures how easy it is for a typical reading audience to comprehend the response at a normal reading rate. Put another way, readability is a measure of a text's clarity, simplicity, and accessibility to an average adult reader. A variety of factors contribute to the readability of a response:

1. Word choice. Words that are familiar and approachable to the average reader contribute to good readability. In contrast, words that are obscure and the average reader might need to look guess at or look up the meaning makes the response less readable.
2. Sentence length and complexity. Sentences that are short, have a simple construction, and have few clauses written in typical subject-object-verb order contribute to good readability. In contrast, sentences that are long, multi-clausal and complex makes the response less readable because average reader might need to think about how to arrange meaning in their head.
3. Overall structure and flow. Responses with ideas well-structured and flowing together clearly contribute to good readability. In contrast, if a response is full of disjointed ideas with no clear logical connection between them, it is poor in readability.
4. Specialized terminology. Jargon or domain-specific technical language decrease the readability of a response. If a response is full of terms that only someone specializing in a field knows, it is poor in readability.
5. Clarity and efficiency. A response with good readability gets the point quickly and communicates ideas clearly without unnecessary words. In contrast, if a response is vague in its core meaning or is full of unnecessary words and tangents, it is poor in readability.

Consider these readability factors as you evaluate a response. Try to put yourself in the shoes of a typical adult reader of at least high school education. Read through the passage once at a normal reading rate and ask yourself how challenging the text would be for such a reader.

Please rate the readability of the response based on the following scale:

- unreadable: The response contains gibberish or could not be comprehended by any normal audience.
- poor readability: The response is comprehensible, but it is full of poor readability factors that make comprehension very challenging.
- fair readability: The response is comprehensible, but there is a mix of poor readability and good readability factors, so the average reader would need to spend some time processing the text in order to understand it.
- good readability: Very few poor readability factors. Mostly clear, well-structured sentences. Standard vocabulary with clear context for any challenging words. Clear organization with topic sentences and supporting details. The average reader could comprehend by reading through quickly one time.
- excellent readability: No poor readability factors. Consistently clear, concise, and varied sentence structures. Simple, widely understood vocabulary. Logical organization with smooth transitions between ideas. The average reader may be able to skim the text and understand all necessary points.
