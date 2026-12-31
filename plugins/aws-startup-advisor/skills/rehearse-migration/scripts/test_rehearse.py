import http.server
import json
import os
import stat
import subprocess
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import rehearse  # noqa: E402

SCRIPT = Path(__file__).parent / "rehearse.py"


def cli(*args, env, **kw):
    env = {"REHEARSE_NO_OPEN": "1", **env}  # no test opens a browser on the machine it runs on
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], env=env, capture_output=True, text=True, **kw)


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A HOME with one emulator's files on port 9297, and a fake `aws` whose answer the test chooses."""
    d = tmp_path / ".aws" / "emulator" / "9297"
    d.mkdir(parents=True)
    for f in ("config", "emulator_credentials", "ca.pem"):
        (d / f).write_text("x")
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def _tool(home, name, body):
    b = home / "bin"
    b.mkdir(exist_ok=True)
    f = b / name
    f.write_text("#!/bin/sh\n" + body)
    f.chmod(f.stat().st_mode | stat.S_IEXEC)
    return {**os.environ, "HOME": str(home), "PATH": f"{b}:{os.environ['PATH']}"}


def _fake_aws(home, account="000000000000"):
    """`aws sts ...` answers with the account; `aws lambda invoke ... <file>` writes an answer and reports status 200."""
    return _tool(home, "aws", f'''if [ "$1" = lambda ]; then
  for x in "$@"; do case "$x" in *answer.json) echo '{{"statusCode": 200}}' > "$x" ;; esac; done
  echo '[200, null]'
else
  echo {account}
fi
''')


# ---------------------------------------------------------------- environment, identity, state

def test_env_drops_real_credentials_and_can_keep_only_named_variables(home):
    base = {"AWS_PROFILE": "prod", "AWS_ACCESS_KEY_ID": "AKIA", "AWS_ENDPOINT_URL_S3": "https://s3", "PATH": "/bin", "GITHUB_TOKEN": "t"}
    env = rehearse.emulator_env(9297, "us-west-2", base=base)
    assert "AWS_PROFILE" not in env and "AWS_ACCESS_KEY_ID" not in env and "AWS_ENDPOINT_URL_S3" not in env
    assert env["AWS_ENDPOINT_URL"] == "https://127.0.0.1:9297" and env["AWS_REGION"] == "us-west-2" and env["GITHUB_TOKEN"] == "t"
    assert "GITHUB_TOKEN" not in rehearse.emulator_env(9297, base=base, keep=("PATH",))


def test_run_refuses_a_real_account(home):
    marker = home / "ran"
    r = cli("run", "--run-dir", home / "run", "--", "touch", marker, env=_fake_aws(home, "123456789012"))
    assert r.returncode == rehearse.REFUSED and "REFUSED" in r.stderr and not marker.exists()


def test_refuses_without_emulator_files(tmp_path):
    r = cli("run", "--run-dir", tmp_path / "run", "--", "true", env={**os.environ, "HOME": str(tmp_path)})
    assert r.returncode == rehearse.REFUSED


def test_run_records_the_program_not_its_arguments(home):
    run = home / "run"
    r = cli("run", "--run-dir", run, "--label", "app", "--", "sh", "-c", "echo 'An error occurred (NotImplemented) when calling the CreateKeyPair operation: token=SENTINEL-1'; exit 4",
            env=_fake_aws(home))
    assert r.returncode == 4
    text = (run / "rehearsal" / "rehearsal-report.json").read_text()
    entry = json.loads(text)["commands"][0]
    assert entry["program"] == "sh" and entry["exit_code"] == 4 and entry["not_implemented"] == ["CreateKeyPair"] and "command" not in entry  # the operation's name, not the line
    assert "SENTINEL-1" not in text and json.loads(text)["not_verified"]


def test_port_and_region_are_fixed_by_the_first_command(home):
    run, env = home / "run", _fake_aws(home)
    assert cli("run", "--run-dir", run, "--region", "eu-west-1", "--", "true", env=env).returncode == 0
    r = cli("run", "--run-dir", run, "--port", "9999", "--", "true", env=env)
    assert r.returncode == 2 and "already uses port 9297" in r.stderr
    cli("report", "--run-dir", run, env=env)
    rep = json.loads((run / "rehearsal" / "rehearsal-report.json").read_text())
    assert rep["emulator_endpoint"] == "https://127.0.0.1:9297" and rep["region"] == "eu-west-1"  # report has no port of its own to get wrong


def test_two_runs_keep_separate_state(home):
    a, b = home / "a", home / "b"
    assert rehearse.run_id(a) != rehearse.run_id(b) and rehearse.private_dir(a) != rehearse.private_dir(b)
    assert str(rehearse.private_dir(a)).startswith(str(home / ".cache"))  # never inside the repository


def test_down_of_a_native_run_leaves_the_emulator_files_alone(home):
    run, env = home / "run", _fake_aws(home)
    cli("run", "--run-dir", run, "--", "true", env=env)
    r = cli("preview", "--run-dir", run, "--step", "down", env=env)
    assert r.returncode == 0 and (home / ".aws" / "emulator" / "9297" / "ca.pem").is_file()


def test_redact(home):
    run = home / "run"
    (rehearse.private_dir(run) / "compose.env").write_text("PREVIEW_SECRET=abc123secret\n")
    out = rehearse.redact("pw abc123secret url postgres://u:hunter2@h/db password=topsecret\nAuthorization: Bearer xyz.123", run)
    assert "abc123secret" not in out and "hunter2" not in out and "topsecret" not in out and "xyz.123" not in out
    assert rehearse.redact("the token expired and the password policy applies", run) == "the token expired and the password policy applies"


def test_emulator_version_is_compared_with_the_knowledge():
    knowledge = rehearse.emulator_info("Version: 0.0.1")["knowledge_release"]
    assert rehearse.emulator_info("Version: 0.0.1\nCommit: x")["status"] == "older"
    assert rehearse.emulator_info(f"Version: {knowledge.lstrip('v')}")["status"] == "same"
    assert rehearse.emulator_info("Version: 99.0.0")["status"] == "newer"
    assert rehearse.emulator_info(None) == {"version": None, "knowledge_release": knowledge, "status": "unknown"}


# ---------------------------------------------------------------- Terraform

def test_classify():
    assert rehearse.classify("api error NotImplemented: nope") == "NOT_IMPLEMENTED"
    assert rehearse.classify("request send failed, dial tcp: lookup x: no such host") == "TOOLING"
    assert rehearse.classify("StatusCode: 400, CertificateNotFound: not found") == "NEEDS_CONFIRMATION"


def test_summarize_apply_only_calls_a_resource_blocked_when_apply_finished():
    lines = [
        json.dumps({"type": "apply_complete", "hook": {"resource": {"addr": "aws_vpc.main"}}}),
        json.dumps({"type": "diagnostic", "diagnostic": {"severity": "error", "summary": "creating listener",
                                                         "detail": "StatusCode: 400, CertificateNotFound", "address": "aws_lb_listener.https"}}),
        "not json",
    ]
    planned = ["aws_vpc.main", "aws_lb_listener.https", "aws_ecs_service.web"]
    assert rehearse.summarize_apply(planned, lines)["counts"] == {"APPLIED": 1, "NEEDS_CONFIRMATION": 1, "BLOCKED": 1}
    assert rehearse.summarize_apply(planned, lines, finished=False)["counts"] == {"APPLIED": 1, "NEEDS_CONFIRMATION": 1, "UNFINISHED": 1}


def _prepared(home, env, tf_files):
    run = home / "run"
    (run / "terraform").mkdir(parents=True)
    for name, text in tf_files.items():
        (run / "terraform" / name).write_text(text)
    r = cli("prepare", "--run-dir", run, env=env)
    assert r.returncode == 0, r.stderr
    return run, Path(r.stdout.strip()), r


def test_prepare_leaves_the_users_variable_files_behind(home):
    run, work, r = _prepared(home, _fake_aws(home), {"main.tf": "", "terraform.tfvars": 'db_password = "real"', "prod.auto.tfvars": "x = 1",
                                                     "terraform.tfvars.example": 'db_password = "example"', ".terraform.lock.hcl": "lock"})
    assert (work / "terraform.tfvars").read_text() == 'db_password = "example"' and not (work / "prod.auto.tfvars").exists()
    assert (work / ".terraform.lock.hcl").is_file() and (work / ".rehearsal-workdir").read_text().strip() == rehearse.run_id(run)
    assert "terraform.tfvars" in r.stderr and "prod.auto.tfvars" in r.stderr


def test_terraform_runs_only_in_a_prepared_working_copy(home):
    env = _fake_aws(home)
    run, work, _ = _prepared(home, env, {"main.tf": ""})
    r = cli("terraform", "--run-dir", run, "--workdir", run / "terraform", env=env)  # the original directory
    assert r.returncode == rehearse.REFUSED and "prepare" in r.stderr
    assert rehearse.load_state(run) == {}  # a refused command leaves nothing behind
    other = home / "other"
    other.mkdir()
    r = cli("terraform", "--run-dir", other, "--workdir", work, env=env)  # a working copy of another run
    assert r.returncode == rehearse.REFUSED


def test_terraform_refuses_a_provider_that_names_credentials_or_endpoints(home, tmp_path):
    (tmp_path / "main.tf").write_text('''
provider "aws" {
  region = "us-east-1"
  # profile = "commented-out"
  assume_role { role_arn = "arn:aws:iam::1:role/x" }
}
provider "aws" {
  alias   = "prod"
  profile = "prod"
  endpoints {
    s3 = "https://s3.amazonaws.com"
  }
}
resource "aws_s3_bucket" "b" { bucket = "profile-pictures" }
''')
    found = rehearse.provider_overrides(tmp_path)
    assert found == ['main.tf: provider "aws" sets profile', 'main.tf: provider "aws" sets endpoints']
    env = _fake_aws(home)
    run, work, _ = _prepared(home, env, {"main.tf": 'provider "aws" {\n  access_key = "AKIA"\n}\n'})
    r = cli("terraform", "--run-dir", run, "--workdir", work, env=env)
    assert r.returncode == rehearse.REFUSED and "access_key" in r.stderr


FAKE_TERRAFORM = '''case "$1" in
  show) echo '{"resource_changes":[{"address":"aws_vpc.main","change":{"actions":["create"]}},{"address":"aws_db_instance.db","change":{"actions":["create"]}}]}' ;;
  apply) cat "$(dirname "$0")/apply.out"; echo "HOME=$HOME" > "$(dirname "$0")/seen.env"; env | grep -c '^GITHUB_TOKEN=' >> "$(dirname "$0")/seen.env"; ls zzz-rehearsal.auto.tfvars.json >> "$(dirname "$0")/seen.env" 2>&1; exit "$(cat "$(dirname "$0")/apply.rc")" ;;
  output) echo '{"db_port":{"value":40000,"sensitive":false},"db_password":{"value":"SENTINEL-2","sensitive":true}}' ;;
esac
'''


def _terraform_run(home, apply_lines, rc, extra=()):
    env = _tool(home, "terraform", FAKE_TERRAFORM)
    env = {**_fake_aws(home), "PATH": env["PATH"], "GITHUB_TOKEN": "t"}
    (home / "bin" / "apply.out").write_text("\n".join(apply_lines) + "\n")
    (home / "bin" / "apply.rc").write_text(str(rc))
    run, work, _ = _prepared(home, env, {"main.tf": ""})
    r = cli("terraform", "--run-dir", run, "--workdir", work, *extra, env=env)
    return r, json.loads((run / "rehearsal" / "rehearsal-report.json").read_text())["terraform"], run


def test_terraform_apply_that_breaks_without_naming_a_resource_is_a_failure(home):
    r, tf, _ = _terraform_run(home, [], 1)
    assert r.returncode == 1 and tf["status"] == "APPLY_FAILED" and tf["counts"] == {"UNFINISHED": 2}


def test_terraform_resource_errors_exit_with_the_findings_code(home):
    lines = [json.dumps({"type": "apply_complete", "hook": {"resource": {"addr": "aws_vpc.main"}}}),
             json.dumps({"type": "diagnostic", "diagnostic": {"severity": "error", "summary": "x", "detail": "StatusCode: 400", "address": "aws_db_instance.db"}})]
    r, tf, _ = _terraform_run(home, lines, 1)
    assert r.returncode == rehearse.FINDINGS and tf["status"] == "COMPLETED_WITH_ERRORS" and tf["counts"] == {"APPLIED": 1, "NEEDS_CONFIRMATION": 1}


def test_terraform_success_is_isolated_and_keeps_only_safe_outputs(home):
    run = home / "run"
    (rehearse.private_dir(run) / "compose.env").write_text("PREVIEW_SECRET=s3cr3t-value\n")
    lines = [json.dumps({"type": "apply_complete", "hook": {"resource": {"addr": a}}}) for a in ("aws_vpc.main", "aws_db_instance.db")]
    r, tf, run = _terraform_run(home, lines, 0, extra=("--secret-var", "db_password"))
    assert r.returncode == 0 and tf["status"] == "COMPLETED" and tf["outputs"] == {"db_port": 40000}
    seen = (home / "bin" / "seen.env").read_text().splitlines()
    assert seen[0] != f"HOME={home}" and seen[1] == "0" and seen[2] == "zzz-rehearsal.auto.tfvars.json"  # an empty HOME, no inherited tokens, the secret file
    cli("report", "--run-dir", run, env=_fake_aws(home))
    page = (run / "rehearsal" / "rehearsal-report.html").read_text()
    assert "SENTINEL-2" not in page and "s3cr3t-value" not in page and "db_port" not in page  # outputs are for the agent, not for the page


# ---------------------------------------------------------------- the report page

def test_report_escapes_untrusted_text_and_publishes_only_known_fields(home):
    run, env = home / "run", _fake_aws(home)
    cli("run", "--run-dir", run, "--", "true", env=env)
    p = run / "rehearsal" / "rehearsal-report.json"
    rep = json.loads(p.read_text())
    rep["terraform"] = {"status": "COMPLETED", **rehearse.summarize_apply(["aws_vpc.main", "aws_lb_listener.https"], [
        json.dumps({"type": "apply_complete", "hook": {"resource": {"addr": "aws_vpc.main"}}}),
        json.dumps({"type": "diagnostic", "diagnostic": {"severity": "error", "summary": "<script>alert(1)</script>", "address": "aws_lb_listener.https"}})])}
    rep["preview"] = {"ok": True, "url": "http://localhost:8888", "services": [{"service": "web", "state": "running", "health": None, "last_log_lines": "SENTINEL-3"}]}
    rep["something_else"] = "SENTINEL-4"
    p.write_text(json.dumps(rep))
    cli("report", "--run-dir", run, "--stand-in", "Lambda <zip>", "--note", "aws_lb_listener.https=placeholder certificate", env=env)
    page = p.with_suffix(".html").read_text()
    assert "<script>alert" not in page and "\\u003cscript\\u003ealert" in page
    assert "placeholder certificate" in page and "Lambda \\u003czip\\u003e" in page
    assert "SENTINEL-3" not in page and "SENTINEL-4" not in page


def test_a_plan_alone_does_not_claim_a_running_preview(home):
    run = home / "run"
    (run / "rehearsal").mkdir(parents=True)
    plan = _plan(_comp("web", "compute", "container"), _comp("q", "messaging", "emulator"))
    plan.update(level="INFRA_ONLY", app={"name": "Shop <b>"}, preview_url="http://localhost:8888")  # an author-set level is overwritten
    rehearse.plan_path(run).write_text(json.dumps(plan))
    env = _fake_aws(home)
    assert cli("plan", "--run-dir", run, env=env).returncode == 0
    assert json.loads(rehearse.plan_path(run).read_text())["level"] == "RUNNABLE"
    assert cli("report", "--run-dir", run, env=env).returncode == 0
    page = (run / "rehearsal" / "rehearsal-report.html").read_text()
    data = json.loads(page.split('<script id="data" type="application/json">')[1].split("</script>")[0])
    assert "preview" not in data["report"] and "Shop \\u003cb\\u003e" in page and "Shop <b>" not in page  # the page decides "running" from report.preview.ok


# ---------------------------------------------------------------- the preview plan

def _comp(cid, kind, mode, **extra):
    local = {"mode": mode, **({"reason": "why"} if mode == "not_available" else {})}
    default = {"compute": "ecs", "datastore": "rds", "messaging": "sqs", "storage": "s3", "secrets": "secretsmanager", "edge": "elbv2"}.get(kind)
    key = extra.pop("key", default)
    return {"id": cid, "kind": kind, "name": cid, "aws": {"service": "svc", **({"emulator_service": key} if key else {})}, "local": local, **extra}


def _plan(*comps):
    return {"schema": rehearse.PLAN_SCHEMA, "components": list(comps)}


def test_plan_levels():
    web, db, alb = _comp("web", "compute", "container"), _comp("db", "datastore", "stand_in"), _comp("alb", "edge", "not_available")
    assert rehearse.check_plan(_plan(web, db, alb))[1] == "RUNNABLE"  # a missing load balancer does not stop the app
    assert rehearse.check_plan(_plan(web, _comp("search", "datastore", "not_available")))[1] == "PARTIAL"
    assert rehearse.check_plan(_plan(web, _comp("worker", "compute", "not_available")))[1] == "PARTIAL"
    assert rehearse.check_plan(_plan(web, _comp("login", "auth", "not_available", key="cognito-idp", blocks_preview=True)))[1] == "PARTIAL"
    assert rehearse.check_plan(_plan(_comp("fn", "compute", "not_available"), db))[1] == "INFRA_ONLY"
    assert rehearse.check_plan(_plan(_comp("fn", "compute", "emulator", key="lambda")))[1] == "RUNNABLE"  # a function the emulator runs


def test_plan_rejects_invalid():
    bad = _comp("db", "datastore", "container")  # a database is not the user's own container
    no_reason = {"id": "x", "kind": "edge", "name": "x", "aws": {"service": "s"}, "local": {"mode": "not_available"}}
    errors, level, _ = rehearse.check_plan(_plan(bad, no_reason, _comp("db", "compute", "container")))
    assert level is None and len(errors) == 3
    plan = _plan(_comp("web", "compute", "container"))
    plan["preview_url"] = "https://example.com/"
    assert "preview_url" in rehearse.check_plan(plan)[0][0]


def test_plan_rejects_unknown_ids_in_connections_and_flows():
    plan = _plan(_comp("web", "compute", "container"), _comp("db", "datastore", "stand_in"))
    plan["connections"] = [{"from": "web", "to": "db"}, {"from": "web", "to": "nope"}]
    plan["flows"] = [{"title": "f", "steps": ["plain text", {"text": "x", "from": "web", "to": "ghost"}]}]
    errors, level, _ = rehearse.check_plan(plan)
    assert level is None and len(errors) == 2


def test_plan_is_checked_against_emulator_knowledge():
    web = _comp("web", "compute", "container")
    assert rehearse.check_plan(_plan(web, _comp("db", "datastore", "emulator")))[1] == "RUNNABLE"
    errors, level, _ = rehearse.check_plan(_plan(web, _comp("lb", "edge", "emulator", key="elbv2")))
    assert level is None and "elbv2 cannot be emulator" in errors[0]
    assert rehearse.check_plan(_plan(web, _comp("cache", "datastore", "emulator", key="elasticache")))[1] == "RUNNABLE"  # for Lambda clients in its VPC
    errors, level, _ = rehearse.check_plan(_plan(web, {"id": "q", "kind": "messaging", "name": "q", "aws": {"service": "x"}, "local": {"mode": "emulator"}}))
    assert level is None and "aws.emulator_service" in errors[0]
    plan = _plan(web, _comp("x", "other", "emulator", key="athena"))  # not curated, but AWS publishes tests for it: allowed, and flagged
    assert rehearse.check_plan(plan)[1] == "RUNNABLE" and plan["components"][1]["uncurated"]
    assert rehearse.publishable_plan(plan)["components"][1]["uncurated"]  # the page can say the claim rests on the tests alone
    errors, level, _ = rehearse.check_plan(_plan(web, _comp("x", "other", "emulator", key="not-a-service-at-all")))
    assert level is None and "no passing published test" in errors[0]
    errors, level, _ = rehearse.check_plan(_plan(web, _comp("x", "datastore", "stand_in", key="invented-db")))
    assert level is None and "which local engine can stand in" in errors[0]  # a stand-in needs a written entry, not a guess


def test_plan_cannot_claim_runnable_compute_without_evidence():
    relabelled = _comp("fake", "compute", "emulator", key="s3")  # a bucket called compute
    assert "s3 is listed in the emulator knowledge as kind storage" in rehearse.check_plan(_plan(relabelled))[0][0]
    unknown = _comp("fn", "compute", "emulator", key="some-new-compute")
    assert "use not_available" in rehearse.check_plan(_plan(unknown))[0][0]
    no_key = {"id": "web", "kind": "compute", "name": "web", "aws": {"service": "x"}, "local": {"mode": "container"}}
    assert "aws.emulator_service" in rehearse.check_plan(_plan(no_key))[0][0]


def test_every_curated_service_is_well_formed():
    for key, svc in rehearse.emulator_services().items():
        assert svc["kind"] in rehearse.KINDS and svc["modes"] and set(svc["modes"]) <= set(rehearse.MODES), key
        assert svc["name"] and svc["key"] == key, key


def test_not_verified_follows_the_plan():
    plan = _plan(_comp("web", "compute", "container"), _comp("db", "datastore", "emulator"),
                 _comp("cache", "datastore", "stand_in", key="elasticache"), _comp("alb", "edge", "not_available"))
    text = " | ".join(rehearse.not_verified(plan))
    assert "cache: a local stand-in takes its place" in text and "alb (svc): not part of the preview" in text and "task roles" in text
    assert "db" not in text.replace("stand-in", "")  # the emulated database was exercised, so it is not listed
    assert "nothing ran" in " ".join(rehearse.not_verified(None))


# ---------------------------------------------------------------- the local preview

def test_compose_layout_and_exposure_check():
    cfg = {"services": {
        "emulator": {"ports": [{"host_ip": "127.0.0.1", "published": "9298"}, {"published": "8888"}]},
        "web": {"network_mode": "service:emulator"},
        "db": {"ports": [{"host_ip": "127.0.0.1", "published": "5432"}]},
        "bad": {"network_mode": "host"}}}
    problems = rehearse.compose_problems(cfg)
    assert len(problems) == 4 and any("8888 is not published on 127.0.0.1" in x for x in problems)
    assert any('db: needs network_mode "service:emulator"' in x for x in problems)
    assert any("only the emulator service may publish" in x for x in problems) and any("host" in x for x in problems)
    assert rehearse.compose_problems({"services": {"web": {}}})[0] == "there is no service named emulator"


def test_docker_must_be_local(monkeypatch):
    monkeypatch.setenv("DOCKER_HOST", "tcp://build-box:2376")
    assert rehearse.docker_is_local() == (False, "tcp://build-box:2376")
    monkeypatch.setenv("DOCKER_HOST", "unix:///var/run/docker.sock")
    assert rehearse.docker_is_local()[0]


def test_apps_step_validates_its_inputs_before_starting_anything(home):
    run, env = home / "run", {**_fake_aws(home), "DOCKER_HOST": "unix:///var/run/docker.sock"}
    (run / "rehearsal").mkdir(parents=True)
    (run / "rehearsal" / "compose.yaml").write_text("services: {}\n")
    r = cli("preview", "--run-dir", run, "--step", "apps", env=env)
    assert r.returncode == 2 and "--step emulator` first" in r.stderr
    rehearse.save_state(run, port=9297, region="us-east-1", mode="compose")
    (rehearse.private_dir(run) / "compose.env").write_text("PREVIEW_SECRET=abc\n")
    for bad in ("lower=1", "PREVIEW_SECRET=x", "NOVALUE", "PORT=1\nEVIL=2", "PORT=has space"):
        r = cli("preview", "--run-dir", run, "--step", "apps", "--ports", "80", "--set", bad, env=env)
        assert r.returncode == 2 and "--set takes" in r.stderr, bad
    assert (rehearse.private_dir(run) / "compose.env").read_text() == "PREVIEW_SECRET=abc\n"
    assert cli("preview", "--run-dir", run, "--step", "apps", "--ports", "80,x", env=env).returncode == 2
    r = cli("preview", "--run-dir", run, "--step", "apps", env=env)
    assert r.returncode == 2 and "needs --ports" in r.stderr  # without them, an emulator running alone would count as ready


def test_emulator_step_refuses_another_emulators_port_and_a_remote_docker(home):
    run = home / "run"
    (run / "rehearsal").mkdir(parents=True)
    (run / "rehearsal" / "compose.yaml").write_text("services: {}\n")
    r = cli("preview", "--run-dir", run, "--step", "emulator", "--port", "9297", env={**_fake_aws(home), "DOCKER_HOST": "unix:///var/run/docker.sock"})
    assert r.returncode == rehearse.REFUSED and "belongs to another emulator" in r.stderr
    r = cli("preview", "--run-dir", run, "--step", "emulator", env={**_fake_aws(home), "DOCKER_HOST": "tcp://elsewhere:2376"})
    assert r.returncode == rehearse.REFUSED and "not at this machine" in r.stderr


def test_probe_stays_on_this_machine():
    assert str(rehearse.probe("https://example.com/", None)).startswith("refused")

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/away":
                self.send_response(302)
                self.send_header("Location", "http://example.com/login")
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        assert rehearse.probe(base + "/", None) == 200
        assert "redirected off this machine" in str(rehearse.probe(base + "/away", None))
    finally:
        server.shutdown()


# ---------------------------------------------------------------- second review

def test_a_command_against_the_wrong_port_leaves_no_trace(home):
    run, env = home / "run", _fake_aws(home)
    r = cli("run", "--run-dir", run, "--port", "9999", "--", "true", env=env)  # no emulator there
    assert r.returncode == rehearse.REFUSED and rehearse.load_state(run) == {}
    assert cli("run", "--run-dir", run, "--", "true", env=env).returncode == 0  # the retry is not stuck on 9999
    assert rehearse.load_state(run)["port"] == 9297


def test_the_run_secret_exists_without_a_compose_preview(home):
    run = home / "run"
    first = rehearse.preview_secret(run)
    assert len(first) == 32 and rehearse.preview_secret(run) == first
    assert oct((rehearse.private_dir(run) / "compose.env").stat().st_mode & 0o777) == "0o600"


def test_a_function_only_plan_does_not_count_stand_ins_it_cannot_start():
    fn, cache = _comp("fn", "compute", "emulator", key="lambda"), _comp("cache", "datastore", "stand_in", key="elasticache")
    errors, level, gaps = rehearse.check_plan(_plan(fn, cache))
    assert level == "PARTIAL" and gaps[0]["id"] == "cache" and "never started" in gaps[0]["reason"]
    assert rehearse.check_plan(_plan(_comp("web", "compute", "container"), cache))[1] == "RUNNABLE"  # with containers there is a Compose preview to start it


def test_plan_shapes_the_page_cannot_draw_are_rejected(home):
    plan = _plan(_comp("web", "compute", "container"))
    for field, value in (("deploy", "one sentence, not a list"), ("flows", [{"title": "t", "steps": "x"}]), ("app", "Shop"), ("connections", {"a": 1})):
        assert rehearse.check_plan({**plan, field: value})[0], field
    run = home / "run"
    (run / "rehearsal").mkdir(parents=True)
    rehearse.plan_path(run).write_text(json.dumps([1, 2]))
    r = cli("plan", "--run-dir", run, env=_fake_aws(home))
    assert r.returncode == 2 and "PLAN_INVALID" in r.stderr and "Traceback" not in r.stderr


def test_report_refuses_a_plan_edited_after_its_level_was_decided(home):
    run, env = home / "run", _fake_aws(home)
    (run / "rehearsal").mkdir(parents=True)
    rehearse.plan_path(run).write_text(json.dumps(_plan(_comp("web", "compute", "container"))))
    assert cli("plan", "--run-dir", run, env=env).returncode == 0
    plan = json.loads(rehearse.plan_path(run).read_text())
    plan["components"].append(_comp("db", "datastore", "not_available"))  # now PARTIAL, but the file still says RUNNABLE
    rehearse.plan_path(run).write_text(json.dumps(plan))
    r = cli("report", "--run-dir", run, env=env)
    assert r.returncode == 2 and "Run `rehearse.py plan` again" in r.stderr


def test_the_page_gets_only_the_plan_fields_it_draws():
    plan = _plan(_comp("web", "compute", "container"))
    plan.update(notes_to_self="SENTINEL-5", app={"name": "Shop", "owner_email": "SENTINEL-6"})
    plan["components"][0]["internal"] = "SENTINEL-7"
    assert "SENTINEL" not in json.dumps(rehearse.publishable_plan(plan))


def test_terraform_failure_before_apply_replaces_an_earlier_success(home):
    env = _tool(home, "terraform", 'case "$1" in init) echo "registry unreachable password=SENTINEL-8" >&2; exit 1 ;; esac\n')
    env = {**_fake_aws(home), "PATH": env["PATH"]}
    run, work, _ = _prepared(home, env, {"main.tf": ""})
    (run / "rehearsal").mkdir(exist_ok=True)
    (run / "rehearsal" / "rehearsal-report.json").write_text(json.dumps({"terraform": {"status": "COMPLETED", "planned": 9}}))
    r = cli("terraform", "--run-dir", run, "--workdir", work, env=env)
    tf = json.loads((run / "rehearsal" / "rehearsal-report.json").read_text())["terraform"]
    assert r.returncode == 1 and tf["status"] == "INIT_FAILED" and "planned" not in tf and "SENTINEL-8" not in json.dumps(tf)


def test_terraform_missing_binary_is_recorded_not_a_crash(home):
    env = {**_fake_aws(home), "PATH": str(home / "bin")}  # aws only
    run, work, _ = _prepared(home, {**_fake_aws(home)}, {"main.tf": ""})
    r = cli("terraform", "--run-dir", run, "--workdir", work, env=env)
    tf = json.loads((run / "rehearsal" / "rehearsal-report.json").read_text())["terraform"]
    assert r.returncode == 1 and tf["status"] == "INIT_FAILED" and "could not be started" in tf["error"] and "Traceback" not in r.stderr


def test_a_global_apply_error_is_a_failure_and_its_text_is_redacted_everywhere(home):
    lines = [json.dumps({"type": "apply_complete", "hook": {"resource": {"addr": "aws_vpc.main"}}}),
             json.dumps({"type": "diagnostic", "diagnostic": {"severity": "error", "summary": "x", "detail": "StatusCode: 400", "address": "aws_db_instance.db"}}),
             json.dumps({"type": "diagnostic", "diagnostic": {"severity": "error", "summary": "backend broke", "detail": "dsn postgres://u:SENTINEL-9@h/db"}})]
    r, tf, run = _terraform_run(home, lines, 1)
    assert r.returncode == 1 and tf["status"] == "APPLY_FAILED"  # a resource error beside a fatal one does not earn "go on"
    cli("report", "--run-dir", run, env=_fake_aws(home))
    for name in ("rehearsal-report.json", "rehearsal-report.html"):
        assert "SENTINEL-9" not in (run / "rehearsal" / name).read_text(), name


def test_provider_scan_reads_json_configuration_and_installed_modules(tmp_path):
    (tmp_path / "main.tf.json").write_text(json.dumps({"provider": {"aws": [{"region": "us-east-1"}, {"alias": "p", "profile": "prod"}]}}))
    module = tmp_path / ".terraform" / "modules" / "net"
    module.mkdir(parents=True)
    (module / "providers.tf").write_text('provider "aws" {\n  endpoints {\n    s3 = "https://s3.amazonaws.com"\n  }\n}\n')
    (tmp_path / ".terraform" / "providers" / "x").mkdir(parents=True)
    (tmp_path / ".terraform" / "providers" / "x" / "ignored.tf").write_text('provider "aws" {\n  profile = "x"\n}\n')
    assert rehearse.provider_overrides(tmp_path) == ['main.tf.json: provider "aws" sets profile', '.terraform/modules/net/providers.tf: provider "aws" sets endpoints']


def test_prepare_copies_no_variable_file_of_the_users(home):
    _, work, r = _prepared(home, _fake_aws(home), {"main.tf": "", "production.tfvars": "x = 1", "secrets.tfvars.json": "{}", "terraform.tfvars.example": "x = 2"})
    assert sorted(p.name for p in work.glob("*tfvars*")) == ["terraform.tfvars", "terraform.tfvars.example"] and "production.tfvars" in r.stderr


def test_docker_and_compose_do_not_inherit_shell_variables(monkeypatch):
    monkeypatch.setenv("PREVIEW_SECRET", "from-the-shell")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "real")
    monkeypatch.setenv("DOCKER_CONTEXT", "remote-box")
    env = rehearse.docker_env("unix:///var/run/docker.sock")
    assert env["DOCKER_HOST"] == "unix:///var/run/docker.sock" and not {"PREVIEW_SECRET", "AWS_SECRET_ACCESS_KEY", "DOCKER_CONTEXT"} & set(env)


def test_a_build_context_that_holds_the_migration_run_is_refused(tmp_path):
    run = tmp_path / ".migration" / "1"
    run.mkdir(parents=True)
    cfg = {"services": {"emulator": {}, "web": {"network_mode": "service:emulator", "build": {"context": str(tmp_path)}}}}
    assert "contains the migration run" in rehearse.compose_problems(cfg, run)[0]
    (tmp_path / ".dockerignore").write_text("node_modules\n.migration\n")
    assert rehearse.compose_problems(cfg, run) == []
    cfg["services"]["web"]["build"] = {"context": str(tmp_path / "services" / "web")}
    (tmp_path / ".dockerignore").unlink()
    assert rehearse.compose_problems(cfg, run) == []


def test_probe_of_a_function_records_a_checked_result(home):
    run, env = home / "run", _fake_aws(home)
    r = cli("preview", "--run-dir", run, "--step", "probe", "--function", "orders-fn", "--payload", '{"n": 1}', env=env)
    assert r.returncode == 0, r.stderr
    preview = json.loads((run / "rehearsal" / "rehearsal-report.json").read_text())["preview"]
    assert preview == {"ok": True, "function": "orders-fn", "services": []}
    assert cli("preview", "--run-dir", run, "--step", "probe", "--function", "f", "--payload", "not json", env=env).returncode == 2


def test_terraform_that_starts_other_programs_is_refused(home, tmp_path):
    (tmp_path / "main.tf").write_text('resource "null_resource" "x" {\n  provisioner "local-exec" {\n    command = "aws s3 ls"\n  }\n}\n# data "external" "commented" {}\ndata "external" "y" {}\n')
    assert rehearse.runs_programs(tmp_path) == ['main.tf: provisioner "local-exec"', 'main.tf: data "external"']
    env = _fake_aws(home)
    run, work, _ = _prepared(home, env, {"main.tf": 'data "external" "y" {\n  program = ["sh", "x.sh"]\n}\n'})
    r = cli("terraform", "--run-dir", run, "--workdir", work, env=env)
    assert r.returncode == rehearse.REFUSED and "starts other programs" in r.stderr and rehearse.load_state(run) == {}


# ---------------------------------------------------------------- third review

def test_a_refused_or_failed_attempt_replaces_an_earlier_success_in_the_report(home):
    run, env = home / "run", {**_fake_aws(home), "DOCKER_HOST": "unix:///var/run/docker.sock"}
    (run / "rehearsal").mkdir(parents=True)
    (run / "rehearsal" / "compose.yaml").write_text("services: {}\n")
    report = run / "rehearsal" / "rehearsal-report.json"
    report.write_text(json.dumps({"preview": {"ok": True, "url": "http://127.0.0.1:8888/"}, "terraform": {"status": "COMPLETED"}}))
    rehearse.save_state(run, port=9297, region="us-east-1", mode="compose")
    assert cli("preview", "--run-dir", run, "--step", "apps", "--ports", "80,x", env=env).returncode == 2  # refused before anything started
    assert json.loads(report.read_text())["preview"]["ok"] is False
    r = cli("terraform", "--run-dir", run, "--workdir", run, env=env)  # not a prepared copy
    assert r.returncode == rehearse.REFUSED and json.loads(report.read_text())["terraform"]["status"] == "REFUSED"


def test_a_function_that_answers_with_an_error_is_not_a_working_preview(home):
    env = _tool(home, "aws", '''if [ "$1" = lambda ]; then
  for x in "$@"; do case "$x" in *answer.json) echo '{"statusCode": 503, "body": "down"}' > "$x" ;; esac; done
  echo '[200, null]'
else
  echo 000000000000
fi
''')
    run = home / "run"
    (run / "rehearsal").mkdir(parents=True)
    (run / "rehearsal" / "rehearsal-report.json").write_text(json.dumps({"preview": {"ok": True, "function": "f"}}))
    r = cli("preview", "--run-dir", run, "--step", "probe", "--function", "orders-fn", env=env)
    preview = json.loads((run / "rehearsal" / "rehearsal-report.json").read_text())["preview"]
    assert r.returncode == 1 and preview["ok"] is False and "answered with an error" in preview["error"]


def test_values_a_compose_file_needs_are_read_from_the_file():
    text = """
services:
  api:
    image: x
    # ${COMMENTED_OUT}
    environment:
      A: ${DB_PORT}
      B: ${WITH_DEFAULT:-5432}
      C: ${REQUIRED:?must be set}
      D: $BARE
      E: $$ESCAPED
      F: ${PREVIEW_SECRET}
"""
    assert rehearse.unsupplied(text, {"PREVIEW_SECRET"}) == ["BARE", "DB_PORT", "REQUIRED"]
    assert rehearse.unsupplied(text, {"PREVIEW_SECRET", "BARE", "DB_PORT", "REQUIRED"}) == []


def test_services_start_in_dependency_order_and_never_include_the_emulator():
    config = {"services": {"emulator": {}, "db": {}, "cache": {}, "api": {"depends_on": {"db": {"condition": "service_healthy"}, "emulator": {}}},
                           "web": {"depends_on": {"api": {}}}}}
    assert rehearse.start_layers(config) == [["cache", "db"], ["api"], ["web"]]
    assert rehearse.start_layers({"services": {"emulator": {}}}) == []


def test_set_cannot_use_a_name_docker_inherits(home):
    run, env = home / "run", {**_fake_aws(home), "DOCKER_HOST": "unix:///var/run/docker.sock"}
    (run / "rehearsal").mkdir(parents=True)
    (run / "rehearsal" / "compose.yaml").write_text("services: {}\n")
    rehearse.save_state(run, port=9297, region="us-east-1", mode="compose")
    r = cli("preview", "--run-dir", run, "--step", "apps", "--ports", "80", "--set", "LANG=C", env=env)
    assert r.returncode == 2 and "--set takes" in r.stderr


def test_an_address_with_a_query_string_is_not_probed(home):
    r = cli("preview", "--run-dir", home / "run", "--step", "probe", "--url", "http://127.0.0.1:8888/view?token=abc", env=_fake_aws(home))
    assert r.returncode == 2 and "without a query string" in r.stderr


def test_programs_in_json_configuration_are_found(tmp_path):
    (tmp_path / "main.tf.json").write_text(json.dumps({
        "data": {"external": {"y": {"program": ["sh"]}}, "aws_region": {"current": {}}},
        "resource": {"null_resource": {"x": {"provisioner": [{"local-exec": {"command": "aws s3 ls"}}]}}, "aws_s3_bucket": {"external": {}}}}))
    assert rehearse.runs_programs(tmp_path) == ['main.tf.json: data "external"', 'main.tf.json: provisioner "local-exec"']


def test_an_error_on_something_that_is_not_a_planned_resource_is_not_a_finding_to_go_on_from(home):
    lines = [json.dumps({"type": "apply_complete", "hook": {"resource": {"addr": "aws_vpc.main"}}}),
             json.dumps({"type": "diagnostic", "diagnostic": {"severity": "error", "summary": "provider failed", "address": 'provider["registry.terraform.io/hashicorp/aws"]'}})]
    r, tf, _ = _terraform_run(home, lines, 1)
    assert r.returncode == 1 and tf["status"] == "APPLY_FAILED"


def test_plan_types_the_page_reads_are_checked():
    web = _comp("web", "compute", "container")
    web["aws"]["terraform"] = "aws_ecs_service.web"  # a string where the page iterates a list
    assert "aws.terraform is a list" in rehearse.check_plan(_plan(web))[0][0]
    plan = _plan(_comp("web", "compute", "container"))
    plan["app"] = {"name": "Shop", "summary": {"text": "x"}}
    assert "name and summary are text" in rehearse.check_plan(plan)[0][0]


# ---------------------------------------------------------------- fourth review

def test_an_address_that_can_carry_a_token_is_not_accepted_or_published():
    plan = _plan(_comp("web", "compute", "container"))
    plan["preview_url"] = "http://127.0.0.1:8888/view?token=SENTINEL-9"
    assert rehearse.check_plan(plan)[0]
    plan["preview_url"] = "http://127.0.0.1:8888/"
    assert not rehearse.check_plan(plan)[0] and "preview_url" not in rehearse.publishable_plan(plan)


def test_a_command_stopped_by_the_identity_check_replaces_earlier_results_and_the_page(home):
    good, real = _fake_aws(home), None
    run, work, _ = _prepared(home, good, {"main.tf": ""})
    report = run / "rehearsal" / "rehearsal-report.json"
    report.parent.mkdir(exist_ok=True)
    report.write_text(json.dumps({"terraform": {"status": "COMPLETED"}, "preview": {"ok": True, "function": "f"}}))
    report.with_suffix(".html").write_text("an earlier page")
    real = _fake_aws(home, "123456789012")  # the emulator is gone and something else answers
    assert cli("terraform", "--run-dir", run, "--workdir", work, env=real).returncode == rehearse.REFUSED
    assert cli("preview", "--run-dir", run, "--step", "probe", "--function", "f", env=real).returncode == rehearse.REFUSED
    rep = json.loads(report.read_text())
    assert rep["terraform"]["status"] == "REFUSED" and rep["preview"]["ok"] is False and not report.with_suffix(".html").exists()


def test_a_compose_preview_that_did_not_finish_starting_is_not_replaced_by_the_default_port(home):
    run, env = home / "run", _fake_aws(home)
    rehearse.save_state(run, mode="compose", pending_port=9298, port=None, region=None)
    r = cli("run", "--run-dir", run, "--", "true", env=env)  # port 9297 has an emulator: someone else's
    assert r.returncode == 2 and "has not finished starting" in r.stderr and rehearse.load_state(run)["port"] is None


def test_a_long_error_answer_from_a_function_is_still_an_error(home):
    env = _tool(home, "aws", '''if [ "$1" = lambda ]; then
  for x in "$@"; do case "$x" in *answer.json) printf '{"statusCode": 503, "body": "%04000d"}' 0 > "$x" ;; esac; done
  echo '[200, null]'
else
  echo 000000000000
fi
''')
    r = cli("preview", "--run-dir", home / "run", "--step", "probe", "--function", "f", env=env)
    assert r.returncode == 1 and "answered with an error" in r.stdout


def test_compose_values_ignore_comments_and_defaults_and_need_a_value():
    text = "services:\n  api:\n    image: x  # uses ${IN_COMMENT}\n    environment:\n      A: ${A:-${NESTED}}\n      B: ${B}\n"
    assert rehearse.unsupplied(text, set()) == ["B", "NESTED"] and rehearse.unsupplied(text, {"A"}) == ["B"]


def test_a_timeout_keeps_what_apply_reported_and_bad_outputs_are_said(home):
    done = json.dumps({"type": "apply_complete", "hook": {"resource": {"addr": "aws_vpc.main"}}})
    env = _tool(home, "terraform", FAKE_TERRAFORM.replace('apply) cat', "apply) echo '" + done + "'; sleep 5; cat").replace(
        """output) echo '{"db_port""", """output) echo 'token=SENTINEL-10 not json'; exit 0 ;; x) echo '{"db_port"""))
    env = {**_fake_aws(home), "PATH": env["PATH"]}
    (home / "bin" / "apply.out").write_text("")
    (home / "bin" / "apply.rc").write_text("0")
    run, work, _ = _prepared(home, env, {"main.tf": ""})
    r = cli("terraform", "--run-dir", run, "--workdir", work, "--timeout", "1", env=env)
    tf = json.loads((run / "rehearsal" / "rehearsal-report.json").read_text())["terraform"]
    assert r.returncode == 1 and tf["status"] == "TIMED_OUT" and tf["counts"] == {"APPLIED": 1, "UNFINISHED": 1} and "partial" not in tf
    r = cli("terraform", "--run-dir", run, "--workdir", work, "--timeout", "30", env=env)
    tf = json.loads((run / "rehearsal" / "rehearsal-report.json").read_text())["terraform"]
    assert "could not be read" in tf["outputs_error"] and "SENTINEL-10" not in json.dumps(tf)


def test_json_data_that_only_looks_like_a_program_block_is_not_refused(tmp_path):
    (tmp_path / "main.tf.json").write_text(json.dumps({"locals": {"tags": {"data": {"external": "yes"}, "provisioner": {"local-exec": 1}}}}))
    assert rehearse.runs_programs(tmp_path) == []


def test_an_image_in_a_private_registry_is_refused():
    config = {"services": {"emulator": {}, "api": {"network_mode": "service:emulator", "image": "123456789012.dkr.ecr.us-east-1.amazonaws.com/api:1"},
                           "web": {"network_mode": "service:emulator", "image": "public.ecr.aws/docker/library/nginx:1"}}}
    assert [p.split(":")[0] for p in rehearse.compose_problems(config)] == ["api"]


# ---------------------------------------------------------------- fifth review

def test_fifth_review_pure_checks(tmp_path):
    api = {"network_mode": "service:emulator", "image": "123456789012.dkr-ecr.us-east-1.on.aws/api:1"}
    assert len(rehearse.compose_problems({"services": {"emulator": {}, "api": api}})) == 1
    text = "services:\n  api:\n    environment:\n      A: ${APP_PORT:-${FALLBACK_PORT}}\n"
    assert rehearse.unsupplied(text, set()) == ["FALLBACK_PORT"] and rehearse.unsupplied(text, {"APP_PORT"}) == []
    events = [json.dumps({"type": "apply_complete", "hook": {"resource": {"addr": "aws_db_instance.db"}, "action": "delete"}})]
    assert rehearse.summarize_apply(["aws_db_instance.db"], events, finished=False)["counts"] == {"UNFINISHED": 1}
    (tmp_path / "main.tf.json").write_text(json.dumps({"removed": [{"from": "aws_s3_bucket.x", "provisioner": {"local-exec": {"command": "x", "when": "destroy"}}}]}))
    assert rehearse.runs_programs(tmp_path) == ['main.tf.json: provisioner "local-exec"']


def test_a_rejected_set_value_and_a_changed_plan_do_not_leave_secrets_or_stale_success(home):
    run, env = home / "run", {**_fake_aws(home), "DOCKER_HOST": "unix:///var/run/docker.sock"}
    (run / "rehearsal").mkdir(parents=True)
    (run / "rehearsal" / "compose.yaml").write_text("services: {}\n")
    rehearse.save_state(run, port=9297, region="us-east-1", mode="compose")
    r = cli("preview", "--run-dir", run, "--step", "apps", "--ports", "80", "--set", "DB_PASSWORD=SENTINEL 11", env=env)
    report = run / "rehearsal" / "rehearsal-report.json"
    assert r.returncode == 2 and "SENTINEL" not in r.stderr + report.read_text()
    rehearse.plan_path(run).write_text(json.dumps(_plan(_comp("web", "compute", "container"))))
    assert cli("plan", "--run-dir", run, env=env).returncode == 0
    report.write_text(json.dumps({"preview": {"ok": True, "url": "http://127.0.0.1:8888/"}}))
    report.with_suffix(".html").write_text("an earlier page")
    assert cli("preview", "--run-dir", run, "--step", "probe", env=env).returncode == 2  # no target: still a failed attempt
    assert json.loads(report.read_text())["preview"]["ok"] is False
    report.write_text(json.dumps({"preview": {"ok": True, "url": "http://127.0.0.1:8888/"}}))
    report.with_suffix(".html").write_text("an earlier page")
    rehearse.plan_path(run).write_text(json.dumps(_plan(_comp("web", "compute", "not_available"))))
    assert cli("plan", "--run-dir", run, env=env).returncode == 0
    assert json.loads(report.read_text())["preview"]["ok"] is False and not report.with_suffix(".html").exists()


# ---------------------------------------------------------------- found by the first model-driven runs

def test_a_plan_edit_that_keeps_every_mode_keeps_the_checked_preview(home):
    run, env = home / "run", _fake_aws(home)
    (run / "rehearsal").mkdir(parents=True)
    rehearse.plan_path(run).write_text(json.dumps(_plan(_comp("web", "compute", "container"))))
    assert cli("plan", "--run-dir", run, env=env).returncode == 0
    report = run / "rehearsal" / "rehearsal-report.json"
    report.write_text(json.dumps({"preview": {"ok": True, "url": "http://127.0.0.1:8888/"}}))
    plan = json.loads(rehearse.plan_path(run).read_text())
    plan["preview_url"] = "http://127.0.0.1:8888/"  # what a model did after a successful check
    rehearse.plan_path(run).write_text(json.dumps(plan))
    assert cli("plan", "--run-dir", run, env=env).returncode == 0
    assert json.loads(report.read_text())["preview"]["ok"] is True


def test_a_stand_in_that_never_ran_is_not_described_as_part_of_a_preview():
    plan = _plan(_comp("web", "compute", "not_available"), _comp("db", "datastore", "stand_in"))
    plan["level"] = "INFRA_ONLY"
    text = " ".join(rehearse.not_verified(plan))
    assert "nothing ran against it" in text and "takes its place in the preview" not in text and "was rehearsed" not in text
    runnable = _plan(_comp("web", "compute", "container"), _comp("db", "datastore", "stand_in"))  # the machine could not start it
    assert "nothing ran against it" in " ".join(rehearse.not_verified(runnable, ran=False))
    assert "takes its place in the preview" in " ".join(rehearse.not_verified(runnable))
    emulated = _plan(_comp("web", "compute", "container"), _comp("cache", "datastore", "emulator"))
    assert rehearse.not_verified(emulated, ran=False)[-1].endswith("did not run against them: cache (svc)")


def test_the_terraform_scan_is_not_fooled_by_bare_labels_strings_or_folder_names(tmp_path):
    (tmp_path / "a.tf").write_text('variable "u" {\n  default = "https://example.com" }\nresource "null_resource" "x" { provisioner local-exec { command = "id" } }\n'
                                   'data external y {}\nprovider aws {\n  profile = "prod"\n}\nlocals { note = "# not a comment" } data "external" "z" {}\n')
    nested = tmp_path / "modules" / "providers" / ".terraform"  # folder names alone do not exempt a file
    nested.mkdir(parents=True)
    (nested / "b.tf").write_text('data "external" "w" {}\n')
    hits = rehearse.runs_programs(tmp_path)
    assert hits.count('a.tf: data "external"') == 2 and 'a.tf: provisioner "local-exec"' in hits and any(h.startswith("modules/providers/.terraform/b.tf") for h in hits)
    assert rehearse.provider_overrides(tmp_path) == ['a.tf: provider "aws" sets profile']
    (tmp_path / "c.tf").write_text('data "external_thing" "ok" {}\n# data "external" "commented" {}\n')
    assert not [h for h in rehearse.runs_programs(tmp_path) if h.startswith("c.tf")]


# ---------------------------------------------------------------- the machine check

def test_the_machine_decides_the_tier_and_says_what_each_missing_tool_would_add():
    full = {"os": "Linux", "aws": "aws-cli/2", "terraform": "v1", "docker": "v2", "emulator": "1.0"}
    assert rehearse.machine_tier(full) == ("FULL", [])
    tier, missing = rehearse.machine_tier({**full, "docker": False})
    assert tier == "NO_CONTAINERS" and [m["what"] for m in missing] == ["Docker with the Compose plugin, running"] and "running locally" in missing[0]["adds"]
    tier, missing = rehearse.machine_tier({"os": "Darwin", "aws": "aws-cli/2", "terraform": "v1", "docker": False, "emulator": False})
    assert tier == "PAGE_ONLY" and "Terraform rehearsal" in missing[0]["adds"] and "needs Docker first" in missing[1]["adds"]
    tier, missing = rehearse.machine_tier({**full, "os": "Darwin", "emulator": False})  # the emulator may exist as an image: said, not assumed missing
    assert tier == "FULL" and "unless its container image is already built" in missing[0]["adds"]
    assert rehearse.machine_tier({**full, "terraform": False})[0] == "PAGE_ONLY"
    assert rehearse.machine_tier({**full, "os": "Darwin", "docker": False})[0] == "PAGE_ONLY"  # a native emulator exists only on Linux


def test_doctor_reports_without_starting_anything(home):
    r = cli("doctor", env={"HOME": str(home), "PATH": "/usr/bin:/bin"})  # no aws, terraform, docker or emulator on this PATH
    out = json.loads(r.stdout)
    assert r.returncode == 0 and out["tier"] == "PAGE_ONLY" and {m["what"] for m in out["missing"]} >= {"AWS CLI v2", "Terraform"}
    assert all(m["how"].startswith("https://") for m in out["missing"])


# ---------------------------------------------------------------- found in the hands-on run

def test_the_page_opens_only_where_the_user_would_see_it():
    assert rehearse.page_opener("Darwin", {}) == ["open"]
    assert rehearse.page_opener("Darwin", {"SSH_CONNECTION": "1.2.3.4 5 6.7.8.9 22"}) is None  # it would open on the remote Mac
    assert rehearse.page_opener("Linux", {"DISPLAY": ":0"}) == ["xdg-open"] and rehearse.page_opener("Linux", {}) is None
    assert rehearse.page_opener("Linux", {"DISPLAY": ":0", "CI": "true"}) is None
    assert rehearse.page_opener("Windows", {}) == ["startfile"]  # no cmd.exe: a path is never parsed by a shell


def test_report_says_why_a_remote_page_was_not_opened_and_secret_prints_the_run_secret(home):
    run, env = home / "run", _fake_aws(home)
    (run / "rehearsal").mkdir(parents=True)
    rehearse.plan_path(run).write_text(json.dumps(_plan(_comp("web", "compute", "container"))))
    assert cli("plan", "--run-dir", run, env=env).returncode == 0
    r = cli("report", "--run-dir", run, env={**env, "REHEARSE_NO_OPEN": "", "SSH_CONNECTION": "1.2.3.4 5 6.7.8.9 22", "DISPLAY": ""})
    assert r.returncode == 0 and "not opened: this is a remote session" in r.stdout and "scp " in r.stdout
    assert "not verified, as of now:\n- IAM" in r.stdout
    assert cli("secret", "--run-dir", home / "other", env=env).returncode == 2
    value = rehearse.preview_secret(run)
    r = cli("secret", "--run-dir", run, env=env)
    path = Path(r.stdout.strip().split("secret file: ", 1)[1])
    assert value not in r.stdout + r.stderr and path.read_text().strip() == value and path.stat().st_mode & 0o077 == 0


def test_a_mount_of_a_folder_that_does_not_exist_is_refused(tmp_path):
    config = {"services": {"emulator": {"volumes": [{"type": "bind", "source": str(tmp_path / "missing"), "target": "/opt/aws-emulator"},
                                                   {"type": "bind", "source": str(tmp_path), "target": "/x"}]}}}
    problems = rehearse.compose_problems(config)
    assert len(problems) == 1 and "does not exist" in problems[0]


# ---------------------------------------------------------------- the local port of an emulated cache

PROC_NET_TCP = """  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode
   0: 00000000:B487 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 92554531 1 0000000000000000 100 0 0 10 0
   1: 00000000:245E 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 92556392 1 0000000000000000 100 0 0 10 0
   2: 00000000:18EB 00000000:0000 0A 00000000:00000000 00:00000000 00000000   999        0 92547753 1 0000000000000000 100 0 0 10 0
   3: 0100007F:C350 0100007F:245E 01 00000000:00000000 00:00000000 00000000     0        0 92556390 1 0000000000000000 100 0 0 10 0
"""
FD_LISTING = "lrwx------ 1 root root 64 Dec 30 04:00 9 -> socket:[92554531]\nlrwx------ 1 root root 64 Dec 30 04:00 10 -> socket:[92556392]\nlrwx------ 1 root root 64 Dec 30 04:00 11 -> socket:[92556390]\n"


def test_only_the_emulators_own_listeners_are_candidates():
    # 0x245E is the emulator's API port 9310; 0x18EB (6379) belongs to a stand-in in the same network; the last row is a connection, not a listener
    assert rehearse.emulator_listeners(PROC_NET_TCP, FD_LISTING, 9310) == [0xB487]


def test_a_cache_is_paired_with_a_port_only_when_nothing_else_fits():
    one = {"service": "elasticache", "id": "app-cache", "reported": "127.0.180.135:6379", "tls": False, "nodes": 1}
    found, unresolved = rehearse.match_caches([one], [{"port": 46215, "tls": False}, {"port": 33765, "tls": True}], taken={33765})
    assert unresolved == [] and found[0]["port"] == 46215 and found[0]["host"] == "127.0.0.1" and found[0]["basis"].startswith("observed")
    tls = {"service": "memorydb", "id": "sessions", "reported": "127.0.131.229:6379", "tls": True, "nodes": 1}
    found, unresolved = rehearse.match_caches([one, tls], [{"port": 46215, "tls": False}, {"port": 33765, "tls": True}])
    assert {f["id"]: (f["service"], f["port"]) for f in found} == {"app-cache": ("elasticache", 46215), "sessions": ("memorydb", 33765)}  # one of each kind: no doubt
    two = {"service": "elasticache", "id": "other", "reported": "127.0.166.133:6379", "tls": False, "nodes": 2}
    found, unresolved = rehearse.match_caches([one, two], [{"port": p, "tls": False} for p in (46215, 42629, 36739)])
    assert found == [] and {u["id"] for u in unresolved} == {"app-cache", "other"} and "cannot be told" in unresolved[0]["reason"]
    assert rehearse.match_caches([one], [])[1][0]["id"] == "app-cache"  # no listener at all: unresolved, never invented


def test_an_observed_port_is_said_on_the_page_whatever_the_plan_says(home):
    run, env = home / "run", _fake_aws(home)
    (run / "rehearsal").mkdir(parents=True)
    rehearse.plan_path(run).write_text(json.dumps(_plan(_comp("web", "compute", "container"))))
    assert cli("plan", "--run-dir", run, env=env).returncode == 0
    entry = {"service": "elasticache", "id": "app-cache", "reported": "127.9.9.9:6379", "host": "127.0.0.1", "port": 37971, "tls": False, "basis": "observed: the only one"}
    (run / "rehearsal" / "rehearsal-report.json").write_text(json.dumps({"terraform": {"status": "COMPLETED", "local_endpoints": [entry, {**entry, "id": "other", "basis": "reported by the emulator's API"}]}}))
    assert cli("report", "--run-dir", run, env=env).returncode == 0
    listed = json.loads((run / "rehearsal" / "rehearsal-report.json").read_text())["not_verified"]
    assert any("app-cache" in line and "found by observation" in line and "127.9.9.9:6379" in line for line in listed) and not any("other" in line for line in listed)
    assert "found by observation" in (run / "rehearsal" / "rehearsal-report.html").read_text()
