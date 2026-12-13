"""Print, as JSON, how to use a finished run's winning prompt in production, and
optionally fill code_templates/use_optimized_prompt.py for the customer's own code.

Usage:
    python render_prompt_handoff.py --project-dir DIR [--entry ID] [--step STEP]
                                    [--winner initial|optimized]
                                    [--endpoint-name NAME] [--inference-component NAME]
                                    [--write-example PATH]

Why: a SageMaker endpoint holds only the model. Deploying the model from the
leaderboard ships no prompt, so the customer's code must send the winning prompt on
every call, the way the held-out evaluation sent it. If it doesn't, it gets the old
score.

Reads `<DIR>/run-log.jsonl` only (no AWS call):
  - the prompt `artifact` entry (`--entry`, else the latest one of `--step`, default
    `optimize-prompt`, that has an `optimized_prompt_uri`): both prompts' text and
    version ARNs, `winner`, `kept_endpoint`, `target_kind`, `target_endpoint` and
    `target_inference_component`;
  - its launch `job` entry (`job_entry`): `inference_params`, the max_tokens and
    temperature the run's evaluation jobs sent.

The winner is `--winner` when given (the prompt chosen at Checkpoint 5), else the
entry's `winner`, else `optimized` with a note that no held-out winner exists. The
endpoint is `--endpoint-name` when given, else the entry's `kept_endpoint`, else its
`target_endpoint` (a run whose target was already an endpoint).

The request matches how the evaluation sent each row: the system text is the prompt
with every `{{variable}}` removed and trimmed, sent as a system message when it is not
empty; the end user's input is the user message; the body is {messages, max_tokens,
temperature, stream: false}, sent with InvokeEndpoint as application/json; the reply is
an OpenAI chat completion, read from choices[0].message.content. A setting the run did
not set is the evaluation service's default for a job that sets none (1024 tokens,
temperature 0), not the model's; that default may change, and `settings_source` says
which settings came from the run.

Output fields: winner, decided, heldout {initial, optimized}, prompt_version_arn,
system_text, variables, target_kind, endpoint_name, inference_component,
inference_params, settings_source, request_body, template_values, example_path,
notes.

--write-example PATH fills code_templates/use_optimized_prompt.py with
`template_values` and writes it to PATH. It never overwrites a file.

Exit codes: 0 printed; 2 no run log or no matching artifact entry; 3 no endpoint name;
4 a Bedrock target (no validated handoff workflow); 5 the --write-example path exists.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

TEMPLATE = Path(__file__).resolve().parents[1] / "code_templates" / "use_optimized_prompt.py"
PLACEHOLDERS = (
    "REGION",
    "ENDPOINT_NAME",
    "INFERENCE_COMPONENT",
    "PROMPT_VERSION_ARN",
    "PROMPT_TEXT",
    "INFERENCE_PARAMS",
)

_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")
_VERSION_ARN_RE = re.compile(
    r"^arn:aws[a-z-]*:bedrock:([a-z0-9-]+):\d{12}:prompt/([A-Z0-9]+):(\d+|DRAFT)$"
)

# The evaluation service's settings for a job that sets no inference parameters.
# They may change; settings_source marks every value taken from here.
EVAL_DEFAULT_MAX_TOKENS = 1024
EVAL_DEFAULT_TEMPERATURE = 0.0


class HandoffError(Exception):
    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code


def read_entries(project_dir: str) -> List[Dict[str, Any]]:
    path = Path(project_dir) / "run-log.jsonl"
    if not path.is_file():
        raise HandoffError(f"no run log at {path}")
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return entries


def find_artifact(entries, entry_id: Optional[str], step: str) -> Dict[str, Any]:
    if entry_id:
        for entry in entries:
            if entry.get("id") == entry_id:
                return entry
        raise HandoffError(f"no run-log entry {entry_id}")
    matches = [
        e
        for e in entries
        if e.get("kind") == "artifact" and e.get("step") == step and e.get("optimized_prompt_uri")
    ]
    if not matches:
        raise HandoffError(f"no prompt artifact entry for step {step!r} in the run log")
    return matches[-1]


def system_text(template: Optional[str]) -> str:
    return _VAR_RE.sub("", template or "").strip()


def decoding(launch: Optional[Dict[str, Any]]):
    params = (launch or {}).get("inference_params") or {}
    max_tokens = params.get("max_tokens", params.get("max_new_tokens"))
    temperature = params.get("temperature")
    values = {
        "max_tokens": int(max_tokens) if max_tokens is not None else EVAL_DEFAULT_MAX_TOKENS,
        "temperature": float(temperature) if temperature is not None else EVAL_DEFAULT_TEMPERATURE,
    }
    source = {
        "max_tokens": "run" if max_tokens is not None else "service_default",
        "temperature": "run" if temperature is not None else "service_default",
    }
    return values, source


def _heldout(entry: Dict[str, Any]) -> Dict[str, Optional[float]]:
    scores = entry.get("heldout_score") or {}
    out = {}
    for key in ("initial", "optimized"):
        value = scores.get(key) if isinstance(scores, dict) else None
        if isinstance(value, dict):
            value = value.get("quality", value.get("score"))
        out[key] = value if isinstance(value, (int, float)) else None
    return out


def build(entries, args: argparse.Namespace) -> Dict[str, Any]:
    artifact = find_artifact(entries, args.entry, args.step)
    launch = next((e for e in entries if e.get("id") == artifact.get("job_entry")), None)
    notes: List[str] = []

    kind = artifact.get("target_kind")
    if kind == "bedrock":
        raise HandoffError(
            "the run's target is a Bedrock model: there is no validated "
            "handoff workflow for a Bedrock target",
            code=4,
        )
    if kind is None:
        notes.append(
            "The run log does not record the target's kind (an older run). Check "
            "that it was a SageMaker endpoint or hub model, not a Bedrock model."
        )

    decided = bool(args.winner or artifact.get("winner"))
    winner = args.winner or artifact.get("winner") or "optimized"
    if not decided:
        notes.append("No held-out winner: this shows the optimized prompt.")
    if winner == "initial":
        template, arn = artifact.get("initial_prompt"), artifact.get("initial_prompt_uri")
        notes.append("The initial prompt won. Keep sending it; the app needs no change.")
    else:
        template, arn = artifact.get("optimized_prompt"), artifact.get("optimized_prompt_uri")

    variables = sorted(set(_VAR_RE.findall(template or "")))
    if len(variables) > 1:
        notes.append(
            "The prompt has more than one variable (%s). The evaluation removed "
            "them all and sent only the user's input." % ", ".join(variables)
        )
    if arn and not _VERSION_ARN_RE.match(arn):
        notes.append(
            f"{arn} is not a Prompt Management version ARN: the example uses the "
            "prompt text inline."
        )
        arn = None

    endpoint = (
        args.endpoint_name or artifact.get("kept_endpoint") or artifact.get("target_endpoint")
    )
    component = args.inference_component or (
        artifact.get("target_inference_component") if not args.endpoint_name else None
    )
    if not endpoint:
        raise HandoffError(
            "no endpoint name: the run deleted its temporary endpoint. Pass "
            "--endpoint-name with the endpoint the app will call.",
            code=3,
        )
    if kind in ("hub", "package") and not artifact.get("kept_endpoint"):
        notes.append(
            "The run's own endpoint is gone. The endpoint named here must use the "
            "same hosting config, or the score may not hold."
        )

    params, source = decoding(launch)
    if "service_default" in source.values():
        notes.append(
            "The run set no %s, so these are the evaluation service's defaults, "
            "which may change."
            % " or ".join(k for k, v in source.items() if v == "service_default")
        )
    text = system_text(template)
    messages = ([{"role": "system", "content": text}] if text else []) + [
        {"role": "user", "content": "<the end user's input>"}
    ]
    match = _VERSION_ARN_RE.match(arn or "")
    region = args.region or (match.group(1) if match else None)
    return {
        "prompt": template,
        "winner": winner,
        "decided": decided,
        "heldout": _heldout(artifact),
        "prompt_version_arn": arn,
        "system_text": text,
        "variables": variables,
        "target_kind": kind,
        "endpoint_name": endpoint,
        "inference_component": component,
        "inference_params": params,
        "settings_source": source,
        "request_body": {"messages": messages, **params, "stream": False},
        "template_values": {
            "REGION": region,
            "ENDPOINT_NAME": endpoint,
            "INFERENCE_COMPONENT": component,
            "PROMPT_VERSION_ARN": arn,
            "PROMPT_TEXT": template,
            "INFERENCE_PARAMS": params,
        },
        "example_path": None,
        "notes": notes,
    }


def fill_template(values: Dict[str, Any]) -> str:
    text = TEMPLATE.read_text(encoding="utf-8")
    for name in PLACEHOLDERS:
        token = f"[{name}]"
        if text.count(token) != 1:
            raise HandoffError(f"{TEMPLATE.name} must hold {token} exactly once")
        text = text.replace(token, repr(values[name]))
    return text


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--project-dir", required=True)
    parser.add_argument("--entry", help="the prompt artifact entry id (default: latest)")
    parser.add_argument("--step", default="optimize-prompt")
    parser.add_argument("--winner", choices=("initial", "optimized"))
    parser.add_argument("--endpoint-name")
    parser.add_argument("--inference-component")
    parser.add_argument("--region", help="default: the prompt version ARN's region")
    parser.add_argument("--write-example", metavar="PATH")
    args = parser.parse_args(argv)

    try:
        handoff = build(read_entries(args.project_dir), args)
        if args.write_example:
            path = Path(args.write_example)
            if path.exists():
                raise HandoffError(f"{path} exists; choose another path", code=5)
            code = fill_template(handoff["template_values"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(code, encoding="utf-8")
            handoff["example_path"] = str(path)
    except HandoffError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return exc.code
    print(json.dumps({k: v for k, v in handoff.items() if k != "prompt"}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
