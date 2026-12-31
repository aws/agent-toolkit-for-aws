---
key: elbv2
name: Elastic Load Balancing (ALB and NLB)
kind: edge
modes: not_available
---

The emulator accepts load balancers, target groups and listeners, so the Terraform applies. It forwards only to targets the emulator runs itself, which does not include your containers; in the preview the browser reaches the container's port directly.

Verified by hand: v1.0.1504: an ALB forwarded to a task the emulator ran and answered 200 at 127.0.0.1 on an emulator port; v1.0.1325: CertificateNotFound for a placeholder certificate.

## Limits

- An HTTPS listener needs its ACM certificate to exist; a placeholder ARN is rejected with CertificateNotFound, as on AWS.
- The published DNS name is a local address and port, not a host name.
- Routing rules, health-check replacement, TLS termination and stickiness are not previewed.
