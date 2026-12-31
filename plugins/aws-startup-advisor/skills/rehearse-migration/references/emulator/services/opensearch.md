---
key: opensearch
name: Amazon OpenSearch Service
kind: datastore
modes: emulator, stand_in, not_available
---

The emulator accepts domains, so the Terraform applies, and it serves the OpenSearch REST API at the endpoint it reports. Use it first; it needs no extra container and no extra memory.

Verified by hand: v1.0.1509, from a container sharing the emulator's network: a domain's reported endpoint (127.0.0.1 on a port the emulator picks) answered HTTPS with `/emulator/ca.pem`. With no access policy, an unsigned request was refused (`User: anonymous is not authorized to perform: es:ESHttpGet`), as on AWS, and requests signed with the emulator's keys for the service `es` succeeded: creating an index with keyword, date, integer and analyzed text mappings, a bulk index, a match query through the `english` analyzer, a filtered and sorted search, a terms aggregation with a sum, an update and deleting the index. With an access policy that allows everyone, unsigned requests worked too.

## Conditions

For `emulator`:

- Take the endpoint from the Terraform outputs or from `rehearse.py run -- aws opensearch describe-domain`, and pass it with `--set`. It is `127.0.0.1:<port>`, over HTTPS with `/emulator/ca.pem` as the certificate authority.
- The application's requests are admitted the way the Terraform set it up: an access policy that admits them, or requests signed (SigV4, service `es`) with the credentials in the preview's environment file.

For `stand_in`: the application failed against the emulated domain in this rehearsal. Use an OpenSearch container when the machine has about 1 GB of memory for it, and quote the error. Use `not_available` when it does not and search is optional in the application.

## Limits

- Features beyond the list above (other analyzers, nested and geo types, scripts, plugins, index templates, snapshots) are evidence only once they ran in this rehearsal.
- Fine-grained access control, VPC-only access and cluster sizing are not exercised.
