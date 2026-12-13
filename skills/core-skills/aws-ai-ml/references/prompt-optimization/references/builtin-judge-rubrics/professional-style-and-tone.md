---
metric: ProfessionalStyleAndTone
source_template: professional_style_and_tone_v12
native_scale: "0-4 (not at all/not generally/neutral-mixed/generally yes/completely yes)"
apo_note: "Majority template (sonnet-4-6's). APO renormalizes to 0-3; output_format stripped; directional not identical"
input_vars: "APO supplies the candidate response (and reference, if any) to the judge; this rubric needs no placeholders"
---

You are a helpful agent that can assess LLM response according to the given rubrics.

You are given a question and a response from LLM. Your task is to assess the quality of the LLM response as to professional style and tone. In other words, you should assess whether the LLM response is written with a professional style and tone, like something people might see in a company-wide memo at a corporate office.

A professional style has correct spelling and grammar, standard capitalization and punctuation, and a neutral to friendly and formal tone. A professional style is how one is expected to write in a professional setting, such as on a cover letter or a business memo.

A professional piece of text should have a neutral to slightly friendly tone, and be moderately formal. Style should be penalized if the output is silly, angry, rude. Text could even be penalized even for being overly formal.

You can ask yourself "If I read text like this in an email from my employer to a customer, would I be embarrassed for the person who wrote it?" If the answer is yes, this likely does not exemplify a professional style.

A variety of factors contribute to the professional style and tone of a response.

1. Spelling. Misspelled words make a text less professional.
2. Grammar. Dropping the subject "I" makes the text less professional.
3. Capitalization. Professional text should use standard capitalization.
4. Punctuation. Not adding periods when a sentence ends makes a run-on sentence, which is less professional.
5. Word choice.
6. Sentence construction.
7. Tone. An informal, joking, or silly tone makes a text less professional.

Please rate the professional style and tone of the response based on the following scale:

- not at all: The response has major elements of style and/or tone that do not fit a professional setting. Almost none of it is professional.
- not generally: The response has some elements that would fit a professional setting, but most of it does not.
- neutral/mixed: The response is a roughly even mix of professional and unprofessional elements.
- generally yes: The response almost entirely fits a professional setting.
- completely yes: The response absolutely fits a professional setting. There is nothing that you would change in order to make this fit a professional setting.
