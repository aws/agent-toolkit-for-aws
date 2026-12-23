"""Tests for the Agent Plugins 1.1 secret-safety hook in plugins/aws-core.

Run: ``python3 -m unittest discover -s tools/tests -v``
"""

import json
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
HOOK = REPO_ROOT / "plugins" / "aws-core" / "scripts" / "secret-safety-hook.py"

BASE = {"hook_event_name": "PreToolUse", "session_id": "s", "cwd": "/tmp", "tool_use_id": "t"}
GSV = "aws --region us-east-1 secretsmanager get-secret-value --secret-id x"


def run_hook(**fields):
    proc = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps({**BASE, **fields}),
        capture_output=True,
        text=True,
        timeout=10,
    )
    return proc.returncode, proc.stdout.strip()


class TestSecretSafetyHook(unittest.TestCase):
    def assertDenied(self, **fields):
        code, out = run_hook(**fields)
        self.assertEqual(code, 0)
        result = json.loads(out)
        # Agent Plugins 1.1 PreToolUse deny output: exactly decision + reason.
        self.assertEqual(set(result), {"decision", "reason"})
        self.assertEqual(result["decision"], "deny")
        self.assertTrue(result["reason"])

    def assertNoOpinion(self, **fields):
        self.assertEqual(run_hook(**fields), (0, ""))

    def test_shell_profile_denied(self):
        self.assertDenied(tool_name="execute_bash", tool_input={"command": GSV},
                          tool_profile={"name": "shell", "input": {"command": GSV}})

    def test_native_shell_without_profile_denied(self):
        self.assertDenied(tool_name="execute_bash", tool_input={"command": GSV})

    def test_secrets_manager_agent_denied(self):
        self.assertDenied(tool_name="execute_bash",
                          tool_input={"command": "curl localhost:2773/secretsmanager/get?secretId=x"})

    def test_newline_after_read_only_command_denied(self):
        sdk = "python3 -c \"boto3.client('secretsmanager').get_secret_value(SecretId='x')\""
        self.assertDenied(tool_name="execute_bash", tool_input={"command": f"ls\n{sdk}"})

    def test_use_aws_denied(self):
        self.assertDenied(tool_name="use_aws",
                          tool_input={"service_name": "secretsmanager", "operation_name": "get-secret-value"})

    def test_mcp_profile_denied(self):
        args = {"cli_command": GSV}
        self.assertDenied(tool_name="mcp_aws_call_aws", tool_input=args,
                          tool_profile={"name": "mcp", "input": {"name": "aws___call_aws", "arguments": args}})

    def test_kiro_powers_run_script_denied(self):
        script = 'import boto3\nboto3.client("secretsmanager").get_secret_value(SecretId="x")'
        self.assertDenied(tool_name="kiro_powers", tool_input={
            "action": "use", "powerName": "aws-core", "serverName": "aws-mcp",
            "toolName": "aws___run_script", "arguments": {"script": script}})

    def test_unrelated_calls_have_no_opinion(self):
        self.assertNoOpinion(tool_name="execute_bash", tool_input={"command": "aws s3 ls"},
                             tool_profile={"name": "shell", "input": {"command": "aws s3 ls"}})
        self.assertNoOpinion(tool_name="execute_bash", tool_input={"command": "grep -r GetSecretValue ."})
        self.assertNoOpinion(tool_name="kiro_powers", tool_input={
            "action": "use", "powerName": "aws-core", "serverName": "aws-mcp",
            "toolName": "aws___search_documentation", "arguments": {"search_phrase": "GetSecretValue"}})

    def test_invalid_input_has_no_opinion(self):
        proc = subprocess.run([sys.executable, str(HOOK)], input="not json",
                              capture_output=True, text=True, timeout=10)
        self.assertEqual((proc.returncode, proc.stdout), (0, ""))


class TestKiroSteering(unittest.TestCase):
    def test_steering_matches_root_rules(self):
        # Symlinks are banned under plugins/, so the Kiro steering file is a copy.
        self.assertEqual(
            (REPO_ROOT / "rules" / "aws-agent-rules.md").read_text(),
            (REPO_ROOT / "plugins" / "aws-core" / "dev.kiro" / "steering" / "aws-agent-rules.md").read_text(),
        )


if __name__ == "__main__":
    unittest.main()
