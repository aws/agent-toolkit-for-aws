#!/usr/bin/env python3
"""Rehearse generated migration artifacts against a local AWS Emulator, never real AWS.

Every command this script starts gets an environment with all AWS_* variables
removed and only the emulator's per-run files set, and nothing starts until
`aws sts get-caller-identity` answers with the emulator's account.

  rehearse.py plan      --run-dir .migration/<id>
  rehearse.py preview   --run-dir .migration/<id> --step emulator|apps|probe|down
  rehearse.py prepare   --run-dir .migration/<id>
  rehearse.py terraform --run-dir .migration/<id> --workdir <dir printed by prepare>
  rehearse.py run       --run-dir .migration/<id> --label app -- <command...>
  rehearse.py report    --run-dir .migration/<id> [--stand-in TEXT]... [--note ADDRESS=TEXT]...

What the gate does and does not do: it proves that the credentials this script hands to a child
resolve to the emulator. It cannot stop a program that brings its own credentials and its own
endpoint. `terraform` therefore also runs with an empty HOME and refuses provider blocks that
name credentials or endpoints; `run` cannot do the same for arbitrary tests (see SKILL.md).
"""

import argparse
import configparser
import hashlib
import json
import os
import re
import secrets
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

EMULATOR_ACCOUNT = "000000000000"
REFUSED = 3
FINDINGS = 4  # terraform finished, and some resources did not apply: read the report before going on
REPORT_SCHEMA = "rehearse-migration.report/v2"
ALWAYS_UNVERIFIED = [
    "IAM, resource-based and KMS key policies (the emulator does not evaluate them as AWS does)",
    "Performance, quotas, cost and Region availability",
]
PLAN_SCHEMA = "rehearse-migration.preview-plan/v1"
KINDS = ("edge", "compute", "messaging", "storage", "datastore", "secrets", "auth", "ai", "other")
BACKING = ("messaging", "storage", "datastore", "secrets")  # what the services cannot work without
MODES = ("container", "emulator", "stand_in", "not_available")
LEVELS = {
    "RUNNABLE": "The whole application can run locally against emulated AWS services.",
    "PARTIAL": "Part of the application can run locally. What is missing, and why, is listed below.",
    "INFRA_ONLY": "No part of the application can run locally yet. This page shows the AWS design and the Terraform rehearsal.",
}
SERVICES_DIR = Path(__file__).resolve().parents[1] / "references" / "emulator" / "services"
LOOPBACK_URL = re.compile(r"https?://(localhost|127\.0\.0\.1)(:\d+)?(/[^\s?#]*)?")  # no query or fragment: those carry tokens
JDK_IMAGE = "public.ecr.aws/amazoncorretto/amazoncorretto:21"
EMULATOR_HOME = "/tmp/emulator-home"  # HOME of the emulator service in compose.yaml, writable by any container user
# Arguments of provider "aws" that would let Terraform use credentials or endpoints other than the emulator's.
PROVIDER_OVERRIDES = ("access_key", "secret_key", "token", "profile", "shared_credentials_files", "shared_config_files", "endpoints")
LIVE_TFVARS = ("*.tfvars", "*.tfvars.json")  # every variable file of the user's; terraform.tfvars.example is not one


ON_DIE = []  # what the running command wants recorded if it is stopped: [callable(code, message)]


def die(code, msg):
    print(msg, file=sys.stderr)
    for record in ON_DIE[:]:
        ON_DIE.remove(record)  # once, and never from inside itself
        record(code, str(msg))
    sys.exit(code)


# ---------------------------------------------------------------- per-run state, kept outside the repository

def run_id(run_dir):
    return "rehearsal-" + hashlib.sha1(str(Path(run_dir).resolve()).encode()).hexdigest()[:10]


def private_dir(run_dir):
    """Keys, secrets and state for one run. Outside the repository, so no build context or commit can pick them up."""
    d = Path.home() / ".cache" / "rehearse-migration" / run_id(run_dir)
    d.mkdir(parents=True, exist_ok=True)
    d.chmod(0o700)
    return d


def load_state(run_dir):
    p = Path.home() / ".cache" / "rehearse-migration" / run_id(run_dir) / "state.json"  # reading must not create the folder
    return json.loads(p.read_text()) if p.is_file() else {}


def save_state(run_dir, **changes):
    state = {**load_state(run_dir), **changes}
    (private_dir(run_dir) / "state.json").write_text(json.dumps(state, indent=1) + "\n")
    return state


def settle(a, default_port=9297):
    """The port and Region of this run, checked against the emulator before they are recorded.

    They are fixed by the first command the emulator answers: a mistyped port leaves no trace, and a later
    command cannot drift to another emulator or Region.
    """
    state = load_state(a.run_dir)
    port, region = getattr(a, "port", None), getattr(a, "region", None)
    for name, given in (("port", port), ("region", region)):
        if given is not None and state.get(name) not in (None, given):
            die(2, f"This run already uses {name} {state[name]}. Drop --{name}, or stop it first with `preview --step down`.")
    if state.get("mode") == "compose" and not state.get("port"):
        die(2, "This run's Compose preview has not finished starting, so there is no emulator of its own to use. "
               "Run `preview --step emulator` again, or `preview --step down`.")
    wanted = {"port": port or state.get("port") or default_port, "region": region or state.get("region") or "us-east-1", "mode": state.get("mode") or "native"}
    gate(emulator_env(wanted["port"], wanted["region"]))
    return save_state(a.run_dir, **wanted)


def preview_secret(run_dir):
    """This run's generated password. It exists as soon as something asks for it, with or without a Compose preview."""
    p = private_dir(run_dir) / "compose.env"
    lines = p.read_text().splitlines() if p.is_file() else []
    for line in lines:
        if line.startswith("PREVIEW_SECRET="):
            return line.split("=", 1)[1]
    p.touch(mode=0o600)
    value = secrets.token_hex(16)
    p.write_text("".join(f"{line}\n" for line in lines) + f"PREVIEW_SECRET={value}\n")
    return value


def redact(text, run_dir):
    """Take this run's secrets and anything shaped like a credential out of text that will be stored or shown."""
    text = str(text or "")
    known = []
    env = private_dir(run_dir)
    for name in ("compose.env", "preview.env"):
        for line in (env / name).read_text().splitlines() if (env / name).is_file() else []:
            key, _, value = line.partition("=")
            if value and re.search(r"SECRET|KEY|TOKEN|PASSWORD", key):
                known.append(value)
    for value in known:
        text = text.replace(value, "<redacted>")
    text = re.sub(r"(://[^/\s:@]+):[^@\s/]+@", r"\1:<redacted>@", text)
    text = re.sub(r"(?im)\b(authorization\s*[=:]\s*).*$", r"\1<redacted>", text)
    return re.sub(r"(?i)\b(password|passwd|secret|token|api[_-]?key|access[_-]?key)(\s*[=:]\s*)(\S+)", r"\1\2<redacted>", text)


# ---------------------------------------------------------------- emulator knowledge and the preview plan

def emulator_services():
    """{service key: {name, kind, modes}} from the front matter of references/emulator/services/*.md."""
    services = {}
    for path in SERVICES_DIR.glob("*.md"):
        lines = path.read_text().splitlines()
        meta = dict(line.split(": ", 1) for line in lines[1:lines.index("---", 1)] if ": " in line)
        meta["modes"] = [m.strip() for m in meta["modes"].split(",")]
        services[path.stem] = meta
    return services


def plan_path(run_dir):
    return Path(run_dir) / "rehearsal" / "preview-plan.json"


def load_plan(run_dir):
    return json.loads(plan_path(run_dir).read_text()) if plan_path(run_dir).is_file() else None


def check_plan(plan, services=None):
    """Validate a preview plan and decide the preview level from it. Returns (errors, level, gaps)."""
    errors, gaps, seen = [], [], set()
    real_catalogue = services is None  # a test passes its own services and has no fidelity folder to check against
    services = emulator_services() if real_catalogue else services
    comps = plan.get("components")
    if plan.get("schema") != PLAN_SCHEMA:
        errors.append(f"schema must be {PLAN_SCHEMA}")
    if not isinstance(comps, list) or not comps:
        return errors + ["components must be a non-empty list"], None, []
    for i, c in enumerate(comps):
        cid = c.get("id") if isinstance(c, dict) else None
        where = f"components[{i}] ({cid})"
        if not isinstance(c, dict) or not cid or cid in seen:
            errors.append(f"{where}: needs a unique id")
            continue
        seen.add(cid)
        c.pop("uncurated", None)
        local = c.get("local") if isinstance(c.get("local"), dict) else {}
        kind, mode = c.get("kind"), local.get("mode")
        if kind not in KINDS:
            errors.append(f"{where}: kind must be one of {', '.join(KINDS)}")
        if mode not in MODES:
            errors.append(f"{where}: local.mode must be one of {', '.join(MODES)}")
        if not c.get("name") or not (c.get("aws") or {}).get("service"):
            errors.append(f"{where}: needs name and aws.service")
        key = (c.get("aws") or {}).get("emulator_service")
        known = services.get(key)
        if mode == "container" and kind != "compute":
            errors.append(f"{where}: only compute components run as container")
        elif mode == "stand_in" and kind == "compute":
            errors.append(f"{where}: compute is container, emulator (a function the emulator runs) or not_available")
        elif mode in ("container", "emulator", "stand_in") and not key:
            errors.append(f"{where}: needs aws.emulator_service, the service key from references/emulator/README.md")
        elif known and known["kind"] != kind:  # the plan may not relabel a queue as compute to look runnable
            errors.append(f"{where}: {key} is listed in the emulator knowledge as kind {known['kind']}, so its component cannot be kind {kind}")
        elif known and mode in MODES and mode != "not_available" and mode not in known["modes"]:  # not_available is always honest
            errors.append(f"{where}: {key} cannot be {mode} in a preview; references/emulator/services/{key}.md allows {', '.join(known['modes'])}")
        elif not known and kind == "compute" and mode != "not_available":
            errors.append(f"{where}: no references/emulator/services/{key}.md, so nothing shows this compute can run in a preview; use not_available")
        elif key and not known and mode == "stand_in":
            errors.append(f"{where}: no references/emulator/services/{key}.md, so nothing says which local engine can stand in for it; use not_available")
        elif key and not known and mode == "emulator":
            summary = SERVICES_DIR.parent / "fidelity" / str(key) / "summary.json"
            counts = json.loads(summary.read_text()) if summary.is_file() else {}
            passing = any(isinstance(counts.get(k), list) and counts[k][:1] and isinstance(counts[k][0], int) and counts[k][0] > 0
                          for k in ("control", "data_api", "data_native", "data_endpoint"))
            if real_catalogue and not passing:
                errors.append(f"{where}: no passing published test for {key} in references/emulator/fidelity/, so nothing shows the emulator provides it; use not_available")
            c["uncurated"] = True  # allowed, said out loud by cmd_plan and shown on the page
        texts = [c.get("name"), (c.get("aws") or {}).get("service"), (c.get("aws") or {}).get("detail"), local.get("detail"), local.get("reason"),
                 (c.get("source") or {}).get("detail") if isinstance(c.get("source") or {}, dict) else 0]
        tf_refs = (c.get("aws") or {}).get("terraform", [])
        if any(t is not None and not isinstance(t, str) for t in texts) or not (isinstance(tf_refs, list) and all(isinstance(t, str) for t in tf_refs)):
            errors.append(f"{where}: name, aws.service, aws.detail, source.detail, local.detail and local.reason are text, and aws.terraform is a list of resource addresses")
        if mode == "not_available" and not local.get("reason"):
            errors.append(f"{where}: not_available needs local.reason")
        if mode == "not_available" and (kind in BACKING or kind == "compute" or c.get("blocks_preview")):
            gaps.append({"id": cid, "name": c.get("name"), "reason": local.get("reason", "")})
    for j, e in enumerate(plan.get("connections") or []):
        if not isinstance(e, dict) or e.get("from") not in seen or e.get("to") not in seen:
            errors.append(f"connections[{j}]: from and to must be component ids")
    for f in plan.get("flows") or []:
        for st in f.get("steps") or []:
            if isinstance(st, dict) and any(st.get(k) is not None and st[k] not in seen for k in ("from", "to")):
                errors.append(f"flow '{f.get('title')}': step from/to must be component ids")
    if plan.get("preview_url") and not (isinstance(plan["preview_url"], str) and LOOPBACK_URL.fullmatch(plan["preview_url"])):
        errors.append("preview_url must be an http or https address on localhost or 127.0.0.1, without a query string or fragment")
    # the page reads these; a wrong shape would break it for the user
    app = plan.get("app") or {}
    if not isinstance(app, dict) or any(app.get(k) is not None and not isinstance(app[k], str) for k in ("name", "summary")):
        errors.append("app must be an object whose name and summary are text")
    if not (isinstance(plan.get("deploy") or [], list) and all(isinstance(x, str) for x in plan.get("deploy") or [])):
        errors.append("deploy must be a list of sentences")
    if not isinstance(plan.get("connections") or [], list):
        errors.append("connections must be a list")
    for f in plan.get("flows") or [] if isinstance(plan.get("flows") or [], list) else [None]:
        steps = f.get("steps") if isinstance(f, dict) else None
        if not (isinstance(f, dict) and isinstance(f.get("title"), str) and isinstance(steps, list)
                and all(isinstance(st, str) or (isinstance(st, dict) and isinstance(st.get("text"), str)) for st in steps)):
            errors.append("flows must be a list of {title, steps}, each step a sentence or {text, from, to}")
            break
    if errors:
        return errors, None, gaps
    runnable = [c for c in comps if c["kind"] == "compute" and c["local"]["mode"] in ("container", "emulator")]
    if runnable and not any(c["local"]["mode"] == "container" for c in comps):
        # no containers means no Compose preview, so nothing would start a stand-in
        gaps += [{"id": c["id"], "name": c["name"], "reason": "This plan starts no containers, so the local stand-in for this component is never started."}
                 for c in comps if c["local"]["mode"] == "stand_in"]
    level = "INFRA_ONLY" if not runnable else ("PARTIAL" if gaps else "RUNNABLE")
    return [], level, gaps


# ---------------------------------------------------------------- what this machine can deliver

SETUP = {
    "aws": ("AWS CLI v2", "https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html"),
    "terraform": ("Terraform", "https://developer.hashicorp.com/terraform/install"),
    "docker": ("Docker with the Compose plugin, running", "https://docs.docker.com/get-started/get-docker/"),
    "emulator": ("AWS Emulator", "https://docs.aws.amazon.com/emulator/latest/userguide/ (Getting started)"),
}
TIERS = {
    "FULL": "Everything the application's level allows: the application running locally, the Terraform rehearsal and the page.",
    "NO_CONTAINERS": "The Terraform rehearsal and the page, and a serverless application's functions. Services that run as containers cannot be started.",
    "PAGE_ONLY": "The page only. Nothing can be rehearsed or run on this machine as it is.",
}


def machine_tier(found):
    """found: {"os", "aws", "terraform", "docker", "emulator"} with truthy values for what works. Returns (tier, missing).

    missing: [{"what", "adds", "how"}], what installing each thing would add, most useful first.
    """
    def need(key, adds):
        return {"what": SETUP[key][0], "adds": adds, "how": SETUP[key][1]}

    basics = [need(k, "Needed for any rehearsal: without it only the page can be written.") for k in ("aws", "terraform") if not found.get(k)]
    native = found.get("emulator") and found.get("os") == "Linux"
    if found.get("docker"):
        tier, missing = "FULL", basics
        if not found.get("emulator"):  # not seen on this machine; it may already exist as a container image, which cannot be told from here
            missing = missing + [need("emulator", "The emulator itself, before the first run, unless its container image is already built: "
                                                  "install the package (Linux) or build the image as the guide describes.")]
    elif native:
        tier, missing = "NO_CONTAINERS", basics + [need("docker", "The application itself running locally, when it has services that run as containers.")]
    else:
        tier = "PAGE_ONLY"
        missing = basics + [need("docker", "The Terraform rehearsal, and the application running locally." if found.get("os") != "Linux" else
                                 "The application running locally, when it has services that run as containers.")]
        if found.get("os") == "Linux":
            missing.append(need("emulator", "The Terraform rehearsal, and a serverless application's functions."))
        else:
            missing.append(need("emulator", "The emulator runs only in a container here, so it needs Docker first."))
    if basics:
        tier = "PAGE_ONLY"  # until these are in place nothing can be rehearsed
    return tier, missing


def probe_machine():
    """What is installed and working, by asking each tool. Nothing is started or changed."""
    import platform

    def works(*cmd):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            return (r.stdout or r.stderr).strip().splitlines()[0][:80] if r.returncode == 0 and (r.stdout or r.stderr).strip() else (r.returncode == 0)
        except (OSError, subprocess.TimeoutExpired):
            return False

    aws = works("aws", "--version")
    docker = False
    try:  # installed is not enough: the engine must answer with its version. `docker info` can exit 0 without one
        engine = subprocess.run(["docker", "version", "--format", "{{.Server.Version}}"], capture_output=True, text=True, timeout=30)
        answers = engine.returncode == 0 and bool(engine.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        answers = False
    if answers:
        local, host = docker_is_local()
        compose = works("docker", "compose", "version")
        docker = f"{compose}" if local and compose else False
    return {"os": platform.system(), "aws": aws if aws and "aws-cli/2" in str(aws) else False,
            "terraform": works("terraform", "version"), "docker": docker, "emulator": works("aws-emulator", "-v")}


def cmd_doctor(a):
    found = probe_machine()
    tier, missing = machine_tier(found)
    print(json.dumps({"tier": tier, "you_get": TIERS[tier], "found": found, "missing": missing}, indent=2))


def cmd_plan(a):
    p = plan_path(a.run_dir)
    if not p.is_file():
        die(2, f"No preview plan at {p}. Write it first (see references/preview.md).")
    try:
        plan = json.loads(p.read_text())
    except ValueError as e:
        die(2, f"{p} is not valid JSON: {e}")
    try:
        errors, level, gaps = check_plan(plan) if isinstance(plan, dict) else (["the plan must be a JSON object"], None, [])
    except (AttributeError, TypeError, KeyError) as e:  # a shape the checks above did not anticipate is still an invalid plan
        errors = [f"the plan has an unexpected shape: {type(e).__name__}: {e}"]
    if errors:
        die(2, "PLAN_INVALID\n" + "\n".join(f"- {e}" for e in errors))
    uncurated = [c["id"] for c in plan["components"] if c.get("uncurated")]
    plan["level"], plan["gaps"] = level, gaps  # decided here, never by the author of the plan
    # What was checked is how each component is provided. An edit that leaves that alone (a description, an address) keeps the check valid.
    modes = {c["id"]: (c.get("local") or {}).get("mode") for c in plan["components"]}
    state = load_state(a.run_dir)
    changed = state.get("plan_modes") not in (None, modes)
    save_state(a.run_dir, plan_modes=modes)
    p.write_text(json.dumps(plan, indent=2) + "\n")
    if report_path(a.run_dir).is_file():  # the page was drawn from the plan as it was; a check of the application was a check of that plan
        update_report(a.run_dir, lambda rep: rep["preview"].update(ok=False, error="The plan changed after the application was checked. Check it again.")
                      if changed and rep.get("preview") else None)
    out = {"level": level, "meaning": LEVELS[level], "gaps": gaps}
    if uncurated:
        out["not_curated"] = {"components": uncurated, "note": "No hand-written entry for these services. Check references/emulator/fidelity/<key>/ and tell the user the claim rests on the published tests alone."}
    print(json.dumps(out, indent=2))


def not_verified(plan, ran=True):
    """What this run leaves unproven, from what the plan says each component was. `ran`: a preview was started in this run."""
    if not plan:
        return ALWAYS_UNVERIFIED + ["The application itself: only the Terraform was rehearsed, nothing ran"]
    out = list(ALWAYS_UNVERIFIED)
    comps = plan.get("components") or []
    if any((c.get("local") or {}).get("mode") == "container" for c in comps):
        out.append("How the services run on AWS: task roles, secret injection, health checks, scaling and deployments")
    if any(c.get("kind") == "compute" and (c.get("local") or {}).get("mode") == "emulator" for c in comps):
        out.append("How the functions run on AWS: cold starts, timeouts, memory limits, concurrency and event-driven invocation")
    unused = []
    for c in comps:
        local, aws = c.get("local") or {}, (c.get("aws") or {}).get("service", "")
        if local.get("mode") == "stand_in" and (plan.get("level") == "INFRA_ONLY" or not ran):
            out.append(f"{c.get('name')} ({aws}): nothing ran against it in this run")
        elif local.get("mode") == "stand_in":
            out.append(f"{c.get('name')}: a local stand-in takes its place in the preview, so {aws} itself is not exercised")
        elif local.get("mode") == "emulator" and c.get("kind") != "compute" and not ran:
            unused.append(f"{c.get('name')} ({aws})")
        elif local.get("mode") == "not_available":
            out.append(f"{c.get('name')} ({aws}): not part of the preview. {local.get('reason', '')}".strip())
    if unused:  # one line, not one per component
        out.append("Created in the emulator by the Terraform rehearsal, but the application did not run against them: " + ", ".join(unused))
    return out


# ---------------------------------------------------------------- the emulator: environment, identity, version

def emulator_env(port, region="us-east-1", base=None, keep=None):
    """An environment whose AWS settings are the emulator's and nothing else. `keep`: the only inherited names to pass on."""
    d = Path.home() / ".aws" / "emulator" / str(port)
    missing = [f for f in ("config", "emulator_credentials", "ca.pem") if not (d / f).is_file()]
    if missing:
        die(REFUSED, f"REFUSED: no emulator files in {d} (missing {', '.join(missing)}). Start AWS Emulator on port {port} first.")
    base = os.environ if base is None else base
    # Drop every AWS_* variable: profiles, keys, role and container credentials, endpoint overrides.
    env = {k: v for k, v in base.items() if not k.startswith("AWS_") and (keep is None or k in keep)}
    ca = str(d / "ca.pem")
    env.update(
        AWS_CONFIG_FILE=str(d / "config"),
        AWS_SHARED_CREDENTIALS_FILE=str(d / "emulator_credentials"),
        AWS_CA_BUNDLE=ca,
        NODE_EXTRA_CA_CERTS=ca,  # additive in Node.js; SSL_CERT_FILE is not set because it replaces the system store
        AWS_EC2_METADATA_DISABLED="true",
        AWS_REGION=region,
        AWS_DEFAULT_REGION=region,
        AWS_ENDPOINT_URL=f"https://127.0.0.1:{port}",
    )
    return env


def gate(env):
    """Refuse unless the credentials in `env` resolve to the emulator's account."""
    try:
        r = subprocess.run(
            ["aws", "sts", "get-caller-identity", "--query", "Account", "--output", "text"],
            env=env, capture_output=True, text=True, timeout=30,
        )
    except FileNotFoundError:
        die(REFUSED, "REFUSED: AWS CLI v2 (`aws`) is not installed; it is needed to confirm the emulator identity.")
    except subprocess.TimeoutExpired:
        die(REFUSED, "REFUSED: identity check timed out. Is the emulator running?")
    account = r.stdout.strip()
    if r.returncode != 0 or account != EMULATOR_ACCOUNT:
        die(REFUSED, f"REFUSED: identity check returned account '{account or r.stderr.strip()[:200]}', "
                     f"not the emulator's {EMULATOR_ACCOUNT}. Nothing was run.")


def version_tuple(text):
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(x) for x in m.groups()) if m else None


def emulator_info(version_text):
    """Compare the running emulator with the release the knowledge in references/emulator/ was built from."""
    source = SERVICES_DIR.parent / "fidelity" / "_source.json"
    knowledge = json.loads(source.read_text())["release"] if source.is_file() else None
    have, want = version_tuple(version_text), version_tuple(knowledge)
    status = "unknown" if not (have and want) else "older" if have < want else "newer" if have > want else "same"
    return {"version": ".".join(map(str, have)) if have else None, "knowledge_release": knowledge, "status": status}


def note_emulator(run_dir, version_text):
    info = emulator_info(version_text)
    if info["status"] == "older":
        print(f"WARNING: AWS Emulator {info['version']} is older than {info['knowledge_release']}, which references/emulator/ describes. "
              "Upgrade it: behaviors the references call working may fail on this version.", file=sys.stderr)
    update_report(run_dir, lambda rep: rep.update(emulator=info) if info["version"] or "emulator" not in rep else None)


def native_version():
    try:
        return subprocess.run(["aws-emulator", "-v"], capture_output=True, text=True, timeout=10).stdout
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None


# ---------------------------------------------------------------- the report

def report_path(run_dir):
    return Path(run_dir) / "rehearsal" / "rehearsal-report.json"


def update_report(run_dir, mutate, keep_page=False):
    p = report_path(run_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    (p.parent / ".gitignore").write_text("*\n")
    report = json.loads(p.read_text()) if p.is_file() else {}
    state = load_state(run_dir)
    observed = [f"{e['service']} {e['id']}: the application reaches the emulator's engine at {e['host']}:{e['port']}, a local port found by observation. "
                f"The emulator's API reports {e['reported']} for it, which it does not serve to a local client"
                for e in (report.get("terraform") or {}).get("local_endpoints") or [] if str(e.get("basis", "")).startswith("observed")]
    report.update(schema=REPORT_SCHEMA,
                  inspect=f'python3 "{Path(__file__).resolve()}" run --run-dir "{Path(run_dir).resolve()}" --label look -- aws s3 ls')
    if state.get("port"):
        report.update(emulator_endpoint=f"https://127.0.0.1:{state['port']}", region=state.get("region"))
    mutate(report)
    report["not_verified"] = not_verified(load_plan(run_dir), ran=bool(report.get("preview"))) + observed  # after mutate: it may add or drop the preview
    p.write_text(json.dumps(report, indent=2) + "\n")
    if not keep_page:  # a page rendered before this change would show what is no longer true
        p.with_suffix(".html").unlink(missing_ok=True)
    return p


def publishable(report):
    """Only what the page shows. Anything else in the report stays out of a file the user may share."""
    tf, pv = report.get("terraform") or {}, report.get("preview") or {}
    out = {k: report[k] for k in ("emulator", "emulator_endpoint", "region", "not_verified", "stand_ins", "notes", "inspect", "preview_blocked") if k in report}
    if tf:
        out["terraform"] = {**{k: tf[k] for k in ("status", "planned", "counts", "error", "outputs_error") if k in tf},
                            "resources": [{k: r[k] for k in ("address", "status", "error") if k in r} for r in tf.get("resources") or []]}
    if pv:
        out["preview"] = {**{k: pv[k] for k in ("ok", "stopped", "url", "url_status", "function", "ports_not_listening", "ports_not_checked", "error") if k in pv},
                          "services": [{k: s.get(k) for k in ("service", "state", "health")} for s in pv.get("services") or []]}
    out["commands"] = [{k: c.get(k) for k in ("label", "program", "exit_code", "not_implemented")} for c in report.get("commands") or []]
    return out


def publishable_plan(plan):
    """The plan fields the page draws, and nothing else an author may have left in the file."""
    if not plan:
        return None

    def pick(d, keys):
        return {k: d[k] for k in keys if isinstance(d, dict) and k in d}

    return {
        **pick(plan, ("level", "gaps", "deploy")),  # not preview_url: the page links only to an address a step checked
        "app": pick(plan.get("app"), ("name", "summary")),
        "components": [{**pick(c, ("id", "kind", "name", "blocks_preview", "uncurated")),
                        "aws": pick(c.get("aws"), ("service", "detail", "terraform", "emulator_service")),
                        "source": pick(c.get("source"), ("detail",)), "local": pick(c.get("local"), ("mode", "detail", "reason"))}
                       for c in plan.get("components") or []],
        "connections": [pick(e, ("from", "to")) for e in plan.get("connections") or []],
        "flows": [{"title": f.get("title"), "steps": [st if isinstance(st, str) else pick(st, ("text", "from", "to")) for st in f.get("steps") or []]}
                  for f in plan.get("flows") or []],
    }


def render_html(report, plan=None):
    # The page builds itself from this JSON using text nodes only. Escaping <, > and & keeps the data
    # inside its script element whatever the report and the plan contain.
    data = json.dumps({"report": publishable(report), "plan": publishable_plan(plan)})
    for ch in "<>&":
        data = data.replace(ch, "\\u%04x" % ord(ch))
    return Path(__file__).with_name("report_page.html").read_text().replace("__DATA__", data)


def page_opener(system, env):
    """The command that opens a file in the user's browser on this machine, or None when there is no screen to open it on."""
    if env.get("REHEARSE_NO_OPEN") or env.get("CI"):
        return None
    if system == "Darwin":
        return None if env.get("SSH_CONNECTION") else ["open"]  # over SSH the browser would open on the remote Mac, unseen
    if system == "Windows":
        return ["startfile"]  # not a program: show_page hands the path to os.startfile, so no shell ever parses it
    if env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"):
        return ["xdg-open"]
    return None


def show_page(path, wanted=True):
    """Open the page for the user, or say exactly why it was not opened and how to see it."""
    import platform
    import socket

    path = Path(path).resolve()
    opener = page_opener(platform.system(), os.environ) if wanted else None
    if opener:
        try:
            if opener == ["startfile"]:
                os.startfile(str(path))  # Windows only
                opened = True
            else:
                opened = subprocess.run([*opener, str(path)], capture_output=True, timeout=20).returncode == 0
            if opened:
                print(f"opened: {path.as_uri()}")
                return True
        except (OSError, AttributeError, subprocess.TimeoutExpired):
            pass
    if os.environ.get("SSH_CONNECTION"):
        print(f"not opened: this is a remote session, so the page is a file on {socket.gethostname()}, not on the user's computer. "
              f"Copy it there to view it, for example: scp {socket.gethostname()}:{path} .")
    elif wanted:
        print(f"not opened: no browser could be started from here. The page is at {path.as_uri()}")
    return False


def cmd_secret(a):
    """Where the user can read this run's generated secret, for an application that asks them to type it. The value is never printed."""
    if not (private_dir(a.run_dir) / "compose.env").is_file():
        die(2, "This run has no generated secret yet: nothing has been started.")
    out = private_dir(a.run_dir) / "preview-secret.txt"  # only the value, so the user can read it without picking it out of a file
    out.touch(mode=0o600)
    out.write_text(preview_secret(a.run_dir) + "\n")
    print(f"secret file: {out}")


def cmd_report(a):
    plan = load_plan(a.run_dir)
    if not report_path(a.run_dir).is_file() and not plan:
        die(2, f"Nothing to report in {a.run_dir}. Run `rehearse.py terraform`, `run` or `plan` first.")
    ON_DIE.append(lambda code, msg: report_path(a.run_dir).with_suffix(".html").unlink(missing_ok=True))  # no page is better than an outdated one
    if plan:
        current = json.loads(json.dumps(plan))
        errors, level, gaps = check_plan(current)
        if errors or level != plan.get("level") or gaps != plan.get("gaps"):
            die(2, "The preview plan changed since its level was decided, or has none. Run `rehearse.py plan` again.")
        plan = {**current, "level": level, "gaps": gaps}  # what the page shows is what was just derived, not what the file carried
    notes = {k: redact(v, a.run_dir) for k, v in (n.split("=", 1) for n in a.note if "=" in n)}
    stand_ins = [redact(x, a.run_dir) for x in a.stand_in]

    def mutate(rep):
        rep.setdefault("stand_ins", []).extend(x for x in stand_ins if x not in rep.get("stand_ins", []))
        rep.setdefault("notes", {}).update(notes)
        rep.pop("preview_blocked", None)
        if not rep.get("preview") and any((c.get("local") or {}).get("mode") == "container" for c in (plan or {}).get("components") or []) \
                and not probe_machine()["docker"]:
            rep["preview_blocked"] = "This machine has no working Docker with the Compose plugin, so the services that run as containers could not be started."

    p = update_report(a.run_dir, mutate, keep_page=True)
    out = p.with_suffix(".html")
    out.write_text(render_html(json.loads(p.read_text()), plan))
    print(f"report: {out}")
    print("not verified, as of now:\n" + "\n".join(f"- {line}" for line in json.loads(p.read_text())["not_verified"]))
    show_page(out, wanted=not a.no_open)


# ---------------------------------------------------------------- where a local client reaches an emulated cache
#
# For a replication group or cache cluster the emulator runs a real engine on a local port, but its API reports an
# address inside the emulated VPC that a container of the preview cannot reach, and names the local port nowhere.
# This finds that port by observation. It is not an interface the emulator documents: every result says how it was
# found, anything ambiguous is left unresolved, and an endpoint the API reports is used as soon as it answers.

def emulator_listeners(proc_net_tcp, fd_listing, api_port):
    """Ports the emulator process itself listens on, other than its API port.

    proc_net_tcp: /proc/net/tcp from the emulator's container. fd_listing: `ls -l /proc/1/fd` there.
    A stand-in sharing the network listens too, but its sockets are not among the emulator's.
    """
    owned = set(re.findall(r"socket:\[(\d+)\]", fd_listing))
    ports = set()
    for line in proc_net_tcp.splitlines()[1:]:
        f = line.split()
        if len(f) > 9 and f[3] == "0A" and f[9] in owned:  # 0A is LISTEN; column 10 is the socket's inode
            ports.add(int(f[1].rsplit(":", 1)[1], 16))
    return sorted(ports - {int(api_port)})


def match_caches(caches, listeners, taken=()):
    """Pair each cache with the one listener that can only be its own. Returns (found, unresolved).

    caches: [{"service", "id", "reported", "tls", "nodes"}]. listeners: [{"port", "tls"}], each known to answer PING as a cache does.
    taken: ports a cache already reports for itself. A cache is paired only when it is the single one of its
    kind (encrypted in transit or not) with a single node, and exactly one listener of that kind is left.
    """
    found, unresolved = [], []
    for tls in (False, True):
        mine = [c for c in caches if bool(c["tls"]) == tls]
        ports = [x["port"] for x in listeners if bool(x["tls"]) == tls and x["port"] not in set(taken)]
        if len(mine) == 1 and mine[0]["nodes"] == 1 and len(ports) == 1:
            found.append({"service": mine[0]["service"], "id": mine[0]["id"], "reported": mine[0]["reported"], "host": "127.0.0.1", "port": ports[0],
                          "tls": tls, "basis": "observed: the only cache engine the emulator listens on that fits this cache. The emulator's API does not report this port"})
        else:
            why = (f"{len(mine)} caches {'with' if tls else 'without'} transit encryption ({sum(c['nodes'] for c in mine)} nodes) and {len(ports)} "
                   "local listeners: which belongs to which cannot be told")
            unresolved += [{"service": c["service"], "id": c["id"], "reported": c["reported"], "reason": why} for c in mine]
    return found, unresolved


def cache_endpoints(state, env):
    """Where a container of this preview reaches each ElastiCache replication group or cluster and each MemoryDB cluster. (found, unresolved)."""
    import select

    denv = docker_env(state["docker_host"])
    cafile = str(Path.home() / ".aws" / "emulator" / str(state["port"]) / "ca.pem")

    def aws(service, *args):
        r = subprocess.run(["aws", service, *args, "--output", "json"], env=env, capture_output=True, text=True, timeout=60)
        return json.loads(r.stdout or "null") if r.returncode == 0 else None

    def inside(script):  # run in the emulator's container: the same network the preview's containers share
        r = subprocess.run(["docker", "exec", state["emulator_id"], "bash", "-c", script], capture_output=True, env=denv, timeout=30)
        return r.stdout if r.returncode == 0 else b""

    def tls_ping(host, port):
        """PING over TLS, the certificate checked against this emulator's CA. The emulator's image has no TLS client, so the
        handshake runs here and its bytes travel through a pipe into the container."""
        pipe = subprocess.Popen(["docker", "exec", "-i", state["emulator_id"], "bash", "-c", f"exec 3<>/dev/tcp/{host}/{port} || exit 1; cat <&3 & cat >&3"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=denv)
        try:
            incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
            tls = ssl.create_default_context(cafile=cafile).wrap_bio(incoming, outgoing, server_hostname="127.0.0.1")
            deadline, sent, reply = time.time() + 4, False, b""
            while time.time() < deadline and len(reply) < 5:
                try:
                    if not sent:
                        tls.do_handshake()
                        tls.write(b"PING\r\n")
                        sent = True
                    reply += tls.read(64)
                except ssl.SSLWantReadError:
                    pass
                data = outgoing.read()
                if data:
                    pipe.stdin.write(data)
                    pipe.stdin.flush()
                if select.select([pipe.stdout], [], [], 0.5)[0]:
                    chunk = os.read(pipe.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    incoming.write(chunk)
            return reply.startswith(b"+PONG")
        except (ssl.SSLError, OSError):
            return False
        finally:
            pipe.kill()

    def answers(host, port):  # "plain", "tls" or None: whether a cache client would get its PONG there, and how
        reply = inside(f"exec 3<>/dev/tcp/{host}/{port} || exit 1; printf 'PING\\r\\n' >&3; timeout 3 head -c 5 <&3")
        if reply.startswith(b"+PONG"):
            return "plain"
        return "tls" if reply[:1] == b"\x15" and tls_ping(host, port) else None  # other services answer TLS too: only a PONG counts

    caches = []
    for g in (aws("elasticache", "describe-replication-groups") or {}).get("ReplicationGroups") or []:
        ep = ((g.get("NodeGroups") or [{}])[0].get("PrimaryEndpoint")) or g.get("ConfigurationEndpoint") or {}
        caches.append({"service": "elasticache", "id": g["ReplicationGroupId"], "reported": f"{ep.get('Address')}:{ep.get('Port')}",
                       "tls": bool(g.get("TransitEncryptionEnabled")), "nodes": len(g.get("MemberClusters") or [])})
    for k in (aws("elasticache", "describe-cache-clusters", "--show-cache-node-info") or {}).get("CacheClusters") or []:
        if not k.get("ReplicationGroupId"):
            ep = ((k.get("CacheNodes") or [{}])[0].get("Endpoint")) or {}
            caches.append({"service": "elasticache", "id": k["CacheClusterId"], "reported": f"{ep.get('Address')}:{ep.get('Port')}",
                           "tls": bool(k.get("TransitEncryptionEnabled")), "nodes": k.get("NumCacheNodes") or 1})
    for m in (aws("memorydb", "describe-clusters", "--show-shard-details") or {}).get("Clusters") or []:
        ep = m.get("ClusterEndpoint") or {}
        caches.append({"service": "memorydb", "id": m["Name"], "reported": f"{ep.get('Address')}:{ep.get('Port')}",
                       "tls": m.get("TLSEnabled") is not False,  # on by default, and left out of the answer when it is
                       "nodes": sum(s.get("NumberOfNodes") or 1 for s in m.get("Shards") or [{}])})
    if not caches:
        return [], []
    ports = emulator_listeners(inside("cat /proc/net/tcp").decode(errors="replace"), inside("ls -l /proc/1/fd").decode(errors="replace"), state["port"])
    found, pending = [], []
    for cache in caches:  # an endpoint the API reports wins whenever it answers: nothing has to be guessed then
        host, _, port = cache["reported"].rpartition(":")
        # The port must be one the emulator itself listens on: every 127.x.x.x address is this machine, so a stand-in
        # on the same port in the shared network would answer for the emulator otherwise.
        if re.fullmatch(r"[0-9.]+", host) and port.isdigit() and int(port) in ports and answers(host, port) == ("tls" if cache["tls"] else "plain"):
            found.append({"service": cache["service"], "id": cache["id"], "reported": cache["reported"], "host": host, "port": int(port), "tls": cache["tls"],
                          "basis": "reported by the emulator's API"})
        else:
            pending.append(cache)
    if not pending:
        return found, []
    kinds = {p: answers("127.0.0.1", p) for p in ports}
    serverless = (aws("elasticache", "describe-serverless-caches") or {}).get("ServerlessCaches") or []
    taken = {e.get("Port") for s in serverless for e in (s.get("Endpoint") or {}, s.get("ReaderEndpoint") or {})} | {f["port"] for f in found}
    more, unresolved = match_caches(pending, [{"port": p, "tls": k == "tls"} for p, k in kinds.items() if k], taken)
    return found + more, unresolved


def redshift_endpoints(state, env):
    """Where a container of this preview reaches each Redshift cluster's SQL listener. (found, unresolved).

    The cluster reports an address nothing listens on; its engine speaks the PostgreSQL protocol on a port the emulator picks.
    """
    def aws(service, *args):
        r = subprocess.run(["aws", service, *args, "--output", "json"], env=env, capture_output=True, text=True, timeout=60)
        return json.loads(r.stdout or "null") if r.returncode == 0 else None

    def inside(script):
        r = subprocess.run(["docker", "exec", state["emulator_id"], "bash", "-c", script], capture_output=True, env=docker_env(state["docker_host"]), timeout=30)
        return r.stdout if r.returncode == 0 else b""

    def speaks_postgres(host, port):  # a PostgreSQL server answers the protocol's SSL request with one byte, S or N
        return inside(f"exec 3<>/dev/tcp/{host}/{port} || exit 1; printf '\\x00\\x00\\x00\\x08\\x04\\xd2\\x16\\x2f' >&3; timeout 3 head -c 1 <&3") in (b"S", b"N")

    clusters = (aws("redshift", "describe-clusters") or {}).get("Clusters") or []
    if not clusters:
        return [], []
    ports = emulator_listeners(inside("cat /proc/net/tcp").decode(errors="replace"), inside("ls -l /proc/1/fd").decode(errors="replace"), state["port"])
    rds = aws("rds", "describe-db-instances") or {}
    taken = {(i.get("Endpoint") or {}).get("Port") for i in rds.get("DBInstances") or []}  # an RDS PostgreSQL instance answers the same way, at a port it reports
    found, pending = [], []
    for k in clusters:
        ep = k.get("Endpoint") or {}
        entry = {"service": "redshift", "id": k["ClusterIdentifier"], "reported": f"{ep.get('Address')}:{ep.get('Port')}"}
        if ep.get("Port") in ports and speaks_postgres("127.0.0.1", ep["Port"]):
            found.append({**entry, "host": "127.0.0.1", "port": ep["Port"], "tls": False, "basis": "reported by the emulator's API"})
        else:
            pending.append(entry)
    free = [p for p in ports if p not in taken and p not in {f["port"] for f in found} and speaks_postgres("127.0.0.1", p)] if pending else []
    if len(pending) == 1 and len(free) == 1:
        found.append({**pending[0], "host": "127.0.0.1", "port": free[0], "tls": False,
                      "basis": "observed: the only PostgreSQL-protocol listener of the emulator that no RDS instance reports. The emulator's API does not report this port"})
        pending = []
    why = f"{len(pending)} Redshift clusters and {len(free)} unclaimed PostgreSQL-protocol listeners: which belongs to which cannot be told"
    return found, [{**p, "reason": why} for p in pending]


# ---------------------------------------------------------------- Terraform

def classify(error_text):
    if "NotImplemented" in error_text or "StatusCode: 501" in error_text:
        return "NOT_IMPLEMENTED"  # emulator coverage gap
    if any(s in error_text for s in ("request send failed", "StatusCode: 0", "no such host", "connection refused", "x509:")):
        return "TOOLING"  # the request never reached an API
    return "NEEDS_CONFIRMATION"  # the emulator rejected it; AWS may or may not


def summarize_apply(planned, apply_lines, finished=True):
    """planned: resource addresses; apply_lines: `terraform apply -json` output lines.

    finished: apply ran to its end. Only then does a resource with no event mean "blocked by a dependency";
    after a timeout or a crash it means nothing more than "unfinished".
    """
    applied, errors = set(), {}
    for line in apply_lines:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "apply_complete":
            if finished or ev["hook"].get("action") != "delete":  # in a run that stopped, a finished deletion may be half of a replacement
                applied.add(ev["hook"]["resource"]["addr"])
        elif ev.get("type") == "diagnostic" and ev["diagnostic"].get("severity") == "error":
            d = ev["diagnostic"]
            errors.setdefault(d.get("address") or "(no resource)", f"{d.get('summary', '')} {d.get('detail', '')}".strip())
    resources = []
    for addr in sorted(set(planned) | set(errors)):
        if addr in errors:
            resources.append({"address": addr, "status": classify(errors[addr]), "error": errors[addr]})
        elif addr in applied:
            resources.append({"address": addr, "status": "APPLIED"})
        else:
            resources.append({"address": addr, "status": "BLOCKED" if finished else "UNFINISHED"})
    counts = {}
    for r in resources:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {"planned": len(planned), "counts": counts, "resources": resources}


def hcl_code(path):
    """A .tf file without its comments. Strings are kept whole, so a `#` or `//` inside one (a URL) hides nothing after it."""
    return re.sub(r'"(?:\\.|[^"\\\n])*"|/\*.*?\*/|(?:#|//)[^\n]*', lambda m: m.group(0) if m.group(0).startswith('"') else " ",
                  path.read_text(errors="replace"), flags=re.S)


def provider_binaries(path, workdir):
    """Under .terraform/providers are the provider programs, not configuration. Nothing else is skipped."""
    return path.relative_to(workdir).parts[:2] == (".terraform", "providers")


def provider_overrides(workdir):
    """Arguments in a provider "aws" block that would take Terraform off the emulator's credentials or endpoint.

    Reads every .tf and .tf.json under the working copy, modules `terraform init` installed included (their
    provider binaries under .terraform/providers are not configuration and are skipped).
    """
    found = []
    for path in sorted(Path(workdir).rglob("*.tf.json")):
        if provider_binaries(path, workdir):
            continue
        try:
            blocks = json.loads(path.read_text(errors="replace")).get("provider", {})
        except (ValueError, AttributeError):
            continue
        aws = blocks.get("aws", []) if isinstance(blocks, dict) else [b.get("aws") for b in blocks if isinstance(b, dict)]
        for block in aws if isinstance(aws, list) else [aws]:
            found += [f"{path.relative_to(workdir)}: provider \"aws\" sets {key}" for key in PROVIDER_OVERRIDES if isinstance(block, dict) and key in block]
    for path in sorted(Path(workdir).rglob("*.tf")):
        if provider_binaries(path, workdir) or path.relative_to(workdir).parts == ("rehearsal_override.tf",):
            continue
        text = hcl_code(path)
        for m in re.finditer(r'provider\s+"?aws"?\s*\{', text):  # Terraform accepts a block label without quotes
            depth, i = 1, m.end()
            while i < len(text) and depth:
                depth += {"{": 1, "}": -1}.get(text[i], 0)
                i += 1
            body = text[m.end():i]
            found += [f"{path.relative_to(workdir)}: provider \"aws\" sets {key}" for key in PROVIDER_OVERRIDES if re.search(rf"^\s*{key}\b\s*[={{]", body, re.M)]
    return found


def runs_programs(workdir):
    """Terraform constructs that start other programs. Nothing in this script confines those, so they are not rehearsed."""
    found = []
    for path in sorted(Path(workdir).rglob("*.tf")):
        if provider_binaries(path, workdir):
            continue
        for m in re.finditer(r'\b(provisioner)\s+"?((?:local|remote)-exec)"?(?![\w-])|\b(data)\s+"?(external)"?(?![\w-])', hcl_code(path)):
            found.append(f'{path.relative_to(workdir)}: {m.group(1) or m.group(3)} "{m.group(2) or m.group(4)}"')

    def blocks(value):  # Terraform JSON lets a block be one object or a list of them
        return [x for x in (value if isinstance(value, list) else [value]) if isinstance(x, dict)]

    def walk(doc):
        for data in blocks(doc.get("data") if isinstance(doc, dict) else None):
            if "external" in data:
                yield 'data "external"'
        for removed in blocks(doc.get("removed") if isinstance(doc, dict) else None):  # a destroy-time provisioner
            for prov in blocks(removed.get("provisioner")):
                yield from (f'provisioner "{k}"' for k in ("local-exec", "remote-exec") if k in prov)
        for resources in blocks(doc.get("resource") if isinstance(doc, dict) else None):
            for by_name in resources.values():
                for body in (b for named in blocks(by_name) for bodies in named.values() for b in blocks(bodies)):
                    for prov in blocks(body.get("provisioner")):
                        yield from (f'provisioner "{k}"' for k in ("local-exec", "remote-exec") if k in prov)

    for path in sorted(Path(workdir).rglob("*.tf.json")):
        if provider_binaries(path, workdir):
            continue
        try:
            found += [f"{path.relative_to(workdir)}: {hit}" for hit in walk(json.loads(path.read_text(errors="replace")))]
        except ValueError:
            found.append(f"{path.relative_to(workdir)}: is not readable JSON, so it cannot be checked")
    return found


def cmd_prepare(a):
    src = Path(a.run_dir) / "terraform"
    if not src.is_dir():
        die(2, f"No terraform/ directory in {a.run_dir}. Run the migration skill's Generate phase first.")
    work = Path(tempfile.mkdtemp(prefix="rehearsal-")) / "tf"
    # The user's own variable files may hold real passwords and account values: a rehearsal never reads them.
    shutil.copytree(src, work, ignore=shutil.ignore_patterns(".terraform", "*.tfstate*", *LIVE_TFVARS))
    # State stays local whatever backend the generated code declares.
    (work / "rehearsal_override.tf").write_text('terraform {\n  backend "local" {}\n}\n')
    (work / ".rehearsal-workdir").write_text(run_id(a.run_dir) + "\n")
    example = work / "terraform.tfvars.example"
    if example.is_file():
        shutil.copy(example, work / "terraform.tfvars")
    skipped = sorted(p.name for pattern in LIVE_TFVARS for p in src.glob(pattern))
    if skipped:
        print(f"note: not copied, because they may hold real values: {', '.join(skipped)}. Supply rehearsal values in the working copy.", file=sys.stderr)
    print(work)


def cmd_terraform(a):
    work = Path(a.workdir)
    marker = work / ".rehearsal-workdir"

    # Whatever stops this command before Terraform ran, the report must not go on showing an earlier rehearsal as the current one.
    ON_DIE.append(lambda code, msg: update_report(a.run_dir, lambda rep: rep.update(terraform={"status": "REFUSED", "error": redact(msg[:2000], a.run_dir)})))

    def refuse(msg):
        die(REFUSED, msg)

    if not marker.is_file() or marker.read_text().strip() != run_id(a.run_dir) or not (work / "rehearsal_override.tf").is_file():
        refuse(f"REFUSED: {work} was not created by `rehearse.py prepare` for this run. Terraform runs only in a prepared working copy.")
    overrides = provider_overrides(work) + runs_programs(work)
    if overrides:
        refuse("REFUSED: the Terraform names its own credentials or endpoints, or starts other programs, so it would not be confined to the emulator:\n"
            + "\n".join(f"- {x}" for x in overrides) + "\nRemove these in the working copy (never in the run's terraform/), list that as a stand-in, and run again.")
    state = settle(a)  # only now, and only once the emulator answered: a refused command leaves no trace in this run's state
    home = work.parent / "home"  # nothing of the user's: no ~/.aws, no ~/.terraformrc, no credential helpers
    home.mkdir(exist_ok=True)
    env = emulator_env(state["port"], state["region"], keep=("PATH", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL", "TERM", "SYSTEMROOT",
                                                             "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy"))
    env.update(HOME=str(home), USERPROFILE=str(home), TF_IN_AUTOMATION="1", TF_CLI_CONFIG_FILE=os.devnull)
    if a.secret_var:  # an auto.tfvars file outranks every other variable file, so the generated secret is the value Terraform uses
        secret_file = work / "zzz-rehearsal.auto.tfvars.json"
        secret_file.touch(mode=0o600)
        secret_file.write_text(json.dumps({name: preview_secret(a.run_dir) for name in a.secret_var}))
    if state["mode"] != "compose":  # a Compose preview recorded the version of the emulator in its container; the host's binary is another one
        note_emulator(a.run_dir, native_version())
    # Until this command writes its own result, the report must not show an earlier one as current.
    update_report(a.run_dir, lambda rep: rep.update(terraform={"status": "INTERRUPTED", "error": "The Terraform rehearsal started and did not finish."}))

    def tf(step, *args, timeout=600):
        """(result, None) or (None, failure record). A timeout or a missing binary is a failure of that step, not a crash."""
        try:
            r = subprocess.run(["terraform", step, *args], cwd=work, env=env, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired as e:
            partial = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else e.stdout or ""
            return None, {"status": "TIMED_OUT", "error": f"terraform {step} did not finish in {timeout} seconds.", "partial": partial}
        except OSError as e:
            return None, {"status": f"{step.upper()}_FAILED", "error": f"terraform could not be started: {e}"}
        if r.returncode != 0 and step != "apply":
            return None, {"status": f"{step.upper()}_FAILED", "error": (r.stderr or r.stdout)[-4000:]}
        return r, None

    def rehearse():
        _, bad = tf("init", "-input=false", "-no-color")
        if bad:
            return bad
        late = provider_overrides(work) + runs_programs(work)  # modules exist only after init
        if late:
            return {"status": "INIT_FAILED", "error": "A module names its own credentials or endpoints, or starts other programs, so apply was not run:\n" + "\n".join(late)}
        _, bad = tf("plan", "-input=false", "-no-color", "-out", "plan.bin")
        if bad:
            return bad
        shown, bad = tf("show", "-json", "plan.bin")
        if bad:
            return {**bad, "status": "PLAN_FAILED"}
        try:
            planned = [c["address"] for c in json.loads(shown.stdout).get("resource_changes", []) if c["change"]["actions"] not in (["no-op"], ["read"])]
        except (ValueError, KeyError, TypeError):
            return {"status": "PLAN_FAILED", "error": "terraform show did not return a readable plan."}
        applied, bad = tf("apply", "-input=false", "-json", "plan.bin", timeout=a.timeout)
        if bad:  # a timeout: what apply had reported stands, and nothing is known about the rest
            return {"status": bad["status"], "error": bad["error"], **summarize_apply(planned, bad.pop("partial", "").splitlines(), finished=False)}
        code = applied.returncode
        summary = summarize_apply(planned, applied.stdout.splitlines(), finished=code >= 0)
        errored = [r["address"] for r in summary["resources"] if r["status"] not in ("APPLIED", "BLOCKED", "UNFINISHED")]
        named = any(addr in planned for addr in errored)
        unnamed = any(addr not in planned for addr in errored)  # an error on a provider, a module or nothing at all is not a resource finding
        if code == 0:
            result = {"status": "COMPLETED", **summary}
        elif code > 0 and named and not unnamed:
            result = {"status": "COMPLETED_WITH_ERRORS", **summary}
        else:  # killed, or failed for a reason that belongs to no resource: the run itself broke, so "blocked" would be a guess
            result = {"status": "APPLY_FAILED", **summarize_apply(planned, applied.stdout.splitlines(), finished=False),
                      "error": (applied.stderr or applied.stdout)[-4000:]}
        outputs, bad = tf("output", "-json")
        if bad:  # apply is done and its result stands; what is missing is said, not hidden
            result["outputs_error"] = f"The outputs could not be read ({bad['error'][:200]}). Values the containers need must be looked up another way."
        if outputs:  # endpoints and ports the emulator picked; sensitive outputs stay out of the report
            try:
                secret = preview_secret(a.run_dir)  # an output that repeats this run's password is not for the report either
                result["outputs"] = {k: v["value"] for k, v in json.loads(outputs.stdout).items()
                                     if v["sensitive"] is False and secret not in json.dumps(v["value"])}
            except (ValueError, TypeError, KeyError, AttributeError):
                result["outputs_error"] = "The outputs could not be read (not the JSON Terraform normally prints). Values the containers need must be looked up another way."
        if state.get("mode") == "compose":  # where the preview's containers reach engines whose endpoint the emulator does not serve
            found, unresolved = [], []
            for kinds, finder in (((".aws_elasticache_", ".aws_memorydb_"), cache_endpoints), ((".aws_redshift_",), redshift_endpoints)):
                if any(kind in f".{addr}" for addr in planned for kind in kinds):
                    try:  # a failure here never changes the rehearsal's result
                        f, u = finder(state, env)
                        found, unresolved = found + f, unresolved + u
                    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
                        unresolved.append({"service": kinds[0].strip("._").replace("aws_", ""), "reason": f"the lookup failed: {type(e).__name__}"})
            result.update({k: v for k, v in (("local_endpoints", found), ("local_endpoints_unresolved", unresolved)) if v})
        return result

    result = rehearse()
    # One place, after the result is final, takes secrets out of everything that will be stored.
    result.pop("partial", None)
    for key in ("error", "outputs_error"):
        if key in result:
            result[key] = redact(result[key], a.run_dir)
    for r in result.get("resources") or []:
        if "error" in r:
            r["error"] = redact(r["error"], a.run_dir)
    p = update_report(a.run_dir, lambda rep: rep.update(terraform=result))
    print(json.dumps({k: v for k, v in result.items() if k != "resources"}, indent=2))
    print(f"report: {p}")
    sys.exit({"COMPLETED": 0, "COMPLETED_WITH_ERRORS": FINDINGS}.get(result["status"], 1))


def cmd_run(a):
    if not a.command:
        die(2, "Nothing to run. Usage: rehearse.py run --run-dir <dir> --label <name> -- <command...>")
    state = settle(a)
    env = emulator_env(state["port"], state["region"])
    proc = subprocess.Popen(a.command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    not_implemented = []
    for line in proc.stdout:
        sys.stdout.write(line)
        if "NotImplemented" in line:  # the operation's name only: the rest of the line is the program's own output
            m = re.search(r"calling the (\w+) operation", line)
            name = m.group(1) if m else "an operation the output does not name"
            if name not in not_implemented and len(not_implemented) < 20:
                not_implemented.append(name)
    code = proc.wait()
    # The program's name only: its arguments can carry tokens and connection strings.
    entry = {"label": a.label, "program": Path(a.command[0]).name, "exit_code": code, "not_implemented": not_implemented}
    update_report(a.run_dir, lambda rep: rep.setdefault("commands", []).append(entry))
    sys.exit(code)


# ---------------------------------------------------------------- the local preview

def compose_problems(config, run_dir=None):
    """config: `docker compose config --format json`. The preview layout, checked before every start:

    one service named emulator owns the network and is the only one that publishes ports, on loopback only;
    every other service joins its network; no image is built from a folder that holds the migration run.
    """
    problems = []
    services = config.get("services") or {}
    if "emulator" not in services:
        problems.append("there is no service named emulator")
    for name, svc in services.items():
        mode = svc.get("network_mode")
        if mode == "host":
            problems.append(f"{name}: network_mode host puts its listeners on every interface of this machine")
        elif name != "emulator" and mode != "service:emulator":
            problems.append(f"{name}: needs network_mode \"service:emulator\"; on any other network it cannot reach the emulator at 127.0.0.1")
        for port in svc.get("ports") or []:
            if name != "emulator":
                problems.append(f"{name}: only the emulator service may publish ports (found {port.get('published')})")
            elif port.get("host_ip") != "127.0.0.1":
                problems.append(f"{name}: port {port.get('published')} is not published on 127.0.0.1")
        if re.match(r"\d{12}\.dkr[.-]ecr[.-]", svc.get("image") or ""):  # shortcut: a Dockerfile's FROM is not read; SKILL.md tells the agent to look
            problems.append(f"{name}: its image is in a private Amazon ECR registry; pulling it would sign in to a real AWS account with the user's Docker credentials. "
                            "Build the image locally, or use a public one")
        for vol in svc.get("volumes") or []:
            source = vol.get("source") if isinstance(vol, dict) else None
            if isinstance(vol, dict) and vol.get("type") == "bind" and source and not Path(source).exists():
                problems.append(f"{name}: mounts {source}, which does not exist; Docker would create it as an empty folder owned by root. "
                                "Install what belongs there first, or correct the path")
        build = svc.get("build")
        context = build.get("context") if isinstance(build, dict) else build
        if context and run_dir:
            context, run = Path(context).resolve(), Path(run_dir).resolve()
            ignore = context / ".dockerignore"
            ignored = ignore.is_file() and any(line.strip().strip("/") in (".migration", "**/.migration") for line in ignore.read_text().splitlines())
            if (run == context or context in run.parents) and not ignored:
                problems.append(f"{name}: builds from {context}, which contains the migration run; a `COPY . .` would put its files in the image. "
                                "Build from the service's own folder, use a published image, or ask the user to add `.migration` to that folder's .dockerignore")
    return problems


def docker_endpoint():
    """The engine Docker would use, by Docker's own precedence: DOCKER_CONTEXT, then DOCKER_HOST, then the current context."""
    context = os.environ.get("DOCKER_CONTEXT")
    if not context and os.environ.get("DOCKER_HOST"):
        return os.environ["DOCKER_HOST"]
    try:
        r = subprocess.run(["docker", "context", "inspect", *([context] if context else []), "--format", "{{.Endpoints.docker.Host}}"],
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def docker_is_local():
    """The preview must start on this machine: a remote engine would start it somewhere else."""
    host = docker_endpoint()
    return host.startswith(("unix://", "npipe://")), host


DOCKER_KEEP = ("PATH", "HOME", "USERPROFILE", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL", "SYSTEMROOT", "XDG_RUNTIME_DIR", "DOCKER_CONFIG")


def docker_env(host):
    """What Docker and Compose inherit: the engine that was checked, and no shell variable a compose file could pick up by accident."""
    return {**{k: v for k, v in os.environ.items() if k in DOCKER_KEEP}, "DOCKER_HOST": host}


def unsupplied(compose_text, supplied):
    """Names compose.yaml needs a value for and has none: `${NAME}` and `$NAME` without a default, not in `supplied`.

    Read from the file itself. Compose only warns about an unset name, and the wording of that warning changes between versions.
    """
    text = re.sub(r"(?m)(^|\s)#.*$", "", compose_text).replace("$$", "")  # shortcut: a quoted ` #` is cut too, so a name after it is missed; Compose still warns
    # A default needs nothing supplied, unless it is in use (its own name has no value) and refers to another name.
    text = re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*):?[-+]((?:[^{}]|\{[^{}]*\})*)\}",
                  lambda m: "" if m.group(1) in supplied or "$" not in m.group(2) else m.group(2), text)
    names = {m.group(1) for m in re.finditer(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?=\}|:\?|\?)", text)}
    names |= {m.group(1) for m in re.finditer(r"\$([A-Za-z_][A-Za-z0-9_]*)", text)}
    return sorted(names - set(supplied))


def start_layers(config):
    """The services other than the emulator, in the order their depends_on asks for. The emulator is never in a start command."""
    deps = {n: set(svc.get("depends_on") or {}) - {"emulator"} for n, svc in config["services"].items() if n != "emulator"}
    layers, done = [], set()
    while deps:
        ready = sorted(n for n, d in deps.items() if d <= done) or sorted(deps)  # a cycle: start what is left together
        layers.append(ready)
        done |= set(ready)
        for n in ready:
            del deps[n]
    return layers


def probe(url, cafile):
    """GET a loopback address, directly. A redirect that leaves this machine is a failure, not a success somewhere else."""
    if not LOOPBACK_URL.fullmatch(url or ""):
        return "refused: not an address on localhost or 127.0.0.1"

    class Local(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not LOOPBACK_URL.fullmatch(newurl):
                raise urllib.error.URLError("redirected off this machine")  # the destination can carry sign-in state: not kept
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), Local,  # no proxy: the answer must come from this machine
                                         urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=cafile)))
    try:
        return opener.open(url, timeout=5).status
    except Exception as ex:  # still starting, or failing: the caller keeps the last reason
        if isinstance(ex, urllib.error.HTTPError):
            return f"HTTP {ex.code}"  # never the exception's text: a redirect it refused can name a destination with sign-in state
        reason = getattr(ex, "reason", ex)
        if str(reason) == "redirected off this machine":
            return f"unreachable: {reason}"
        return f"unreachable: {type(reason if isinstance(reason, BaseException) else ex).__name__}"


def apply_set(a, compose_env):
    """Values compose.yaml references as ${NAME}: paths on this machine, or values that exist only after the Terraform rehearsal."""
    if not a.set:
        return
    preview_secret(a.run_dir)
    pairs = dict(line.split("=", 1) for line in compose_env.read_text().splitlines() if "=" in line)
    for item in a.set:
        name, sep, value = item.partition("=")
        if not sep or not re.fullmatch(r"[A-Z][A-Z0-9_]*", name) or name == "PREVIEW_SECRET" or name.startswith(("AWS_", "REHEARSAL_", "DOCKER_")) \
                or name in DOCKER_KEEP or not re.fullmatch(r"[\x21-\x7e]*", value):  # a name Docker inherits would silently win over --set
            die(2, f"--set takes NAME=value: an upper-case name that is not reserved, and a value of printable characters without spaces, got one for {name!r}")  # never the value: it may be a password
        pairs[name] = value
    compose_env.write_text("".join(f"{k}={v}\n" for k, v in pairs.items()))


def cmd_preview(a):
    rdir, priv, project = Path(a.run_dir).resolve() / "rehearsal", private_dir(a.run_dir), run_id(a.run_dir)
    compose_file, files, compose_env, app_env = rdir / "compose.yaml", priv / "files", priv / "compose.env", priv / "preview.env"
    state = load_state(a.run_dir)

    if a.step != "down":  # whatever stops this attempt, an earlier success is no longer the current result
        ON_DIE.append(lambda code, msg: update_report(a.run_dir, lambda rep: rep.update(
            preview={"ok": False, "services": [], "error": redact(msg[:600], a.run_dir)})))
    if a.url and not LOOPBACK_URL.fullmatch(a.url):
        die(2, "--url takes an address on localhost or 127.0.0.1 without a query string or fragment: "
               "the page links to exactly what was checked, and a query can carry a token.")
    if a.step == "probe" and not (a.url or a.function):
        die(2, "--step probe needs --url or --function")
    if a.step == "probe":  # no containers: the application is functions, and perhaps an API, inside a natively started emulator
        state = settle(a)
        env = emulator_env(state["port"], state["region"])
        # Recorded before the check, so a check that breaks never leaves an earlier success in the report.
        update_report(a.run_dir, lambda rep: rep.update(preview={"ok": False, "services": [], "error": "The check of the application started and did not finish."}))
        if a.function:
            try:
                json.loads(a.payload)
            except ValueError:
                die(2, "--payload must be a JSON document")
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "answer.json"
                try:
                    r = subprocess.run(["aws", "lambda", "invoke", "--function-name", a.function, "--cli-binary-format", "raw-in-base64-out", "--payload", a.payload,
                                        str(out), "--query", "[StatusCode, FunctionError]", "--output", "json"], env=env, capture_output=True, text=True, timeout=180)
                    code, stdout, stderr = r.returncode, r.stdout, r.stderr
                except subprocess.TimeoutExpired:
                    code, stdout, stderr = 1, "", "the invocation did not return in 180 seconds"
                whole = out.read_text(errors="replace") if out.is_file() else ""
            answer = whole[:2000]
            try:
                status, function_error = json.loads(stdout)
            except (ValueError, TypeError):
                status, function_error = None, (stderr or stdout)[-400:]
            try:  # the invocation succeeding is not the application succeeding: a proxy response can carry its own failure
                body = json.loads(whole)
                app_error = isinstance(body, dict) and ("errorMessage" in body or (isinstance(body.get("statusCode"), int) and body["statusCode"] >= 400))
            except ValueError:
                app_error = False
            if app_error and not function_error:
                function_error = "The function ran and answered with an error (see the answer)."
            result = {"ok": code == 0 and status == 200 and not function_error, "function": a.function, "services": []}
            if not result["ok"]:
                result["error"] = redact(str(function_error or "The invocation failed.")[:300], a.run_dir)
            shown = {**result, "status": status, "function_error": redact(function_error, a.run_dir) if function_error else None, "answer": redact(answer, a.run_dir)}
        else:
            status = probe(a.url, str(Path.home() / ".aws" / "emulator" / str(state["port"]) / "ca.pem"))
            result = shown = {"ok": status == 200, "url": a.url, "url_status": status, "services": []}
        update_report(a.run_dir, lambda rep: rep.update(preview=result))
        print(json.dumps(shown, indent=2))
        sys.exit(0 if result["ok"] else 1)

    stopped = lambda rep: rep["preview"].update(ok=False, stopped=True, services=[]) if rep.get("preview") else None  # noqa: E731
    if a.step == "down" and state.get("mode") != "compose":  # before anything that needs Docker: this run never used it
        update_report(a.run_dir, stopped)
        shutil.rmtree(priv, ignore_errors=True)
        print("This run did not start a preview with Docker Compose, so there is nothing of its own to stop. "
              "An emulator you started yourself is stopped the way you started it (references/start-emulator.md).")
        return

    host = docker_endpoint()
    if not host.startswith(("unix://", "npipe://")):  # every step, teardown included, works on the engine that was checked
        if not host:
            die(2, "Docker is not installed or its engine is not running, so the application cannot be started as containers. "
                   "Start Docker and run this step again, or go on without it: the Terraform rehearsal and the page do not need it (`rehearse.py doctor`).")
        die(REFUSED, f"REFUSED: Docker points at {host}, not at this machine. A preview runs locally; switch to a local Docker context.")
    if state.get("docker_host") not in (None, host):
        die(REFUSED, f"REFUSED: this run's preview was started on {state['docker_host']}, and Docker now points at {host}. Switch back before going on.")
    denv = docker_env(host)

    def docker(*args):
        return subprocess.run(["docker", *args], capture_output=True, text=True, env=denv)

    def compose(*args, check=True):
        env = {**denv, "REHEARSAL_FILES": str(files), "REHEARSAL_ENV_FILE": str(app_env)}
        r = subprocess.run(["docker", "compose", "-f", str(compose_file), "-p", project, "--env-file", str(compose_env), *args],
                           capture_output=True, text=True, env=env)
        if check and r.returncode != 0:
            die(1, f"docker compose {' '.join(args[:3])} failed:\n{redact((r.stderr or r.stdout)[-2000:], a.run_dir)}")
        return r

    def validated(strict):  # strict is kept for the callers' intent; missing values are found by unsupplied() before this
        """The configuration that is about to start, checked on every start."""
        config = json.loads(compose("config", "--format", "json").stdout)
        problems = compose_problems(config, a.run_dir)
        if problems:
            die(REFUSED, "REFUSED: compose.yaml would expose the preview beyond this machine or breaks the preview layout:\n" + "\n".join(f"- {x}" for x in problems))
        return config

    def emulator_shape(config):  # what would make Compose replace the emulator container
        return hashlib.sha1(json.dumps(config["services"]["emulator"], sort_keys=True).encode()).hexdigest()

    def snapshot():
        out = compose("ps", "-a", "--format", "json").stdout.strip()
        rows = json.loads(out) if out.startswith("[") else [json.loads(line) for line in out.splitlines() if line]
        return [{"service": r.get("Service"), "state": r.get("State"), "health": r.get("Health") or None,
                 **({"exit_code": r.get("ExitCode")} if r.get("State") == "exited" else {})} for r in rows]

    if a.step == "down":
        # By project name, so it works even if compose.yaml was edited or removed since the preview started.
        r = docker("compose", "-p", project, "down", "-v", "--remove-orphans", "--rmi", "local")  # the images it built go too
        listed = docker("ps", "-aq", "--filter", f"label=com.docker.compose.project={project}")
        left = listed.stdout.split()
        if r.returncode != 0 or listed.returncode != 0 or left:  # not being able to look is not the same as seeing nothing
            die(1, f"The preview could not be shown to have stopped; {len(left)} of its containers were listed. Nothing else was removed, so run this step again.\n"
                   f"{(r.stderr or listed.stderr or r.stdout)[-800:]}")
        host_dir = Path.home() / ".aws" / "emulator" / str(state.get("port") or state.get("pending_port"))
        owner = host_dir / "rehearsal-owner"
        if owner.is_file() and owner.read_text().strip() == project:  # only the keys and certificate this run copied there
            shutil.rmtree(host_dir, ignore_errors=True)
        update_report(a.run_dir, stopped)
        shutil.rmtree(priv, ignore_errors=True)
        print("preview stopped")
        return

    if not compose_file.is_file():
        die(2, f"No {compose_file}. Write it first (see references/preview.md).")

    if a.step == "emulator":
        compose_state = state if state.get("mode") == "compose" and state.get("port") else {}  # a native run's port, or an unverified one, is not this preview's
        pending = state.get("pending_port") if state.get("mode") == "compose" and not compose_state else None
        port, region = a.port or compose_state.get("port") or pending or 9298, a.region or compose_state.get("region") or "us-east-1"
        if pending and port != pending:  # its container and files may still be there, and teardown follows one port
            die(2, f"An earlier start of this run's preview on port {pending} did not finish. Run `preview --step down` first, or use that port again.")
        if compose_state and (port != compose_state["port"] or region != compose_state["region"]):
            die(2, f"This run's preview already uses port {compose_state['port']} and Region {compose_state['region']}. Stop it first with `preview --step down`.")
        host_dir = Path.home() / ".aws" / "emulator" / str(port)
        owner = host_dir / "rehearsal-owner"
        if host_dir.exists() and not (owner.is_file() and owner.read_text().strip() == project):
            die(REFUSED, f"REFUSED: {host_dir} belongs to another emulator. Stop that one, or pass a different --port and use the same port in compose.yaml.")
        files.mkdir(exist_ok=True)
        files.chmod(0o755)
        app_env.touch(mode=0o600)
        preview_secret(a.run_dir)  # stand-in databases take their password from here, never from compose.yaml
        apply_set(a, compose_env)
        config = validated(strict=False)  # values that only exist after the Terraform rehearsal may still be missing
        update_report(a.run_dir, lambda rep: rep.pop("preview", None))  # a new attempt: nothing from an earlier one counts
        # What teardown needs is recorded before the start, because a start that fails can still leave a container behind.
        # The port and Region are not this run's yet, and the emulator's files are only ever removed by their owner mark.
        save_state(a.run_dir, mode="compose", pending_port=port, docker_host=host, port=None, region=None)
        compose("up", "-d", "--no-deps", "emulator")
        host_dir.mkdir(parents=True, exist_ok=True)
        owner.write_text(project + "\n")
        state = save_state(a.run_dir, emulator_id=compose("ps", "-q", "emulator").stdout.strip(), emulator_shape=emulator_shape(config))
        src = f"emulator:{EMULATOR_HOME}/.aws/emulator/{port}"
        for _ in range(30):
            if all(compose("cp", f"{src}/{f}", str(host_dir / f), check=False).returncode == 0 for f in ("config", "emulator_credentials", "ca.pem")):
                break
            time.sleep(1)
        else:
            die(1, f"The emulator did not write its files to {src}. Check `docker compose logs emulator`, and that compose.yaml uses port {port}.")
        gate(emulator_env(port, region))
        state = save_state(a.run_dir, port=port, region=region)  # only now: the emulator answered on this port
        shutil.copy(host_dir / "ca.pem", files / "ca.pem")
        (files / "ca.pem").chmod(0o644)  # a public certificate; container users must be able to read it
        creds = configparser.ConfigParser()
        creds.read(host_dir / "emulator_credentials")
        section = creds[creds.sections()[0]]
        app_env.write_text(  # keys only this emulator run accepts
            f"AWS_ACCESS_KEY_ID={section['aws_access_key_id']}\nAWS_SECRET_ACCESS_KEY={section['aws_secret_access_key']}\n"
            f"AWS_REGION={region}\nAWS_DEFAULT_REGION={region}\nAWS_ENDPOINT_URL=https://127.0.0.1:{port}\n"
            "AWS_CA_BUNDLE=/emulator/ca.pem\nNODE_EXTRA_CA_CERTS=/emulator/ca.pem\n")
        if a.java:
            (files / "truststore.p12").unlink(missing_ok=True)
            user = ["--user", f"{os.getuid()}:{os.getgid()}"] if hasattr(os, "getuid") else []
            r = docker("run", "--rm", *user, "-v", f"{files}:/e", JDK_IMAGE, "keytool", "-importcert", "-noprompt", "-alias", "aws-emulator",
                       "-file", "/e/ca.pem", "-keystore", "/e/truststore.p12", "-storetype", "PKCS12",
                       "-storepass", "changeit")  # the conventional trust store password; it guards a public certificate
            if r.returncode != 0:
                die(1, f"Could not build the Java trust store:\n{(r.stderr or r.stdout)[-1000:]}")
            (files / "truststore.p12").chmod(0o644)
        v = compose("exec", "-T", "emulator", "sh", "-c", "aws-emulator -v 2>/dev/null || /opt/aws-emulator/bin/aws-emulator -v", check=False).stdout
        note_emulator(a.run_dir, v)
        print(f"emulator ready on https://127.0.0.1:{port} (account {EMULATOR_ACCOUNT}, Region {region})")
        return

    # step "apps"
    if state.get("mode") != "compose" or not state.get("port"):
        die(2, "Run `rehearse.py preview --step emulator` first, and let it finish.")
    # Recorded before any check below can refuse, so a failed retry never leaves an earlier success in the report.
    update_report(a.run_dir, lambda rep: rep.update(preview={"ok": False, "services": [], "error": "Starting the application was attempted and did not finish."}))
    if not a.ports or not re.fullmatch(r"none|\d+(,\d+)*", a.ports):
        die(2, f"--step apps needs --ports: the comma-separated port of every service that listens in the shared network, "
               f"or `none` when no service listens (workers only), got {a.ports!r}")
    if any(getattr(a, name) not in (None, state[name]) for name in ("port", "region")):
        die(2, f"This run's preview uses port {state['port']} and Region {state['region']}. Drop --port and --region.")
    gate(emulator_env(state["port"], state["region"]))
    apply_set(a, compose_env)
    have = {k for k, sep, v in (line.partition("=") for line in compose_env.read_text().splitlines()) if sep and v}  # an empty value is not a value
    have |= {"REHEARSAL_FILES", "REHEARSAL_ENV_FILE", *DOCKER_KEEP}
    missing = unsupplied(compose_file.read_text(), have)
    if missing:
        die(2, f"compose.yaml references values that were not supplied: {', '.join(missing)}. Pass each with --set NAME=value.")
    config = validated(strict=True)
    layers = start_layers(config)
    if not layers:
        die(2, "compose.yaml has no application services to start.")
    if compose("ps", "-q", "emulator").stdout.strip() != state.get("emulator_id") or emulator_shape(config) != state.get("emulator_shape"):
        die(1, "The emulator service changed since this preview started: its container is gone, or compose.yaml now describes it differently, "
               "which would make Compose replace it. Everything Terraform created lives in that container's memory. Undo the change to the "
               "emulator service, or run `preview --step down` and start again from `--step emulator`.")
    services, expected, stalled = [], {"emulator"}, None
    once = {n for n, svc in config["services"].items() if str((svc.get("labels") or {}).get("rehearsal.init", "")).lower() == "true"}
    deadline = time.time() + a.wait

    def unhealthy(rows):
        missing = [{"service": n, "state": "missing", "health": None} for n in sorted(expected - {r["service"] for r in rows})]
        # A container left by an earlier attempt is not judged before its layer starts: `up` is what restarts it.
        def fine(r):  # a service marked as a one-off step is done when it exited cleanly; everything else must be up
            if r["service"] in once:
                return r["state"] == "exited" and r.get("exit_code") == 0
            return r["state"] == "running" and r["health"] in (None, "healthy")
        return missing + [r for r in rows if r["service"] in expected and not fine(r)]

    # Layer by layer, and never the emulator: Compose is not given the chance to replace the container Terraform filled.
    for layer in layers:
        compose("up", "-d", "--no-deps", *layer)
        expected |= set(layer)
        while time.time() < deadline:
            services = snapshot()
            if not unhealthy(services):
                break
            if any(s["service"] in once and s["state"] == "exited" and s.get("exit_code") != 0 for s in services):
                break  # a one-off step failed: waiting longer changes nothing
            time.sleep(1)
        if unhealthy(services):
            stalled = layer  # kept to the end: coming up late does not start the layers after it
            break
    expected |= {n for layer in layers for n in layer}  # a layer that was never started is missing, not fine
    result = {"services": services}
    # "running" is not "listening": wait for each service port inside the shared network.
    def listening(port_number):
        return compose("exec", "-T", "emulator", "bash", "-c", f"exec 3<>/dev/tcp/127.0.0.1/{port_number}", check=False).returncode == 0

    closed = [] if a.ports == "none" else [int(x) for x in a.ports.split(",")]
    if closed and not listening(state["port"]):  # the emulator image has no shell that can do this check: say so, do not call ports closed
        result["ports_not_checked"], closed = True, []
    while closed and not unhealthy(services) and time.time() < deadline:
        closed = [x for x in closed if not listening(x)]
        if closed:
            time.sleep(2)
    result["ports_not_listening"] = closed
    if a.url:
        cafile = str(Path.home() / ".aws" / "emulator" / str(state["port"]) / "ca.pem")
        for _ in range(30):
            result["url_status"] = probe(a.url, cafile)
            if result["url_status"] == 200 or str(result["url_status"]).startswith("refused"):
                break
            time.sleep(2)
        result["url"] = a.url
    result["services"] = services = snapshot()  # the last word: a service that died while the others were starting is not "ok"
    bad = unhealthy(services)
    for s in bad:  # shown to you now, never stored: logs can hold connection strings
        print(f"--- last log lines of {s['service']} ({s['state']}, {s['health']})\n"
              + redact(compose("logs", "--no-color", "--tail", "15", s["service"], check=False).stdout[-1500:], a.run_dir), file=sys.stderr)
    emulator_kept = compose("ps", "-q", "emulator").stdout.strip() == state.get("emulator_id")
    checked = result.get("url_status") == 200 if a.url else not result.get("ports_not_checked")
    result["ok"] = not bad and not closed and emulator_kept and checked and not stalled
    if stalled:
        result["error"] = f"{', '.join(stalled)} did not come up in time, so the services after them were not started. Run the step again."
    if not emulator_kept:
        result["error"] = "The emulator container was replaced while starting the services; what Terraform created is gone."
    if not checked and not a.url:
        result["error"] = "Ports could not be checked in this emulator image; pass --url so there is evidence the application answers."
    update_report(a.run_dir, lambda rep: rep.update(preview=result))
    print(json.dumps(result, indent=2))
    sys.exit(0 if result["ok"] else 1)


def main(argv=None):
    ON_DIE.clear()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, region=True):
        p.add_argument("--run-dir", required=True)
        p.add_argument("--port", type=int, help="the emulator port; fixed by this run's first command (9298 for a Compose preview, else 9297)")
        if region:
            p.add_argument("--region", help="the one Region the Terraform and the application use; fixed by this run's first command (default us-east-1)")

    p = sub.add_parser("doctor", help="say what this machine can deliver, and what installing each missing tool would add")
    p.set_defaults(fn=cmd_doctor)
    p = sub.add_parser("plan", help="validate rehearsal/preview-plan.json and decide the preview level")
    p.add_argument("--run-dir", required=True)
    p.set_defaults(fn=cmd_plan)
    p = sub.add_parser("preview", help="start, check or stop the local preview")
    common(p)
    p.add_argument("--step", required=True, choices=("emulator", "apps", "probe", "down"))
    p.add_argument("--java", action="store_true", help="with --step emulator: also build a Java trust store for the emulator certificate")
    p.add_argument("--url", help="with --step apps or probe: the preview address on localhost to check")
    p.add_argument("--function", help="with --step probe: a Lambda function to invoke instead of an address")
    p.add_argument("--payload", default="{}", help="with --function: the JSON event to invoke it with")
    p.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", help="with --step emulator or apps: a value compose.yaml references as ${NAME} (repeatable)")
    p.add_argument("--ports", help="with --step apps, required: comma-separated ports the services listen on inside the shared network")
    p.add_argument("--wait", type=int, default=120, help="with --step apps: seconds to wait for services")
    p.set_defaults(fn=cmd_preview)
    p = sub.add_parser("prepare", help="copy terraform/ to a temporary working directory and print its path")
    p.add_argument("--run-dir", required=True)
    p.set_defaults(fn=cmd_prepare)
    p = sub.add_parser("terraform", help="init, plan and apply the working copy on the emulator; write the report")
    common(p)
    p.add_argument("--workdir", required=True)
    p.add_argument("--timeout", type=int, default=1800, help="seconds allowed for apply")
    p.add_argument("--secret-var", action="append", default=[], metavar="NAME", help="a Terraform password variable to fill with this run's PREVIEW_SECRET (repeatable)")
    p.set_defaults(fn=cmd_terraform)
    p = sub.add_parser("run", help="run one command against the emulator and record its result")
    common(p)
    p.add_argument("--label", default="app")
    p.add_argument("command", nargs=argparse.REMAINDER)
    p.set_defaults(fn=cmd_run)
    p = sub.add_parser("report", help="add stand-ins and notes to the report and render rehearsal-report.html")
    p.add_argument("--run-dir", required=True)
    p.add_argument("--stand-in", action="append", default=[], help="one stand-in input you supplied (repeatable)")
    p.add_argument("--note", action="append", default=[], metavar="ADDRESS=TEXT", help="your reading of one non-applied resource (repeatable)")
    p.add_argument("--no-open", action="store_true", help="write the page without opening it in the browser")
    p.set_defaults(fn=cmd_report)
    p = sub.add_parser("secret", help="print the path of a file holding this run's generated secret, for an application that asks the user to type it")
    p.add_argument("--run-dir", required=True)
    p.set_defaults(fn=cmd_secret)
    a = ap.parse_args(argv)
    if getattr(a, "command", None) and a.command[0] == "--":
        a.command = a.command[1:]
    a.fn(a)


if __name__ == "__main__":
    main()
