<!-- markdownlint-disable MD033 -->

# Sub-skill: provision (stage 3)

> Loaded from [SKILL.md](../SKILL.md). Uses [broker-parameters.md](broker-parameters.md) and
> [config-surfaces.md](config-surfaces.md).

**Goal:** create the approved Amazon MQ for RabbitMQ broker in the user's account and load its
topology, but only after the user's explicit approval at Gate 2. The broker is an ordinary
broker the user owns: its name, environment, credentials and eventual deletion are theirs.
This skill does not create sandbox or temporary brokers.

**Inputs:** Gate 1 approved; `create-broker.json`, `definitions.json` (validated), optional
`configuration.conf`, `sizing-and-cost.json` or the report's cost.

**Self-managed RabbitMQ source:** also follow the provision section of [rabbitmq-source.md](rabbitmq-source.md). It adds the user's network prerequisites (VPN or Direct Connect, and DNS for the endpoint), the on-premises ranges for the pre-flight's `--client-cidr`, and where the import runs and with which credentials.

**Hard rules:**

- Before Gate 2 gets a clear yes, run **read-only** calls only (`aws sts get-caller-identity`,
  the pre-flight's `ec2:Describe*` calls and, for an import into an existing broker, step 6's
  name read). Every write (creating a secret, a configuration
  or the broker, and the definitions import) happens after Gate 2, and each one is named in the
  Gate 2 message.
- **Gate 2 is answered only after you have shown the Gate 2 summary (step 4).** A request such
  as "provision it", "go ahead" or an approval of the migration report, given before the
  summary, is not Gate 2 approval. Always show the summary, then stop and wait.
- Use the bundled pre-flight and the commands in this file. Do not write your own provisioning
  or pre-flight script, and do not add tools the user may not have (such as `jq`).
- Never list, guess or switch AWS profiles or read `~/.aws` files. If no credentials are
  active, say so: the user activates their own credentials in their own shell, never in the chat.
  If a call fails with an authorization error (`AccessDenied`, `AccessDeniedException`,
  `UnauthorizedOperation`, Amazon MQ's `ForbiddenException`, or a message that says "not
  authorized to perform"), name the missing permission from the permissions section and offer the
  hand-over commands; never tell the user to switch to another role or to give you credentials
  that can write.

## Contents

- Creating the broker and importing the topology are separate; say so up front
- Permissions the user's credentials need
- Step 1. Check the environment (read-only)
- Step 2. Resolve the real network values and run the pre-flight (read-only)
- Step 3. Credentials for the broker
- Step 4. Gate 2: approve broker creation
- Step 5. Create (after Gate 2)
- Step 6. Import the topology (after Gate 2)
- Notes

## Creating the broker and importing the topology are separate; say so up front

1. **Create the broker** through the AWS API with the user's AWS credentials, then wait until
   it is `RUNNING` (typically 15 to 20 minutes).
2. **Import the topology** (`definitions.json`) through the RabbitMQ management API on the new
   broker. This needs the broker's admin credentials and a network path to its console. A
   private broker is reachable only from inside its VPC (or over VPN, Direct Connect or a
   peered network).

Offer to run each. If the user declines either one, or the AWS CLI or credentials are not
available, hand over the exact commands for it (with the user's real values, never secrets)
and stop.

## Permissions the user's credentials need

- Read-only checks: `sts:GetCallerIdentity`; pre-flight `ec2:DescribeSubnets`,
  `ec2:DescribeSecurityGroups`, `ec2:DescribeVpcs`, `ec2:DescribeAvailabilityZones`,
  `ec2:DescribeRouteTables`, `ec2:DescribeNetworkAcls`.
- Creation: `mq:CreateBroker`, `mq:CreateTags`, `mq:DescribeBroker`; with a configuration
  `mq:CreateConfiguration` and `mq:UpdateConfiguration`; with a customer managed KMS key
  (`EncryptionOptions.KmsKeyId`), `kms:CreateGrant` and `kms:DescribeKey` on that key, because
  Amazon MQ and Amazon EBS use grants on it ([data protection](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/data-protection.html)); for simple authentication, or an admin kept with OAuth 2.0,
  `secretsmanager:GetSecretValue` on the admin and application-user secrets (and `secretsmanager:CreateSecret`,
  `secretsmanager:GetRandomPassword` only for new secrets); plus the EC2
  permissions Amazon MQ needs to create the broker's network interfaces, and `iam:CreateServiceLinkedRole` for
  `mq.amazonaws.com` when this is the account's first RabbitMQ broker ([service-linked role](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/using-service-linked-roles.html)). See
  [IAM permissions required to create an Amazon MQ broker](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/security-api-authentication-authorization.html).
  `mq:CreateBroker` supports no resource-level permissions, and neither the broker nor a new
  configuration has an ID before it is created, so `mq:CreateBroker` and `mq:CreateConfiguration`
  need `"Resource": "*"`, as do `secretsmanager:GetRandomPassword` and the EC2 permissions on that
  page ([Amazon MQ actions and resources](https://docs.aws.amazon.com/service-authorization/latest/reference/list_mq.html)).
  Scope the other actions to the broker, its configuration and the secrets rather than `mq:*` or
  `*FullAccess`.
- Deleting a failed broker (step 5, only after its own yes): `mq:DeleteBroker` on that broker.

## 1. Check the environment (read-only)

Say what you will run and why, and run it only after the user's go-ahead (SKILL.md rule 6).
One go-ahead can cover these calls and the step 2 pre-flight when you name both:

```bash
aws --version
aws sts get-caller-identity --query '{Account:Account,Arn:Arn}' --output json
```

With OAuth 2.0 only (no `Users`), `create-broker` needs AWS CLI 2.28.23 or later ([OAuth 2.0 tutorial](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/oauth-tutorial.html)):
if `aws --version` is older, the user upgrades it before step 5, never adds a user instead.
If the CLI is missing or the identity call fails (no or expired credentials), say so, and
continue with steps 2 to 4 anyway: run the pre-flight (it will report "could not evaluate"),
then show the Gate 2 summary with "account not confirmed" and "pre-flight not run" and stop.
A public broker is the exception: its pre-flight makes no AWS call, so it still runs and reports
its `C4-host-reachability` WARN; show that result instead of "pre-flight not run".
Nothing can be created from this session until the user's own credentials are active and the
user answers Gate 2; offer the hand-over commands as the alternative.

## 2. Resolve the real network values and run the pre-flight (read-only)

A pre-flight check FAILs only on a condition that prevents any use of the broker; anything else is a WARN for Gate 2.

**Public broker** (only when the user asked for `PubliclyAccessible: true`): public RabbitMQ
brokers use no security groups, and a public cluster needs no subnets ([private brokers](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configuring-private-broker.html)). Remove
`SecurityGroups` from `create-broker.json` and ask for no security group. For `CLUSTER_MULTI_AZ`,
remove `SubnetIds` too: a public cluster has no subnet requirements
([CreateBroker API reference](https://docs.aws.amazon.com/amazon-mq/latest/api-reference/brokers.html)). For `SINGLE_INSTANCE`, keep one real subnet, because the
same reference says a single instance requires one subnet. Do the same when a Gate 2 option
switches a private broker to public. Then run the pre-flight below; its WARN names any of these
fields still left in `create-broker.json`.

For a private broker, ask for the real subnet and security-group IDs, and replace the `CHANGE_ME_*` network
placeholders in `create-broker.json` (the password placeholder stays). The security group needs
TCP 5671 and 443 from each client range and from the host that runs the import. In the same
input message, ask for the client ranges (CIDRs) the applications connect from, and pass each one
to the pre-flight with `--client-cidr`. Without them C3 checks only this host and the VPC, so a
rule that allows only the import host passes while no client can connect. If the user does not
give them, or names only client security groups, do not stop for them: run the pre-flight
without them, and say in the Gate 2 summary, next to the pre-flight result, that no client range
was checked. If the user has
none, the user creates one before the pre-flight and gives its ID; the skill does not create
security groups or change their rules. `<broker-name>` in these commands, and in the run ID of
steps 5 and 6, is the broker name the user chose (step 3). Offer these
commands for the user to run (repeat
`{CidrIp=...}` per range; `Ipv6Ranges=[{CidrIpv6=...}]` for IPv6):

```bash
aws ec2 create-security-group --group-name '<broker-name>-sg' --description 'Amazon MQ <broker-name>' \
  --vpc-id <vpc-id> --region <R> --query GroupId --output text
aws ec2 authorize-security-group-ingress --group-id <sg-id> --region <R> --ip-permissions \
  'IpProtocol=tcp,FromPort=5671,ToPort=5671,IpRanges=[{CidrIp=<client CIDR>},{CidrIp=<import host>/32}]' \
  'IpProtocol=tcp,FromPort=443,ToPort=443,IpRanges=[{CidrIp=<client CIDR>},{CidrIp=<import host>/32}]'
```

As an optional item inside the Gate 2 summary (never a blocking question before it), ask whether the user scrapes Prometheus metrics: if they do
(RabbitMQ 4.2 and later), it also needs 16001 on a single instance or 16001-16003 on a cluster
(confirm the ports in `describe-broker` once the broker exists), only from their monitoring or
scraper source, never from `0.0.0.0/0`. Always say these ports are optional, needed only if
the user scrapes Prometheus; the pre-flight does not check them; the rule is in [SKILL.md](../SKILL.md) (Security considerations)
([Prometheus metrics](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-prometheus-metrics.html)). Never run the pre-flight
while network values are still placeholders; it refuses them (exit 3), so ask first. Then:

```bash
python3 -I scripts/preflight_network.py --create-broker-json <dir>/create-broker.json --region <R> \
  [--client-cidr <client CIDR> ...]   # once per client range the user gave
```

It checks the subnet count for the deployment mode (C1: a `SINGLE_INSTANCE` with other than 1
subnet is a FAIL; a private cluster with no subnet is refused before any AWS call, exit 3,
"SubnetIds must be a non-empty list of IDs"; a private `CLUSTER_MULTI_AZ` with fewer
subnets than the recommended one per Availability Zone, up to 3, is a WARN, because the
CreateBroker reference requires only at least one subnet (`subnetIds`) for a private cluster
([CreateBroker](https://docs.aws.amazon.com/amazon-mq/latest/api-reference/brokers.html));
with fewer subnets the client-facing VPC endpoint ENIs sit in fewer AZs than the recommended
one subnet per AZ, up to 3; no AWS page says what more subnets than recommended add, so that
WARN asks to remove subnets down to the recommended count or to keep the layout knowingly), that
subnets share one VPC, use
distinct AZs and each have a free IPv4 address for the broker (an IPv6-only subnet is not checked for this), security-group ingress for 443 and 5671 (open-to-the-internet ingress is a
WARN; C3 is a FAIL only when no rule allows TCP 443 or TCP 5671 from any address,
and rules that cover neither this host, the VPC nor a client range, or one port that no rule
allows from any address while the other is allowed, are a WARN that names the uncovered ranges,
or the closed port and the traffic it carries: 443 the web console and the HTTP management API
that the definitions import uses, 5671 AMQPS client traffic), whether the broker is public,
whether this host can reach a private broker, whether
the subnets look public (`C5-subnet-private`: a subnet that auto-assigns public IPs or routes
0.0.0.0/0 to an internet gateway, as default-VPC subnets do, is a WARN; so is a subnet that no
returned route table applies to, whose routes are "not checked", and so are route tables that
could not be read or did not come back), and whether the
subnets' network ACLs let TCP 443 and 5671 in and the return traffic out (`C6-subnet-nacl`:
network ACLs are stateless and the lowest-numbered matching rule wins
([network ACL rules](https://docs.aws.amazon.com/vpc/latest/userguide/nacl-rules.html)). C6
checks the `--client-cidr` ranges and this host (when its IP is known), not the VPC; without
`--client-cidr`, it checks this host and the VPC ranges instead. C6 is a
FAIL only when no checked target has usable broker traffic. The checked targets are each
`--client-cidr` range and this host inside the VPC or, without `--client-cidr`, the whole VPC
IPv4 range (all its CIDRs together) and this host inside the VPC; a target is stopped when every
address of it has both TCP 443 and TCP 5671 in, or every port of the return range 32768-65535
out, denied by the ACL of every broker subnet. A broker subnet without the range's IP version
counts as denying it,
since those clients cannot reach its node; a range wholly inside a broker subnet always gets
through to that subnet's node (the whole VPC IPv4 range can still be stopped). While some
checked target gets through, a stopped one is a WARN that names it, such as this host alone or
one of two client ranges. So when this host is inside a broker subnet, C6 never FAILs; when this
host gets through only because of that, the WARN names that subnet and says that this host's
own subnet bypasses the network ACL, so the result says nothing about clients elsewhere. Nor
does C6 FAIL when `describe-vpcs` failed and this host, known but in no broker subnet, may be a
target that gets through (see the "not checked" paragraph below). Every
other block is a WARN that names the blocked part: only
one of 443 and 5671, part of the range (as for a client range a security-group rule covers only
partly in C3), part of the ports 32768-65535, a block in only some broker subnets, this host
outside the VPC (its IP is a guess behind NAT or VPN, as in C3 and C4) and, without
`--client-cidr`, the VPC IPv6 range. To check an IPv6 range as a client range, pass it as a
`--client-cidr` together with the IPv4 client ranges: once any `--client-cidr` is given, the
VPC IPv4 range is not checked. A block only of the return ports 1024-32767,
which NAT gateways, Lambda and load balancers use, is a WARN
([ephemeral ports](https://docs.aws.amazon.com/vpc/latest/userguide/custom-network-acl.html)). Each
subnet's ACL is checked only for the IP versions that subnet has, so an IPv6 deny does not matter
for an IPv4-only subnet; a range wholly inside a broker subnet (this host in it, or a
`--client-cidr` inside it) is not checked against that subnet's ACL, because an ACL does not
filter traffic within its subnet, though the other broker subnets' ACLs are still checked for
it (a range that no broker subnet's ACL applies to, as inside a single instance's subnet, is a
PASS: "no network ACL applies"); a range only partly inside a broker subnet is judged on that
subnet's ACL rules alone, and the detail may name the whole range; C6 names every blocked range
among those it checks, is a WARN "no network ACL came back for <subnet>" for a broker subnet
with no ACL in the answer, and is a
"not checked" WARN when the ACLs could not be read or no client range could be
checked). For a public broker it
makes no AWS call and reports only the public-broker `C4-host-reachability` WARN, because public
RabbitMQ brokers use no security groups and a public cluster needs no subnets ([private brokers](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configuring-private-broker.html));
for a public `SINGLE_INSTANCE` broker it only checks, without an AWS call, that `SubnetIds`
holds exactly one well-formed subnet ID (exit 3 otherwise). If `create-broker.json` still lists
`SecurityGroups`, or a cluster's `SubnetIds`, that WARN says to remove them before create-broker.
`PubliclyAccessible` must be a JSON `true` or `false`, and must agree with
`--publicly-accessible` when both are given (exit 3 otherwise). Exit 3 means it could
not evaluate (placeholders left, invalid IDs, a bad option, no AWS CLI, an AWS error): report the message.
That AWS error is one from `describe-subnets` or `describe-security-groups`, or no usable
credential. An AWS error, a timeout or output that is not JSON from
`describe-availability-zones` or `describe-vpcs` is not exit 3 (no usable credential still is):
each check that needs the call is a "not checked" WARN naming it, and the others still run. For
`describe-availability-zones` that is C1 of a cluster (a single instance needs one subnet
whatever the region, so its C1 is still checked; an empty list of available Availability Zones
is a "not checked" WARN too); for `describe-vpcs` it is C4, the VPC part of
C3 (a C3 PASS or FAIL on this host and the client ranges stands; only a C3 WARN that VPC-wide
ingress could have made a PASS says "VPC not checked": rules that cover neither this host nor a
client range, or this host's IP unknown with no client range missing; the open-to-the-internet,
one port closed, referenced security group or prefix list, IPv6-only and client-range WARNs do
not depend on the VPC and keep their own text) and C6 (without `--client-cidr` the VPC is not
checked, and this host counts as
inside the VPC only when it is in a broker subnet). A C6 FAIL never rests on data that was not
read: when `describe-vpcs` failed and this host's IP is known but in no broker subnet, nobody
knows whether this host is a target that gets through, so even with every other checked target
stopped C6 is a WARN that names the stopped targets and says that whether this host is in the
VPC was not checked because `describe-vpcs` failed; with no host IP, fully blocked client ranges
are still a FAIL. When the call failed on an expired or invalid
security token (such as `ExpiredToken`, `ExpiredTokenException`, `RequestExpired`,
`InvalidClientTokenId` or `UnrecognizedClientException`), the "not checked" WARN names that
cause and says to refresh the credentials and run the pre-flight again; any other AWS error
keeps the generic "not checked" text.
Only a FAIL stops before the Gate 2 summary: report it and ask the user to fix the network. A
WARN goes into the Gate 2 summary as a decision, with the options for that check, and you still
show the whole summary: for a `C1-subnet-cardinality` WARN of a cluster with fewer subnets than
the recommended one per Availability Zone, up to 3, the user adds subnets in other Availability
Zones, or keeps the layout knowingly; for one with more subnets than that, the user removes subnets down to the recommended count, or keeps the layout knowingly; for a
`C3-sg-ingress-*` WARN, the user scopes the rule to the client CIDRs
or security groups, adds ingress for the ranges it names (this host, the VPC or client ranges)
or for the closed port it names, or confirms that those ranges, or the traffic that port
carries, need no access; for `C3-host-ingress` (no rule
allows this host, or its IP could not be determined; that matters only if it runs the definitions
import), the user adds ingress on 443 and 5671 for the address of the host that runs the import,
runs step 2 of provisioning from a host the rules allow, confirms that a rule already covers the
host that runs the import (when its IP could not be determined), or confirms that another host
runs the import; for `C4-host-reachability`, run step 2 of provisioning from inside
the VPC or (only if they ask) make the broker public, as the "Public broker" paragraph above
says; for the public-broker C4 WARN, the user
confirms public access or makes the broker private; for `C5-subnet-private`, choose private
subnets, one per Availability Zone; for a C5 "not checked" WARN (routes not checked for the
subnets it names, or route tables that could not be read or did not come back), the user confirms
which route table applies to each broker subnet and that it has no route to an internet gateway,
or associates such a route table with the subnet, or, when the route tables could not be read,
grants `ec2:DescribeRouteTables` and runs the pre-flight again; for `C6-subnet-nacl`, the user adds network ACL rules for the
ranges it names, numbered before any deny, confirms those ranges need no access, or, since a C6
WARN does not stop all use, keeps the broker creation going and fixes the ACL later; for a
"not checked" C6 WARN, the user confirms that the network ACLs allow that traffic, or grants
`ec2:DescribeNetworkAcls` and the pre-flight runs again; for "no network ACL came back for
<subnet>", the user confirms that subnet's ACL allows that traffic, or the pre-flight runs again;
for a "not checked" WARN that names `describe-availability-zones` or `describe-vpcs` (C1, C3, C4
or C6), the user grants `ec2:DescribeAvailabilityZones` or `ec2:DescribeVpcs` and the pre-flight
runs again, or confirms by hand what that check covers (the subnet count for the deployment
mode, or ingress, reachability and network ACLs for the VPC ranges); when that WARN names an
expired or invalid security token, the user refreshes the credentials and the pre-flight runs
again ("refresh the credentials and run the pre-flight again"), or confirms by hand.
For a C3, C4 or C5 WARN, the Gate 2 yes counts only when
the user also decides it; the same holds for a C6 WARN and a C1 WARN, "not checked" or
not. An option
that changes the network or
`create-broker.json` (the user scopes the rule or adds ingress, adds network ACL rules,
associates a route table, picks other subnets or adds or removes subnets,
makes the broker public, or makes the broker private) is not a Gate 2 yes by itself,
even with "go ahead": once the user says it is done, run the pre-flight again (with the user's
go-ahead) and show the Gate 2 summary again before any write. Running step 2 of provisioning from inside the VPC, or keeping the
finding as is, is recorded in `decisions.md` as the outcome of that WARN with the Gate 2 answer.
Without Python, check the same items by hand with `aws ec2 describe-*` and say
the pre-flight script did not run.

## 3. Credentials for the broker

- **OAuth 2.0:** confirm the IdP values in `configuration.conf` (JWKS URI, issuer, resource
  server ID) and, for a private broker, ask how it reaches the JWKS URI ([config-surfaces.md](config-surfaces.md) section 3). No admin password is needed when `Users` is omitted (OAuth 2.0 only). An admin kept
  with OAuth 2.0 (`auth_backends.2 = internal`, one entry in `Users`) gets its password from
  Secrets Manager exactly as with simple authentication below.
- **Simple authentication, or an admin kept with OAuth 2.0:** the admin password comes from AWS Secrets Manager and never
  appears in chat, logs, command lines or the output folder. If the user types a password in
  the chat, never repeat it in your answer (refer to it as `<redacted>`), do not write it to any
  file, and ask them to store it in Secrets Manager themselves. Ask for the secret's name or ARN.
  If the user has none, a new secret is one of the writes listed at Gate 2. Amazon MQ for RabbitMQ rules:
  at least 12 characters, at least 4 unique, no `,` `:` `=`; never `guest`.
- **Broker name and admin user name:** while `BrokerName` in `create-broker.json` is still a `CHANGE_ME_*` value, or (simple authentication, or an admin kept with OAuth 2.0) `Users[0].Username` is, ask for it in the one message that asks for every missing input. A broker name has 1 to 50 characters, letters, digits, `-` and `_` only, and cannot be changed after creation; an admin name has 2 to 100 characters, letters, digits, `-`, `.` and `_` only, never `guest` and never `monitoring-AWS-OWNED-DO-NOT-DELETE` ([CreateBroker](https://docs.aws.amazon.com/amazon-mq/latest/api-reference/brokers.html)). Ask again for a name with another character before it goes into a command. Set the names in `create-broker.json`, then run the admin-name check of [plan.md](plan.md) section 4: if a `definitions.json` user has that name, the import would change that user's password and tags, so ask the user to rename the application user or choose another admin name, and run `validate_definitions.py` on the changed file again with the same options as before. A self-managed RabbitMQ source chose the name before convert ran ([rabbitmq-source.md](rabbitmq-source.md), Bootstrap admin).
- **Application users (simple authentication):** every user in `definitions.json` that has a `CHANGE_ME_*` password gets its real password from its own Secrets Manager secret during the import (step 6), so no user is ever live with its placeholder. Ask for one secret name or ARN per such user in the one message that asks for every missing input (SKILL.md rule 1), and offer a new secret named `<broker-name>-<user>` as the default. If the user takes the default, or has no secret for an application user, that new secret is one of the writes listed at Gate 2. A user without a password, such as a client certificate user from a self-managed RabbitMQ source, gets no secret. The import gives such a user no password, so if a user of that name already exists on the broker, the import clears its password and it can no longer log in with one; step 6 therefore refuses a user without a password that has the admin user's name. A new secret per user is a Gate 2 write, generated with the same rules as the admin password. With OAuth 2.0 only there are no application users.
- **Before the Gate 2 summary (simple authentication):** check every application user name and every secret name or ARN that step 6 will use, the offered defaults included. Step 6 puts each one in single quotes: a user name with a single quote (`'`) goes in as `'\''` (SKILL.md rule 13), but a user name with a newline or another control character cannot go into it, because step 6 keeps the names it set one per line. Neither can a secret name or ARN with a character other than ASCII letters, digits and `/_+=.@:-`. Ask the user how to handle each one in the input message, for example rename the user, or leave it out of the import. A secret name the user gives in their answer gets the same check, and a follow-up question before the summary if it fails. To leave a user out, remove it and its `permissions` and `topic_permissions` entries from `definitions.json` before the import. Then run `validate_definitions.py` on the file again with the same options as before, which for a self-managed RabbitMQ source include `--source rabbitmq`. Leaving out only its `set_password` line does not work: it keeps its `CHANGE_ME_*` password, so step 6 imports nothing. After the import, the user creates that application user by hand, with its password and permissions. Each secret, the admin secret included, must hold only the password, as plain text. Step 6 refuses an application user's secret that is empty, is `None` (what the CLI prints for a secret with no `SecretString`), is shorter than 12 characters, holds a JSON object, such as a key/value secret, or holds a `CHANGE_ME_*` placeholder or `<redacted>`, and does not import.

## 4. Gate 2: approve broker creation

Show the summary only when no input question is left: every input that steps 2 and 3 ask for has an answer, every name the step 3 check flags is resolved, and `create-broker.json` holds no `CHANGE_ME_*` value except the admin password placeholder and the `Configuration` `Id` and `Revision`, which step 5 sets after Gate 2. Any other one (the broker and admin names, subnets, security groups, a KMS key ARN) is an input question. An answer to an input question is never Gate 2 approval ("create a new secret" answers the secret question; it does not approve the writes). A pre-flight WARN is not an input question: it goes into the summary as a decision (step 2), and an option that changes the network means a new pre-flight and a new summary. Nor is the optional Prometheus question: ask it inside the summary.

Show, in one message:

- what will be created: engine and version, instance type, deployment mode, storage size,
  subnets, security groups, public or private, authentication (for a private broker, its path
  to the identity provider), and the broker name the user
  chose, plus each raised resource limit in `configuration.conf` (`sizing.limits_to_raise` of
  that instance type);
- every AWS write that will run, in order: the admin secret and one secret per application user that has a `CHANGE_ME_*` password, each only if new; the configuration if any; the broker; and the definitions import, which sets each application user's real password from its secret (step 6), so every user has its real password before any client moves; and, as the user's own step after the import, each parameter that holds `<redacted>` in `definitions.json`, which the import leaves out (step 6); for an import into an existing broker, each object it would replace (step 6);
- with simple authentication, or an admin kept with OAuth 2.0, that each secret must hold only the password, as plain text, not a JSON object such as a key/value secret;
- the estimated monthly cost from the plan, which starts as soon as the broker exists; quote the plan's figure even when the plan priced another Region, and say which Region it was priced for; with simple authentication, or an admin kept with OAuth 2.0, also the Secrets Manager line (`cost.secrets`: the new secrets and their monthly cost, or no figure and the [AWS Secrets Manager pricing](https://aws.amazon.com/secrets-manager/pricing/) link), with API calls named and not estimated; if the step 3 answers changed the number of new secrets, re-run `size_and_cost.py` with the new `secrets_manager.new_secrets` first;
- the account and Region from step 1 (or "not confirmed");
- the pre-flight result (or "not run", and why), with every pre-flight WARN listed as a decision
  and its options, and "no client range checked" when it ran without `--client-cidr`;
- that the broker keeps running and billing until the user deletes it.

End with the gate line (SKILL.md rule 2). When the user answers, record the question and answer in `decisions.md`. Proceed only on a clear yes. "Looks good?"
or silence is not a yes. If the user says no, stop and offer the hand-over commands.

## 5. Create (after Gate 2)

Before the first command, pick a run ID for this provision session, `<broker-name>-<YYYYMMDDHHMMSS>` in UTC, and record it in `decisions.md` as `Provision run: <run-id>` (SKILL.md rule 9). Every private temporary file in steps 5 and 6 carries it in its name.

```bash
# only for each new secret (the admin, then one per application user): the value goes through a private temp file
(
umask 077
PW="$(mktemp "${TMPDIR:-/tmp}/amq-secret-"'<run-id>.XXXXXX')" || exit 1
trap 'rm -f "$PW"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
aws secretsmanager get-random-password --password-length 32 --exclude-characters ',:="\\' \
  --require-each-included-type --region <R> --query RandomPassword --output text | tr -d '\n' > "$PW" &&
  [ -s "$PW" ] && aws secretsmanager create-secret --name '<name>' --region <R> --secret-string "file://$PW"
)

# only if configuration.conf exists; use the EngineVersion from create-broker.json
aws mq create-configuration --engine-type RABBITMQ --engine-version <EngineVersion> --name '<name>' --region <R>
aws mq update-configuration --configuration-id <c-id> --region <R> \
  --data "$(base64 < <dir>/configuration.conf | tr -d '\n')"
# then set "Configuration": {"Id": "<c-id>", "Revision": <rev>} in create-broker.json

# simple authentication: inject the password into a private temporary copy only
(
umask 077
CB="$(mktemp "${TMPDIR:-/tmp}/amq-create-broker-"'<run-id>.XXXXXX')" || exit 1
trap 'rm -f "$CB"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
AMQ_ADMIN_PASSWORD="$(aws secretsmanager get-secret-value --secret-id '<secret>' --region <R> \
  --query SecretString --output text)" \
python3 -I -c 'import json,os,sys; p=os.environ["AMQ_ADMIN_PASSWORD"]; (p and not any(ord(c) < 32 or ord(c) == 127 for c in p)) or sys.exit("no password read for the admin user, or it holds a newline or another control character: stop"); d=json.load(open(sys.argv[1])); d["Users"][0]["Password"]=p; json.dump(d, open(sys.argv[2], "w"))' \
  <dir>/create-broker.json "$CB" &&
  [ -s "$CB" ] && aws mq create-broker --cli-input-json "file://$CB" --region <R>
)
# OAuth 2.0 only: aws mq create-broker --cli-input-json 'file://<dir>/create-broker.json' --region <R>

# wait for RUNNING (poll about once a minute)
aws mq describe-broker --broker-id <b-id> --region <R> --query BrokerState --output text
```

If the process was killed or the host crashed during these commands, delete only the `${TMPDIR:-/tmp}/amq-secret-<run-id>.*` and `${TMPDIR:-/tmp}/amq-create-broker-<run-id>.*` files, with the run ID from `decisions.md`, and only when no command of this session is still running. Never delete `amq-*` files with another run ID or none: they belong to another session.

Record the broker ID in `decisions.md`.

**If creation fails** (`CREATION_FAILED`, or an API error): before any AWS call, give the likely
causes (IAM permissions, subnets, security groups, quota) and the rules below. Then offer to read
the error with `aws mq describe-broker` (read-only, with the user's go-ahead, rule 6). If the
user declines or the account cannot be read, hand over the command and say what to look for in
its output. Deleting the failed broker (`aws mq delete-broker`) is a separate write
that needs its own explicit yes: say so and ask for it. A request to "clean it up" or retry is
not that yes: do not bundle the delete into a multi-step plan approved as a whole; after its
own yes, run it as a single step. Do not retry silently, and
do not leave a failed broker without telling the user. Tell the user too that each secret created
in this step stays, and bills, when the broker failed or is deleted: a retry can use it again, and
deleting it is another separate write with its own yes.

## 6. Import the topology (after Gate 2)

Before the block below, run `validate_definitions.py` on `<dir>/definitions.json` again, with the
same options as before (`--source rabbitmq` for a self-managed RabbitMQ source). Each
binding-end WARN (a non-built-in `amq.*` end included) needs its Gate 1 outcome in `decisions.md` ([config-surfaces.md](config-surfaces.md) section 4, Binding ends); unresolved, the import
fails with HTTP 400 `resources_missing` for that binding. If one has none, ask the user before
you import, name the binding, and record the answer. This is a
question, not a stop: import once the user has answered, after validating the file again if the
answer changed it.

```bash
CONSOLE="$(aws mq describe-broker --broker-id <b-id> --region <R> --query 'BrokerInstances[0].ConsoleURL' --output text)"
# credentials reach curl on stdin (-K -), never on the command line; curl reads one option per line,
# so \ and " are escaped, and a secret that is empty or holds a newline or another control character
# inside it is refused (a trailing newline cannot be told from the one aws adds: it is dropped, and
# the password then fails to authenticate); on refusal the function hands curl only a config that
# allows no network protocol, so curl sends nothing (checked on curl 7.72 to 8.11: before 8.7 curl
# says the protocol is not supported; 8.7 and later stop at the line that is not an option)
amq_auth() { local p; p="$(aws secretsmanager get-secret-value --secret-id '<secret>' \
  --region <R> --query SecretString --output text)" || p=
  case "$p" in ""|*[[:cntrl:]]*) echo "amq_auth: no password read from the secret, or it holds a newline or another control character: stop" >&2
    printf '%s\n' 'proto = "=file"' amq-auth-refused; return 1 ;; esac
  p="${p//\\/\\\\}"; printf 'user = "<admin-user>:%s"\n' "${p//\"/\\\"}"; }
# simple authentication: each application user's real password goes into a private temporary copy only.
# The subshell keeps umask 077 out of your shell; the traps delete the copy on exit, Ctrl-C, kill or a dropped session.
(
umask 077
DEFS="$(mktemp "${TMPDIR:-/tmp}/amq-definitions-"'<run-id>.XXXXXX')" || exit 1
trap 'rm -f "$DEFS"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
cp <dir>/definitions.json "$DEFS" || exit 1
set_password() {
  AMQ_USER="$1" AMQ_SECRET="$2" AMQ_PASSWORD="$(aws secretsmanager get-secret-value --secret-id="$2" \
    --region <R> --query SecretString --output text)" \
  python3 -I -c 'import json, os, sys
n, s, p = os.environ["AMQ_USER"], os.environ["AMQ_SECRET"], os.environ["AMQ_PASSWORD"]
p or sys.exit("no password read for " + n + " from the secret " + s)
p == "None" and sys.exit("the secret " + s + " for " + n + " has no SecretString")
len(p) < 12 and sys.exit("the secret " + s + " for " + n + " is shorter than 12 characters")
(p.startswith("CHANGE_ME") or "<redacted>" in p) and sys.exit("the secret " + s + " for " + n + " holds a placeholder, not a real password")
try:
    is_object = isinstance(json.loads(p), dict)
except ValueError:
    is_object = False
is_object and sys.exit("the secret for " + n + " holds a JSON object, not only the password: name a secret whose whole value is the password")
d = json.load(open(sys.argv[1]))
[u.update(password=p) for u in d.get("users", []) if u.get("name") == n]
json.dump(d, open(sys.argv[1], "w"))' "$DEFS" && SET_USERS="$SET_USERS$1"$'\n'
}
SET_USERS=
# one line per application user: its exact name and its secret name or ARN, each in single quotes
set_password '<user>' '<user-secret>'
set_password '<user>' '<user-secret>'
# import only when every user with a password got it from its secret above (never a password from the file itself) and no user has a password_hash;
# parameters holding <redacted> are left out of the copy and listed, to create with their real values after the import
AMQ_SET="$SET_USERS" AMQ_ADMIN='<admin-user>' python3 -I -c 'import json,os,sys
d = json.load(open(sys.argv[1])); done = os.environ["AMQ_SET"].split("\n")
left = [str(u.get("name")) for u in d.get("users", []) if "password_hash" in u or ("password" in u and (not u.get("name") or u.get("name") not in done))]
left and sys.exit("no password read from a secret, or a password_hash, for: " + ", ".join(left))
[u for u in d.get("users", []) if u.get("name") == os.environ["AMQ_ADMIN"] and "password" not in u] and sys.exit("the user " + os.environ["AMQ_ADMIN"] + " has no password: the import would clear the admin password; remove it from definitions.json")
for k in ("parameters", "global_parameters"):
    out = [p for p in d.get(k, []) if "<redacted>" in json.dumps(p)]
    out and print("left out of the import, create after it with the real value:", k, ", ".join(str(p.get("name")) for p in out), file=sys.stderr)
    k in d and d.update({k: [p for p in d[k] if p not in out]})
"<redacted>" in json.dumps(d) and sys.exit("a <redacted> value is left outside parameters: fix definitions.json")
json.dump(d, open(sys.argv[1], "w"))' "$DEFS" &&
  amq_auth | curl -sS --fail -K - -H 'content-type: application/json' \
    -X POST "$CONSOLE/api/definitions" --data @"$DEFS"
)
# a "no password read from a secret" or "<redacted> value is left" line means the import did not run: stop, fix it, and run the block again
# record each parameter listed as "left out of the import" as a `Left out of import: <parameter>` entry in decisions.md (SKILL.md rule 9); creating it with its real value after the import is the user's step (below)
amq_auth | curl -sS --fail -K - "$CONSOLE/api/queues"   # likewise /api/exchanges, /api/policies, /api/bindings
```

If the import POST fails with HTTP 400 `resources_missing` for a binding end the user said exists on the broker, that binding is missing: still read the broker back, report the binding as missing in the matched or missing comparison below, and ask the user that binding-end decision again.

If the process was killed or the host crashed during this block, delete only the `${TMPDIR:-/tmp}/amq-definitions-<run-id>.*` files, with the run ID from `decisions.md`, and only when no command of this session is still running; never those with another run ID or none.

**Parameters left out of the import.** Each parameter the block lists as left out holds a secret, such as a shovel or federation URI with a password. Creating it is the user's own step, named in the Gate 2 summary. The user writes its entry as `definitions.json` lists it (`vhost`, `component`, `name` and `value`; `name` and `value` for a global parameter), with the real value in place of `<redacted>`, into a file only they can read (`chmod 600`) outside the output folder, sends it as below, and then deletes the file. You never see, type or write the value. URL-encode the vhost and the parameter name (`%2F` for `/`, SKILL.md rule 13).

```bash
amq_auth | curl -sS --fail -K - -H 'content-type: application/json' \
  -X PUT "$CONSOLE"'/api/parameters/<component>/<vhost>/<name>' --data @'<private-file>'
amq_auth | curl -sS --fail -K - -H 'content-type: application/json' \
  -X PUT "$CONSOLE"'/api/global-parameters/<name>' --data @'<private-file>'
```

With OAuth 2.0 only, `definitions.json` has no users, so import it as is (`--data @<dir>/definitions.json`) unless it holds `<redacted>` values: then import a private copy without the parameters that hold them, as the block above does. Use a management token from the user's IdP instead of the admin password. The user saves the token, and only the token, on one line in a file only they can read (`chmod 600`) outside the output folder, and you put its path in place of `<token-file>` in single quotes (`'<token-file>'`, SKILL.md rule 13). It reaches curl on standard input, never on the command line: `amq_token` takes the place of `amq_auth` in every command of this skill.

```bash
amq_token() { local t; t="$(cat '<token-file>')" || t=
  case "$t" in ""|*[[:cntrl:]]*) echo "amq_token: the token file is empty or unreadable, or holds more than one line or a control character: stop" >&2
    printf '%s\n' 'proto = "=file"' amq-token-refused; return 1 ;; esac
  t="${t//\\/\\\\}"; printf 'header = "Authorization: Bearer %s"\n' "${t//\"/\\\"}"; }
amq_token | curl -sS --fail -K - -H 'content-type: application/json' \
  -X POST "$CONSOLE/api/definitions" --data @<dir>/definitions.json
```

**Import into an existing broker.** The import never deletes an object, but it is not add-only:
it leaves an existing queue or exchange as it is and replaces each user (password and tags
included), permission, topic permission, policy and parameter of the same name. So for a broker
this session did not create, before Gate 2 and with the user's go-ahead (SKILL.md rule 6), list
the names already there (`CONSOLE` and `amq_auth` from the blocks above, `amq_token` with OAuth
2.0 only; it prints no password hash or value), and name each one `definitions.json` also lists
in the Gate 2 summary:

```bash
for r in users permissions topic-permissions policies parameters global-parameters; do echo "== $r"
  amq_auth | curl -sS --fail -K - "$CONSOLE/api/$r" | python3 -I -c 'import json,sys
for o in json.load(sys.stdin): print(o.get("vhost", ""), o.get("component", "") or o.get("exchange", ""), o.get("name") or o.get("user"))'; done
```

After the import, compare the broker with `definitions.json` and report each object as matched or missing. Never import `definitions.json` itself while it lists users, because their `CHANGE_ME_*` passwords would go live. Record each AMQPS endpoint exactly as `describe-broker` reports it (`BrokerInstances[].Endpoints`; do not build one from the broker ID) in `decisions.md` for migrate-clients, and with simple authentication also each application user's secret name (never its value). For a dual-stack or IPv6 broker, mark the endpoint that ends in `on.aws` as the one for IPv6 clients ([connecting to Amazon MQ](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/connect-to-amazonmq.html)); if none is listed, ask the user for it. There is no `rabbitmqctl` on Amazon MQ for RabbitMQ: the management API is the only bulk import path.

If this host cannot reach a private broker's console, hand over these commands to run from
inside the VPC and stop.

## Notes

- `definitions.json` is kept as a standalone artifact. If Amazon MQ for RabbitMQ adds loading definitions at
  broker creation, step 6 folds into step 5 without changing the file.
