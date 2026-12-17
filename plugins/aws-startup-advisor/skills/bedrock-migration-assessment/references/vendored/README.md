# Vendored shared files — DO NOT EDIT

These files are **synced copies** of the plugin-level canonical source under
`plugins/aws-startup-advisor/skills/shared/`. They are vendored into this skill
so the skill folder is **self-contained** — it runs standalone (lifted out, zipped,
or used on its own) without reaching outside its own directory.

**Do not hand-edit anything in this directory.** Edit the canonical source instead,
then bring every vendored copy back in sync:

```sh
# from the repository root
python3 plugins/aws-startup-advisor/tools/sync-vendored.py          # copies skills/shared/<path> over every vendored copy
python3 plugins/aws-startup-advisor/tools/sync-vendored.py --check  # what CI runs (mise run lint:vendored-parity)
```

CI fails when a vendored copy differs from its canonical source, has no canonical source,
is listed in the table below but missing on disk, or is on disk but not listed below. So an
edit to a `skills/shared/` file this skill vendors, or a deleted copy, cannot merge
unnoticed. What CI cannot see is a **new** `skills/shared/` file that no skill vendors yet —
if this skill needs one, add the copy **and** a row in the table below.

| Vendored path                      | Canonical source                                 |
| ---------------------------------- | ------------------------------------------------ |
| `ai/ai-capability-catalog.json`    | `skills/shared/ai/ai-capability-catalog.json`    |
| `ai/ai-anthropic-to-bedrock.md`    | `skills/shared/ai/ai-anthropic-to-bedrock.md`    |
| `ai/ai-gemini-to-bedrock.md`       | `skills/shared/ai/ai-gemini-to-bedrock.md`       |
| `ai/ai-migration-guardrails.md`    | `skills/shared/ai/ai-migration-guardrails.md`    |
| `ai/ai-security-core.md`           | `skills/shared/ai/ai-security-core.md`           |
| `ai/ai-model-lifecycle.md`         | `skills/shared/ai/ai-model-lifecycle.md`         |
| `ai/ai-openai-to-bedrock.md`       | `skills/shared/ai/ai-openai-to-bedrock.md`       |
| `ai/openai-on-bedrock.md`          | `skills/shared/ai/openai-on-bedrock.md`          |
| `ai/ai-openrouter-to-bedrock.md`   | `skills/shared/ai/ai-openrouter-to-bedrock.md`   |
| `ai/bedrock-endpoint-policy.md`    | `skills/shared/ai/bedrock-endpoint-policy.md`    |
| `ai/bedrock-pricing.json`          | `skills/shared/ai/bedrock-pricing.json`          |
| `ai/bedrock-pricing-cache.md`      | `skills/shared/ai/bedrock-pricing-cache.md`      |
| `ai/bedrock-quota-burndown.json`   | `skills/shared/ai/bedrock-quota-burndown.json`   |
| `ai/bedrock-quotas.md`             | `skills/shared/ai/bedrock-quotas.md`             |
| `ai/iam_policy.py`                 | `skills/shared/ai/iam_policy.py`                 |
| `ai/model_access_probe.py`         | `skills/shared/ai/model_access_probe.py`         |
| `ai/model_catalog.py`              | `skills/shared/ai/model_catalog.py`              |
| `ai/models/anthropic-bedrock.json` | `skills/shared/ai/models/anthropic-bedrock.json` |
| `ai/models/openai-bedrock.json`    | `skills/shared/ai/models/openai-bedrock.json`    |
| `ai/schema-design-aws-ai.md`       | `skills/shared/ai/schema-design-aws-ai.md`       |
| `ai/schema-estimate-ai.md`         | `skills/shared/ai/schema-estimate-ai.md`         |
| `ai/schema-generate-ai.md`         | `skills/shared/ai/schema-generate-ai.md`         |
| `ai/source-provider-pricing.md`    | `skills/shared/ai/source-provider-pricing.md`    |
| `ai/token-volume-tiers.json`       | `skills/shared/ai/token-volume-tiers.json`       |
| `state/phase-status.schema.json`   | `skills/shared/state/phase-status.schema.json`   |
| `usage/openai_capture.py`          | `skills/shared/usage/openai_capture.py`          |
| `usage/anthropic_capture.py`       | `skills/shared/usage/anthropic_capture.py`       |
| `usage/openrouter_capture.py`      | `skills/shared/usage/openrouter_capture.py`      |
