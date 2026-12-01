# Source: Amazon Redshift

## What arrives

- Amazon Redshift reaches AWS Context through an AWS Glue Data Catalog connection on the account's default catalog. Its scope names one Redshift namespace. Its `glueConnectionMappings` entry names an AWS Glue connection of type `REDSHIFT` to that namespace's warehouse. Serverless namespaces and provisioned clusters work the same way.
- The namespace arrives as a node named by its id, with its databases, schemas, tables, views and materialized views, and every column. Table and column comments, Spectrum external tables and datashare consumer databases are not carried.
- A row question runs SQL on the warehouse through the Glue connection, with the database login in that connection's secret. Every allowed caller's answers read with that login. Ask through AgenticRetrieveStream or `aws context agentic-retrieve`.
- `aws context execute-sql` serves AWS Glue Data Catalog tables and S3 table bucket tables in the agent context's account only. A Redshift table node has an id such as `redshiftTable:<namespace-id>:<database>:<schema>:<table>` and no Glue table ARN, so `execute-sql` answers 400 for it.
- A Glue mapping uses the system `data` ontology.

## Before you plan

| Question | Who answers |
|---|---|
| Which Serverless namespace or provisioned cluster, in this account and Region, and which databases the questions need | The warehouse owner |
| Which read-only database login every allowed caller may read through, never an administrator login, and the ARN of its AWS Secrets Manager secret | The warehouse owner |
| Expected answers to one row question and one metadata question | The warehouse owner |
| How AWS Glue reaches the warehouse: VPC, subnet and security groups, with the host and port read from the warehouse's own configuration, and how the network owner expects the connector to reach its AWS service dependencies ("The network owner's part") | The network owner |
| The AWS Glue connection of type `REDSHIFT` (its name, its role and its secret), and the grants to the AWS Context roles | The account's administrator |
| Whether the account has opted in to Glue catalog discovery in the Region (`source-glue-tables.md`) | The account owner |

## The network owner's part

- AWS Glue reaches the warehouse through network interfaces that it places in the Glue connection's subnet. They have private IP addresses only.
- At least one of the Glue connection's security groups has a self-referencing inbound rule for all TCP ports. The warehouse's security group admits the warehouse port from the Glue connection's group.
- The VPC has DNS resolution and DNS hostnames turned on.
- The connector also reaches AWS services from that subnet, and the network owner confirms the path. One configuration with no NAT gateway has answered row questions. It had a gateway endpoint for Amazon S3 on the subnet's route table and interface endpoints for AWS Secrets Manager and AWS KMS with private DNS turned on. Which of these each row question needs is not established.
- Where the connector cannot reach a service it needs, a row question can run for about 10 minutes and end with `An internal error occurred.`

## The plan for the owners

Write one page that lists, for each owner, what to provide or confirm. Then read each item yourself with these read-only commands:

- The namespace ARN: `aws redshift-serverless get-namespace --region <region> --namespace-name <name>` (`namespace.namespaceArn`), or `aws redshift describe-clusters --region <region> --cluster-identifier <cluster>` (`Clusters[0].ClusterNamespaceArn`, never the cluster ARN).
- The warehouse endpoint, once it is established that the endpoint belongs to the selected namespace. Serverless: `aws redshift-serverless get-workgroup --region <region> --workgroup-name <workgroup>` returns `workgroup.namespaceName`. It must equal the selected namespace's name, and only then are `workgroup.endpoint.address` and `workgroup.endpoint.port` the endpoint to compare with the Glue connection's host and port. Provisioned: the cluster's `Clusters[0].ClusterNamespaceArn` must equal the selected namespace ARN before its `Clusters[0].Endpoint` is used. If either relationship cannot be read, stop: the check is not passed.
- The Glue connection: `aws glue get-connection --region <region> --name <Glue connection> --hide-password`. Ready when, in `Connection`, `ConnectionType` is `REDSHIFT`, `Status` is `READY`, `ConnectionProperties.HOST` and `ConnectionProperties.PORT` equal the warehouse endpoint, and `AuthenticationConfiguration.SecretArn` is the approved login's secret.
- One Glue connection per namespace.
- Read the subnet's routing and endpoint configuration ("The network owner's part"). Record what you find. It is not a pass or fail:
  - The Glue connection read above gives `PhysicalConnectionRequirements.SubnetId`. `aws ec2 describe-subnets --region <region> --subnet-ids <subnet>` gives its `VpcId`.
  - `aws ec2 describe-route-tables --region <region> --filters Name=association.subnet-id,Values=<subnet>` gives the subnet's route table. If the call succeeds and returns no table, read the VPC's main route table with `--filters Name=vpc-id,Values=<vpc> Name=association.main,Values=true`. Record each route's state, destination and target.
  - `aws ec2 describe-vpc-endpoints --region <region> --filters Name=vpc-id,Values=<vpc>` lists the VPC's endpoints. For an Amazon S3 gateway endpoint, record whether its `RouteTableIds` include the subnet's route table. For a Secrets Manager or AWS KMS interface endpoint, record its `State` and `PrivateDnsEnabled`.
  - If a read is denied, or the network uses another path, ask the network owner to confirm the path. The expected row answer shows whether the connection works.

Then ask for one yes, in plain words, before any create in this account (SKILL.md, "Rules that outrank every step").

## What the skill creates after the yes

1. The data access role. Its trust is the one in `permissions.md`, "The data access role", with its `aws:SourceAccount` condition. The administrator grants what the plan lists. Each of these three grants is required, and a role holding only these three has answered row questions:
   - `glue:GetConnection` on the catalog ARN and on the Glue connection's ARN;
   - `secretsmanager:GetSecretValue` on the approved login's secret;
   - `glue:ManagedConnector`, for queries through the Glue connection. The AWS authorization reference lists no resource type for it, so it cannot be limited to named resources.
   These grants apply to the secret-backed `BASIC` connection used here. A denied row query may identify the missing action. Confirm the role ARN from the connection's `accessConfig.iamRole.roleArn`.
2. The ingestion role. Use the Redshift ingestion role its owner supplies. Record its ARN in the plan and leave its trust and permissions unchanged. If the owner has no role to supply, offer to draft a request for the account administrator. Name the account, Region, default Glue catalog ARN and Redshift namespace. Ask for an ingestion role ARN or a complete Redshift trust and permissions policy confirmed by the AWS Context service team. Stop before creating resources until the role is supplied or the confirmed policy is included in the user-approved plan. The warehouse owner must also approve the Glue connection's read-only login for everyone who may query the agent context. If tables have not arrived when the waiting window in `arrival-check.md` ends, report the missing tables and the ingestion role's ARN to the user, for the role's owner. Never widen the role to make them arrive.
3. The connection:

   ```bash
   aws context create-connection --region <region> --name <name> --client-token <token> \
     --data-source "type=GLUE_DATA_CATALOG,location={arn=arn:aws:glue:<region>:111122223333:catalog}" \
     --scope '{"selectors": [{"path": [{"level": "glueService", "id": "REDSHIFT"}, {"level": "redshiftNamespace", "id": "<namespace ARN>"}]}]}' \
     --glue-connection-mappings '[{"path": [{"level": "redshiftNamespace", "id": "<namespace ARN>"}], "glueConnectionArn": "arn:aws:glue:<region>:111122223333:connection/<Glue connection>"}]' \
     --access-config "iamRole={roleArn=<data access role ARN>}" \
     --ingestion-config "roleArn=<ingestion role ARN>"
   ```

4. The mapping, with the system `data` ontology, `arn:aws:context:<region>::ontology/data`. Add it yourself only on an agent context this session created. On a shared agent context, its owner applies the full mapping change (`first-build.md`, "Adding a source").

## Endpoint identity check

Before the first question, confirm again that the endpoint belongs to the selected namespace: for Serverless, `workgroup.namespaceName` equals the namespace's name; for a provisioned cluster, `ClusterNamespaceArn` equals the namespace ARN. Only then confirm that the Glue connection's `HOST` and `PORT` equal that endpoint. If the relationship cannot be read, stop: the check is not passed. CreateConnection accepts a mapping to a Glue connection that points at another warehouse. Answers then carry that warehouse's figures under the requested namespace's name. If they differ, stop and tell the administrator.

## Check that it worked

- Count what arrived by the waiting rule in `arrival-check.md`. Compare each table's distinct column names with the list the warehouse owner gives. An edge count can be one over with nothing missing.
- Ask the owner's row question through AgenticRetrieveStream or `aws context agentic-retrieve`, and compare the answer with the expected one. A failed or unavailable check stays pending or unknown.
- Look up events for the data access role ARN during the test window. Parse each `CloudTrailEvent` in memory. Confirm an STS `AssumeRole` event whose `requestParameters.roleArn` matches the planned role, whose `userIdentity.invokedBy` is `context.amazonaws.com`, and which has no `errorCode`. Emit only the matching event time and name. Otherwise leave the audit check pending.

## Errors

| What the user sees | Cause | Tell |
|---|---|---|
| 400 `... names an Amazon Redshift namespace with no entry in glueConnectionMappings.` | The namespace has no mapping entry | Yourself: add the entry |
| 400 `... must be an Amazon Redshift namespace ARN when glueConnectionMappings applies.` | A cluster ARN | Yourself: use `ClusterNamespaceArn` |
| 400 `glueConnectionMappings[0].path must name the levels [redshiftNamespace] in that order.` | A mapping per database | Yourself: map the namespace |
| 400 `glueConnectionMappings contains a duplicate glueConnectionArn at index 1.` | Two namespaces on one Glue connection | The administrator: one Glue connection per namespace |
| 400 `... covers every resource of glueService REDSHIFT; name each redshiftNamespace when glueConnectionMappings applies.` | A whole-service selector with a mapping | Yourself: name each namespace |
| 400 naming the Glue connection's type | Not a `REDSHIFT` Glue connection | The administrator |
| 400 `glueConnectionMappings[0].path[0].id must belong to the caller's account, partition and Region.` | A namespace in another account | The user: not covered by this skill |
| A row question declines and names an action | A grant is missing on the data access role | The administrator: the action, the resource and the principal from the answer |
| A row question runs for about 10 minutes and ends with `An internal error occurred.` | Possibly the connector cannot reach an AWS service from the Glue connection's subnet | The network owner: give the error, the elapsed time and the configuration you read ("The plan for the owners") |
| `aws context execute-sql` answers 400 `... is outside the connection's scope.` or `... is not a valid Glue table ARN.` | `execute-sql` does not serve Redshift tables. A Glue table outside the connection's scope gives the same 400 | Yourself: for a table already identified as a mapped Redshift table, ask through AgenticRetrieveStream or `aws context agentic-retrieve`. For a Glue table, check its ARN and the connection's scope |
| A question about a term defined only in a Redshift comment declines | Comments are not carried | The warehouse owner |
| A renamed column's old name stays beside the new one | The old column's node is kept | The user. Report it (`troubleshooting.md`, "Reporting a problem") |
