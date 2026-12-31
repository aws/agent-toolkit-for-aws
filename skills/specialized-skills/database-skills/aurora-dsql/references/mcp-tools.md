# MCP Tools for the Aurora DSQL Skill

This file describes how the Aurora DSQL skill interacts with MCP servers. The skill PREFERS
direct `psql` (via [`scripts/psql-connect.sh`](../scripts/psql-connect.sh)) and PostgreSQL drivers
over MCP-mediated DSQL execution. MCP is consulted primarily for **AWS knowledge** (docs lookup,
service limits, AWS API calls) via the official AWS MCP Server.

## AWS MCP Server (recommended)

When connected, the AWS MCP Server provides:

**Knowledge tools** (no extra setup beyond the server itself):

- `aws___search_documentation` — search across all AWS documentation, including DSQL service
  docs and skills. PREFER for verifying DSQL limits or finding the canonical doc page.
- `aws___read_documentation` — fetch a specific AWS docs page in markdown form.
- `aws___recommend` — content recommendations related to a specific docs page.
- `aws___retrieve_skill` — fetch the full content of a domain-specific AWS skill discovered via
  `aws___search_documentation`.
- `aws___list_regions` / `aws___get_regional_availability` — confirm DSQL or a dependent feature
  is available in the target region before recommending an architecture.

**AWS API tools** (require IAM credentials):

- `aws___run_script` — sandboxed Python with authenticated AWS API access through
  `await call_boto3(...)`. Useful for `dsql:CreateCluster`, `dsql:GetCluster`, `dsql:ListClusters`,
  etc., when the user wants the assistant to drive cluster lifecycle operations directly, and for
  multi-step or parallel workflows like "list every cluster in the region, check whose tags include
  `Environment=eval`, then describe the matching ones." For asynchronous DSQL operations
  (`CreateCluster`, `DeleteCluster`) poll readiness with another `GetCluster` call — DSQL returns
  the cluster status directly, not an MCP task ID. May return an MCP task ID for very long scripts.
- `aws___get_presigned_url` — generate pre-signed Amazon S3 URLs for uploading/downloading files
  (e.g., DSQL bulk-loading source data).

**MCP session tools** (no IAM):

- `aws___get_tasks` — poll MCP-side task IDs returned by `aws___run_script`
  when the MCP wrapper queues a long-running invocation. **NOT** for polling AWS-API-side async
  operations like `dsql:CreateCluster` — those return their status field directly.

### Cluster lifecycle without a shell

In MCP-only environments (no shell access), cluster create, inspect and delete calls go through the AWS MCP Server's `aws___run_script` tool. The tool takes one argument, `code`: Python that calls `call_boto3` with the PascalCase operation name and the API's camelCase parameters, assigns `result`, and ends with `result` as its final expression:

```python
result = await call_boto3(service_name="dsql", operation_name="CreateCluster", region_name="<region>",
    params={"tags": {"created_by": "<model-id>", "Environment": "eval", "Project": "dsql-skill-eval"}, "deletionProtectionEnabled": True})
result
```

```python
result = await call_boto3(service_name="dsql", operation_name="GetCluster", region_name="<region>",
    params={"identifier": "<cluster-id>"})
result
```

```python
result = await call_boto3(service_name="dsql", operation_name="DeleteCluster", region_name="<region>",
    params={"identifier": "<cluster-id>"})
result
```

`CreateCluster` and `DeleteCluster` are asynchronous on the DSQL side — the API returns immediately with the cluster's current `status` (`CREATING` / `DELETING`). Poll readiness by re-running the `GetCluster` script until `status == "ACTIVE"` (create) or the call fails with `ResourceNotFoundException` (delete). `ClientError` is not defined in the sandbox, so catch `Exception` and check the message:

```python
try:
    r = await call_boto3(service_name="dsql", operation_name="GetCluster", region_name="<region>",
        params={"identifier": "<cluster-id>"})
    result = {"status": r["status"]}
except Exception as e:
    result = {"deleted": "ResourceNotFoundException" in str(e), "error": str(e)}
result
```

`aws___get_tasks` is for polling MCP-side long-running tool invocations — not the DSQL API.

See [AWS CLI `aws dsql` reference](https://docs.aws.amazon.com/cli/latest/reference/dsql/) for full parameter details and call context.

See [documentation-tools.md](documentation-tools.md) for per-tool detail and example calls.

Setup, auth, and per-assistant invocation differ by client — see the official
[AWS MCP Server docs](https://docs.aws.amazon.com/aws-mcp/latest/userguide/mcp-server.html).

## Database Operations

Database operations against a DSQL cluster run through `psql` by default. The wrapper script
[`scripts/psql-connect.sh`](../scripts/psql-connect.sh) handles IAM auth token generation, TLS
defaults, application_name tagging, and single-statement guards.

See [database-tools.md](database-tools.md) for the full read / write / schema-discovery patterns.

## Detailed References

- **[input-validation.md](input-validation.md)** — **MUST** load before building any query.
  Build SQL with `safe_query.build()`, which rejects raw strings by construction.
- **[safe_query.py](../scripts/safe_query.py)** — the validated-query helper module.
- **[database-tools.md](database-tools.md)** — `psql`-based read / write / schema patterns.
- **[workflow-patterns.md](workflow-patterns.md)** — common multi-step workflow patterns.

## Additional Resources

- [Aurora DSQL Documentation](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/)
- [Aurora DSQL Connectivity Tools](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/aws-sdks.html)
- [AWS MCP Server](https://docs.aws.amazon.com/aws-mcp/latest/userguide/mcp-server.html)
