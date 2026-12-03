# Use a Model That Bedrock Already Hosts

## When this applies

The user wants to call a model that Amazon Bedrock already hosts, without fine-tuning it (cues in
Step 1 of the main workflow). There is nothing to deploy. A fine-tuned model stays in the main
workflow, which deploys it to SageMaker. A user who wants to browse or pick from the Bedrock
models the account can call, as baseline candidates, is browsing the catalog.
`model-selection/references/bedrock-candidates.md` enumerates it with its script. Read that
reference instead of item 1 below.

## What to do

1. **Identify the model ID or inference profile ID.** If the user does not know it, list the
   on-demand models in the region resolved in item 3 below, offer the ones that match what they
   named, and ask them to choose:

   ```bash
   aws bedrock list-foundation-models --region <region> --by-inference-type ON_DEMAND --query "modelSummaries[].modelId"
   ```

   A model missing from that list, or one whose
   `aws bedrock get-foundation-model --model-identifier <model-id> --region <region> --query modelDetails.inferenceTypesSupported`
   lacks `ON_DEMAND`, may run only through an inference profile (some Claude models do); offer the
   matching profile IDs, whose geographic prefix (for example `us.` or `eu.`) matches the region:

   ```bash
   aws bedrock list-inference-profiles --region <region> --query "inferenceProfileSummaries[].inferenceProfileId"
   ```

   A model that runs only on `bedrock-mantle` (item 3) may not be listed; its model card (see
   Model cards in Links) gives its ID.

2. **State the access prerequisites.** Access is on by default in commercial regions; outside
   GovCloud there is no Model access page to enable. The call needs `bedrock:InvokeModel` on the
   model, or, through an inference profile, on the profile and on the foundation model in each
   Region it routes to (see Inference profile permissions in Links). A first call to a model sold
   through AWS Marketplace (Model access prerequisites in Links names the providers that do not sell
   through it) also needs `aws-marketplace:Subscribe`, `aws-marketplace:Unsubscribe`, and
   `aws-marketplace:ViewSubscriptions` and a valid payment method on the account, and some Anthropic
   models need a one-time use-case form (open the model in the Bedrock console model catalog);
   otherwise the call returns `AccessDeniedException`. The first call to a third-party model accepts
   the provider's license agreement (see Links), and for a Marketplace model also subscribes the
   account to it.
   These requirements may change; see Model access prerequisites in Links.

3. **Give them the Converse call** from `../code_templates/invoke-bedrock-hosted-model.py`, with
   `[MODEL_ID]` and `[REGION]` filled in and `PROMPT` set to the user's prompt if they gave one,
   written as a Python string literal with its quotes, backslashes and line breaks escaped
   (otherwise keep the example). Before the code, state the model ID and region it uses, that the
   call is billed per input and output token (see Pricing in Links), and that it needs `boto3`
   1.34.116 or later, the first release with the Converse API; take the region from the
   conversation or `python -c "import boto3; print(boto3.session.Session().region_name)"`, which
   reads `AWS_DEFAULT_REGION` and the AWS config, and ask only if neither gives one. `MAX_TOKENS` (a setting, not a
   placeholder) caps the output tokens at 512; raise it if the reply is cut off, or if a reasoning
   model reports `max_tokens` as its stop reason without printing any text. The call uses
   boto3 because the SageMaker Python SDK has no Bedrock Runtime client. By default, show only the import and the Converse
   call (Cells 1 and 2, without the `%pip` line) in your reply: it is one call, with nothing to
   deploy and no project to write into, so it needs no approval step. Write it to a file or notebook
   only if the user asks, once they confirm the model ID and region; then write the whole template,
   as a notebook with both cells or as a `.py` script without the `%pip` line.
   Converse cannot reach a model that runs only on the `bedrock-mantle` endpoint (see Endpoint
   availability in Links; this may change). For one of those, give the user two links instead of
   the template: Model cards in Links, where the model's card lists the APIs and endpoint URL for
   that endpoint (use the path the card gives, which can differ from the API guides' path), and the
   matching Chat Completions, Responses, or
   Messages API guide in Links. Do not offer Converse as a fallback for it. When the user asks what it costs, price it by the model id the card gives with `pricing/references/inference-pricing.md`. The user authenticates with AWS credentials or a short-term Bedrock API
   key, not a long-term one (see API keys in Links).

   **A candidate evaluated with a Knowledge Base** (a leaderboard hand-off that carries
   `RAG_KNOWLEDGE_BASE_ARN`): `rag-handoff.md` puts its snippet in front of this template's call,
   which builds the evaluated prompt. Everything else in this item still applies to it: the region,
   the per-token billing, and the `bedrock-mantle` rule (a model that runs only there has no
   validated RAG snippet).

4. **Stop.** Do not run the license gate: the user makes the call, and item 2 tells them it accepts
   the license. If the user asks you to run the call, first get their explicit acceptance of the
   provider's license, and say that the call is billed per token and the charge cannot be undone. Do
   not run `sdk-getting-started`, do not set up a project
   or write project files, and do not mention SageMaker endpoints unless the user asks for one.

## Links

- Converse API guide: https://docs.aws.amazon.com/bedrock/latest/userguide/conversation-inference.html
- Converse API reference: https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html
- Supported models and IDs: https://docs.aws.amazon.com/bedrock/latest/userguide/models-supported.html
- Inference profiles: https://docs.aws.amazon.com/bedrock/latest/userguide/cross-region-inference.html
- Inference profile permissions: https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-prereq.html
- Model access prerequisites: https://docs.aws.amazon.com/bedrock/latest/userguide/model-access.html
- Pricing: https://aws.amazon.com/bedrock/pricing/
- Endpoint availability: https://docs.aws.amazon.com/bedrock/latest/userguide/models-endpoint-availability.html
- Model cards: https://docs.aws.amazon.com/bedrock/latest/userguide/model-cards.html
- Chat Completions guide: https://docs.aws.amazon.com/bedrock/latest/userguide/inference-chat-completions.html
- Responses API guide: https://docs.aws.amazon.com/bedrock/latest/userguide/inference-responses-api.html
- Messages API guide: https://docs.aws.amazon.com/bedrock/latest/userguide/inference-messages-api.html
- API keys: https://docs.aws.amazon.com/bedrock/latest/userguide/api-keys.html
- Third-party model license agreements: https://aws.amazon.com/legal/bedrock/third-party-models/
