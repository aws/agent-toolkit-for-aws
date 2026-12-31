# Starting AWS Emulator for a rehearsal

The minimum needed to get an emulator that `rehearse.py` can use. For anything else (upgrades, other SDKs, errors), use the `aws-emulator` skill from the AWS MCP server if it is available, or the [AWS Emulator user guide](https://docs.aws.amazon.com/emulator/latest/userguide/). Do not reproduce their content from memory.

`rehearse.py` needs three files the emulator writes at start, in `~/.aws/emulator/<port>/`: `config`, `emulator_credentials` and `ca.pem`. They change on every start. Never commit or print them.

## Is one already running?

```bash
curl -fs --cacert ~/.aws/emulator/9297/ca.pem https://127.0.0.1:9297/__admin/health
```

`ok` means yes, but check two things before using it, because you did not start it and do not know how it was started:

- It listens on loopback only: `ss -ltn | grep ':9297 '` (macOS: `lsof -nP -iTCP:9297 -sTCP:LISTEN`) must show `127.0.0.1`, not `0.0.0.0` or `*`. If it listens on every interface, tell the user and start your own on another port instead.
- You cannot know its telemetry setting. Do not tell the user telemetry is off for an emulator you did not start.

If you use it, do not stop it at the end. An emulator that already holds resources can make the rehearsal collide with existing names; if apply reports "already exists" errors, tell the user and offer to start a second emulator on another port (`-p 9299`). This run is fixed to its port by then: run `rehearse.py preview --run-dir .migration/<id> --step down`, which clears this run's own state and stops no emulator, then pass `--port 9299` on the next `rehearse.py terraform` or `run`; later commands remember it.

## Linux

`aws-emulator -v` shows whether it is installed. If not, ask before installing: the package install needs `sudo` (commands in the user guide, "Getting started").

```bash
nohup aws-emulator -p 9297 -t off --idle-timeout 7200 > /tmp/aws-emulator-9297.log 2>&1 &
```

`-t off` turns usage telemetry off; `--idle-timeout` stops it after two hours without a call. Wait for the health check above to print `ok`. To stop it, kill the process you started by its PID.

## macOS and Windows

The emulator runs only in a container. `docker info` must succeed, and `docker context inspect --format '{{.Endpoints.docker.Host}}'` must print an address that starts with `unix://` or `npipe://`: a remote engine would start the emulator on another machine. Build and start the image exactly as the user guide describes ("Getting started", Docker); do not improvise the commands. Whatever the guide's current commands are, these must hold for the rehearsal:

- The port is published on `127.0.0.1` only (`-p 127.0.0.1:9297:9297`), never as a bare `-p 9297:9297`.
- Telemetry is off (`-e EMULATOR_TELEMETRY=off`).
- After every start, the container's `config`, `emulator_credentials` and `ca.pem` are copied to `~/.aws/emulator/9297/` on the host.

To stop it, remove the container you started and delete `~/.aws/emulator/9297`.

## Known limits that affect a rehearsal

- One Region and one account per emulator. The emulator does not model Regions consistently: some services keep resources apart per Region (DynamoDB does, see `emulator/services/dynamodb.md`), others share one space. Generated Terraform that uses provider aliases for several Regions therefore cannot be rehearsed faithfully in one emulator; say so, and treat name collisions and missing resources across Regions as emulator artifacts.
- Rust, .NET and Java clients need their own trust settings for `ca.pem`; `rehearse.py` sets them for the AWS CLI, Terraform, Python and Node.js only.
- AWS SDKs from before mid-2023 ignore the endpoint setting and call real AWS. With the emulator's keys those calls fail with an authentication error; report them as `TOOLING`, and never supply real credentials to make them pass.
