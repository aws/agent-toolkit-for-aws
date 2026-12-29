---
key: opensearch
name: Amazon OpenSearch Service
kind: datastore
modes: stand_in, not_available
---

Control plane only for the preview. Use an OpenSearch container when the machine has memory for it.

Not verified by hand. This rests on the published scores alone.

## Limits

- An OpenSearch container needs about 1 GB of memory. Use `not_available` when search is optional in the application.
