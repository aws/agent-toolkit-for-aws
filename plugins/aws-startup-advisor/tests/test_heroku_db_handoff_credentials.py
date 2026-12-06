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
DOCS = "\n".join(
    (
        PLUGIN_ROOT / "skills" / "heroku-to-aws" / "references" / "phases" / "generate" / name
    ).read_text(encoding="utf-8")
    # The per-target guide sections follow generate-docs.md and precede generate-docs-data.md, so the Phase 6
    # failback commands stay in the part of DOCS that the read-before-use check walks.
    for name in (
        "generate-docs.md",
        "generate-docs-prereq-cnb-template.md",
        "generate-docs-dns-route53-template.md",
        "generate-docs-deploy-beanstalk-template.md",
        "generate-docs-deploy-fargate-template.md",
        "generate-docs-rollback-database-template.md",
        "generate-docs-data.md",
        "generate-docs-phase2-template.md",
    )
)

MASK = "| sed -E 's#://[^@]*@#://<credentials>@#'"
READ = "printf 'AWS database password: '; read -rs TARGET_DB_PASSWORD; echo"


def _handoff_block() -> str:
    start = DOCS.index("# 5. DATABASE HANDOFF")
    end = DOCS.index("# 7. Verify application is working with new database", start)
    return DOCS[start:end]


def test_no_config_set_line_carries_the_password_literal_or_echoes_it() -> None:
    lines = [line for line in DOCS.splitlines() if line.startswith("heroku config:set DATABASE_URL=")]
    assert len(lines) == 1, lines
    for line in lines:
        assert "{{TARGET_DB_PASSWORD}}" not in line, line
        assert "${TARGET_DB_PASSWORD}" in line, line
        # `heroku config:set` prints every value it set, password included.
        assert line.endswith(" >/dev/null"), line


def test_handoff_reads_the_password_in_its_own_block_before_step_5_and_unsets_it_after() -> None:
    step4 = DOCS.index("# 4. Verify data in target database")
    block = _handoff_block()
    read_at = DOCS.index(READ, step4)
    assert read_at < DOCS.index("# 5. DATABASE HANDOFF", step4)
    set_at = block.index("\nheroku config:set DATABASE_URL=")
    unset_at = block.index("unset TARGET_DB_PASSWORD")
    assert set_at < unset_at
    # The explanation stays next to the command so a reader of the rendered guide sees why.
    assert "shell history" in re.sub(r"\s+", " ", block[:set_at].replace("\n#", " "))
    assert "never appears on a command line" not in DOCS


def test_every_read_is_alone_in_its_fenced_block() -> None:
    # `read -s` takes the terminal: in a shell without bracketed paste (bash < 5.1, macOS
    # /bin/bash), a pasted block stops at the prompt and the commands after it never run — in the
    # handoff that would leave the app between `addons:detach` and `config:set`. So a block that
    # reads a password contains nothing else.
    blocks = re.findall(r"```bash\n(.*?)```", DOCS, flags=re.S)
    reads = [b for b in blocks if "read -rs" in b]
    assert len(reads) == 6, len(reads)
    for b in reads:
        commands = [l for l in b.splitlines() if l.strip() and not l.lstrip().startswith("#")]
        assert len(commands) == 1 and "read -rs" in commands[0], b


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
