"""Text contract: the heroku-to-aws MIGRATION_GUIDE database handoff keeps the AWS database
password off the command line.

`heroku config:set DATABASE_URL=postgres://user:PASSWORD@...` with the password inline writes
it to the operator's shell history (and into the guide file when the placeholder is filled in
place). The guide
reads it with `read -s` into a variable, expands the variable, and unsets it afterwards; every
`heroku config:get DATABASE_URL` that prints the URL is piped through a credential mask, because
the value Heroku returns is the full URL, password included.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
DOCS = (
    PLUGIN_ROOT / "skills" / "heroku-to-aws" / "references" / "phases" / "generate" / "generate-docs.md"
).read_text(encoding="utf-8")

MASK = "| sed -E 's#://[^@]*@#://<credentials>@#'"
READ = "printf 'AWS database password: '; read -rs TARGET_DB_PASSWORD; echo"


def _handoff_block() -> str:
    start = DOCS.index("# 5. DATABASE HANDOFF")
    end = DOCS.index("# 7. Verify application is working with new database", start)
    return DOCS[start:end]


def test_no_config_set_line_carries_the_password_literal() -> None:
    for line in DOCS.splitlines():
        if line.startswith("heroku config:set DATABASE_URL="):
            assert "{{TARGET_DB_PASSWORD}}" not in line, line
            assert "${TARGET_DB_PASSWORD}" in line, line


def test_handoff_reads_the_password_silently_before_setting_and_unsets_it_after() -> None:
    block = _handoff_block()
    read_at = block.index(READ)
    set_at = block.index("\nheroku config:set DATABASE_URL=")
    unset_at = block.index("unset TARGET_DB_PASSWORD")
    assert read_at < set_at < unset_at
    # The explanation stays next to the command so a reader of the rendered guide sees why.
    assert "shell history" in block[:set_at]


def test_every_printed_database_url_is_masked() -> None:
    commands = [
        line for line in DOCS.splitlines()
        if "heroku config:get DATABASE_URL" in line and not line.lstrip().startswith(("- [ ]", "#", "|"))
    ]
    assert len(commands) == 2, commands  # cutover step 7 and the failback re-attach check
    for line in commands:
        assert MASK in line, line
    # The TLS prerequisite comment that previews the handoff URL uses the variable, not the literal.
    preview = re.search(r"# postgres://\{\{TARGET_DB_USER\}\}:(\S+?)@", DOCS)
    assert preview and preview.group(1) == "${TARGET_DB_PASSWORD}", preview


def test_mask_hides_the_credentials_and_keeps_the_host() -> None:
    url = "postgres://appuser:S3cr3t!x@mydb.abc.us-east-1.rds.amazonaws.com:5432/app?sslmode=verify-full"
    out = subprocess.run(
        ["sh", "-c", f"printf '%s\\n' '{url}' {MASK}"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert out == "postgres://<credentials>@mydb.abc.us-east-1.rds.amazonaws.com:5432/app?sslmode=verify-full"
    assert "appuser" not in out and "S3cr3t" not in out


def test_no_command_carries_a_password_placeholder_inline() -> None:
    # Every pg_dump/pg_restore/psql the guide shows by hand expands a variable that was read
    # with `read -s`; the only remaining placeholders are the assignments inside the generated
    # scripts/migrate-postgres.sh template, which the user edits in a file rather than typing.
    assert 'PGPASSWORD="{{' not in DOCS
    for name in ("SOURCE_DB_PASSWORD", "TARGET_DB_PASSWORD"):
        holders = [line for line in DOCS.splitlines() if f"{{{{{name}}}}}" in line]
        assert holders == [f'{name}="{{{{{name}}}}}"'], holders
    # Every expansion is preceded (in the same shell session: since the last `unset`) by the
    # silent read of that variable, so a reader following the guide top-down never hits an
    # empty password.
    guide_end = DOCS.index("Write to `$MIGRATION_DIR/scripts/migrate-postgres.sh`")
    for line_no, line in enumerate(DOCS.splitlines(), 1):
        if 'PGPASSWORD="$' in line and _offset(line_no) < guide_end:
            var = line.split('PGPASSWORD="$', 1)[1].split('"', 1)[0]
            assert var in ("SOURCE_DB_PASSWORD", "TARGET_DB_PASSWORD"), (line_no, var)
            before = DOCS[: _offset(line_no)]
            read_at = before.rfind(f"read -rs {var}")
            unset_at = max(before.rfind(f"unset {var}"), before.rfind(f"unset SOURCE_DB_PASSWORD {var}"))
            assert read_at > unset_at >= -1 and read_at != -1, (line_no, var)


def _offset(line_no: int) -> int:
    return sum(len(l) + 1 for l in DOCS.splitlines()[: line_no - 1])
