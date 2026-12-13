# Build, Deployment and Runtime Logs

The build and deployment log and the runtime log, field by field: what each holds and how to read it. The debugging workflow, sampling and correlation are in [debugging.md](debugging.md).

## Build and deployment log

**Holds** one deployment's whole run: its sign-in configuration (one `[auth]` line), its migrations (`[migrate]` lines), then the install and build output as the commands print it. Never sampled. A `--prebuilt` deployment has no build lines.

```bash
aws amplifygen3 deployment get --id <id> -e production      # Reason code and Reason; the command for the full log
aws amplifygen3 logs get --log-type deployment -d <id> -e production
```

- Read it with `-d <id>`: `--active` never shows a failed build ([logs.md](logs.md#deployment-scope)).
- The deployment's `Reason` is cut at 1,000 characters, so the error that matters is often only in the full log.
- `[migrate] ERROR: ...` is a migration's SQL failing (reason code `MIGRATION_FAILED`); its database lines are `logs get --log-type database -d <id>` ([backend-troubleshooting-deploy-failures.md](backend-troubleshooting-deploy-failures.md)).
- A deployment's migrations that applied stay applied when its build then fails, and the next deployment skips them.

The build environment:

- Node.js 24 on Linux arm64, whatever `.nvmrc` or `package.json` `engines` says.
- No C/C++ compiler: a native module installs only from a prebuilt binary for that platform.
- The upload is the working tree without the paths `.gitignore` and `.amplifyignore` exclude, by git's rules (a later `!` line re-includes a path); `.amplifyignore` has the last word.
- `npm ci` needs a lock file in sync with `package.json`.
- The build reads the environment's variables ([core-var.md](core-var.md)).

The common build failures and their fixes: [Build Failures](troubleshooting-build.md#build-failures).

## Runtime log

**Holds** what the app's server code (server rendering, API routes, middleware) prints and its uncaught exceptions, for the whole environment, whichever deployment served. Never sampled. A client-only app (a static SPA) has no runtime log.

```bash
aws amplifygen3 logs get -e production --since 30m --filter "ERROR"
aws amplifygen3 logs get -e production --since 30m --filter '{ $.level = "ERROR" }'
```

| Field | Meaning |
|---|---|
| `timestamp` | When it was printed (ISO 8601, UTC) |
| `level` | `ERROR` for `console.error` (an uncaught exception too), `WARN` for `console.warn`, `INFO` for `console.log` and `console.info` |
| `message` | The printed text; for an exception, its message and stack. Detail such as an address and port is often only here |
| `errorType`, `errorMessage`, `stackTrace` | An exception's class, its first message line and its stack, minified as built |
| `requestId` | An id for that run of the server code; the Request ID on a timeout page is this id |
| plain text | A direct write to stdout or stderr, such as the server's own start-up and shutdown lines (`[nextjs] Starting server ...`); what the app prints at start-up is JSON |

For an error the code catches and renders as its own message (unless the code logs it), a request cut off at a time limit (middleware at about 10 seconds, a function at 60 seconds) or a request the firewall blocked, read the access log.

The common runtime errors and their fixes (a variable set only in `.env.local`, a write to the deployed code's directory, a browser global read during a server render): [Runtime Errors](troubleshooting-runtime.md#runtime-errors).
