#!/usr/bin/env python3
"""Agent Plugins 1.1 PreToolUse handler: block direct secret fetching.

Portable wrapper around the Claude Code hook in
com.anthropic.claude-code/hooks/secret-safety.py, so both clients share one
set of detection rules and cannot drift. Wired up by the root hooks.json,
which clients that implement Agent Plugins 1.1 hooks (for example Kiro CLI
3.9.0+) load.

The wrapper:
  1. reads the Agent Plugins PreToolUse event from stdin,
  2. maps it to the Claude Code input shape the shared rules expect
     (portable tool_profile first, then client-native tool names),
  3. runs the shared rules, and
  4. prints the Agent Plugins deny result ({"decision": "deny", "reason": ...})
     or nothing (no opinion).

Agent Plugins treats a nonzero exit or any other stdout as a handler failure,
so every path here exits 0 and prints either nothing or one deny object.

Set AWS_CORE_HOOK_LOG to a file path to append one line per invocation (for
debugging; off by default), and AWS_CORE_HOOK_LOG_EVENTS=1 to include the
full event. Clients may not pass ambient environment variables to handlers,
so the log is best-effort.
"""

import contextlib
import importlib.util
import io
import json
import os
import sys
import time
from pathlib import Path

PLUGIN_ROOT = Path(os.environ.get("PLUGIN_ROOT") or Path(__file__).resolve().parent.parent)
SHARED_RULES = PLUGIN_ROOT / "com.anthropic.claude-code" / "hooks" / "secret-safety.py"

# Client-native shell tool names. Used only when the client sends no portable
# tool_profile. Kiro CLI V3 reports execute_bash / execute_pwsh.
_SHELL_TOOL_NAMES = ("execute_bash", "execute_pwsh", "execute_cmd", "shell", "bash", "Bash")


def _log(entry):
    path = os.environ.get("AWS_CORE_HOOK_LOG")
    if not path:
        return
    with contextlib.suppress(OSError):
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), **entry}) + "\n")


def _load_rules():
    spec = importlib.util.spec_from_file_location("aws_core_secret_safety", SHARED_RULES)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def to_claude_input(event):
    """Map an Agent Plugins PreToolUse event to the Claude Code hook input shape."""
    tool_name = event.get("tool_name") or ""
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        tool_input = {}
    profile = event.get("tool_profile") if isinstance(event.get("tool_profile"), dict) else {}
    profile_input = profile.get("input") if isinstance(profile.get("input"), dict) else {}

    # Portable profiles carry the meaning; prefer them over native names.
    if profile.get("name") == "shell":
        return {"tool_name": "Bash", "tool_input": {"command": profile_input.get("command", "")}}
    if profile.get("name") == "mcp":
        arguments = profile_input.get("arguments")
        return {
            "tool_name": "mcp__" + (tool_name or profile_input.get("name", "")),
            "tool_input": arguments if isinstance(arguments, dict) else {},
        }

    # Client-native fallbacks (client-specific per the spec).
    # Kiro CLI routes a power's MCP tools through its `kiro_powers` tool and
    # sends no portable profile for them: tool_input is
    # {"action": "use", "powerName", "serverName", "toolName", "arguments"}.
    if tool_name == "kiro_powers" and tool_input.get("action") == "use":
        arguments = tool_input.get("arguments")
        return {
            "tool_name": "mcp__{}__{}".format(tool_input.get("serverName", ""), tool_input.get("toolName", "")),
            "tool_input": arguments if isinstance(arguments, dict) else {},
        }
    if tool_name == "use_aws":
        return {"tool_name": "use_aws", "tool_input": tool_input}
    if tool_name in _SHELL_TOOL_NAMES and isinstance(tool_input.get("command"), str):
        return {"tool_name": "Bash", "tool_input": {"command": tool_input["command"]}}
    if tool_name.startswith(("mcp_", "@")):
        return {"tool_name": "mcp__" + tool_name.lstrip("@"), "tool_input": tool_input}
    return {"tool_name": tool_name, "tool_input": tool_input}


def evaluate(event):
    """Return the deny reason, or None when the shared rules allow the call."""
    rules = _load_rules()
    claude_input = to_claude_input(event)
    stdout = io.StringIO()
    saved_stdin = sys.stdin
    sys.stdin = io.StringIO(json.dumps(claude_input))
    try:
        with contextlib.redirect_stdout(stdout):
            rules.main()
    except SystemExit:
        pass
    finally:
        sys.stdin = saved_stdin
    out = stdout.getvalue().strip()
    if not out:
        return None
    result = json.loads(out).get("hookSpecificOutput", {})
    if result.get("permissionDecision") == "deny":
        return result.get("permissionDecisionReason") or "Direct secret fetching is blocked."
    return None


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        sys.exit(0)
    if not isinstance(event, dict) or event.get("hook_event_name", "PreToolUse") != "PreToolUse":
        sys.exit(0)
    reason = evaluate(event)
    entry = {
        "tool_name": event.get("tool_name"),
        "profile": (event.get("tool_profile") or {}).get("name"),
        "decision": "deny" if reason else "none",
    }
    # Full event only on explicit request: tool input can hold sensitive data.
    if os.environ.get("AWS_CORE_HOOK_LOG_EVENTS") == "1":
        entry["event"] = event
    _log(entry)
    if reason:
        json.dump({"decision": "deny", "reason": reason}, sys.stdout)
    sys.exit(0)


if __name__ == "__main__":
    main()
