---
name: aws-network-monitoring
description: >-
  Determines whether the AWS network or the workload caused a latency or packet-loss
  problem, and sets up network monitoring or reviews what is missing: Network Flow Monitor
  (health indicator, top contributors, agent install and troubleshooting), Performance
  Monitor (AWS network path health), Infrastructure Performance (Region and AZ
  latency), Network Synthetic Monitor (probes to
  on-premises and other private endpoints), and Internet Monitor (internet-path slowness for users by location
  or ISP, internet weather and outages). Applies to network path health and
  Network Flow Monitor agent issues (IAM, SSM install, HTTP 403, no metrics).
version: 2
---

# AWS Network Monitoring

## Overview

Domain expertise for monitoring the network your workloads use, and for telling an
AWS network problem from a workload problem. Four services, picked by the question:
Network Flow Monitor (your workload traffic, needs agents), Performance Monitor
(AWS-measured paths, no agents), Network Synthetic Monitor (probes you configure, such as to on-premises),
and Internet Monitor (the internet path to end users). Network Flow Monitor agent
install, IAM and troubleshooting are in the agent files below.
Network Flow Monitor agents are lightweight software that publish TCP performance
metrics (round-trip time, retransmissions, timeouts, data transferred) to the Network Flow Monitor backend.

**Works best with** the [AWS MCP server](https://docs.aws.amazon.com/aws-mcp/) — enables running SSM commands, attaching IAM policies, and validating agent status directly. All guidance also works with standard AWS CLI access.

## Routing

| User need | Action |
|-----------|--------|
| Was it the AWS network or my workload, or which workloads are worst (timeouts, retransmissions, round-trip time) | Read [network-path-performance.md](references/network-path-performance.md) |
| Monitor latency and packet loss to on-premises (Direct Connect or VPN) or over PrivateLink, nothing installed | Use Network Synthetic Monitor (API `networkmonitor`, formerly CloudWatch Network Monitor). See [monitoring-recommendations.md](references/monitoring-recommendations.md) |
| Latency between Regions or AZs, or whether AWS network degradation affects my workloads (Performance Monitor) | Read [network-path-performance.md](references/network-path-performance.md) |
| What monitoring should I use or recommend, or what monitoring am I missing | Read [monitoring-recommendations.md](references/monitoring-recommendations.md) |
| "How's the internet weather?" / are there global internet outages right now (no monitor needed) | Read [internet-monitor.md](references/internet-monitor.md) |
| Installing Network Flow Monitor agents on EC2 | Read [agent-install-ec2.md](references/agent-install-ec2.md) |
| Configuring IAM for Network Flow Monitor agents | Read [agent-permissions.md](references/agent-permissions.md) |
| Troubleshooting Network Flow Monitor agents (403, no metrics, connectivity) | Read [troubleshooting.md](references/troubleshooting.md) |
| Spans multiple areas | Read the most specific reference first, then consult others as needed |

## Guardrail — where this skill's own files live (MCP vs local install)

This skill can be loaded two ways, and they resolve the skill's own bundled
files from different places. Determine how the skill was loaded before reading
a reference:

- **Loaded through the AWS MCP `retrieve_skill` tool:** The skill is not
  installed on the local filesystem. You MUST fetch each reference via
  `retrieve_skill` with the `file` parameter (e.g.
  `file="references/network-path-performance.md"`). Do NOT `file_read` these
  paths locally — they do not exist on disk.
- **Installed locally** (e.g. `.kiro/skills/aws-network-monitoring/` or
  `~/.claude/skills/aws-network-monitoring/`): Read files from the local skill
  directory using relative paths.

This distinction applies only to the skill's own packaged files. User data and
session artifacts are always read from and written to the user's working
directory. Never fetch or write customer data through `retrieve_skill`.

## Files

| File | Content |
|------|---------|
| [internet-monitor.md](references/internet-monitor.md) | Internet Monitor: internet weather (global internet health) and which resources a monitor can hold |
| [network-path-performance.md](references/network-path-performance.md) | Is it the AWS network or my workload: Infrastructure Performance, Performance Monitor and Network Flow Monitor data |
| [monitoring-recommendations.md](references/monitoring-recommendations.md) | Comparison of the four monitors, and the coverage review procedure |
| [agent-install-ec2.md](references/agent-install-ec2.md) | End-to-end Network Flow Monitor agent installation via SSM Distributor, activation, verification |
| [agent-permissions.md](references/agent-permissions.md) | IAM policy setup for Network Flow Monitor agent metric publishing |
| [troubleshooting.md](references/troubleshooting.md) | Error → cause → fix for Network Flow Monitor agent issues (HTTP 403, missing metrics, connectivity) |

## Supported versions

For supported Linux distributions, kernel versions, and architectures, see the
[AWS documentation](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-NetworkFlowMonitor-agents-versions.html).
Windows is not supported.

## Security Considerations

- **Least-privilege IAM**: Attach only `CloudWatchNetworkFlowMonitorAgentPublishPolicy` for publishing metrics and `AmazonSSMManagedInstanceCore` for SSM management. Do not use `*FullAccess` policies.
- **Private subnets**: When the instance is in a private subnet, prefer VPC endpoints for SSM (`com.amazonaws.<region>.ssm`, `.ssmmessages`, `.ec2messages`) over a NAT gateway to keep traffic on the AWS network.
- **Creating monitors and scopes**: create a Performance Monitor, Network Flow Monitor scope or monitor, Network Synthetic Monitor or Internet Monitor monitor only after the customer agrees, with a role limited to that service's create and read actions.
- **Credential storage**: Never embed AWS credentials on the instance; the publish policy MUST be attached to the instance role, not configured as static keys.
- **Audit trail**: Ensure CloudTrail is enabled in the account so SSM `SendCommand` invocations and IAM `AttachRolePolicy` actions performed during agent setup are logged for security investigations.
- **References**: [CloudWatch Network Flow Monitor security](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-NetworkFlowMonitor-security.html), [IAM best practices](https://docs.aws.amazon.com/IAM/latest/UserGuide/best-practices.html)
