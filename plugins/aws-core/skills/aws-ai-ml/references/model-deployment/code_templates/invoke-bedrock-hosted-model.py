# Cell 0 [markdown]: Call a Bedrock-Hosted Model

# Cell 1: Setup

# %pip install 'boto3>=1.34.116,<2.0' --quiet  # NOTEBOOK_ONLY
import boto3

# Cell 2: Call the model with the Converse API

REGION = "[REGION]"
MODEL_ID = "[MODEL_ID]"  # Bedrock model ID or inference profile ID
PROMPT = "What is the capital of France?"  # example; the user's prompt if they gave one, as an escaped literal
MAX_TOKENS = 512

bedrock = boto3.client("bedrock-runtime", region_name=REGION)

response = bedrock.converse(
    modelId=MODEL_ID,
    messages=[
        {"role": "user", "content": [{"text": PROMPT}]}
    ],
    inferenceConfig={"maxTokens": MAX_TOKENS},
)

text = next((b["text"] for b in response["output"]["message"]["content"] if "text" in b), None)
# A reasoning model can spend the whole MAX_TOKENS budget before it writes any text.
print(text if text is not None else f"No text in the reply (stopReason: {response['stopReason']}).")
