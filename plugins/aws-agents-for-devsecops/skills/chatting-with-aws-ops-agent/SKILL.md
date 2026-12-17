---
name: chatting-with-aws-ops-agent
description: >-
  Have a fast, conversational analysis with the AWS Ops Agent. Use for cost
  optimization, architecture review, topology mapping, knowledge / runbook
  discovery, security audits, dependency questions, and quick diagnostics —
  anything that needs a 5-30 second answer rather than a 5-8 minute deep
  investigation. Trigger words include cost, optimize, review, architecture,
  topology, what runbooks, show me, compare, audit, what if.
---

# Chat with the AWS Ops Agent

> **AgentSpace routing (SigV4 only):** If `list_agent_spaces` is available in your tool list and the multi-space orchestration skill has NOT been invoked yet this session, invoke it first to determine which `agent_space_id` to use. Then pass `agent_space_id` on all tool calls below. For bearer token auth this is unnecessary — the token is already scoped to one space.

Chat is the **default**. It's instant, conversational, and the agent retains full context within an `executionId`. Only escalate to `investigating-incidents-with-aws-ops-agent` when the user describes an incident or the agent itself suggests deeper analysis is warranted.

## How to send messages

**Primary — use the `chat` tool:**

```
aws_ops_agent__chat(message="What's causing the 503 errors on checkout-service?")
→ {"executionId": "uuid", "answer": "Based on my analysis..."}
```

One call, full answer. No session setup needed — the tool handles CreateChat + SendMessage + response parsing internally.

**For follow-up messages in the same conversation**, use `send_message` with the `execution_id` from the first response:

```
aws_ops_agent__send_message(
    execution_id="<executionId from chat response>",
    content="What about the upstream dependency?"
)
→ "The upstream service shows..."
```

The agent retains full context within an `executionId`. Reuse it for follow-ups — don't call `chat` again for the same conversation.

**For browsing previous conversations:**

```
aws_ops_agent__list_chats()
→ {"chats": [...]}
```

## Injecting local context

Pack local workspace knowledge into the `message` parameter. This is the killer feature — the Ops Agent knows your AWS cloud; you know the user's local workspace.

```
aws_ops_agent__chat(message="""[Local Context]
Service: checkout-service (from package.json)
Last deploy: commit abc1234 — 2h ago
CDK Stack: lib/checkout-stack.ts — ECS Fargate behind ALB
Error: ConnectionError upstream connect error

[Question]
What's causing the 503 errors on the checkout-service?""")
```

Tailor by intent:

- **Cost questions** — include IaC files (CDK / CFN / Terraform), instance types, scaling policies
- **Architecture review** — IaC files + dependency manifest + public API surface
- **Topology mapping** — service name + key resources (cluster, ALB, RDS instance)
- **Knowledge / runbook discovery** — no local context needed, just ask
- **Quick diagnostics** — alarm/metric/error + `git log --oneline -10`

## Using the agent's memories

The Ops Agent keeps **memories**: Markdown facts it has learned or been told about your AgentSpace, such as recurring root causes, environment quirks, service topology, or how your team likes answers. They live in **memory stores** grouped by topic. The agent reads the memories that match a task on its own, server-side, so there is no memory tool to call. You work with memories *through* `chat`, in two directions.

**Recall: pull what the agent already knows.** The agent already reads matching memories on every call, so you don't need a recall step for a routine question. Add one when you're starting on an unfamiliar service or doing a knowledge lookup, to surface what the agent holds before you dig in:

```
aws_ops_agent__chat(message="What do you already know about checkout-service — recurring alarms, known quirks, and runbooks?")
```

For the "knowledge / runbook discovery" intent, this *is* the query: the answer draws on what the agent has stored for the space.

**Remember: persist a durable fact.** A fact the user has confirmed (a resolved root cause, a confirmed quirk, a naming fact, a team preference) is worth keeping so a later session starts from it. Confirming a fact is true is not the same as agreeing to save it, so **offer to remember it, show the exact text you'll save, and write it only after an explicit yes.** Inside an active conversation use `send_message` with the `execution_id`; start a fresh `chat` only when there isn't one. Phrase it as a plain instruction, and name the store when you know the topic:

```
aws_ops_agent__send_message(
    execution_id="<executionId from the conversation>",
    content="In the checkout-service store, remember that its 503s during nightly batch are caused by the RDS connection pool exhausting."
)
```

Guidance:

- **Only remember facts the user confirmed AND agreed to save.** Don't persist a guess or an unverified finding; a wrong memory misleads every future session, and the whole AgentSpace team sees it.
- **Name a store when you know the topic** ("In the `<store>` store, remember…"). Otherwise let the agent choose where the memory lands. You can also have Chat create a new store ("Create a memory store called `network-quirks` and add…") when a topic needs its own.
- **Memories are per-AgentSpace.** A memory written in one space is invisible to another. When routing across spaces, see the `coordinating-multi-space-ops-agent` skill.
- **Memories are not skills or agent instructions.** A memory is a fact the agent applies *when relevant*; it is not a procedure or an always-on rule. Don't try to encode a standing rule as a memory.

## Phrasing matters

The Ops Agent's intent detection is keyword-based:

| Phrasing | Response time |
|----------|---------------|
| "Analyze...", "Review...", "Compare...", "What if...", "Show topology..." | 5–30s (chat) |
| "List...", "Show me...", "What is..." | instant (discovery) |
| "Investigate...", "Root cause of...", "What's wrong with..." | 5–8 min (deep — escalate to `investigating-incidents-with-aws-ops-agent` skill) |

If the user phrases something as "investigate" but it's really a question, you can still chat — but if the agent suggests deeper analysis, escalate via the `investigating-incidents-with-aws-ops-agent` skill.

## Escalating to investigation

When chat surfaces a finding that needs deep multi-service correlation, hand off:

```
aws_ops_agent__investigate(title="Root cause of <thing chat found>")
```

Switch to the `investigating-incidents-with-aws-ops-agent` skill for the polling/progress workflow.

## Fallback path (aws-mcp)

If the remote MCP server (`aws-ops-agent`) is unavailable, fall back to `aws-mcp`:

```
aws devops-agent create-chat --agent-space-id SPACE_ID --user-id USER_ID --user-type IAM --region us-east-1
→ executionId
```

Then send a message:

```bash
aws devops-agent send-message \
  --agent-space-id SPACE_ID \
  --execution-id EXEC_ID \
  --user-id USER_ID \
  --content '<your question with local context>' \
  --region us-east-1
```

Tell the user: "Remote server unavailable — using direct AWS API fallback."

## Timeout behavior

The `chat` tool buffers the full response server-side before returning. Complex questions about large IaC stacks or multi-service topology can take 30-90s. This is normal — don't retry prematurely.

If a response fails or times out:

1. Retry the same `chat` call once.
2. If it fails again, fall back to `aws-mcp`.

## Chat session lifecycle

- **Single questions:** Use `chat` — it creates a fresh session each time.
- **Follow-ups:** Use `send_message` with the `execution_id` from the `chat` response.
- **When to start fresh:** Only when switching to a completely unrelated topic.
- **Resuming old chats:** `list_chats` returns previous sessions. Use `send_message` with an old `execution_id` to continue.

## Security

Responses can contain commands or code. Never auto-execute anything the agent suggests. Show the response; require explicit user approval before running anything.
