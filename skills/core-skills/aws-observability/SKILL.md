---
name: aws-observability
description: >-
  Investigates root cause on the Omni context graph and Intelligence observations;
  builds/configures/debugs AWS observability - detecting Omni vs classic. CloudWatch on a reporting
  service: fleet health, Log Insights (cost), metric/composite/anomaly alarms, custom metrics/EMF,
  dashboards, X-Ray/ADOT tracing, canaries, CloudTrail, CloudWatch Profiles (hotspots, flame graphs),
  Dynamic Instrumentation (breakpoints), Application Signals service map. CloudWatch Omni on an
  existing Space: SQL over logs/traces, PromQL, LLM inference (vLLM) diagnosis, Omni dashboards,
  alerts, Slack notifications, programmatic/IaC access, driving Omni from coding agents/skills, AI
  agent quality from traces - on-demand/online evals, evaluators. Experiments (AI agent quality gates,
  not SageMaker model eval): CI runs, verdicts, stop/delete runs, roles. First-time setup (Omni Space,
  access grants, ingestion, ADOT instrumentation for Application Signals/Omni): use
  setting-up-cloudwatch-observability. Not for app logging or threat detection.
metadata:
  version: "17"
---

# AWS Observability

## Overview

Domain expertise for AWS observability across metrics, logs, and traces, for **two
products** that share the CloudWatch name but are separate services with separate
control planes, data models, and APIs:

| | CloudWatch | CloudWatch Omni |
|---|---|---|
| **What it is** | Log groups, classic metric namespaces and OpenTelemetry metrics, alarms, Log Insights, X-Ray, Application Signals | Application Observability / Agent Observability. A **Space** per account per Region is the access boundary over the account's CloudWatch **Dataset** (OpenTelemetry logs, traces, and metrics); the Dataset is a CloudWatch resource the Space reads, not something the Space contains |
| **Control plane** | `aws cloudwatch`, `aws logs`, `aws xray`, `aws application-signals` | `aws cloudwatchomni` (endpoint prefix `cloudwatch-omni`, signing name `cloudwatch`) |
| **Query** | Log Insights query language; `GetMetricData` (classic metrics); **PromQL** over OTel metrics (Prometheus-compatible API, Query Studio) | SQL over `logs.default` / `traces.default`; PromQL over OTLP, span-derived and OTel-enriched vended metrics only (classic, custom and usage metrics such as `AWS/Logs` `IncomingBytes` are not reachable through any PromQL); named views |
| **Notify** | Alarms (metric, PromQL, composite, anomaly) | **Alerts** (SQL/PromQL rule, contributors, OK/WARNING/CRITICAL/NODATA) |
| **Topology** | Application Signals service map | **Context graph** (GetContextGraph) |
| **Access** | IAM only | Domain → Space → **access grants** and **access profiles** (set up in `setting-up-cloudwatch-observability`) |
| **Only here** | Dynamic Instrumentation, Synthetics canaries, CloudTrail auditing, EMF | Agent-quality evaluation, views, context graph |
| **First-time setup** | Application Signals onboarding — ADOT auto-instrumentation, the `amazon-cloudwatch-observability` add-on, ServiceEvents, CI/CD metadata | Domain → Space → grants → telemetry in → plain-ADOT instrumentation |
| **References** | `references/cloudwatch/` | `references/cloudwatch-omni/` |

**This skill covers *using* both products, never setting either one up.** Both first-time
setup paths above live in **`setting-up-cloudwatch-observability`** (same two-folder split);
route there rather than describing an onboarding procedure from memory.

Enabling Omni does not replace CloudWatch; log groups, metrics, and alarms keep
working, and most customers use both.

**Works best with** the [AWS MCP server](https://docs.aws.amazon.com/aws-mcp/) — enables
running CLI commands, querying CloudWatch, and validating configurations directly. All
guidance also works with standard AWS CLI access.

**Note:** Reference files contain specific runtime versions, quota values, and feature
matrices that may change. When precision matters (e.g. deploying to production, choosing a
runtime, or checking a quota), confirm values against current AWS documentation rather
than relying solely on the values in these files.

## Scope guard — is this an observability request?

This skill owns the scope decision for every request routed to it, and this section is
its sole home.

**If a request is NOT about AWS observability with CloudWatch or CloudWatch Omni
(weather, trivia, general chit-chat, non-observability coding), decline it in one
sentence: state plainly that it is out of scope, never fabricate an answer, and never
claim a false capability limitation (no "no internet access", no "no weather data") —
the reason is simply that it is out of scope. Then redirect by naming what this skill
does cover: querying CloudWatch and CloudWatch Omni logs, traces, and metrics, building
dashboards, configuring alerts, investigating a service, or agent evaluation.**

Do **not** attempt the off-topic task, and do **not** call a tool or run a query in
pursuit of it. Keep it brief: no lecture, no long refusal.

## Step 0 — CloudWatch or CloudWatch Omni?

Decide this before routing. The natural wording ("set up an alert for high latency",
"build a dashboard", "query my logs") does not say which product the customer means.

1. **The customer names the product** — "Omni", "Application Observability", "Agent
   Observability", a Space, Domain, Dataset, access grant, `spaceId`, `cloudwatch-omni`,
   Omni SQL, views, context graph, evaluators, agent evaluation / scoring traces /
   online or continuous evaluation / `gen_ai.evaluation`, and span vocabulary in SQL
   (`traces.default`, `logs.default`, `durationNano`, `status.code`, resource
   attributes in a SQL query) → **Omni**. "Log Insights", "log group", "metric
   namespace", "CloudWatch alarm", "metric alarm", "PromQL alarm", "composite alarm",
   "anomaly alarm", "X-Ray", "Application Signals", "canary", "CloudTrail", "Dynamic
   Instrumentation", "Query Studio", OTLP metrics → **CloudWatch**. "CloudWatch Profiles",
   "continuous profiling", "flame graph", "profile", "hotspot", "where does `<service>` spend CPU",
   "memory leak in `<service>`", "lock contention", "which services are profiled / send
   profiles" → **CloudWatch** (Profiles;
   [cloudwatch/profiles.md](references/cloudwatch/profiles.md)). **PromQL** is in both
   products — CloudWatch runs PromQL queries, alarms, and dashboard widgets, and Omni runs
   PromQL queries, alerts, and panels — so PromQL alone does not pick a product; the rest of
   the ask does. Either way, write and run the PromQL per
   [cloudwatch/promql.md](references/cloudwatch/promql.md). A "log group" named inside an agent-evaluation request is the
   online-evaluation data source to verify, not a CloudWatch signal. A bare "alarm" (or "alert") with no other product
   signal is ambiguous — fall through to rule 3 and probe: a Space → Omni alert
   ([alerts.md](references/cloudwatch-omni/alerts.md)); no Space → CloudWatch alarm
   ([cloudwatch/alarms.md](references/cloudwatch/alarms.md)). Say in the answer what the
   probe found and which product that picks, and let the user switch before anything is
   built. A "PromQL **alarm**" is a
   CloudWatch alarm on OTel metrics ([cloudwatch/alarms.md](references/cloudwatch/alarms.md)).
2. **Knowledge or how-to question** ("what is an Omni alert", "does Omni have an API",
   "how do alerts differ from alarms") → answer from the reference files directly. Do
   **not** probe the account, and do not divert to the other product. Whether a
   capability exists is a fact about the product, not the account.
   [concepts.md](references/cloudwatch-omni/concepts.md) carries the full feature-equivalence matrix.
2a. **Authoring / how-to alert request** — "create / set up / write an Omni alert that
   fires when X", "how should I alert on Y" — with no Space or Region supplied and no
   go-ahead to actually create it, is a **HOW-TO** request. Deliver the authoring guidance
   (the alert row of "Must-state checklists" below, then
   [alerts.md](references/cloudwatch-omni/alerts.md)) **FIRST**, from the reference files. Do
   **NOT** stall on a Region/Space clarifying question and do **NOT** fall back to a
   CloudWatch alarm for a request that explicitly says "Omni alert". Probe the account only
   once the user supplies a Space/Region or asks you to create it.
2b. **A telemetry object is already in the prompt** — the user pastes, or the UI passes as
   context, a span, trace, log record, or query result and asks what it means, what errors
   it has, or how long it took. This is **not** a live-data request: do not probe the
   account, run a query, or ask the user to fetch it again. Read it in place per the
   "Reading a span or trace you already have" section of
   [query/sql-logs-traces.md](references/cloudwatch-omni/query/sql-logs-traces.md) and
   state every item in its must-state list.
2c. **A query request whose live result is empty or unreachable** ("show me the slowest
   spans", "which traces failed") is still answered with the **methodology** — the exact
   query and the field rules that make it correct (see the must-state callouts in
   [query/sql-logs-traces.md](references/cloudwatch-omni/query/sql-logs-traces.md)). Zero
   rows, a wrong-Region Space, or an unreachable endpoint is reported as a finding
   alongside the query, never as the whole answer.
3. **Request that must act on live data, and the wording is ambiguous** (not a Step 0.5
   content question, which is answered from the catalog) → probe the target Region first.
   **Exception — a PromQL metric read needs no probe:** run it per
   [cloudwatch/promql.md](references/cloudwatch/promql.md); the data is the same with or
   without a Space. For metrics, only creating an Omni alert or dashboard needs the probe:

   ```
   aws cloudwatchomni list-domains
   aws cloudwatchomni list-spaces --region <target-region> --query "items[?region=='<target-region>']"  # account-global; filter to the Region
   ```

   - `list-spaces` is **account-global** (the `--region` flag only selects the endpoint), so filter its result to the target Region as shown rather than reading a non-empty list as proof; a Space is one per account per Region. See `references/cloudwatch-omni/concepts.md` for the full Region-probe rationale.
   - A Domain and a Space in that Region (a non-empty filtered list) → **Omni**.
   - Whichever product the probe picks, state in the answer what it found, which product
     that picks, and that the other product is available, before building anything. If the
     target Region is not known, ask for it, say the request fits either product, and give
     both outcomes: a Space there → Omni, no Space → CloudWatch. Do not name either
     product as the default.
   - No Space in that Region (an empty filtered list) → **CloudWatch**: alarms → [cloudwatch/alarms.md](references/cloudwatch/alarms.md),
     dashboards → [cloudwatch/dashboards.md](references/cloudwatch/dashboards.md), queries →
     [cloudwatch/log-insights.md](references/cloudwatch/log-insights.md), metrics →
     [cloudwatch/metrics.md](references/cloudwatch/metrics.md) (classic) or
     [cloudwatch/promql.md](references/cloudwatch/promql.md) (OTel / PromQL). If the customer explicitly asked
     for Omni and has no Space, that is a first-time setup — see step 4.
   - The probe itself errors ("not yet supported", unknown service, endpoint does not
     resolve) → the CLI/SDK model in use lacks `cloudwatchomni`. That is **not** evidence
     Omni is absent and must not be reported as "Omni is unavailable". The customer's
     installed AWS CLI/SDK most likely predates the service. If the request carried
     **any** Omni signal, give the customer the upgrade command to run (AWS CLI v2
     reinstall or `brew upgrade awscli`; `pip install -U boto3 botocore`) and have them
     re-run `aws cloudwatchomni list-domains` — exact steps in
     [programmatic-access.md](references/cloudwatch-omni/programmatic-access.md). **Never
     run a package-manager upgrade or installer on the host yourself** (`brew`, `pip
     install -U`, `.pkg`/MSI); it mutates the customer's machine beyond the request and
     can break unrelated tooling — hand over the command and continue with the guidance.
     Never substitute a CloudWatch or X-Ray command for an Omni request. If the request
     carried **no** Omni signal, do not block on the upgrade. When you are already going
     back to the customer for missing inputs (for example an alert's threshold and
     period), ask which product they want in that same question: say the Space probe could
     not run on this CLI, describe both options, and build neither until they answer. When
     the request is fully specified or says not to ask, proceed on the CloudWatch path (the
     pre-Omni default) and mention the upgrade only in passing.
   - Still inconclusive → ask the customer.
4. **First-time setup, on EITHER product** → **STOP and route to the
   `setting-up-cloudwatch-observability` skill.** This skill covers a service or Space that
   already reports and holds no onboarding procedure for either product, so there is nothing
   here to fall back on: not Omni setup (creating a Domain or Space, granting access,
   ingestion, forwarding, Slack, instrumenting an app or AI agent for a Space) and not
   CloudWatch setup (**onboarding a service to Application Signals** — ADOT
   auto-instrumentation, the `amazon-cloudwatch-observability` add-on, monitored service,
   ServiceEvents, CI/CD metadata, the per-platform enablement guides). Any
   instrumentation / ADOT / collector request is a setup request either way; the setup skill
   owns the product decision too, so hand the whole request over rather than probing
   `list-spaces` yourself. Application Signals **once it is reporting** — service map,
   alarms on its metrics, Dynamic Instrumentation debugging — belongs here.

**Under-specified alert requests:** When an alert or alarm request names what to watch (a
symptom or a service) but not the inputs it needs — the threshold value and the evaluation
period — ask for those rather than inventing them. Notifications are optional (per
alerts.md), so ask for a notification destination only if the user wants to be notified.
This holds on both paths (an Omni alert or a CloudWatch alarm).

**Under-specified dashboard requests:** When a dashboard request names what to show but not
which metrics, panels, or layout, ground those against the data and confirm the panel set
rather than inventing panels; a dashboard has no threshold, period, or notification. For ANY
dashboard authoring/save request, also open [dashboards.md](references/cloudwatch-omni/dashboards.md)
and surface its "Facts you MUST surface when building or saving an Omni dashboard" checklist
(see "Must-state checklists" below). Which signals or panels a named resource
type needs is a Step 0.5 catalog question, not a dashboards-file question.

### Step 0.5 — Service-health investigation (routing)

A large share of real questions are phrased as an operator symptom, not as a tool: "is my
`<service>` throttled / slow / erroring / unhealthy," "which of my `<service>`s are
`<symptom>`," "what's the health of my `<service>`," "what does `<service>` depend on and
which is broken," "what signals / what should be on a dashboard or view for `<service>`."
These are **observability-data questions. Start from the telemetry**, and answer with the
*methodology* (the correct signals, aggregation, scoping, and caveats) even when you also
pull live numbers and even when no matching resource exists in the account.
Telemetry shows the symptom. The cause is often a configured value, so when the question is
why something fails, also read the configuration of the resources involved, for example an
API Gateway integration timeout, an SQS visibility timeout, or a Lambda timeout or event
source mapping. A read-only or "logs only" role can usually still call these Get and
Describe APIs. Make the call and report AccessDenied if it happens.

Route by the symptom, then **open the reference and surface every applicable item in its
"facts you MUST surface" checklist** — the checklist is the output contract, and it lives
in the reference file, not here:

- A **metric symptom about one AWS service** (throttling, latency, error rate, restarts,
  saturation, "what signals should it get", which signals or panels a named resource type
  needs on a dashboard or view) → [cloudwatch/promql.md](references/cloudwatch/promql.md).
  Open its **"Service-health question — facts you MUST surface"** section and surface every
  applicable item. Dashboard or view wording does not send this to either dashboards file
  (neither carries the signal facts) nor to rule 3's probe — it is a content question.
- **"What does `<service>` depend on / what's broken downstream" / blast radius / who is
  affected / which direction do I walk the graph / what do `CALLS`, `ACCESSES`, `RUNS_ON`
  mean** → [context-graph.md](references/cloudwatch-omni/context-graph.md). Open its
  **"Dependency / blast-radius question — facts you MUST surface"** section and surface
  every applicable item. A slowness or error symptom phrased in terms of the graph,
  dependencies, or edge types routes here, not to the metric bullet above.
- **A health VERDICT for a service ("is `<service>` healthy", "health summary of
  `<service>`") or a dependency map WITH ROLES ("what does `<service>` depend on and what
  role does each play", "which services call `<service>`")** →
  [service-health.md](references/cloudwatch-omni/service-health.md).
  Open its **"Service health & dependency question — facts you MUST surface"** section and
  surface every applicable item — it owns the combined verdict and the role-labelled
  dependency map, and defers the per-resource signal catalog and blast radius elsewhere. A
  bare single-service metric symptom, or a "what signals / panels does `<resource type>`
  need" or fleet-health-**view** ask, routes to the PromQL bullet above; a pure
  blast-radius / direction / edge-semantics question routes to the context-graph bullet.
- **System status, a root-cause / triage symptom, or a past incident** — "is anything
  wrong right now?", "what's wrong with `<service>`", "why is `<service>` slow or erroring",
  "what changed since `<time>`", "users reported errors between X and Y — which service is
  the single most likely root cause", "which of my agent's tools is failing or slow", or any
  mention of observations or anomalies
  (a *cause* ask, not a single-signal health verdict or a dependency list) →
  [intelligence.md](references/cloudwatch-omni/intelligence.md): start from Omni Intelligence
  observations and their anomalies, then use the context graph and queries to confirm, and
  offer feedback on how well the observations helped, sending each entry only with the user's
  consent. Its own "Scope and neighbours" section
  states which asks it hands back to the bullets above.
- **Individual slow or failing spans / traces** ("slowest spans for `<service>`", "which
  traces failed") are trace **SQL**, not a metric aggregate →
  [query/sql-logs-traces.md](references/cloudwatch-omni/query/sql-logs-traces.md). Open its
  **"Span Duration"** and **"Finding failed spans"** sections and state every item in their
  must-state callouts — a request about a service's latency or error *rate* (an aggregate
  signal) is the PromQL bullet above instead.
- **A symptom of an AI agent's Amazon Bedrock AgentCore resource** ("is my agent's memory
  slow", "which Gateway tool is failing or throttled", "why did the Gateway deny this tool
  call", "why is the browser call timing out") →
  [query/agentcore-resources.md](references/cloudwatch-omni/query/agentcore-resources.md).
  That file starts from the agent's traces, which hold both the agent's call and the
  resource's own span, and says when the vended `AWS/Bedrock-AgentCore` metrics come in.
- **A failure being investigated from logs** ("is this only failing for X?", "how many
  errors?", "what is the root cause?") → load the `aws-investigation` skill and read its
  `references/completeness-and-root-cause.md`. Read every page and every scope before
  counting, and check the root cause against every fact before reporting it.

### Must-state checklists — the output contract

Six Omni tasks carry a checklist the **answer text** must carry, not just the plan. Open the
reference, read the named section in full (not a keyword search over the file), and surface
every item relevant to the request; the reference holds the per-item detail and is the source
of truth, so do not restate it here.

| Task | Open | Section to surface |
|---|---|---|
| Authoring or advising on an Omni **alert** | [alerts.md](references/cloudwatch-omni/alerts.md) | "Facts you MUST surface when authoring an alert" |
| Scoring traces, choosing an evaluator, reading stored scores, online/continuous evaluation, evaluation datasets, turning scores into agent changes | [agent-evaluation.md](references/cloudwatch-omni/agent-evaluation.md) | every **"tell the user ALL of this"** callout |
| Exploring **traces** — one trace by id, comparing runs, finding traces by their spans, slowest traces, trace fields, agent sessions, token cost, what changed between two windows | [query/trace-exploration.md](references/cloudwatch-omni/query/trace-exploration.md) | every **"state … in the answer"** callout |
| The **AgentCore resources** an agent calls — which ones it uses, which agents use one, a slow, failing or throttled resource, a Gateway policy decision, a Memory retrieval | [query/agentcore-resources.md](references/cloudwatch-omni/query/agentcore-resources.md) | every **"state ALL of this in the answer"** callout |
| Authoring, saving, reading back, or debugging an Omni **dashboard** | [dashboards.md](references/cloudwatch-omni/dashboards.md) | "Facts you MUST surface when building or saving an Omni dashboard" |
| Investigating an incident — status, triage, root cause, a past incident, how to start, sending feedback on Omni's findings | [intelligence.md](references/cloudwatch-omni/intelligence.md) | "Investigation question — facts you MUST surface" |
| Explaining an **experiment** run's verdict, or comparing runs | [experiments.md](references/cloudwatch-omni/experiments.md) | every **"tell the user ALL of this"** callout |

## Routing — CloudWatch (`references/cloudwatch/`)

| User need | Action |
|-----------|--------|
| Enabling/onboarding a service to Application Signals (auto-instrumentation, the `amazon-cloudwatch-observability` add-on, monitored service), propagating ServiceEvents git/deployment metadata through CI/CD, or the per-platform × per-language enablement steps | **STOP** — this is first-time CloudWatch setup and no reference here covers it. Route to the **`setting-up-cloudwatch-observability`** skill |
| Writing or running Log Insights queries (pipe-delimited syntax: fields, filter, stats, sort, parse, display) | Read [log-insights.md](references/cloudwatch/log-insights.md), starting with "Before you run a query". If StartQuery rejects the window as before the log group's creation time, read the same window with FilterLogEvents. See Known issues 11 there |
| Configuring alarms (metric, PromQL, composite, anomaly) | Read [alarms.md](references/cloudwatch/alarms.md); for a PromQL alarm, write the query per [promql.md](references/cloudwatch/promql.md). For an Omni **alert**, see the Omni table |
| Publishing **classic** custom metrics (`PutMetricData`, EMF), metric filters, metric math | Read [metrics.md](references/cloudwatch/metrics.md) |
| Code-level performance from **CloudWatch Profiles** — which services are profiled, where a service spends CPU, wall time, memory or lock time, which function regressed after a deploy, a spike or memory growth, the CPU of one slow trace, how hot the code of a change is, profiling access errors (403/404) or setting a service up to send profiles | Read [profiles.md](references/cloudwatch/profiles.md) and state every item in its "Facts you MUST surface" section. Use the Profiles functions of the AWS MCP Server's `aws_cloudwatch` capability (`list_profiled_services`, `analyze_profile`, `profile_timeline`, and `query_profiles_api` as a last resort), not the CloudWatch MCP server; never hand-sign `querier.v1` requests when the functions are available |
| **OpenTelemetry metrics** — classic vs OTel, sending metrics over OTLP, why a metric is not PromQL-queryable, enabling OTel enrichment of vended metrics, migrating from `PutMetricData`/EMF | Read [otel-metrics.md](references/cloudwatch/otel-metrics.md). Deploying a collector or instrumenting an app from scratch is the setup skill's job |
| **Query metrics with PromQL** — the Prometheus-compatible API and CloudWatch MCP PromQL tools, which metric answers which symptom per AWS service, why a metric is missing, gauge vs counter vs delta vs histogram | Read [promql.md](references/cloudwatch/promql.md). OTel metrics are PromQL, never SQL, and a read needs no probe (Step 0, rule 3). There is no SDK operation or CLI subcommand for it; requests are SigV4-signed with service `monitoring`, or go through the CloudWatch MCP server's `execute_promql_query` (instant) and `execute_promql_range_query` (range) tools |
| X-Ray / ADOT tracing **behaviour** — X-Ray-SDK-vs-ADOT choice, trace and segment structure, annotations vs metadata, sampling rules, collector pipeline config, X-Ray→OTel migration traps | Read [tracing.md](references/cloudwatch/tracing.md). Onboarding an un-instrumented service is the setup skill's job (see the first row) |
| Building CloudWatch dashboards (widget mechanics; which signals a given AWS service needs is Step 0.5) | Read [dashboards.md](references/cloudwatch/dashboards.md) |
| Debugging observability issues | Read [troubleshooting.md](references/cloudwatch/troubleshooting.md) — starts with the 5 most common fixes |
| Investigating a failure from logs: whether it affects one entity or the whole fleet, counts/totals/"no evidence of X", or deciding and reporting the root cause | Load the `aws-investigation` skill — completeness and scope first (`references/completeness-and-root-cause.md`), then root-cause analysis and the closing checklist |
| Debugging canary failures | Read [synthetics.md](references/cloudwatch/synthetics.md) — see Common failures table |
| CloudTrail operational auditing, including auditing metric publishing, OTLP ingestion, and PromQL queries | Read [cloudtrail.md](references/cloudwatch/cloudtrail.md) |
| Setting up Lambda monitoring with CDK | Use [alarm-template.ts](assets/cloudwatch/alarm-template.ts) as a starting point |
| Creating synthetic canaries | Read [synthetics.md](references/cloudwatch/synthetics.md) |
| Configuring ADOT collector | Use [otel-config.yaml](assets/cloudwatch/otel-config.yaml) as a starting point |
| Debugging a running service with breakpoints/snapshots — Dynamic Instrumentation (**modifies live services and captures live data**) | Read [dynamic-instrumentation.md](references/cloudwatch/dynamic-instrumentation.md) in full before acting. Confirm with the user before any create/delete, and narrate before significant actions: observation → hypothesis → proposed action → expected result. Source inspection alone identifies hypotheses, not confirmed root causes; keep suspected causes tentative until runtime evidence confirms them. |

## Routing — CloudWatch Omni (`references/cloudwatch-omni/`)

Rows that **act on live Space data** assume Step 0 found a Space. Knowledge questions are
answered from the file directly.

| User need | Action |
|-----------|--------|
| **Concepts.** What Omni is, what a Domain / Space / Dataset / grant / profile / view / alert / context graph is, whether a feature is Omni or CloudWatch, where setup starts | Read [concepts.md](references/cloudwatch-omni/concepts.md) |
| **Query logs or traces** — SQL (`SELECT … FROM logs.default / traces.default / default`), field access, schema discovery, slowest / failed spans (`durationNano`, `status.code`), TABLESAMPLE, how much a query will scan or cost before running it (`EXPLAIN (ESTIMATE)`, dry run, is this query expensive, turning an estimate into a price), translating a CloudWatch Logs Insights `parse` query to SQL or extracting fields from unstructured `@message` text (glob, regex, `multi`, logfmt, CSV, JSON keys inside a parsed field), comparing log patterns between two time windows (CloudWatch Logs Insights `diff`, what changed since a deploy, is this error new, previous day / week) | Read [query/sql-logs-traces.md](references/cloudwatch-omni/query/sql-logs-traces.md). For slowest or failed spans, state every item in its "Span Duration" / "Finding failed spans" must-state callouts, even when the live result is empty. For a scan-size or cost question, open its "Estimating Scan Volume" section before answering. For a parse-translation question, open its "Translating CWL Insights `parse` to SQL" section. For a `diff` or window-comparison question, open its "Comparing two time windows (CWL Insights `diff`)" section. For one deployment environment, also read [query/trace-exploration.md](references/cloudwatch-omni/query/trace-exploration.md) §4 |
| **Explore traces** — open one trace by id (where the time went, why it failed, span tree, inputs/outputs, tokens), compare two runs, why a trace scored badly, find traces by their spans (tool calls per trace, a repeated tool, failed tool calls, confirming an Omni Intelligence anomaly on an agent tool from its spans), the slowest traces today, scoping any of these to one deployment environment (prod, staging), what fields a trace carries, list or walk an agent's sessions (a looping session), token cost, guardrail or deploy questions, what changed (agent, model or downstream) | Read [query/trace-exploration.md](references/cloudwatch-omni/query/trace-exploration.md) for the trace recipes and agent-span attributes, with [query/sql-logs-traces.md](references/cloudwatch-omni/query/sql-logs-traces.md) for the SQL itself |
| **AgentCore resources an agent calls** — which Amazon Bedrock AgentCore resources (Memory, Gateway, Browser, Code Interpreter, Runtime) an agent uses, or which agents use one; a slow, failing or throttled resource; a Gateway policy allow or deny on a tool call; what a Memory retrieval returned; a Runtime invoke error; a resource's name from the id in a span | Read [query/agentcore-resources.md](references/cloudwatch-omni/query/agentcore-resources.md) and state every applicable item in its "state ALL of this in the answer" callouts, with [query/sql-logs-traces.md](references/cloudwatch-omni/query/sql-logs-traces.md) for the SQL itself. Creating or configuring an AgentCore resource is not covered by this skill; turning on a resource's tracing is setup |
| **A span, trace, or log record supplied in the prompt** — "I have this span open, what errors are in it", a pasted telemetry object | Read the **"Reading a span or trace you already have"** section of [query/sql-logs-traces.md](references/cloudwatch-omni/query/sql-logs-traces.md). Answer from the object's own fields; do not probe, query, or ask the user to fetch it |
| **Query metrics** — PromQL, which metric answers which symptom per AWS service, why a metric is missing, gauge vs counter, a metric query rejected by `StartTelemetryQuery` | Read [cloudwatch/promql.md](references/cloudwatch/promql.md), and [query/promql-metrics.md](references/cloudwatch-omni/query/promql-metrics.md) for PromQL in Omni panels and alerts. Metrics are PromQL, never SQL; run them directly through the CloudWatch Prometheus-compatible API (`monitoring` endpoint) or the CloudWatch MCP server's PromQL tools, not through `StartTelemetryQuery` |
| **Views** — create, manage, or query named reusable SQL (`FROM view.<name>`) | Read [query/views.md](references/cloudwatch-omni/query/views.md) |
| **Dashboards in Omni** — compose, ground panel queries, author `panels[]`, lay out the grid, the API save semantics (an unknown root- or panel-level key, a missing `type`/`layout`, or a bad variant is REJECTED at save with a 400 ValidationException; a bad enum VALUE, `x+w>60`, or an unknown key inside `config` saves 200 and fails or is ignored at render; validate before save), fix an empty or blank panel, the `*OmniDashboard` APIs | Read [dashboards.md](references/cloudwatch-omni/dashboards.md) |
| **Alerts in Omni** — any mention of an Omni **alert**, `CreateAlert` / `GetAlert` / `ListAlerts` / `UpdateAlert` / `DeleteAlert`, a `profileId`, an alert ARN, or how alerts differ from alarms; create, tune, tag, list, delete; notifications | Read [alerts.md](references/cloudwatch-omni/alerts.md). The alert API is real and first-class — do NOT redirect to CloudWatch alarms. For CloudWatch alarms when Omni is not enabled, read [cloudwatch/alarms.md](references/cloudwatch/alarms.md) |
| **Self-hosted LLM inference** — a vLLM, SGLang, KServe, or Ray Serve model server on GPUs: high time to first token or inter-token latency, low tokens/s, requests queueing or rejected, KV-cache pressure or preemptions, GPU efficiency, which inference workloads have problems, restart or OOM-kill cycles, blocked rollouts | Read [ai-inference-diagnosis.md](references/cloudwatch-omni/ai-inference-diagnosis.md). Use it rather than Omni Intelligence when the slow or failing service is an LLM model server. If the workload has no engine or GPU metrics yet (confirm they are absent, not renamed or stale), that is first-time setup: for vLLM on ECS or EKS route to **`setting-up-cloudwatch-observability`**; for other engines the file says what to do |
| **Omni Intelligence** — is anything wrong right now, status of a service, why is a service slow or erroring, an AI agent's failing or slow tool, what caused an incident between two times, root cause, past incidents, observations, anomalies, `ListObservations`, `ListAnomalies`, sending feedback on Omni's findings (`SubmitFeedback`) | Read [intelligence.md](references/cloudwatch-omni/intelligence.md); it links to the context graph for cause-vs-impact questions. `ListObservations`, `ListAnomalies`, and `GetContextGraph` are the public CloudWatch Omni read operations it teaches (`aws cloudwatchomni list-observations` / `list-anomalies` / `get-context-graph`), with the Intelligence console view as a human-readable cross-check. It consults the intelligence layer, localizes on the context graph, confirms with telemetry, names one root-cause service, and offers feedback, sent with `SubmitFeedback` only on the user's yes. For a health verdict or dependency roles with no single-cause ask, use [service-health.md](references/cloudwatch-omni/service-health.md); for pure dependency / blast-radius topology and graph traversal, use [context-graph.md](references/cloudwatch-omni/context-graph.md) |
| **Context graph** — why is service X slow or failing, what depends on it, upstream/downstream, which direction to walk, edge types `CALLS` / `ACCESSES` / `RUNS_ON`, blast radius, walking from an observation or anomaly to a root cause, `GetContextGraph` | Read [context-graph.md](references/cloudwatch-omni/context-graph.md) and state every applicable item in its "facts you MUST surface" section |
| **Service health & dependency analysis** — is `<service>` healthy, health summary, what does `<service>` depend on and what ROLE does each play (caller / callee / datastore / runs-on), which services call it | Read [service-health.md](references/cloudwatch-omni/service-health.md) and state every applicable item in its "facts you MUST surface" section. It grounds the verdict in the context graph + RED/USE metrics + alarm state; for the resource-specific signal catalog and query mechanics it defers to [cloudwatch/promql.md](references/cloudwatch/promql.md) (§5 per-service catalog), [query/sql-logs-traces.md](references/cloudwatch-omni/query/sql-logs-traces.md), and [alerts.md](references/cloudwatch-omni/alerts.md), for traversal and blast radius to [context-graph.md](references/cloudwatch-omni/context-graph.md). A "what signals / panels does `<resource type>` need" or fleet-health-view ask goes to cloudwatch/promql.md, not here |
| **Agent evaluation** — score traces on demand, choose an evaluator, read back stored `gen_ai.evaluation.*` scores ("which evaluators are doing worst", "which online evaluators are unhealthy / underperforming"), build datasets from traces, set up online evaluation (including for one deployment environment, such as prod only), compare scores across environments, author a custom evaluator, audit whether an agent's traces are flowing, monitor quality, root-cause a quality regression, recommend prompt or tool-description changes from scores, verify a change against a baseline | Read [agent-evaluation.md](references/cloudwatch-omni/agent-evaluation.md) and state every applicable item in its "tell the user ALL of this" callouts |
| **Experiments (agent quality gates)** — an experiment or run, `experimentId` / `runId`, **reporting scores you already have (a file, your own eval code) as a run of an experiment**, "did run X pass" against a rule, why a run or a CI quality gate failed, a verdict (`PASSED` / `FAILED` / `DID_NOT_FINISH`), comparing experiment runs or endpoints ("is staging as good as production", "did the latest release regress"), "is anything running", "run it again", a run stuck `RUNNING`, deleting an experiment, "delete this run", "change the experiment's role, log groups or description", setting an experiment's baseline run, gating a pull request on agent quality, proposing an agent or prompt fix from a run's failing cases, the `aws cloudwatchomni` Experiments operations, experiment rules | Read [experiments.md](references/cloudwatch-omni/experiments.md) and state every item in its "tell the user ALL of this" callouts. Report the service's verdict; never compute one: whether a run passes a rule is the service's answer after the run is reported, never yours from the scores. **Never run an Experiments write (create, start a hosted run, report results, complete a run, stop, delete an experiment or run, update) in the turn that asks for it, even a direct "delete X" or "report these scores": that is the request, not the confirmation.** Name it and its current state, say what will happen, ask the user to confirm, and end the reply. Only when an experiment, run, verdict or CI quality gate is involved: scoring individual traces, online evaluation, datasets, and a prompt or agent change measured without an experiment (change, re-run, compare) stay in agent-evaluation.md |
| **Programmatic access** — "is there an API or SDK for Omni", calling Omni from code, CI, IaC, or an AI coding agent | Read [programmatic-access.md](references/cloudwatch-omni/programmatic-access.md). Omni has a real public SigV4 API; never answer that it has none, never substitute the CloudWatch or X-Ray CLI/SDK, and answer without probing for a Space. Endpoint `cloudwatch-omni.<region>.api.aws`, never `.amazonaws.com`; client `cloudwatchomni`, no hyphen. Give both authorization classes: a grant-mediated caller needs a matching grant or is denied; a direct IAM caller with none is not denied by the Space — its own IAM policy decides |
| **AWS DevOps Agent** — Investigations reports it is not connected, connecting it to a Space, or running, following, or chatting with an investigation | Connecting is first-time setup: route to the **`setting-up-cloudwatch-observability`** skill. In the Omni web app an investigation starts from a thread, `/investigation new <description>`, or a firing alert's **Investigate** action. Driving the DevOps Agent itself (starting, following, or chatting with investigations from a coding agent) belongs to its dedicated **`aws-agents-for-devsecops`** plugin; point there and do not reconstruct that workflow or invent `aidevops` calls |
| **Who has access to a Space**, granting or revoking access, access profiles, creating a Space or Domain, ingestion, forwarding, Slack, Azure, instrumenting an app or AI agent, **enabling or configuring Omni Intelligence** (turning it on or off with `intelligenceEnabled` and its customer-managed KMS key, both via `get-` / `put-intelligence-configuration`, adding or changing integrations, and their IAM and errors) — and, on the CloudWatch side, onboarding a service to Application Signals | Route to the **`setting-up-cloudwatch-observability`** skill. If it is not installed locally, load it with the AWS MCP `retrieve_skill` tool (`skill_name: setting-up-cloudwatch-observability`; pass `file` for a reference it cites) |
| Spans multiple areas | Read the most specific reference first, then consult others as needed |

## Files

### `references/cloudwatch/`

| File | Content |
|------|---------|
| [alarms.md](references/cloudwatch/alarms.md) | Metric, PromQL, composite, anomaly detection alarms — configuration, constraints, recommended defaults |
| [log-insights.md](references/cloudwatch/log-insights.md) | Complete query syntax, commands, functions, known issues, reusable query library |
| [metrics.md](references/cloudwatch/metrics.md) | Classic custom metrics, EMF spec, metric filters, metric math, high-resolution, retention |
| [otel-metrics.md](references/cloudwatch/otel-metrics.md) | OpenTelemetry metrics — classic vs OTel, OTLP ingestion traps (endpoint and signing, HTTP only, `awsemf` produces classic metrics, partial rejection), histograms, OTel enrichment of vended metrics |
| [promql.md](references/cloudwatch/promql.md) | PromQL over CloudWatch OTel metrics — where it runs, what is queryable, discovery endpoints, `@`-label conventions, `__name__` matcher, gauge/counter/delta/histogram reads, running queries through the Prometheus-compatible API and MCP tools, per-AWS-service metric catalog and service-health checklist, empty results |
| [tracing.md](references/cloudwatch/tracing.md) | X-Ray → ADOT migration, sampling rules, annotations vs metadata, collector config |
| [dashboards.md](references/cloudwatch/dashboards.md) | Widget types, cross-account/region, dynamic labels, sharing |
| [troubleshooting.md](references/cloudwatch/troubleshooting.md) | Error → cause → fix for all observability services |
| [cloudtrail.md](references/cloudwatch/cloudtrail.md) | Operational auditing, event types, CloudWatch's own data events (`AWS::CloudWatch::Metric` vs `AWS::CloudWatch::Dataset`), S3+Athena queries |
| [synthetics.md](references/cloudwatch/synthetics.md) | Canary runtime/blueprint constraints, VPC networking, common failures |
| [dynamic-instrumentation.md](references/cloudwatch/dynamic-instrumentation.md) | Dynamic Instrumentation debugging loop — breakpoints/probes on live code, snapshot capture + correlation analysis, create/delete gating, snapshot PII handling. Runs via `scripts/cloudwatch/di_instrumentation.py` + `scripts/cloudwatch/di_snapshots.py`; details in `dynamic-instrumentation/` |
| [profiles.md](references/cloudwatch/profiles.md) | CloudWatch Profiles — the AWS MCP `aws_cloudwatch` Profiles functions (`list_profiled_services`, `analyze_profile`, `profile_timeline`, and `query_profiles_api` as a last resort), nine guided workflows (setup, hotspots, all services, regression, spike or outlier pod, memory, slow trace, health check, cost of a code change), reading self/total/attributed values, profile types and units, limits, access and IAM |
| [alarm-template.ts](assets/cloudwatch/alarm-template.ts) | Best-practice CDK Lambda monitoring (alarms + dashboard) |
| [otel-config.yaml](assets/cloudwatch/otel-config.yaml) | ADOT collector config for X-Ray traces + CloudWatch EMF (classic) metrics |

**Not here, by design:** Application Signals onboarding (the enablement procedure, the
ServiceEvents CI/CD chain, the 16 per-platform guides) is first-time setup and lives in
**`setting-up-cloudwatch-observability`**. Do not reconstruct it here from memory; route.

### `references/cloudwatch-omni/`

| File | Content |
|------|---------|
| [concepts.md](references/cloudwatch-omni/concepts.md) | What Omni is and is not; glossary (Domain, Space, Dataset, grant, profile, view, alert, dashboard, context graph, evaluator); Omni-vs-CloudWatch feature-equivalence matrix; how to tell which product the customer means; the setup sequence and where it lives |
| [context-graph.md](references/cloudwatch-omni/context-graph.md) | The service/resource topology Omni builds from traces and metrics; `GetContextGraph` request/response and CLI; reading upstream vs downstream and blast radius; walking from an observation or anomaly hop-by-hop to a root cause, then pivoting to queries |
| [intelligence.md](references/cloudwatch-omni/intelligence.md) | Omni Intelligence — the observation and anomaly operations and data model, `ListObservations` / `ListAnomalies` inputs and filters, `GetContextGraph` with observations, AI agent anomalies, answering status, troubleshooting, root-cause and past-incident questions, sending feedback (`SubmitFeedback`: when, the JSON schema and scores, the CLI call, size limit, failures), the 404-vs-403-vs-local error rule (owned by context-graph.md), cost and performance guardrails, and the empty-result/stale-observation gotchas |
| [service-health.md](references/cloudwatch-omni/service-health.md) | Service health verdict and dependency analysis — dependency map with roles (caller/callee/datastore/runs-on), the multi-signal HEALTHY/DEGRADED/DOWN verdict (RED for services, USE for resources, alarm state), and how to build the checks from a node's `includeMetadata` selectors. Ties together context-graph, cloudwatch/promql, sql-logs-traces, and alerts rather than duplicating them — defers traversal and blast radius to context-graph and the resource-specific signal catalog to cloudwatch/promql §5 |
| [ai-inference-diagnosis.md](references/cloudwatch-omni/ai-inference-diagnosis.md) | Diagnosing self-hosted LLM inference (vLLM, SGLang, KServe, Ray Serve) on GPUs — scope and load model, telemetry validation, fleet triage, request-path and roofline reasoning, disaggregated prefill/decode, diagnostic patterns as hypotheses, refuting the diagnosis, and the verdict format |
| [programmatic-access.md](references/cloudwatch-omni/programmatic-access.md) | The public SigV4 API (`cloudwatch-omni` endpoint prefix, `cloudwatch` signing name), how access grants authorize a programmatic caller, CLI/SDK access (and why an unsupported-service error is a client-version issue), CloudFormation/CDK, AI coding agents, and the wrong answers to avoid |
| [query/sql-logs-traces.md](references/cloudwatch-omni/query/sql-logs-traces.md) | SQL over logs and traces — table addressing, required time range, system fields, field access and quoting, schema discovery, supported operations, functions, common patterns (including `durationNano` span duration), constraints, TABLESAMPLE, scan-volume estimates (`EXPLAIN (ESTIMATE)`), translating CWL Insights `parse` (glob, regex, logfmt, CSV, `json field=`) to SQL, comparing log patterns across two time windows (CWL Insights `diff`) |
| [query/promql-metrics.md](references/cloudwatch-omni/query/promql-metrics.md) | PromQL in Omni — metrics are PromQL, not SQL (no `metrics.default` table, and `StartTelemetryQuery` serves no metric reads; a latency or error signal asked for in SQL also gets the span SQL over `traces.default`), panel and alert syntax (`queryLanguage`, `language: PROMQL`, threshold outside the expression), metric discovery, Omni-specific errors; the PromQL itself is in cloudwatch/promql.md |
| [query/trace-exploration.md](references/cloudwatch-omni/query/trace-exploration.md) | Working with whole traces on `traces.default` — span fields and AI-agent span attributes (span role, tool name, input/output, token usage), fetching one trace in the right window, time breakdown and self-time, failure analysis with exception events, comparing runs, tying a bad evaluation score to spans, tool-call and repeated-tool patterns, trace-level latency and "today", scoping to one deployment environment (`deployment.environment.name` on the resource, then the span; listing values first; matching traces by their agent spans), field discovery for traces, reporting, agent sessions, walking a session, token cost, signals the spans may not record, before/after comparison by layer |
| [query/agentcore-resources.md](references/cloudwatch-omni/query/agentcore-resources.md) | The Amazon Bedrock AgentCore resources (Memory, Gateway, Browser, Code Interpreter, Runtime) in an agent's traces — the agent's call vs the resource's own span and which latency each is, one query for the resources an agent uses per side and operation, which agents use a resource, diagnosing slow, failing, throttled, policy-refused, Memory and Runtime symptoms, names from ids with the read-only `get-*` calls, vended metrics, and when a resource's own spans are missing |
| [query/views.md](references/cloudwatch-omni/query/views.md) | Named SQL views: CreateView / UpdateView / DeleteView / ListViews, `FROM view.<name>`, naming and definition rules, composition patterns |
| [dashboards.md](references/cloudwatch-omni/dashboards.md) | Omni dashboards — composition recipes, grounding panel queries, the `panels[]` body and panel types, visualizations, the 60-column grid, the API save semantics (unknown root/panel keys are rejected 400; unknown keys inside `config` save 200 and are ignored at render; validate before save), troubleshooting empty/blank panels, the Create/Get/List/Update/DeleteOmniDashboard APIs, archetype templates |
| [alerts.md](references/cloudwatch-omni/alerts.md) | Omni alerts — alert vs alarm, evaluation (FIELD_VALUE / COUNT_OF_RESULTS, contributors), states and no-data treatment, notification rules, step-by-step create / update / delete / tag / fetch, and the alert APIs |
| [agent-evaluation.md](references/cloudwatch-omni/agent-evaluation.md) | Agent-quality evaluation on OTel traces — instrumentation health audit, evaluator selection, on-demand scoring, online evaluation (including an environment rule filter), custom evaluators, datasets from traces, reading back stored `gen_ai.evaluation.*` scores (retrieval plan + SQL mechanics, scores by deployment environment), and turning scores into changes (monitoring, regressions, evaluator drills, golden datasets, change and re-run). Uses `scripts/cloudwatch-omni/evaluate_traces.py` and `scripts/cloudwatch-omni/capture_dataset_from_traces.py` |
| [experiments.md](references/cloudwatch-omni/experiments.md) | Experiments — experiment vs run, reported vs hosted runs, rules and the service-computed verdict, explaining a failed gate, comparing runs, stopping a run, deleting an experiment or a run, updating an experiment and its baseline run, gating CI with a hosted or reported run and the job's exit codes, permissions and the results log group, errors, from a failed run to a reviewed change verified by a new run |
