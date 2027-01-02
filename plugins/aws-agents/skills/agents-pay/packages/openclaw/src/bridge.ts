import {
  spawn,
  type ChildProcess,
  type SpawnOptionsWithStdioTuple,
  type StdioPipe,
} from "node:child_process";
import { constants } from "node:fs";
import { access } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const MAX_INPUT_BYTES = 128 * 1024;
const MAX_OUTPUT_BYTES = 128 * 1024;
const MAX_STDERR_BYTES = 16 * 1024;
const BRIDGE_TIMEOUT_MS = 30_000;

type BridgeRequest =
  | {
      operation: "get_payment_session";
      region: string;
      payment_manager_arn: string;
      payment_session_id: string;
      user_id: string;
      agent_name: string;
    }
  | {
      operation: "process_payment";
      region: string;
      payment_manager_arn: string;
      payment_session_id: string;
      payment_instrument_id: string;
      user_id: string;
      agent_name: string;
      client_token: string;
      version: string;
      payload: Record<string, unknown>;
    };

const packageRoot = fileURLToPath(new URL("../", import.meta.url));
const bridgePath = path.join(
  packageRoot,
  "runtime",
  "agentcore_bridge.py",
);
const pythonPath =
  process.platform === "win32"
    ? path.join(
        packageRoot,
        "skills",
        "agents-pay",
        ".venv",
        "Scripts",
        "python.exe",
      )
    : path.join(
        packageRoot,
        "skills",
        "agents-pay",
        ".venv",
        "bin",
        "python",
      );

export function parseBridgeResponse(serialized: string): Record<string, unknown> {
  const parsed: unknown = JSON.parse(serialized);
  if (
    !parsed ||
    typeof parsed !== "object" ||
    Array.isArray(parsed) ||
    !("ok" in parsed) ||
    parsed.ok !== true ||
    !("result" in parsed) ||
    !parsed.result ||
    typeof parsed.result !== "object" ||
    Array.isArray(parsed.result)
  ) {
    throw new Error("AgentCore bridge returned an invalid response");
  }
  return parsed.result as Record<string, unknown>;
}

const BRIDGE_ENV_NAMES = new Set([
  "HOME",
  "PATH",
  "LANG",
  "TZ",
  "TMPDIR",
  "SSL_CERT_FILE",
  "SSL_CERT_DIR",
  "REQUESTS_CA_BUNDLE",
  "HTTPS_PROXY",
  "https_proxy",
  "HTTP_PROXY",
  "http_proxy",
  "NO_PROXY",
  "no_proxy",
]);

/**
 * Build the bridge subprocess environment from an allowlist: AWS SDK settings
 * (AWS_*), locale, CA bundles, and proxy settings. Other Gateway variables,
 * including unrelated credentials, are not passed to the subprocess.
 */
export function bridgeEnvironment(
  source: NodeJS.ProcessEnv,
): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = {};
  for (const [name, value] of Object.entries(source)) {
    if (value === undefined) continue;
    if (
      BRIDGE_ENV_NAMES.has(name) ||
      name.startsWith("AWS_") ||
      name.startsWith("LC_")
    ) {
      env[name] = value;
    }
  }
  env.PYTHONDONTWRITEBYTECODE = "1";
  env.PYTHONNOUSERSITE = "1";
  return env;
}

const USE_PROCESS_GROUP = process.platform !== "win32";

/**
 * Spawn options for the bridge. On POSIX the helper leads its own process
 * group so teardown can signal the whole group, not just the direct child.
 */
export function bridgeSpawnOptions(
  cwd: string,
  env: NodeJS.ProcessEnv,
): SpawnOptionsWithStdioTuple<StdioPipe, StdioPipe, StdioPipe> {
  return {
    cwd,
    env: bridgeEnvironment(env),
    shell: false,
    stdio: ["pipe", "pipe", "pipe"],
    windowsHide: true,
    detached: USE_PROCESS_GROUP,
  };
}

/**
 * Kill the bridge and any process it started. Signalling the process group
 * means a subprocess forked by the helper cannot outlive the tool call.
 */
export function terminateBridge(child: Pick<ChildProcess, "pid" | "kill">): void {
  if (USE_PROCESS_GROUP && child.pid) {
    try {
      process.kill(-child.pid, "SIGKILL");
      return;
    } catch {
      // Group already gone (ESRCH); fall through to the direct child.
    }
  }
  try {
    child.kill("SIGKILL");
  } catch {
    // Already exited.
  }
}

export async function invokeAgentCoreBridge(
  request: BridgeRequest,
): Promise<Record<string, unknown>> {
  const serialized = JSON.stringify(request);
  if (Buffer.byteLength(serialized) > MAX_INPUT_BYTES) {
    throw new Error("AgentCore bridge request exceeded its size limit");
  }

  await Promise.all([
    access(bridgePath, constants.R_OK),
    access(pythonPath, constants.X_OK),
  ]);

  return new Promise((resolve, reject) => {
    const child = spawn(
      pythonPath,
      [bridgePath],
      bridgeSpawnOptions(packageRoot, process.env),
    );
    const stdout: Buffer[] = [];
    let stdoutBytes = 0;
    let stderrBytes = 0;
    let settled = false;

    const clearStdout = () => {
      for (const chunk of stdout) chunk.fill(0);
      stdout.length = 0;
    };

    const finishWithError = (message: string) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      terminateBridge(child);
      clearStdout();
      reject(new Error(message));
    };

    const timer = setTimeout(() => {
      finishWithError("AgentCore bridge timed out");
    }, BRIDGE_TIMEOUT_MS);

    child.on("error", () => {
      finishWithError("AgentCore bridge could not start");
    });
    child.stdout.on("data", (chunk: Buffer) => {
      stdoutBytes += chunk.length;
      if (stdoutBytes > MAX_OUTPUT_BYTES) {
        finishWithError("AgentCore bridge response exceeded its size limit");
        return;
      }
      stdout.push(chunk);
    });
    child.stderr.on("data", (chunk: Buffer) => {
      stderrBytes += chunk.length;
      if (stderrBytes > MAX_STDERR_BYTES) {
        finishWithError("AgentCore bridge diagnostics exceeded their size limit");
      }
    });
    child.stdin.on("error", () => {
      finishWithError("AgentCore bridge input failed");
    });
    child.on("close", (code) => {
      // Reap anything the helper left behind, even on a clean exit.
      terminateBridge(child);
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      if (code !== 0) {
        clearStdout();
        reject(new Error("AgentCore bridge request failed"));
        return;
      }
      const combined = Buffer.concat(stdout);
      try {
        resolve(parseBridgeResponse(combined.toString("utf8")));
      } catch {
        reject(new Error("AgentCore bridge returned an invalid response"));
      } finally {
        combined.fill(0);
        clearStdout();
      }
    });

    child.stdin.end(serialized);
  });
}
