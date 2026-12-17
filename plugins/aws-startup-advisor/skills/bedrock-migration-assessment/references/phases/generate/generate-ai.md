# Generate

Writes the migration plan `$MIGRATION_DIR/generation-ai.json` in the provider-neutral contract `references/vendored/ai/schema-generate-ai.md` (JSON Schema: `references/contracts/generation-ai.schema.json`), and the migration artifacts in `$MIGRATION_DIR/ai-migration/`. This skill writes that contract's shape; the contract's Status section describes what gcp-to-aws and azure-to-aws emit today.

Generate never edits the user's code and never runs anything against AWS. Every artifact is a file the user reviews and runs. To rewrite SDK calls on a branch, the user runs llm-to-bedrock.

**Execute every step in order.** The inputs are the files earlier phases wrote in `$MIGRATION_DIR`. Read nothing outside `$MIGRATION_DIR` and this skill, write nothing outside `$MIGRATION_DIR`, and do not scan code again.

## Step 0: Plan

```bash
python3 <SKILL_BASE>/scripts/generate-ai.py plan $MIGRATION_DIR
```

Read the JSON it prints. Do not redirect it to a file, not even under `/tmp`: Step 1 writes the values you need to copy. On a non-zero exit, stop and tell the user:

| `error`                                    | What to tell the user                                                                       |
| ------------------------------------------ | ------------------------------------------------------------------------------------------- |
| `phase_incomplete`                         | An earlier phase is not complete; resume the run at the phase `detail` names.               |
| `preferences_invalid`                      | The saved answers no longer pass their checks; change answers in Clarify.                   |
| `design_invalid`                           | The design no longer passes `design-ai.py check`; re-run Design.                            |
| `estimate_invalid`                         | `estimation-ai.json` no longer passes `estimate-ai.py check`; re-run Estimate.              |
| `region_invalid` or `model_id_invalid`     | A saved Region or model id is malformed; re-run Clarify or Design as `detail` says.         |
| `iam_unsupported`                          | The IAM helper cannot authorize a row; quote `detail`, then re-run Clarify if it names a recorded requirement, else Design. |
| `host_answers_invalid`                     | `host-answers.json` is a link, unreadable, or not the shape the host writes. Only the host skill can write it again; say so and stop. |
| `combined_run`                             | A host skill started this run and did not ask for Generate (`stop_after` in `host-answers.json` is not `generate`). The host skill runs Generate when its own Generate phase starts; on your own, start a new run of this skill. |
| `no_bedrock_routes`                        | Every workload targets another AWS service; there is nothing for Generate to write.         |
| any other value                            | Quote `detail`.                                                                             |

On success the JSON has:

- `routes[]`: one per `bedrock_models[]` row and gateway set, with the workloads it serves (a row that serves a direct workload and a gateway workload gives one route for each, and the gateway route's id ends in `__via-<gateway>`), the source and target model, `migration_path`, `required_client_api`, `endpoint`, `base_url`, `credential` (`bedrock_token` or `sigv4`), the Mantle selector or `endpoint_assumption`, `fronted_by`, `call_sites`, and `kind`:

  | `kind`             | What changes in the user's code                                                                                      |
  | ------------------ | -------------------------------------------------------------------------------------------------------------------- |
  | `client_config`    | The source SDK stays. Its base URL, credential, and model id change. The request and response shape stay the same.  |
  | `provider_adapter` | The call moves to boto3 Converse or InvokeModel: a new request and response shape.                                   |
  | `gateway_config`   | The gateway stays. Its model mapping points at Bedrock.                                                              |

- `not_generated[]`: workloads that target another AWS service (Transcribe, Polly). They get no artifact; name each in the summary.
- `manifest`: `scaffold` lists the files Step 1 writes, and `agent` lists the files you write in Step 2 (README.md and prompts.json, plus `ai-migration/ai-system-card.md` on an EU AI Act high-risk run).
- `fixed`: the values `generation-ai.json` must carry verbatim (Step 3).
- `budget`, `iam_policy`, `quota_flags`, `compliance`: what `setup_bedrock.sh` uses.
- `ai_regime`: the EU AI Act tier from Clarify (`{eu_ai_act_tier, applies, high_risk}`). On `high_risk` you also write the system card (Step 2) and the README carries the AI Act disclosures from `disclosures[]`.
- `confidence_ceiling`: Estimate's confidence. Generate's confidence is never higher.
- `credits_line` and `disclosures[]`: for the README and the summary.

## Step 1: Scaffold the artifacts

```bash
python3 <SKILL_BASE>/scripts/generate-ai.py scaffold $MIGRATION_DIR
```

It deletes `$MIGRATION_DIR/ai-migration/`, keeping only the user's `invoke/<route_id>.py` files listed in `manifest.user`, then writes every file in `manifest.scaffold` from the plan, so a file from an earlier design cannot survive. Do not edit these files: Step 3's check compares them with a fresh render. It also writes `$MIGRATION_DIR/generation-ai.json` with every `fixed` value already in place and each field you write in Step 3 set to a string that starts with `WRITE:`.

| File                                 | What it is                                                                                                                                                                                    |
| ------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `routes/<route_id>.py`               | One per route. `call_bedrock(prompt)` uses the route's API, base URL, and model id, and on a `web_search` route sends the `web_search` tool with `external_web_access` false; `call_source(prompt)` calls the current provider where the plan knows how; `generate(prompt, source_call)` switches on `AI_PROVIDER`. |
| `gateway/<route_id>.yaml` or `.json` | `gateway_config` routes only: a LiteLLM `model_list` entry, or the OpenRouter provider-routing fields.                                                                                        |
| `test_comparison.py`                 | Runs every route against Bedrock and, unless `--target-only`, the source; reports latency, errors, and expected-trait scores. Without `--target-only`, a route with no successful source call is `INCOMPLETE`, not a pass. `--quick` sends one built-in prompt per route. |
| `setup_bedrock.sh`                   | Dry run unless `--execute`, and safe to run again: model checks, the IAM policy, environment variables, quota warnings, an AWS Budgets budget on the Amazon Bedrock service and a Cost Anomaly Detection monitor, compliance notes, and a `--target-only --quick` check. Claude models bill through AWS Marketplace, not under Amazon Bedrock, so with a Claude route it creates no budget until the user exports `BUDGET_SERVICES`; `BUDGET_USD` overrides the planned figure the same way. Both are environment variables, so the file stays as scaffolded. |
| `iam-policy.json`                    | The least-privilege policy for exactly these routes, with `ACCOUNT_ID` filled in by `setup_bedrock.sh`. It is a policy document only: this skill does not know which role the application runs as. |

An `invoke` route other than Titan Text Embeddings has no body the plan knows. Its `call_bedrock` loads `invoke(client, model_id, prompt)` from `ai-migration/invoke/<route_id>.py`, which the user writes and check accepts; do not write it yourself. When the route sends a guardrail (a compliance run with a guardrail-capable runtime route), `call_bedrock` loads the five-argument form `invoke(client, model_id, prompt, guardrail_identifier=None, guardrail_version=None)` and the body must forward both to `invoke_model`; the per-route disclosure says which signature applies and whether the IAM policy enforces the guardrail or it is applied in application code as defense in depth.

The feature flag is `AI_PROVIDER`: `source` (the default, the current provider), `bedrock`, or `shadow` (both; the source answer is returned and the Bedrock call is logged).

## Step 2: Write README.md and prompts.json

Write `$MIGRATION_DIR/ai-migration/prompts.json`: a JSON list of 3 to 8 entries `{"id", "prompt", "expected_traits": [...], "route"}` drawn from what the workloads do (their `workload_id`, capability, and the design rationale). `route` is a route id, or omit it so every route gets the prompt. Every route needs at least one prompt. Never copy text from the user's code, logs, or data into a prompt.

Write `$MIGRATION_DIR/ai-migration/README.md` for the person doing the migration, in this order:

1. What this folder is: artifacts only, no code was changed, and llm-to-bedrock rewrites the SDK calls on a branch.
2. One section per route: the workloads and call sites, the source and Bedrock model ids, the endpoint (`bedrock-mantle (<selector>, <source>)` or `bedrock-runtime`, quoting `endpoint_assumption` verbatim), and a before and after example in the workload's language from its `sdk_method`. For `client_config`, show only the client construction and model string changing; an OpenAI client also passes `default_headers={"OpenAI-Organization": Omit(), "OpenAI-Project": Omit()}`, as the route file does, so the source account's ids are not sent to Bedrock. For `provider_adapter`, show the new Converse or InvokeModel call and its response parsing. For `gateway_config`, show the gateway entry.
3. How to use `AI_PROVIDER`: wire `generate(prompt, source_call=<existing call>)` or the route's `call_bedrock`, start in `shadow`, then `bedrock`; set `source` to roll back.
4. The order to run things: `setup_bedrock.sh` (dry run, then `--execute`), `test_comparison.py --target-only --quick`, then the full comparison with source credentials in the environment the SDKs already read.
5. **Harden the Bedrock integration** — write this section when Design named an AI-security posture; otherwise offer it as optional hardening. Give the concrete, costed steps per `references/vendored/ai/ai-security-core.md`, keyed to the compliance regime and data classification, and no control the design did not call for:
   - **Guardrail.** Create a Bedrock Guardrail with the policy set the data classification implies (content filters; denied topics; managed-PII masking for pii/phi/cardholder data; contextual grounding for retrieval workloads) and attach it on every `Converse` / `InvokeModel` call via `guardrailIdentifier`. State the cost from `references/vendored/ai/bedrock-pricing-cache.md` § Guardrails — managed policies bill per 1,000 text units (word filters and regex PII are free), with the ~$200/mo-per-2M-requests anchor — and record the request-volume and average-text-length assumption you used, matching the Estimate line.
   - **Least-privilege IAM.** Pin the role to the exact model and inference-profile ARNs, never `bedrock:*`. When Generate built a guardrail, `iam-policy.json` already pins the `bedrock:GuardrailIdentifier` condition — a paired Allow + explicit Deny — on each native `InvokeModel` / `Converse` route the policy conditions (`setup_bedrock.sh` fills in the guardrail id), so there is nothing to add by hand; present the generated condition block, do not ask the user to write it. A route the condition cannot reach — an OpenAI-/Anthropic-compatible or `bedrock-mantle` surface, or a native route whose foundation-model ARN is shared with such a surface — is allowed unconditioned; it still sends the guardrail where its call can carry it, but apply that route's guardrail in application code with `ApplyGuardrail`. Only a Mantle-only compliance run generates no guardrail at all; there, create one and apply it by hand on the Mantle path.
   - **Invocation logging + KMS.** Enable Bedrock model-invocation logging to CloudWatch Logs and/or S3 with a customer-managed KMS key, and restrict the log destination's IAM — logs retain original request/response content, which Guardrail masking does not redact.
   - **ZDR enforcement** — write this subsection only when `design_constraints.data_retention_mode` is `none`. Emit the org-wide control as a **reviewable artifact the user applies**, copied from `references/vendored/ai/ai-security-core.md` § Data-retention posture (ZDR) → ZDR enforcement: the per-Region `aws bedrock put-account-data-retention --mode none` and per-Project `update-project --data-retention mode=none` setup, then the two-statement `Null`-guarded SCP (covering `bedrock` and `bedrock-mantle`) verbatim in a fenced block; say it must be set before the SCP and does not touch the management account (use IAM there). For each design row whose `retention_posture` is `trusted_program_exception`, add the matching exception and name the program (OpenAI ZDR — runs under the SCP after org-scope opt-in, no exception; PSP / EFS / EDC — need a per-enrolled-account exception). State that **ZDR itself is free** — mode `none` carries no Bedrock charge; only PSP adds the customer's own S3 + KMS cost, matching the Estimate note. Record the **availability narrowing**: under this SCP, models that require retention stay unavailable — name every target the design marked `excluded_retention_required`. Add the **cross-Region residency caveat**: a retention-requiring model under a cross-Region (geo/global) profile stores content in the destination Region. When the mode is not `none`, write no SCP; instead state each route's `retention_posture` in its per-route section so the retention requirement is disclosed before cutover.
   - **Network isolation.** Reach Bedrock over `bedrock-runtime` VPC interface endpoints (PrivateLink) when the regime requires a private data plane; note the per-AZ endpoint cost from the infra pricing cache.
   - **Safety eval.** Before cutover, run `prompts.json` through the guardrail and confirm it blocks the disallowed categories while the expected traits still pass.
   - **Framework mapping.** For each control written in this section, name the NIST AI RMF function (Govern / Map / Measure / Manage) and the ISO/IEC 42001 clause it maps to, per `references/vendored/ai/ai-security-core.md` Part 8 — a governance crosswalk for the reader, not a new resource or a certification.
6. **AI-regime obligations** — when `ai_regime.applies` is true, add this per `references/vendored/ai/ai-security-core.md` Part 7, keyed to `ai_regime.eu_ai_act_tier`, and to nothing more:
   - **`high_risk`.** Also write `$MIGRATION_DIR/ai-migration/ai-system-card.md` — it is listed in `manifest.agent`, so the check expects it. Cover the intended use and users, the data the system processes, its known limitations, the human-oversight measure, and the model and guardrail configuration, and name every Bedrock model id from the routes. In the README, add a human-oversight and risk-management note and a conformity-assessment handoff: route it to the user's AWS account team or an AWS Partner, never a self-serve step, and say the EU AI Act retention window extends invocation logging (ai-security-core.md Part 1 row 6). Cite the EU AI Act, the NIST AI RMF, and ISO/IEC 42001 as ai-security-core.md Part 7 does, and map each control named here to its NIST AI RMF function (Govern / Map / Measure / Manage) and ISO/IEC 42001 clause per ai-security-core.md Part 8; do not assert conformity on the user's behalf. When Design recorded a cross-region residency warning, carry its in-Region / single-Region mitigation (pin an in-Region or in-boundary geo inference profile, or disable cross-region inference) as a go-live obligation.
   - **`limited`.** Add a user-facing AI-disclosure step for the client code and an output-marking note, matching the `disclosures[]` entry; write no system card.
   - **`minimal` / `none`.** No obligations. Note once that re-classification, if the use changes, is the user's duty.
7. Every entry in `disclosures[]`, every `not_generated[]` workload, and `credits_line`.

Credentials come from Bedrock tokens (`aws-bedrock-token-generator`) or the default AWS credential chain. Never tell the user to put a key in a file, and never show a key, a `.env` file, or a dotenv loader. Dependencies to name: `openai>=2.45.0,<3` and `aws-bedrock-token-generator>=1,<2` for OpenAI-compatible routes, `anthropic` for Messages routes, `boto3` for Converse and InvokeModel.

## Step 3: Complete generation-ai.json and check

Edit `$MIGRATION_DIR/generation-ai.json` in place: replace every string that starts with `WRITE:`, fill `migration_plan.phases`, and change nothing else. The `fixed` values, the dashboards, and `artifacts_by_source` (each model's `ai-migration/` files; call sites stay in `files_to_modify`) are already correct. What you write:

- `migration_plan.approach`: one sentence per route kind present.
- `migration_plan.phases[]` of `{name, sequence, activities[]}`: set up and shadow, compare, then set `AI_PROVIDER=bedrock` on one service or environment at a time, and retire the source credentials after the service is stable. The flag switches a whole process, so a rollout is by deployment, not by percentage of requests.
- `migration_plan.duration_drivers[]`: named by mechanism (model count, `provider_adapter` routes, prompt and eval work for `model_change: true` rows), never in weeks or hours.
- `step_by_step_guide.dependency_changes`: the packages to add and remove.
- `production_readiness_checklist`: at least 5 items, covering model access, IAM attached to the right role, quotas, the comparison passing, monitoring, and a tested rollback.
- `recommendation.approach` and `key_risks[]` (every `model_change: true` row, every `quota_flags[]` entry, every disclosure). `confidence` starts at `confidence_ceiling`; lower it if you have a reason, never raise it.

Then:

```bash
python3 <SKILL_BASE>/scripts/generate-ai.py check $MIGRATION_DIR
```

Fix every reported `errors[]` entry and run the check again until it prints `"ok": true`. For `artifact_modified`, `artifact_missing`, or `artifact_unexpected`, run Step 1 again, then do Step 2 and Step 3 again. Do not complete Generate while the check fails. It enforces the contract, the `fixed` values, that no `WRITE:` string is left, the confidence ceiling, that `ai-migration/` holds exactly the manifest, that every scaffolded file is unchanged, that README.md names every Bedrock model id and the flag, the shape of prompts.json, and that no file holds a credential-shaped string or reads a `.env` file. It cannot judge the prose, the examples, or the prompts.

## Step 4: Present the summary

In under 25 lines:

1. That these are artifacts only: no code changed, nothing ran against AWS, and llm-to-bedrock rewrites the calls.
2. A table per route: workloads, source model, Bedrock model, endpoint, kind, and the route file.
3. The order to run things (README.md item 4), with `setup_bedrock.sh` dry run first.
4. The budget figure and its basis and which services it covers, or that no budget is set and why.
5. Every quota flag, compliance note, disclosure, and `not_generated[]` workload.
6. `credits_line`, as one line with no dollar amounts.
