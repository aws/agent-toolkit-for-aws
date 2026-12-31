# Monitoring recommendations and coverage review

Which monitoring to recommend for which need, and how to review what an account is missing.

## Which monitor for which need

| I want to know                                                        | Use                       |
| --------------------------------------------------------------------- | ------------------------- |
| Is my app or the AWS network the cause, and which workloads are worst | Network Flow Monitor      |
| Is AWS degrading the paths my VPCs use, with no agents                | Performance Monitor       |
| Is the link to on-premises, or a PrivateLink path, healthy            | Network Synthetic Monitor |
| Is the internet or an ISP slowing my users                            | Internet Monitor          |

**Performance Monitor** (`networkflowmonitor`, `*-performance-monitor`)

- Measures: impact score and latency of network paths, inferred from AWS network monitoring signals, not your own traffic.
- Covers: AZ pairs, other Regions and AWS services, per AZ pair with subnet-flow drill-down.
- Best for: many VPCs or accounts with no agents. It is protocol-agnostic, so it also catches UDP degradation.
- Needs: a monitor on the VPCs. Not for workload-level ranking.

**Network Flow Monitor** (`networkflowmonitor`)

- Measures: timeouts, retransmissions, round-trip time, data transferred and a health indicator, from your real traffic. It is the most accurate of the four.
- Covers: your traffic within and between Regions, including AWS services, per flow (TCP 5-tuple) and per agent host.
- Best for: is it my app or the AWS network, and which workloads are worst.
- Needs: agents on EC2, a scope and a monitor. Not for internet or on-premises paths.

**Network Synthetic Monitor** (`networkmonitor`, formerly CloudWatch Network Monitor)

- Measures: packet loss and round-trip time of probes. Accurate on what it tests, blind to paths you did not configure.
- Covers: on-premises over Direct Connect or VPN, and AWS-to-AWS (PrivateLink, VPC-to-VPC, cross-Region), to any endpoint reachable by private IP, per configured path.
- Best for: Direct Connect or VPN slowness, and a flaky PrivateLink path.
- Needs: a probe per path, which is a VPC subnet plus a destination IP, protocol and port. Its health indicator covers only Direct Connect and inter-Region paths.

**Internet Monitor** (`internetmonitor`)

- Measures: availability and performance of the internet path to your users, inferred from internet measurements.
- Covers: the public internet between AWS and your users, per city and ISP.
- Best for: is it the ISP or the internet for my users.
- Needs: a monitor on VPCs, CloudFront distributions, NLBs or WorkSpaces directories. Not for traffic between AWS resources.

Infrastructure Performance (AWS-measured network latency between Regions, between AZs and within an AZ) and the internet weather feed (global internet health) are single read-only APIs, not monitors. They need no setup. See [network-path-performance.md](network-path-performance.md) and [internet-monitor.md](internet-monitor.md).

## Coverage review

For "what monitoring am I missing" or "review my network monitoring". Review the account and Region the customer is working in, or the ones they name. For each service, list what exists and what should be covered, then compare.

- Network Flow Monitor: `list-scopes` (its targets are accounts and Regions) and `list-monitors`, then `get-monitor` for each monitor's local resources. There should be a scope that targets the accounts and Regions with workloads, and a monitor whose local resources name each VPC with workloads, or its subnets, AZs, Region or EKS cluster.
- Performance Monitor: `list-performance-monitors`, then `get-performance-monitor` for its target VPCs. Each VPC whose paths matter should be a target.
- Network Synthetic Monitor: `aws networkmonitor list-monitors`, then `get-monitor` for each monitor's probes (source subnet and destination IP). There should be at least one probe for each path to on-premises, for example each Direct Connect virtual interface.
- Internet Monitor: `aws internetmonitor list-monitors`, then `get-monitor` for each monitor's `Resources`. Only internet-facing resources should be covered: VPCs with an attached internet gateway, enabled CloudFront distributions, Network Load Balancers with `Scheme: internet-facing` (`describe-load-balancers` also returns Application and Gateway Load Balancers, which a monitor can't hold) and WorkSpaces directories.

Then:

- `describe-vpcs` returns a VPC ID, but a monitor's resources are ARNs. Build `arn:aws:ec2:<region>:<account>:vpc/<vpc-id>` before comparing, or every VPC will look uncovered.
- For Internet Monitor, compare the other resource types by ARN too. `list-distributions` and `describe-load-balancers` already return ARNs; `describe-workspace-directories` returns a directory ID, so build `arn:aws:workspaces:<region>:<account>:directory/<directory-id>`.
- A resource type that returns nothing is "none found", not a gap. A resource that is not internet-facing, such as a VPC with no internet gateway or an internal NLB, is not a gap for Internet Monitor. With no on-premises connection, there is nothing for Network Synthetic Monitor to cover.
- State what you listed for each service, so the customer can see the review was complete. Name each gap by its ID, grouped by service.
- Offer to create the missing monitors and wait. Create nothing without the customer's explicit yes. Which resource types can share an Internet Monitor monitor is in [internet-monitor.md](internet-monitor.md).
