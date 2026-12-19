# Route B2 Recipe: Private DMS Instance Plus a Relay

## Purpose

The create steps for Route B2: a private dual-stack DMS replication instance that reaches an IPv6-only Supabase host through a small relay host in the same VPC. The facts, the pros and cons and the tested status are in `references/shared/prerequisites-and-connectivity.md` ("Connectivity Routes: Facts" and "Route B2 relay: when to use it"). The instance command is in `references/phases/mobilize/mobilize-replication.md`, Step 3b. This file holds everything else that Route B2 needs. The route ran once (DMS 3.5.4, 2026-12-15).

Create these resources only when the user chose Route B2 from the facts table. Route B2 is never offered first and never chosen for the user.

## Consent before the first command

Tell the user, and wait for a yes:

```text
"Route B2 keeps the replication instance and Aurora private. It adds a small relay host that you operate: a t4g.nano EC2 instance in your VPC that copies the database connection to Supabase over IPv6. It stores no credential. It adds about $18 per month to the instance's $27 (about $4 for one week; AWS Price List, us-east-1, queried 2026-12-15). It is a host you patch and delete afterwards, with the other resources that Route B2 adds (13 resources in the tested run). The DMS source endpoint uses require or verify-ca, not verify-full, because the endpoint host is the relay's private address. Do you want Route B2? Please answer yes or no."
```

Record the answer in `decisions.network_consent` and the choice in the migration notes. Print the delete commands for every resource below at the same time.

## Steps

1. **Network.** Two new subnets in two Availability Zones, each with an IPv6 block, and one route table with `::/0` to an egress-only internet gateway (the VPC's existing one, or create it) and no internet gateway or NAT route. Check first, read-only, that the gateway exists and is attached.
2. **Secrets Manager endpoint.** An interface endpoint in both subnets. The DMS page says the endpoint's subnets must be the same as the subnets in the replication subnet group ([Configuring VPC endpoints for AWS DMS](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_VPC_Endpoints.html), read 2026-12-17). Read "Route B2 relay: when to use it" about private DNS before you create it in a VPC that other workloads share. Add `secretsManagerEndpointOverride=<endpoint DNS name>` to the `--extra-connection-attributes` of both DMS endpoints (`references/phases/mobilize/mobilize-replication.md`, Step 1b).
3. **Replication instance.** The route C command from Step 3b with `--network-type DUAL` added, in the replication subnet group made of the two new subnets.
4. **Relay security group.** Inbound TCP 5432 from the DMS security group only, and outbound TCP 5432 to IPv6 addresses only:

   ```bash
   aws ec2 create-security-group --group-name dms-relay-<project-name> --description "DMS relay" --vpc-id <vpc-id> --tag-specifications 'ResourceType=security-group,Tags=[{Key=Project,Value=<project-tag>}]' --region <aws-region>
   aws ec2 authorize-security-group-ingress --group-id <relay-sg-id> --protocol tcp --port 5432 --source-group <dms-sg-id> --region <aws-region>
   aws ec2 authorize-security-group-egress --group-id <relay-sg-id> --ip-permissions 'IpProtocol=tcp,FromPort=5432,ToPort=5432,Ipv6Ranges=[{CidrIpv6=::/0,Description=relay to Supabase over IPv6}]' --region <aws-region>
   ```

   A new security group carries outbound rules that allow all traffic. Read them, then revoke each one that allows all traffic by its rule id:

   ```bash
   aws ec2 describe-security-group-rules --filters Name=group-id,Values=<relay-sg-id> --query "SecurityGroupRules[?IsEgress].[SecurityGroupRuleId,IpProtocol,FromPort,CidrIpv4,CidrIpv6]" --output text --region <aws-region>
   aws ec2 revoke-security-group-egress --group-id <relay-sg-id> --security-group-rule-ids <all-traffic-rule-id> --region <aws-region>
   ```

5. **Relay host.** Launch it in one of the new subnets with no public IPv4 address, one IPv6 address, IMDSv2 required, no instance profile, no key pair and an encrypted gp3 volume:

   ```bash
   aws ec2 run-instances --image-id <al2023-arm64-ami-id> --instance-type t4g.nano --subnet-id <relay-subnet-id> --security-group-ids <relay-sg-id> --ipv6-address-count 1 --no-associate-public-ip-address --metadata-options HttpTokens=required --block-device-mappings 'DeviceName=/dev/xvda,Ebs={VolumeSize=8,VolumeType=gp3,Encrypted=true,DeleteOnTermination=true}' --user-data file://relay-userdata.sh --tag-specifications 'ResourceType=instance,Tags=[{Key=Name,Value=dms-relay-<project-name>},{Key=Project,Value=<project-tag>}]' --region <aws-region>
   ```

   `relay-userdata.sh` holds no credential. It starts a TCP forwarder with keepalives under systemd and prints the resolved addresses and the PostgreSQL SSL reply as a self-test. `<source-host>` is the Supabase host name:

   ```bash
   #!/bin/bash
   exec > >(logger -t relay -s 2>/dev/console) 2>&1
   cat >/opt/relay.py <<'PY'
   import asyncio, socket
   HOST, PORT = "<source-host>", 5432
   def keepalive(w):
       s = w.get_extra_info("socket")
       s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
       s.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 30)
       s.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 10)
       s.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 6)
   async def pipe(r, w):
       try:
           while True:
               data = await r.read(65536)
               if not data:
                   break
               w.write(data)
               await w.drain()
       except Exception:
           pass
       finally:
           try:
               w.close()
           except Exception:
               pass
   async def handle(cr, cw):
       try:
           sr, sw = await asyncio.open_connection(HOST, PORT, family=socket.AF_INET6)
       except Exception as e:
           print("upstream connect failed:", e, flush=True)
           cw.close()
           return
       keepalive(cw)
       keepalive(sw)
       await asyncio.gather(pipe(cr, sw), pipe(sr, cw))
   async def main():
       server = await asyncio.start_server(handle, "0.0.0.0", PORT)
       await server.serve_forever()
   asyncio.run(main())
   PY
   python3 - <<'PY'
   import socket
   try:
       print("resolved:", [a[4][0] for a in socket.getaddrinfo("<source-host>", 5432, socket.AF_UNSPEC, socket.SOCK_STREAM)])
       s = socket.create_connection(("<source-host>", 5432), 8)
       s.sendall(bytes.fromhex("0000000804d2162f"))
       print("ssl reply:", s.recv(1))
   except Exception as e:
       print("selftest failed:", repr(e))
   PY
   cat >/etc/systemd/system/relay.service <<'UNIT'
   [Unit]
   After=network-online.target
   [Service]
   ExecStart=/usr/bin/python3 /opt/relay.py
   Restart=always
   [Install]
   WantedBy=multi-user.target
   UNIT
   systemctl daemon-reload && systemctl enable --now relay.service
   ```

   Read the self-test with `aws ec2 get-console-output --instance-id <relay-instance-id> --latest --output text --region <aws-region>`. The line `ssl reply: b'S'` shows that the relay reaches Supabase over IPv6. The tested run used Amazon Linux 2023 and its system `python3`, with no package install.
6. **Source secret and endpoint.** The secret's `host` is the relay's private IPv4 address. Use `SslMode` `require`, or `verify-ca` with the Supabase root CA imported into DMS (`verify-full` fails on the relay address: the certificate names the Supabase host, not the relay). Then run Step 6 of the DMS setup. If the source connection test fails, read `describe-connections`, the relay console output and the relay security group before you change anything, and ask the user before you fall back to a public instance.

## Delete order

Delete in this order, and confirm each is gone before the next: the task, the DMS endpoints, the replication instance, the relay host, the Secrets Manager endpoint, the replication subnet group, the extra rule on the Aurora security group, the three security groups (relay, endpoint, DMS), the route table and its associations, the two subnets, the secrets, and the access role. The tested run created 13 resources for the route.
Delete commands, in the same order. Print them with the consent text and run each one only after the user says so:

```bash
aws dms delete-replication-task --replication-task-arn <task-arn> --region <aws-region>
aws dms delete-endpoint --endpoint-arn <source-endpoint-arn> --region <aws-region>
aws dms delete-endpoint --endpoint-arn <target-endpoint-arn> --region <aws-region>
aws dms delete-replication-instance --replication-instance-arn <replication-instance-arn> --region <aws-region>
aws ec2 terminate-instances --instance-ids <relay-instance-id> --region <aws-region>
aws ec2 delete-vpc-endpoints --vpc-endpoint-ids <secrets-manager-endpoint-id> --region <aws-region>
aws dms delete-replication-subnet-group --replication-subnet-group-identifier <replication-subnet-group> --region <aws-region>
aws ec2 revoke-security-group-ingress --group-id <aurora-sg-id> --security-group-rule-ids <extra-rule-id> --region <aws-region>
aws ec2 delete-security-group --group-id <relay-sg-id> --region <aws-region>
aws ec2 delete-security-group --group-id <endpoint-sg-id> --region <aws-region>
aws ec2 delete-security-group --group-id <dms-sg-id> --region <aws-region>
aws ec2 disassociate-route-table --association-id <association-id> --region <aws-region>
aws ec2 delete-route-table --route-table-id <route-table-id> --region <aws-region>
aws ec2 delete-subnet --subnet-id <subnet-id> --region <aws-region>
aws secretsmanager delete-secret --secret-id <secret-name> --recovery-window-in-days 7 --region <aws-region>
```

Repeat the `disassociate-route-table` and `delete-subnet` commands for each of the two subnets. Delete the access role last: detach or delete its policies, then `aws iam delete-role --role-name <role-name>`.
