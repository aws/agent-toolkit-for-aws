---
key: eks
name: Amazon EKS
kind: compute
modes: container, not_available
---

The emulator accepts clusters, node groups and add-ons. The preview runs each workload's image as a container beside the emulator.

Not verified by hand. This rests on the published scores alone.

## Conditions

- Each workload has a pullable image and its configuration can be read from the manifests.

## Limits

- No Kubernetes behavior is previewed: scheduling, services, ingress, config maps and IRSA.
