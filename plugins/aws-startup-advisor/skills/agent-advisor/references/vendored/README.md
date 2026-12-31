# Vendored shared files — DO NOT EDIT

These files are **synced copies** of the plugin-level canonical source under
`plugins/aws-startup-advisor/skills/shared/`. They are vendored into this skill
so the skill folder is **self-contained** — it runs standalone (lifted out, zipped,
or used on its own) without reaching outside its own directory.

**Do not hand-edit anything in this directory.** Edit the canonical source instead,
then run `python3 plugins/aws-startup-advisor/tools/sync-vendored.py` from the repository root to bring every
skill's `references/vendored/` copy back in sync. Every copy must stay **byte-identical**
to the canonical source; CI runs `python3 plugins/aws-startup-advisor/tools/sync-vendored.py --check`
(`mise run lint:vendored-parity`) and fails on any drift, any copy with no canonical source,
any row in the table below with no file on disk, and any file on disk with no row. It cannot
see a new `skills/shared/` file no skill vendors yet — adding one here means the copy **and** a row.

| Vendored path                      | Canonical source                                 |
| ---------------------------------- | ------------------------------------------------ |
| `ai/ai-security-core.md`           | `skills/shared/ai/ai-security-core.md`           |
| `ai/bedrock-endpoint-policy.md`    | `skills/shared/ai/bedrock-endpoint-policy.md`    |
| `ai/bedrock-pricing.json`          | `skills/shared/ai/bedrock-pricing.json`          |
| `ai/bedrock-pricing-cache.md`      | `skills/shared/ai/bedrock-pricing-cache.md`      |
| `ai/iam_policy.py`                 | `skills/shared/ai/iam_policy.py`                 |
| `ai/model_catalog.py`              | `skills/shared/ai/model_catalog.py`              |
| `ai/openai-on-bedrock.md`          | `skills/shared/ai/openai-on-bedrock.md`          |
| `ai/models/anthropic-bedrock.json` | `skills/shared/ai/models/anthropic-bedrock.json` |
| `ai/models/openai-bedrock.json`    | `skills/shared/ai/models/openai-bedrock.json`    |
| `dsl/INTERPRETER.md`               | `skills/shared/dsl/INTERPRETER.md`               |

This skill vendors the DSL interpreter contract, the Bedrock endpoint policy
(`bedrock-runtime` default, `mantle_selector` enum) obeyed by Model Recommend, the
provider-neutral Bedrock pricing cache, and the Anthropic/OpenAI model-selection catalogs
read by `scripts/model_recommendation.py`, plus the Bedrock IAM policy generator
(`ai/iam_policy.py`, with the `ai/model_catalog.py` it imports by path) that the POC shapes run to
emit the task/function/job role's Bedrock statements (`decision-refs/poc-shapes.md`). It also vendors
the canonical Bedrock security posture (`ai/ai-security-core.md`) — the Guardrail, invocation-logging,
network-isolation, least-privilege-IAM (`GuardrailIdentifier`), EU-AI-Act and NIST/ISO posture that the
design names and the POC applies for a model-bearing Bedrock unit, keyed to the run's `compliance`
answer (baseline-recommended always, escalated when `compliance` names a framework). The catalogs are themselves rendered from
`skills/shared/ai/models/bedrock-model-registry.json` by `tools/build-model-catalogs.py`: change the
registry, rebuild, then sync. Both the registry and the tool live in the plugin repository; a
standalone install of this skill carries only the rendered catalogs. It does not vendor the shared state schema
(`skills/shared/state/phase-status.schema.json`) — agent-advisor's
`.phase-status.json` carries advisor-specific keys and statuses, declared in
SKILL.md § State file per INTERPRETER.md § Skill bindings.
