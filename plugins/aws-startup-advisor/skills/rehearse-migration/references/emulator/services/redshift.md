---
key: redshift
name: Amazon Redshift
kind: datastore
modes: emulator, not_available
---

The emulator accepts clusters, subnet and parameter groups, so the Terraform applies. SQL reaches it two ways: the Redshift Data API, through the emulator's AWS endpoint, and a PostgreSQL-protocol listener for the cluster.

Verified by hand: v1.0.1509: a single-node cluster reached `available`; `aws redshift-data execute-statement` ran `select 1+1` and returned 2; `psql` from a container sharing the emulator's network ran the same query on the cluster's local listener. The endpoint DescribeClusters reports (`0.0.0.0`, port 5439) refused connections.

## Conditions

For `emulator`:

- An application that uses the **Data API** needs nothing more than the preview's environment file.
- An application that connects with a **driver** uses the `host` and `port` listed for the cluster under `terraform.local_endpoints` in `rehearsal-report.json` (`rehearse.py terraform` finds the listener, because the reported endpoint is not served). Put the entry's `basis` in the component's `reason`.

Use `not_available` when the cluster is listed under `terraform.local_endpoints_unresolved`, or when the application's SQL fails in this rehearsal. Do not put a PostgreSQL container in its place: it is a different engine, and what would run on it says little about Redshift.

## Limits

- Only `select 1+1` was checked. AWS's published tests for the cluster's SQL endpoint all fail (0 of 14 in `fidelity/redshift/summary.json`), among them temporary credentials and Redshift-specific behavior; Data API tests pass (38 of 39). Treat every query the application needs as evidence only once it ran in this rehearsal.
- Distribution and sort keys, workload management, Spectrum and COPY from Amazon S3 are not exercised.
