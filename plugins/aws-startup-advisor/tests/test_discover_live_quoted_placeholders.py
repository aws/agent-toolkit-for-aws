"""Text contract: live-discovery capture commands quote every placeholder they interpolate.

The Azure and GCP capture tables chain commands: a later row takes a resource group, server,
connector or instance-group name from an earlier row's output. Azure resource-group names may
contain `(`, `)` or `.`; an unquoted `(` or `)` is a shell syntax error and the row is recorded
as `failed` for a well-formed resource. The rule is one argument per captured value, so every
`<placeholder>` that is a flag value or a positional argument is double-quoted: a `"` directly
before the `<`. Single quotes do not count, so the guides and this test agree on one form.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parent.parent / "skills"
FILES = {
    "azure-to-aws": SKILLS / "azure-to-aws" / "references" / "phases" / "discover" / "discover-live.md",
    "gcp-to-aws": SKILLS / "gcp-to-aws" / "references" / "phases" / "discover" / "discover-live.md",
}

# A placeholder used as a flag value (`--flag <x>`, `--flag=<x>`, `-n <x>`) or as a positional
# argument after a CLI verb, without a `"` directly before the `<`. A single-quoted `'<x>'` is
# an offender too. Placeholders nested inside an already double-quoted string
# (`--filter "name='<x>'"`) do not follow the flag or verb directly, so they are not matched.
UNQUOTED_FLAG_VALUE = re.compile(r"""(?:--[A-Za-z][A-Za-z-]*(?:=| )|-[a-z] )'?<[^>]+>'?""")
UNQUOTED_POSITIONAL = re.compile(r"""\b(?:describe|list-instances|show|get) '?<[^>]+>'?""")


def _command_lines(text: str) -> list[str]:
    """Table rows and fenced-code lines that run `az`/`gcloud`/`python3`; prose is skipped."""
    return [
        line for line in text.splitlines()
        if re.search(r"(^|[`\s])(az|gcloud|bq|gsutil|python3) ", line) or line.lstrip().startswith("--")
    ]


@pytest.mark.parametrize("skill", sorted(FILES))
def test_every_interpolated_placeholder_is_quoted(skill: str) -> None:
    text = FILES[skill].read_text(encoding="utf-8")
    offenders = []
    for line in _command_lines(text):
        offenders += UNQUOTED_FLAG_VALUE.findall(line)
        offenders += UNQUOTED_POSITIONAL.findall(line)
    assert offenders == [], offenders


@pytest.mark.parametrize(
    "fragment",
    [
        "--region <region>",
        "--region=<region>",
        "-g <rg>",
        "--region='<region>'",
        "--region '<region>'",
        "describe <connector-id>",
        "describe '<connector-id>'",
    ],
)
def test_patterns_flag_unquoted_and_single_quoted_values(fragment: str) -> None:
    assert UNQUOTED_FLAG_VALUE.findall(fragment) or UNQUOTED_POSITIONAL.findall(fragment), fragment


@pytest.mark.parametrize(
    "fragment",
    [
        '--region "<region>"',
        '--region="<region>"',
        '-g "<rg>"',
        'describe "<connector-id>"',
        '''--filter "name='<x>'"''',
    ],
)
def test_patterns_accept_double_quoted_values(fragment: str) -> None:
    assert UNQUOTED_FLAG_VALUE.findall(fragment) == [] and UNQUOTED_POSITIONAL.findall(fragment) == [], fragment


@pytest.mark.parametrize("skill", sorted(FILES))
def test_capture_table_states_the_quoting_rule(skill: str) -> None:
    text = FILES[skill].read_text(encoding="utf-8")
    rule_at = text.index("Double-quote every value copied from an earlier capture into a later command")
    table_at = text.index("| #", rule_at)
    assert rule_at < table_at, "the rule belongs to the capture-table preamble, before the rows"


def test_the_rows_that_chain_captured_names_are_quoted() -> None:
    azure = FILES["azure-to-aws"].read_text(encoding="utf-8")
    assert 'az sql db list --resource-group "<rg>" --server "<name>"' in azure
    assert 'az cognitiveservices account deployment list -n "<name>" -g "<rg>"' in azure
    gcp = FILES["gcp-to-aws"].read_text(encoding="utf-8")
    assert 'vpc-access connectors describe "<connector-id>" --region="<from the connector id>"' in gcp
    assert gcp.count('instance-groups managed list-instances "<group>"') == 2
    assert '--zone="<zone>"' in gcp and '--region="<region>" --format="json(instance)"' in gcp
