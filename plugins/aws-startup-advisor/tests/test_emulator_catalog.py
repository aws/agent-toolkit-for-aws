"""The emulator knowledge rehearse-migration reads: the builder's aggregation and the committed files."""

import importlib.util
import json
import os
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_emulator_catalog", PLUGIN / "tools" / "build-emulator-catalog.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def _row(key, service, *labels, kind="behavioral"):
    return json.dumps({"key": key, "service": service, "kind": kind, "labels": list(labels)})


def test_aggregate_keeps_named_tests_per_plane_and_outcome():
    manifest = [
        _row("rds/create-instance", "rds", "plane:control"),
        _row("rds/select-roundtrip", "rds", "plane:data", "dp:native"),
        _row("rds/reboot-drops-sessions", "rds", "plane:data", "dp:native"),
        _row("rds/no-result", "rds", "plane:control"),  # skipped or missing: not counted, not listed
        _row("ecs/alb-reaches-task", "ecs__elbv2", "plane:data", "dp:endpoint"),
        _row("rds/wire", "rds", "plane:control", kind="wire"),
    ]
    results = {"rds/create-instance": ("pass", ""), "rds/select-roundtrip": ("pass", ""), "rds/reboot-drops-sessions": ("not_implemented", "RebootDBInstance"),
               "ecs/alb-reaches-task": ("fail", ""), "rds/wire": ("pass", "")}
    s = tool.aggregate(manifest, results)
    assert s["rds"]["counts"]["control"] == [1, 1] and s["rds"]["counts"]["data_native"] == [1, 2]
    assert s["rds"]["tests"]["data.pass"] == ["select-roundtrip [native]"] and s["rds"]["tests"]["data.fail"] == ["reboot-drops-sessions [native]"]
    assert s["rds"]["tests"]["control.pass"] == ["create-instance"] and s["rds"]["not_implemented"] == {"RebootDBInstance": 1}
    # a test across services counts for each member but is listed under neither
    assert s["ecs"]["counts"]["with_other_services"] == [0, 1] and s["elbv2"]["counts"]["with_other_services"] == [0, 1] and not s["ecs"]["tests"]


def test_gap_titles_come_from_the_documents_and_go_to_the_longest_matching_service(tmp_path):
    (tmp_path / "20261022T000000Z-cognito-idp-lambda-triggers.md").write_text("Issue-Severity: HIGH\n\n# Triggers are never invoked\n\n## Operation\nSignUp\n")
    (tmp_path / "20261022T000001Z-s3control-host-prefix.md").write_text("# Account host prefix does not resolve\n")
    (tmp_path / "x-unknown-thing.md").write_text("# Ignored\n")
    gaps = tool.read_gaps(tmp_path, {"cognito", "cognito-idp", "s3", "s3control"})
    assert gaps == {"cognito-idp": ["SignUp: Triggers are never invoked"], "s3control": ["Account host prefix does not resolve"]}


def test_committed_files_are_in_sync_and_stay_small_enough_to_search():
    assert tool.main(["--check"]) == 0
    assert json.loads((tool.FIDELITY / "_source.json").read_text())["release"].startswith("v")
    summaries, (curated, problems) = tool.load_summaries(), tool.load_curated()
    assert len(summaries) > 300 and len(curated) > 30 and not problems
    for key in curated:  # curated services carry the named lists; the rest only what fails
        assert (tool.FIDELITY / key / "summary.json").is_file(), key
    assert not any((tool.FIDELITY / k / "data.pass.txt").exists() for k in summaries if k not in curated)
    assert max(p.stat().st_size for p in tool.FIDELITY.glob("*/summary.json")) < 2000
    assert max(p.stat().st_size for p in tool.SERVICES.glob("*.md")) < 4000


def test_front_matter_problems_are_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(tool, "SERVICES", tmp_path)
    (tmp_path / "rds.md").write_text("---\nkey: rds\nname: RDS\nkind: datastore\nmodes: emulator, stand_in\n---\nbody\n")
    (tmp_path / "bad.md").write_text("---\nkey: other\nname: X\nkind: datastore\nmodes: magic\n---\n")
    (tmp_path / "none.md").write_text("no front matter\n")
    curated, problems = tool.load_curated()
    assert curated["rds"]["modes"] == ["emulator", "stand_in"] and len(problems) == 2


def test_inputs_that_do_not_belong_together_are_refused_and_nothing_is_replaced(tmp_path, monkeypatch):
    import argparse
    import gzip

    fidelity = tmp_path / "fidelity"
    (fidelity / "rds").mkdir(parents=True)
    (fidelity / "rds" / "summary.json").write_text('{"control": [1, 1]}')
    monkeypatch.setattr(tool, "FIDELITY", fidelity)
    scores, manifest = tmp_path / "scores.json.gz", tmp_path / "manifest.jsonl"
    with gzip.open(scores, "wt") as f:
        json.dump({"commit": "c", "scoredAt": "t", "units": [{"kind": "behavioral", "unitId": "other.test", "outcome": "pass"}]}, f)
    manifest.write_text(_row("rds/a", "rds", "plane:control") + "\n" + _row("rds/b", "rds", "plane:control") + "\n")
    args = argparse.Namespace(scores=str(scores), manifest=str(manifest), issues_dir=None, release="v9", corpus_commit="x", allow_shrink=False)
    problems = tool.build_fidelity(args)
    assert problems and "not from the same release" in problems[0]
    assert (fidelity / "rds" / "summary.json").read_text() == '{"control": [1, 1]}' and [p.name for p in tmp_path.iterdir() if p.name.startswith("fidelity")] == ["fidelity"]


def test_a_service_name_that_is_a_path_is_refused():
    problems = tool.input_problems({"../../etc": {}, "rds": {}}, 10, 10, {})
    assert len(problems) == 1 and "not a plain name" in problems[0]


def test_a_truncated_manifest_is_refused_even_though_it_matches_itself(tmp_path, monkeypatch):
    import argparse
    import gzip

    fidelity = tmp_path / "fidelity"
    for name in ("rds", "sqs", "s3", "ecs", "lambda", "dynamodb"):
        (fidelity / name).mkdir(parents=True)
        (fidelity / name / "summary.json").write_text("{}")
    monkeypatch.setattr(tool, "FIDELITY", fidelity)
    monkeypatch.setattr(tool, "load_curated", lambda: ({}, []))
    scores, manifest = tmp_path / "scores.json.gz", tmp_path / "manifest.jsonl"
    with gzip.open(scores, "wt") as f:
        json.dump({"commit": "c", "scoredAt": "t", "units": [{"kind": "behavioral", "unitId": "rds.a", "outcome": "pass"}]}, f)
    manifest.write_text(_row("rds/a", "rds", "plane:control") + "\n")  # one service where there were six
    args = argparse.Namespace(scores=str(scores), manifest=str(manifest), issues_dir=None, release="v9", corpus_commit="x", allow_shrink=False)
    problems = tool.build_fidelity(args)
    assert problems and "--allow-shrink" in problems[0] and (fidelity / "sqs" / "summary.json").is_file()
    args.allow_shrink = True
    assert tool.build_fidelity(args) == [] and not (fidelity / "sqs").exists() and (fidelity / "rds" / "summary.json").is_file()


def test_results_the_manifest_no_longer_names_are_a_reason_to_refuse():
    assert tool.input_problems({"rds": {}}, matched=2, behavioral=2, curated={}, scored=100)[0].startswith("the manifest names only 2 of the 100")
    assert tool.input_problems({"rds": {}}, matched=96, behavioral=97, curated={}, scored=100) == []


def test_an_interrupted_swap_is_put_back(tmp_path, monkeypatch):
    old = tmp_path / "fidelity.abc.old"
    (old / "rds").mkdir(parents=True)
    monkeypatch.setattr(tool, "FIDELITY", tmp_path / "fidelity")
    (tmp_path / "fidelity.aaa.old").mkdir()  # an older leftover must not block the recovery
    os.utime(tmp_path / "fidelity.aaa.old", (1, 1))
    tool.recover_interrupted_swap()
    assert (tmp_path / "fidelity" / "rds").is_dir() and not list(tmp_path.glob("fidelity.*.old"))
