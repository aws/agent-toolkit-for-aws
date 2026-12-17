# Backend Troubleshooting: First Checks and the Local Stack

Start with `local status`, `local logs` and the error's `kind` and `resolution`. Start-up `kind`s cover the container runtime, image pull and signature, a migration at start and ports. Never substitute a plain Postgres image; never stop another program's port without asking.

Gather evidence before changing anything; after two or three failed attempts, stop and report what you found.

## First checks

1. `aws amplifygen3 local status` — which service is unhealthy (gateway, db, auth)?
2. `aws amplifygen3 local logs --tail 200` — the backend container's own error.
3. Read the error's `kind` and `resolution` fields (below, and [commands](backend-troubleshooting-commands.md)) — the CLI usually names the fix.
4. For a failing API call, read recent requests and nearby database errors:
   - `aws amplifygen3 local logs --log-type backend-access --tail 50`, then find the call by `path` and `status_code`;
   - `aws amplifygen3 local logs --log-type database --tail 200`, and look for `"error_severity":"ERROR"`.
5. For data problems, compare `aws amplifygen3 local db query` (as `amplify_admin`, which bypasses RLS) with the same read via the Data API as the caller ([policies](backend-auth-policies.md#testing-policies)).

## Error kinds from the local commands

| `kind` | Meaning | Fix |
|---|---|---|
| `not_initialized` | No `amplify.local.json` in this directory (gitignored, so a fresh clone has none); from `local run` (`No amplify.jsonc found in <dir>.`) or `local backend add`, no `amplify.jsonc` | `cd` to the project. In a clone, `aws amplifygen3 local run` writes it; in a new project, `aws amplifygen3 local init --type fullstack` (with `--app <name>`, the deployed app's name, if the app is already online) |
| `not_running` | Stack not started (or never recorded) | `aws amplifygen3 local run` |
| `connection_error` | Endpoint recorded but unreachable (stack stopped or crashed), or the stack took the request and never answered (paused or hung). After `local migration apply`, `local run` or `local backend seed` the SQL may have run: check `local migration list` | `local status` (reads the stack's state). For a paused container (`local status` warns) or a running stack `local run` says failed its health check: `local stop`, then `local run`; `local run` alone keeps a running stack as it is |
| `container_runtime_not_found` | No `docker` (or, for Finch, `finch`) on `PATH`, or its `info` fails (daemon or VM down) | Install or start Docker, or Finch (`finch vm start`), then re-run |
| `unsupported_container_runtime` | `AWS_AMPLIFY_CONTAINER_RUNTIME` or `"containerRuntime"` names a runtime other than `docker` or `finch` | Unset it or set it to `docker` or `finch` |
| `pull_failed` | "Could not pull and verify the local backend image, and no copy of it was verified in the last 7 days." Offline, also when the last-verified copy records no release version (an older AWS CLI verified it): connect and run again. The pull reads ECR Public with no login | First read the `Image pull failed` warning before it, the container runtime's own error (such as no network to `public.ecr.aws`, a proxy, or Docker Desktop asking to sign in); fix what it names and retry once (`local run` already tries the pull three times, `trying again in <n>s`). `The registry refused the pull, so trying again will not fix it` means no access to that image: don't retry. Behind a proxy that re-signs TLS (a `Could not read public.ecr.aws/... (... CERTIFICATE_VERIFY_FAILED ...)` warning), pass `--ca-bundle <file>` to `local run` (or set `AWS_CA_BUNDLE`): a full CA bundle with the proxy's root, as it replaces the CLI's own list; the container runtime's pull also needs that root in its trust store. Don't turn off TLS verification: it is not a fix, and it does not apply to the pull. If it still fails, tell the user and offer the cloud `preview` backend ([setup](backend-local-setup.md#prerequisites)), never a plain Postgres image: the stack also runs auth and the Data API. `--rebuild` never falls back to the cache |
| `signature_invalid` | The image's AWS Signer signature did not verify | Don't run that image. Retry once, then tell the user |
| `image_revoked` | The image (the current release or the `--image-version` you pinned) is revoked | Don't run it: drop `--image-version` or pin another version; a revoked current release is being rolled back, so retry in a few minutes |
| `revocation_unchecked` | `--image-version` pinned a release and AWS Signer could not say whether it is revoked | Use AWS credentials allowed `signer:GetRevocationStatus`, or run the current release |
| `registry_unavailable` | The registry named the image's digest but its signatures could not be read | Retry once in a few minutes; if it still fails, tell the user and offer the cloud `preview` backend |
| `image_not_found` | No such release (`--image-version`), or the release has no current tag | Check the version, or drop `--image-version` and `AWS_AMPLIFY_LOCAL_IMAGE_VERSION` |
| `migration_failed` | A migration failed while `local run` applied it, or `migrations/` holds a file `apply` refuses (`checksum_mismatch`, `naming_error`); the message names the file and the Postgres error | Fix the file, then `local migration apply` (the stack keeps running). `extension "<name>" is not available` for a name on the extension allowlist means the local image lacks it, and the file is right ([Postgres](backend-postgres-best-practices.md)) |
| `timeout` | Services not healthy within 60 s while the stack kept running | `local status` (it may just be slow), then `local logs` |
| `stack_exited` | The stack stopped while starting; the message quotes its first error line | Fix what it names, then `local run` again; `local logs` has the full output |
| `config_not_applied` | A changed `amplify.jsonc` or `.secrets/client_secrets.env` did not start in the check container, so the running stack kept the previous config | Fix what it quotes, then `local run` |
| `port_in_use` | A port set with a port flag (`--port`/`--db-port`/`--gui-port`) is busy; the dev server's port (from its script, its config or `PORT`) is one the backend uses or takes by default; or the ports `local run` picked were taken on every retry | Don't probe for a free port: plain `local run` (no port flag) moves a recorded port another program holds to a free one and records it; a flag's port is never moved, so drop the flag or pass another port, or change the dev server's port. Never stop the other program without asking |
| `invalid_port` | A port flag's value or a recorded port is not 1-65535, or the dev server's `PORT` is not 0-65535 | Fix it |
| `ports_differ` | A port flag names another port than the one the running stack publishes; it keeps its ports, so nothing changed | To move it: `local stop`, then the same `local run`. To keep it: leave the flag out |
| `container_run_failed` | The container failed to start for another reason | `docker ps -a`, then `local logs` |
| `network_create_failed` | The container runtime could not create the stack's network (the message quotes its error) | Fix what it names, then `local run`. With Docker out of address ranges, the resolution names `docker network prune` or `default-address-pools` in the daemon's config |

**Frontend can't find the backend.** A dev server not started by `local run` gets no `AMPLIFY_BACKEND_URL` and is not trusted (its calls fail with only "Failed to fetch"): start the app with plain `aws amplifygen3 local run` ([local run](backend-local-dev-server.md)).
