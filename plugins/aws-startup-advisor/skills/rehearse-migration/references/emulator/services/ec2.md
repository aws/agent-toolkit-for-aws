---
key: ec2
name: Amazon EC2 and VPC networking
kind: other
modes: emulator
---

The emulator accepts VPCs, subnets, route tables, gateways and security groups, so the network in the generated Terraform applies.

Verified by hand: v1.0.1504: VPC, subnets, internet gateway, route and security group created; the missing-route pull failure observed.

## Limits

- The scores show the most control-plane gaps of any service; expect some resources to be `NOT_IMPLEMENTED`.
- Whether an instance runs a workload was not verified. Treat an application that runs on EC2 instances as a `compute` component in `not_available` mode, with no `aws.emulator_service` (this entry describes networking, not compute). Running such an application from a container image is not supported in this version.
- Network reachability is partly modelled: a Fargate task in a subnet with no route to an internet gateway failed to pull its image, as on AWS. Do not rely on it to prove a network design.
