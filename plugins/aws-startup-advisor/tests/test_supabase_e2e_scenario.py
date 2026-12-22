"""End-to-end scenario test for the supabase-to-aws skill.

The fixture holds inputs only (fixtures/supabase-e2e-scenario/vercel-dev-prior-migration): a small
IPv6-only development database on a shared account, with leftovers from an earlier migration. The
test renders the plan with the helper, validates it, then walks the plan gate with a small reference
state machine. The choice vocabulary is parsed from assess-confirm.md, so documentation drift breaks
the test. Every test works on copies in a temporary directory.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = PLUGIN_ROOT / "skills" / "supabase-to-aws"
SCRIPTS = SKILL_DIR / "scripts"
HELPER = SCRIPTS / "render-supabase-migration-plan.py"
VALIDATOR = SCRIPTS / "validate-supabase-migration-plan.py"
CONFIRM_DOC = SKILL_DIR / "references" / "phases" / "assess" / "assess-confirm.md"
ARTIFACT_TOOL = PLUGIN_ROOT / "scripts" / "validate-artifacts.py"
SCENARIO = PLUGIN_ROOT / "fixtures" / "supabase-e2e-scenario" / "vercel-dev-prior-migration"
PLACEHOLDER_REF = "abcdefghijklmnopqrst"
REAL_REF_SHA256 = "8699f0e4b539e0190441802bbc24cfae52ac91c244939ae9d1eb0dd997ce547c"
INPUTS = ("source-inventory.json", "preferences.json", "cost-estimate.json", "decision-summary.md", ".phase-status.json")
PHASE_NAMES = ("assess", "mobilize", "migrate", "modernize")
PHASE_VALUES = {"pending", "in_progress", "completed"}
RUN_MODES = {"decide", "decide_and_execute"}


# ----------------------------------------------------------------------------- helpers


@pytest.fixture()
def run_dir(tmp_path: Path) -> Path:
    target = tmp_path / "run"
    target.mkdir()
    for name in INPUTS:
        shutil.copy2(SCENARIO / name, target / name)
    return target


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *args], capture_output=True, text=True, check=False)


def _render(run_dir: Path, mode: str) -> subprocess.CompletedProcess:
    return _run(str(HELPER), "--mode", mode, "--migration-dir", str(run_dir))


def _validate(run_dir: Path, mode: str) -> str:
    result = _run(str(VALIDATOR), "--mode", mode, "--migration-dir", str(run_dir), str(run_dir / "migration-plan.html"))
    return (result.stdout + result.stderr).strip()


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _section(text: str, start: str, end: str) -> str:
    return text.split(start, 1)[1].split(end, 1)[0]


# ----------------------------------------------------------------------------- gate vocabulary


def _parse_vocabulary() -> tuple[dict[str, set[str]], set[str], set[str]]:
    """Return (replies per choice, named-change words for [C], example non-choices) from assess-confirm.md."""
    doc = CONFIRM_DOC.read_text(encoding="utf-8")
    block = _section(doc, "**What counts as a choice.**", "### Choice handling")
    replies: dict[str, set[str]] = {}
    change_words: set[str] = set()
    for line in block.splitlines():
        match = re.match(r"\|\s*\[([ABC])\]\s*\|(.*)\|\s*$", line)
        if not match:
            continue
        choice, cell = match.group(1), match.group(2)
        replies[choice] = {_normalize(item) for item in re.findall(r"`([^`]+)`", cell)}
        if choice == "C":
            parenthetical = re.search(r"\(([^)]*)\)", cell)
            if parenthetical:
                change_words = {w for w in re.findall(r"[a-z]+", parenthetical.group(1).lower()) if w not in {"an", "the", "or", "and"}}
    sentence = re.search(r"Anything else is not a choice\.([^\n]*)", block)
    assert sentence, "assess-confirm.md no longer says what is not a choice"
    examples = {_normalize(item) for item in re.findall(r'"([^"]+)"', sentence.group(1))}
    return replies, change_words, examples


def _normalize(reply: str) -> str:
    return re.sub(r"^[^\w]+|[^\w]+$", "", reply.strip().lower())


def _classify(reply: str) -> str | None:
    replies, change_words, _ = _parse_vocabulary()
    norm = _normalize(reply)
    for choice, items in replies.items():
        if norm in items:
            return choice
    if norm and set(re.findall(r"[a-z]+", norm)) & change_words and norm.split()[0] not in {"proceed", "ok", "go", "next"}:
        return "C"
    return None


# ----------------------------------------------------------------------------- reference gate


class Gate:
    """Reference state machine for the plan gate, following assess-confirm.md Step 4 and Choice handling."""

    def __init__(self, run_dir: Path, today: str = "2026-05-12") -> None:
        self.dir = run_dir
        self.today = today
        self.asked = 0
        self.log: list[str] = []

    @property
    def prefs(self) -> dict:
        return _read_json(self.dir / "preferences.json")

    @property
    def status(self) -> dict:
        return _read_json(self.dir / ".phase-status.json")

    def reply(self, text: str, approver: str | None = None, acknowledge: bool = True) -> str:
        choice = _classify(text)
        if choice is None:
            self.asked += 1
            return "ask_once" if self.asked == 1 else "gate_open"
        self.asked = 0
        return {"A": self._confirm, "B": self._save, "C": self._adjust}[choice](approver, acknowledge)

    def _confirm(self, approver: str | None, acknowledge: bool) -> str:
        prefs = self.prefs
        account = prefs["target"].get("account", {})
        if account.get("environment") in {"production", "unknown"} and account.get("acknowledged") is not True:
            if not acknowledge:
                return self._save(None, True)  # a refusal is treated as [B]
            prefs["target"]["account"]["acknowledged"] = True
        prefs["decisions"]["plan_confirmed"] = True
        prefs["decisions"]["approval"] = {"approver": approver or "user", "confirmed_on": self.today}
        _write_json(self.dir / "preferences.json", prefs)
        assert _render(self.dir, "confirmed").returncode == 0
        verdict = _validate(self.dir, "confirmed")
        if not verdict.startswith("REPORT_OK"):
            prefs["decisions"]["plan_confirmed"] = False
            prefs["decisions"]["approval"] = {"approver": None, "confirmed_on": None}
            _write_json(self.dir / "preferences.json", prefs)
            return "reset"
        status = self.status
        status.update(
            {
                "run_mode": "decide_and_execute",
                "current_phase": "mobilize",
                "last_updated": f"{self.today}T10:00:00Z",
            }
        )
        status["phases"]["assess"] = "completed"
        _write_json(self.dir / ".phase-status.json", status)
        return "confirmed"

    def _save(self, approver: str | None, acknowledge: bool) -> str:
        status = self.status
        status.update({"run_mode": "decide", "current_phase": "assess", "last_updated": f"{self.today}T10:00:00Z"})
        status["phases"].update({"assess": "in_progress", "mobilize": "pending", "migrate": "pending", "modernize": "pending"})
        _write_json(self.dir / ".phase-status.json", status)
        return "saved"

    def _adjust(self, approver: str | None, acknowledge: bool) -> str:
        prefs = self.prefs
        prefs["decisions"]["plan_confirmed"] = False
        prefs["decisions"]["approval"] = {"approver": None, "confirmed_on": None}
        _write_json(self.dir / "preferences.json", prefs)
        status = self.status
        status.pop("run_mode", None)
        _write_json(self.dir / ".phase-status.json", status)
        assert _render(self.dir, "decision").returncode == 0
        assert _validate(self.dir, "decision").startswith("REPORT_OK")
        return "adjusting"


def _assert_state_shape(status: dict) -> None:
    assert set(status) <= {"migration_id", "last_updated", "current_phase", "run_mode", "phases"}
    assert {"migration_id", "last_updated", "current_phase", "phases"} <= set(status)
    assert tuple(status["phases"]) == PHASE_NAMES or set(status["phases"]) == set(PHASE_NAMES)
    assert set(status["phases"].values()) <= PHASE_VALUES
    assert status["current_phase"] in PHASE_NAMES
    if "run_mode" in status:
        assert status["run_mode"] in RUN_MODES
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", status["last_updated"])


# ----------------------------------------------------------------------------- tests


def test_scenario_artifacts_pass_the_contract_tool(run_dir: Path) -> None:
    result = _run(str(ARTIFACT_TOOL), "--run-dir", str(run_dir), "--skill", "supabase-to-aws")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "0 error(s)" in result.stdout
    # the same tool also covers the checked-in fixture directory by name
    fixtures = _run(str(ARTIFACT_TOOL), "--fixtures")
    assert fixtures.returncode == 0, fixtures.stdout + fixtures.stderr


def test_scenario_inputs_describe_the_documented_case() -> None:
    inv, prefs, cost = (_read_json(SCENARIO / n) for n in ("source-inventory.json", "preferences.json", "cost-estimate.json"))
    assert inv["project"]["ref"] == PLACEHOLDER_REF
    assert inv["connectivity"]["ipv6_only"] is True and inv["database"]["size_gb"] == 0.011
    assert inv["objects"]["tables"] == 7
    assert [t["table"] for t in inv["objects"]["dms_artifacts"]] == ["awsdms_heartbeat"]
    assert inv["rls"]["public_tables_without_rls"] == 8
    for feature in ("auth", "storage", "realtime", "edge_functions"):
        assert inv["features"][feature]["detected"] is False
    assert cost["source"]["current_monthly"] is None
    assert cost["source"]["current_monthly_source"] == "unknown" and prefs["source"]["current_monthly_source"] == "unknown"
    assert cost["target"]["auto_pause"] is True and cost["target"]["awake_hours_per_month"] == 160 and cost["target"]["awake_acu"] == 0.5
    target = prefs["target"]
    assert target["account"] == {"id": "111122223333", "environment": "non_production", "shared": True}
    assert target["prior_migration_evidence"] is True
    assert {r["type"] for r in target["existing_resources"]} == {"cluster", "dms_instance"}
    assert prefs["business"]["environment"] == "development"
    assert prefs["decisions"]["path"] == "offline" and prefs["decisions"]["path_mode"] == "fast_path"
    assert prefs["decisions"]["plan_confirmed"] is False
    assert prefs["decisions"]["plan_verdict"]["outcome"] == "conditional_go"
    assert "Data API" in prefs["features"]["postgrest"]["intent"]


def test_scenario_extension_allowlist_for_the_copy_leaves_out_unsupported_extensions() -> None:
    """The copy creates only extensions marked compatible; the scenario's supabase_vault must not be among them."""
    inventory = json.loads((SCENARIO / "source-inventory.json").read_text(encoding="utf-8"))
    allowlist = [e["name"] for e in inventory["extensions"] if e["aurora"] == "compatible"]
    assert "supabase_vault" in {e["name"] for e in inventory["extensions"] if e["aurora"] != "compatible"}
    assert "supabase_vault" not in allowlist and {"uuid-ossp", "pgcrypto"} <= set(allowlist)
    # every compatible entry says which check decided it; the copy needs `cluster` (Mobilize writes it)
    for entry in inventory["extensions"]:
        if entry["aurora"] == "compatible":
            assert entry.get("aurora_source") in ("docs", "fixed_list", "cluster"), entry["name"]
    doc = (SKILL_DIR / "references" / "phases" / "migrate" / "migrate-small-copy.md").read_text(encoding="utf-8")
    ddl = re.search(r"```sql\n(-- small-copy: schema-ddl\n.*?)```", doc, re.S).group(1)
    assert "supabase_vault" not in ddl and "e.extname = ANY (cfg.extensions)" in ddl


def test_decision_render_validates(run_dir: Path) -> None:
    result = _render(run_dir, "decision")
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("RENDERED")
    assert _validate(run_dir, "decision").startswith("REPORT_OK")


def test_gate_vocabulary_is_read_from_the_documentation() -> None:
    replies, change_words, examples = _parse_vocabulary()
    assert set(replies) == {"A", "B", "C"}
    assert {"a", "confirm", "continue to mobilize"} <= replies["A"]
    assert {"b", "save", "done for now"} <= replies["B"]
    assert {"c", "adjust"} <= replies["C"]
    assert {"answer", "path", "region"} <= change_words
    assert {"proceed", "ok", "next stage", "go ahead"} <= examples
    for example in examples:
        assert _classify(example) is None, example
    assert _classify("[A]") == "A" and _classify("Confirm and continue.") == "A"
    assert _classify("[B]") == "B" and _classify("done for now!") == "B"
    assert _classify("change the region") == "C" and _classify("Adjust") == "C"


@pytest.mark.parametrize("reply", ["proceed", "ok", "next stage", "go ahead"])
def test_gate_ambiguous_reply_changes_nothing_and_asks_once(run_dir: Path, reply: str) -> None:
    assert _render(run_dir, "decision").returncode == 0
    before = {name: (run_dir / name).read_bytes() for name in (*INPUTS, "migration-plan.html", "migration-plan.md")}
    gate = Gate(run_dir)
    assert gate.reply(reply) == "ask_once"
    assert gate.reply(reply) == "gate_open"  # a second non-choice keeps the gate open
    after = {name: (run_dir / name).read_bytes() for name in before}
    assert before == after


def test_gate_choice_a_confirms_rerenders_and_advances_state_in_one_edit(run_dir: Path) -> None:
    doc = CONFIRM_DOC.read_text(encoding="utf-8")
    assert "Always ask for the approver name before stamping [A]" in doc
    assert "Record `user` only if the user declines" in doc
    assert "`run_mode: \"decide_and_execute\"`, `phases.assess: \"completed\"`, `current_phase: \"mobilize\"`" in doc
    assert "in one edit, never one field at a time" in doc
    assert _render(run_dir, "decision").returncode == 0
    gate = Gate(run_dir)
    assert gate.reply("[A]", approver="Dana Lee") == "confirmed"
    prefs, status = gate.prefs, gate.status
    assert prefs["decisions"]["plan_confirmed"] is True
    assert prefs["decisions"]["approval"] == {"approver": "Dana Lee", "confirmed_on": "2026-05-12"}
    _assert_state_shape(status)
    assert (status["run_mode"], status["current_phase"], status["phases"]["assess"]) == ("decide_and_execute", "mobilize", "completed")
    assert [status["phases"][p] for p in ("mobilize", "migrate", "modernize")] == ["pending"] * 3
    # the re-rendered plan shows the approver and date, and validates in confirmed mode
    assert _validate(run_dir, "confirmed").startswith("REPORT_OK")
    markdown = (run_dir / "migration-plan.md").read_text(encoding="utf-8")
    approvals = markdown.split("## Approvals", 1)[1]
    assert "Plan confirmed: yes" in approvals and "Approver: Dana Lee" in approvals and "Confirmed on: 2026-05-12" in approvals


def test_gate_choice_a_records_user_only_when_the_approver_is_declined(run_dir: Path) -> None:
    assert _render(run_dir, "decision").returncode == 0
    gate = Gate(run_dir)
    assert gate.reply("confirm", approver=None) == "confirmed"
    assert gate.prefs["decisions"]["approval"]["approver"] == "user"
    assert "Approver: user" in (run_dir / "migration-plan.md").read_text(encoding="utf-8")


def test_gate_choice_b_saves_and_keeps_mobilize_pending(run_dir: Path) -> None:
    assert _render(run_dir, "decision").returncode == 0
    before_prefs = (run_dir / "preferences.json").read_bytes()
    gate = Gate(run_dir)
    assert gate.reply("save and stop") == "saved"
    status = gate.status
    _assert_state_shape(status)
    assert (status["run_mode"], status["current_phase"], status["phases"]["assess"]) == ("decide", "assess", "in_progress")
    assert [status["phases"][p] for p in ("mobilize", "migrate", "modernize")] == ["pending"] * 3
    assert (run_dir / "preferences.json").read_bytes() == before_prefs  # plan_confirmed stays false
    assert gate.prefs["decisions"]["plan_confirmed"] is False


def test_gate_choice_c_clears_confirmation_and_removes_run_mode(run_dir: Path) -> None:
    assert _render(run_dir, "decision").returncode == 0
    initial = _read_json(run_dir / ".phase-status.json")
    assert initial["run_mode"] == "decide"
    # an interrupted [A] left the confirmation stamped while assess is not completed: [C] clears it
    prefs = _read_json(run_dir / "preferences.json")
    prefs["decisions"]["plan_confirmed"] = True
    prefs["decisions"]["approval"] = {"approver": "Dana Lee", "confirmed_on": "2026-05-12"}
    _write_json(run_dir / "preferences.json", prefs)
    gate = Gate(run_dir)
    assert gate.reply("change the region") == "adjusting"
    prefs, status = gate.prefs, gate.status
    assert prefs["decisions"]["plan_confirmed"] is False
    assert prefs["decisions"]["approval"] == {"approver": None, "confirmed_on": None}
    assert "run_mode" not in status
    _assert_state_shape(status)
    assert status["phases"]["assess"] == "in_progress"
    assert [status["phases"][p] for p in ("mobilize", "migrate", "modernize")] == ["pending"] * 3
    assert _validate(run_dir, "decision").startswith("REPORT_OK")
    assert initial["phases"] == status["phases"]


def test_gate_choice_a_on_an_unknown_account_needs_acknowledgement(run_dir: Path) -> None:
    prefs = _read_json(run_dir / "preferences.json")
    prefs["target"]["account"]["environment"] = "unknown"
    _write_json(run_dir / "preferences.json", prefs)
    assert _render(run_dir, "decision").returncode == 0
    refused = Gate(run_dir)
    assert refused.reply("[A]", approver="Dana Lee", acknowledge=False) == "saved"  # a refusal is treated as [B]
    assert refused.prefs["decisions"]["plan_confirmed"] is False
    assert refused.status["run_mode"] == "decide"
    accepted = Gate(run_dir)
    assert accepted.reply("[A]", approver="Dana Lee", acknowledge=True) == "confirmed"
    assert accepted.prefs["target"]["account"]["acknowledged"] is True
    assert _validate(run_dir, "confirmed").startswith("REPORT_OK")


def test_confirmed_render_is_deterministic_and_keeps_the_scenario_facts(run_dir: Path) -> None:
    assert _render(run_dir, "decision").returncode == 0
    gate = Gate(run_dir)
    assert gate.reply("[A]", approver="Dana Lee") == "confirmed"
    first = {n: (run_dir / n).read_bytes() for n in ("migration-plan.html", "migration-plan.md")}
    assert _render(run_dir, "confirmed").returncode == 0
    assert first == {n: (run_dir / n).read_bytes() for n in first}


def test_static_checks_on_the_scenario(run_dir: Path) -> None:
    assert _render(run_dir, "decision").returncode == 0
    markdown = (run_dir / "migration-plan.md").read_text(encoding="utf-8")
    texts = {p.name: p.read_text(encoding="utf-8") for p in (*(SCENARIO.iterdir()), run_dir / "migration-plan.html", run_dir / "migration-plan.md")}
    for name, text in texts.items():
        # only the placeholder project reference appears
        for token in set(re.findall(r"(?<![a-z0-9])[a-z]{20}(?![a-z0-9])", text)):
            assert hashlib.sha256(token.encode()).hexdigest() != REAL_REF_SHA256, name
        assert not re.search(r"AKIA[0-9A-Z]{16}|aws_secret_access_key|BEGIN [A-Z ]*PRIVATE KEY", text, re.I), name
        assert not re.search(r"\b(Heroku|GCP|Azure)\b", text), name
        assert "var(" not in text and ":root" not in text, name
    assert PLACEHOLDER_REF in markdown
    conditions = _section(markdown, "## Migration Plan Summary", "## Source Database Inventory")
    assert "shared with other teams" in conditions
    assert "first request after idle waits" in conditions and "resume" in conditions
    assert "earlier migration" in conditions
    # the RLS-off row comes first in the risk table
    risks = _section(markdown, "## Top Risks", "## Rollback Plan")
    first_row = next(line for line in risks.splitlines() if line.startswith("| ") and not line.startswith("| Risk") and "---" not in line)
    assert first_row.startswith("| Row-level security is disabled on 8 public tables")
    # the two open items for tables without row-level security
    items = _section(markdown, "## Assumptions and Open Items", "## Approvals")
    assert "public key" in items and "row-level security" in items.lower()
    assert "server-side" in items and "application" in items
    assert "Existing resources were found in the target account" in items
    assert "AWS account | 111122223333, non-production, shared with other teams: yes" in markdown.replace("|  ", "| ")
