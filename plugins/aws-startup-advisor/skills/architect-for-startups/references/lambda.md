# Lambda — Startup-Specific Guidance

**Scope:** Unless a row explicitly names Web Functions, the pricing, tuning, language, and CPU architecture guidance below describes **Lambda Event Functions**, the existing event-invocation model.

[Lambda Web Functions](https://docs.aws.amazon.com/lambda/latest/dg/web-functions.html) run Node.js HTTP servers directly and support native response streaming. Their [request timeout](https://docs.aws.amazon.com/lambda/latest/dg/web-functions-revisions.html) defaults to 30 seconds and is configurable up to 900 seconds. They have their own deployment configuration and pricing; do not apply Event Function cost estimates or tuning settings to them. Check current runtime and Region availability before choosing them.

## When Lambda is the Right Default for Startups

**Pre-seed to Series A**: Lambda should be your default compute unless you have a reason not to use it.

- On-demand Event Functions have zero compute cost at idle — you only pay when code runs. A startup with 10K requests/day pays ~$0.20/month.
- No infrastructure to manage during the "build fast, validate hypothesis" phase.
- AWS free tier: 1M requests + 400K GB-seconds/month — most early startups never exceed this.

**The inflection point**: Lambda becomes expensive relative to containers at ~$300-500/month in Lambda spend with predictable, sustained traffic. At that point, a single Fargate task running 24/7 is cheaper.

For event-driven GPU inference, media processing, or rendering, package the Event Function as an OCI image and deploy it on a G-series Lambda Managed Instances capacity provider. Budget for the underlying EC2 capacity, the management fee, and Lambda requests. A published GPU function version keeps one execution environment, and its GPU instance, running by default, so it bills with no traffic; set the minimum to 0 to [scale to zero](https://docs.aws.amazon.com/lambda/latest/dg/lambda-managed-instances-scaling.html) if callers can retry through a few minutes of throttling (HTTP 429) while the first environment starts. Check G-series quota and Region availability before choosing this option. [AWS announcement](https://aws.amazon.com/blogs/aws/aws-lambda-now-supports-gpu-instances-for-event-functions-on-lambda-managed-instances/)

## Startup Cost Traps

1. **Provisioned Concurrency before you need it**: Costs ~$15/month per provisioned instance even with zero traffic. Don't enable until you have latency SLAs requiring <100ms p99 cold starts AND paying customers who need them.

2. **Memory over-allocation**: Startups often set 1024MB "to be safe." At low traffic this barely matters, but at scale the difference between 256MB and 1024MB is 4x cost. Benchmark with [AWS Lambda Power Tuning](https://github.com/alexcasalboni/aws-lambda-power-tuning) once you have real traffic.

3. **Step Functions standard workflows for high-volume**: Standard Workflows cost $25 per million state transitions. If you're processing events at volume, Express Workflows cost $1 per million (but max 5-min duration). Most startups should start with Standard and switch to Express when the bill surprises them.

4. **VPC-attached Lambda + NAT Gateway**: A NAT Gateway costs $32/month + data processing fees — often more than the Lambda itself for early startups. Use VPC endpoints ($7/month each) for S3 and DynamoDB, or keep Lambda outside the VPC entirely until you need private resource access.

## Counterintuitive Startup Advice

- **Monolith Lambda is fine at your stage.** The "anti-pattern" of one Lambda handling multiple routes via API Gateway is actually optimal for a 1-3 person team. Split functions when: (a) you have different scaling/memory needs per route, or (b) cold starts on a bloated package exceed your latency budget. Don't prematurely decompose.

- **Skip Powertools until you have production traffic.** Structured logging and tracing matter when debugging distributed systems at scale. At pre-product-market-fit, `console.log` and CloudWatch Logs Insights are sufficient. Add Powertools when you have >5 Lambda functions in production.

- **Python or Node.js, period.** Unless your team is exclusively Java/Go developers, the startup hiring pool and example ecosystem for Lambda skews heavily Python/Node. Pick one and standardize. Language choice is a one-way door at the team level.

## When to Graduate from Lambda

| Signal                                                           | What to Do                                        |
| ---------------------------------------------------------------- | ------------------------------------------------- |
| Monthly Lambda bill > $500 with predictable traffic              | Evaluate ECS Fargate — likely 40-60% cheaper      |
| P99 latency >2s due to cold starts on critical path              | Add Provisioned Concurrency OR move to containers |
| On-demand Event Functions, or synchronous invocations on Managed Instances, exceeding the 30-min execution timeout | Move to ECS tasks, split the work with Step Functions, or checkpoint it as steps with [Lambda durable functions](https://docs.aws.amazon.com/lambda/latest/dg/durable-functions.html) (each step still runs within the function timeout) |
| Invocations from Amazon MQ or Amazon DocumentDB event source mappings exceeding 14 minutes, on demand or on Managed Instances | Move the consumer to ECS tasks, or hand the long work off to Step Functions. These sources get neither the 30-minute nor the 90-minute limit. |
| Asynchronous or event source mapping invocations on Managed Instances, including GPU functions, that need more than 30 minutes (except Amazon MQ and Amazon DocumentDB sources) | Configure up to 90 minutes per invocation. Split longer jobs or use ECS or AWS Batch. |
| Team spending >20% of time on Lambda packaging/deployment issues | Consider containers for developer experience      |
| Node.js HTTP server or streaming responses within the request timeout | Consider Web Functions (30s default, 900s maximum); no WebSocket upgrades or guaranteed process lifetime |
| WebSockets, HTTP requests exceeding 900s, or a guaranteed long-running process | Use containers; an HTTP-server programming model does not remove these limits |
| Response bodies larger than 6MB | Evaluate [Event Function response streaming](https://docs.aws.amazon.com/lambda/latest/dg/configuration-response-streaming.html), which supports up to 200MB; check its runtime, Region, and invocation-path constraints before selecting it |

Web Function endpoints [remove `Connection` and `Upgrade` headers](https://docs.aws.amazon.com/lambda/latest/dg/web-functions-http.html). Their [execution environments can be removed at any time](https://docs.aws.amazon.com/lambda/latest/dg/web-functions-env-lifecycle.html); reuse across requests is not a lifetime guarantee.

## Credits-Specific Guidance

- Lambda compute is covered by AWS Activate credits. During the credits period, don't optimize Lambda cost — optimize developer velocity instead. Over-provision memory, use Provisioned Concurrency liberally, etc.
- When credits expire, expect Lambda bills to be the first "surprise" because teams never optimized during the free period. Budget 2 weeks for Lambda cost optimization before credits run out.

## Choosing a CPU architecture

For on-demand Event Functions, default to `arm64` (Graviton): 20% cheaper, often faster, and no config change for Python or Node.js. The exception is native binary dependencies compiled for x86. For GPU-backed Managed Instances, match the OCI image and function architecture to the instance types in the capacity provider. For example, G5, G6, and G6e use `x86_64`.
