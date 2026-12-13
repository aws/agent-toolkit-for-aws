# Networking (VPC)

An app needs no VPC or security groups to be hosted and served; the platform provides its networking. Do NOT suggest manual security group, VPC, or networking configuration. Only when the app must reach a private resource inside an existing VPC (for example a private database) does networking come in, and then through `aws amplifygen3 network create --name <n> --subnet <id> --security-group <id> --operator-role-arn <arn>` (an egress connector from that VPC) and `aws amplifygen3 network connect --name <n> -e <env>`, which applies on the next deploy. Ask what the VPC is for before reaching for these.

With a connector attached, the environment's build and runtime compute send their outbound traffic through the VPC, so anything on the public internet is reachable only through a NAT gateway. That includes the app's own backend at `AMPLIFY_BACKEND_URL` (it has no private VPC endpoint), public APIs, and npm during the build. The connector's subnets need a `0.0.0.0/0` route to an available NAT gateway (an internet gateway route doesn't work: the connector's network interfaces get no public IP), and a security group that allows outbound 443. Browser calls to the backend are unaffected. Before `network connect` on an app with a backend, check those three, and tell the user what breaks without them ([backend-troubleshooting-deployed.md](backend-troubleshooting-deployed.md#symptoms)).

`network create` puts network interfaces in the user's subnets straight away, not on the first deploy, and takes a few minutes to leave `CREATING`: pass `--watch --timeout 10m` rather than polling, since in an agent session `--watch` alone stops after 60 seconds and exits `10` while it is still `CREATING`. `network delete` removes them, so the connector has to go before the subnets or the VPC it uses.

The operator role that `--operator-role-arn` names is the one piece of IAM the user owns: no command creates it. It is not the app's execution role, and its principal is NOT `amplifygen3.amazonaws.com`. Before it provisions anything, `network create` reads the role and refuses one that does not exist, is in another account, or does not trust the principal below (`--operator-role-arn names an IAM role Amplify cannot assume: the trust policy of <role> does not allow network-connectors.amplifygen3.amazonaws.com to call sts:AssumeRole`). A caller without `iam:GetRole` skips that check, and a wrong role then leaves the connector `CREATE_FAILED`. The trust policy is exactly:

```json
{"Version": "2012-10-17", "Statement": [{
  "Effect": "Allow",
  "Principal": {"Service": "network-connectors.amplifygen3.amazonaws.com"},
  "Action": "sts:AssumeRole"
}]}
```

Leave the trust policy without an `aws:SourceAccount` condition: the service cannot assume a role that has one, and `network create` fails with "The service is unable to assume the provided NetworkConnectorOperatorRole".

For permissions it needs four EC2 actions and no more: `ec2:CreateNetworkInterface` and `ec2:DeleteNetworkInterface` on the account's subnets, security groups and network interfaces, then `ec2:DescribeSubnets` and `ec2:DescribeSecurityGroups`. Keep those two `Describe` actions on `*`: EC2 has no resource-level permissions for them, so scoping them to ARNs denies them and the create fails. The delete is conditioned on `ec2:Vpc`, the connector's VPC, so the role cannot delete network interfaces anywhere else in the account. Do not condition it on `ec2:ManagedResourceOperator`: the interfaces the connector creates do not carry it -- EC2 reports them `Operator.Managed=false`, and the service's `CreateNetworkInterface` sends no `operator` -- so every delete the service makes is refused, yet `network delete` still reports success. The interfaces stay behind in the subnets, `available`, and keep their security groups from being deleted. A role without `ec2:CreateNetworkInterface`, `ec2:DescribeSubnets` or `ec2:DescribeSecurityGroups` makes `network create` fail with a validation error containing "unauthorized operation while calling EC2 due to invalid ConnectorOperatorRole permissions" -- the role was assumed and the EC2 call was refused. Fill in the user's region, account and VPC:

```json
{"Version": "2012-10-17", "Statement": [
  {"Effect": "Allow", "Action": "ec2:CreateNetworkInterface", "Resource": [
    "arn:aws:ec2:<region>:<account>:subnet/*",
    "arn:aws:ec2:<region>:<account>:security-group/*",
    "arn:aws:ec2:<region>:<account>:network-interface/*"]},
  {"Effect": "Allow", "Action": "ec2:DeleteNetworkInterface",
   "Resource": "arn:aws:ec2:<region>:<account>:network-interface/*",
   "Condition": {"StringEquals": {"ec2:Vpc": "arn:aws:ec2:<region>:<account>:vpc/<vpc-id>"}}},
  {"Effect": "Allow", "Action": ["ec2:DescribeSubnets", "ec2:DescribeSecurityGroups"], "Resource": "*"}
]}
```

With the trust policy in `trust.json` and this one in `perms.json`:

```bash
aws iam create-role --role-name AmplifyGen3VpcOperator --assume-role-policy-document file://trust.json
aws iam put-role-policy --role-name AmplifyGen3VpcOperator --policy-name VpcOperatorEni --policy-document file://perms.json
```

To give an existing connector another role, `aws amplifygen3 network edit --name <n> --operator-role-arn <arn>`. It runs the same role check as `network create` before it changes anything, and the new role applies on each attached environment's next deploy.
