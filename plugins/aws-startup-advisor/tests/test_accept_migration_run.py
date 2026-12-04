"""Regression tests for independent local migration acceptance."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/accept-migration-run.py"
PLUGIN = SCRIPT.parent.parent
spec = importlib.util.spec_from_file_location("accept_migration_run", SCRIPT)
acceptance = importlib.util.module_from_spec(spec)
assert spec.loader
spec.loader.exec_module(acceptance)


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value), encoding="utf-8")


def decision_run(parent: Path) -> Path:
    """A sanitized storage-only decision pack, using the checked-in report golden."""
    root = parent / "0723-1900"
    shutil.copytree(PLUGIN / "fixtures/gcp-decision-gate/after-decide-complete", root)
    write_json(root / "gcp-resource-inventory.json", {
        "metadata": {"report_date": "2026-07-23", "project_directory": "example",
                     "terraform_version": "1.9.5"},
        "summary": {"total_resources": 1, "primary_resources": 1, "secondary_resources": 0,
                    "total_clusters": 1, "classification_coverage": "100%"},
        "resources": [{"address": "google_storage_bucket.assets", "type": "google_storage_bucket",
                       "name": "assets", "classification": "PRIMARY", "tier": "storage",
                       "confidence": 1, "config": {"location": "US"},
                       "depth": 0, "cluster_id": "storage_1"}],
        "graviton_profile": [],
        "ai_detection": {"has_ai_workload": False, "confidence": 0, "confidence_level": "none",
                         "signals_found": [], "ai_services": []},
    })
    write_json(root / "gcp-resource-clusters.json", {"clusters": []})
    write_json(root / "preferences.json", {"design_constraints": {
        "target_region": {"value": "us-east-1", "chosen_by": "user",
                          "prompt": "Target AWS region?", "design_consequence": "Use us-east-1"},
    }})
    write_json(root / "aws-design.json", {"phase": "design", "services": [
        {"aws_service": "S3", "source_resource_id": "google_storage_bucket.assets"},
    ]})
    return root


def execution_run(parent: Path) -> Path:
    return execution_artifacts(decision_run(parent), gcp=True)


def execution_artifacts(root: Path, *, gcp: bool) -> Path:
    state = json.loads((root / ".phase-status.json").read_text())
    state["run_mode"] = "decide_and_execute"
    state["phases"]["generate"] = "completed"
    write_json(root / ".phase-status.json", state)
    if gcp:
        write_json(root / "generation-infra.json", {"phase": "generate"})
    write_json(root / "validation-report.json", {
        "$schema": "validation-report/v2", "status": "passed", "policy_status": "POLICY_OK",
        "attempts": 0, "errors_found": [], "errors_fixed": [], "policy_violations": [],
        "offline_fallback_used": False, "timestamp": "2026-07-23T20:00:00Z",
        "terraform_version": "1.9.5",
    })
    write_json(root / "artifact-validation-status.json", {"artifact_status": "ARTIFACTS_OK"})
    (root / "MIGRATION_GUIDE.md").write_text("# Migration guide\n")
    (root / "README.md").write_text("# Artifact catalog\n")
    terraform = root / "terraform"
    terraform.mkdir()
    (terraform / "main.tf").write_text('''terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}
provider "aws" {
  region = "us-east-1"
}
''')
    bucket = '''resource "aws_s3_bucket" "assets" {
  bucket = "example-migration-bucket"
}
'''
    if gcp:
        (terraform / "storage.tf").write_text(bucket)
        (terraform / "variables.tf").write_text(
            'variable "aws_region" {\n  type = string\n  default = "us-east-1"\n}\n')
        (terraform / "outputs.tf").write_text(
            'output "bucket_name" {\n  value = aws_s3_bucket.assets.bucket\n}\n')
        (terraform / "baseline.tf").write_text("# Minimal acceptance fixture.\n")
        (terraform / "README.md").write_text("# Terraform test fixture\n")
    else:
        with (terraform / "main.tf").open("a") as stream:
            stream.write(bucket)
    (root / "scripts").mkdir()
    scripts = (("01-validate-prerequisites.sh", "02-migrate-data.sh", "05-validate-migration.sh")
               if gcp else ("verify.sh",))
    for name in scripts:
        (root / "scripts" / name).write_text("#!/usr/bin/env bash\nset -euo pipefail\n")
    return root


def heroku_minimal_design(services: list[dict]) -> dict:
    """The smallest aws-design.json the heroku contract accepts
    (skills/heroku-to-aws/references/shared/schema-heroku-aws-design.json). Tests that
    used to write {"services": [...]} stubs go through here so they exercise a design the
    skill could actually have emitted."""
    full = []
    for i, svc in enumerate(services):
        entry = {"service_id": f"svc:{i}", "source_resource_id": f"formation:example:{i}",
                 "heroku_app": "example", "aws_service": "Fargate", "confidence": "deterministic",
                 "aws_config": {"region": "us-east-1"}}
        entry.update(svc)
        full.append(entry)
    return {"phase": "design", "design_source": "fixture", "timestamp": "2026-11-01T00:00:00Z",
            "metadata": {"total_services": len(full), "total_apps_migrated": 1},
            "services": full, "deferred": [], "warnings": [],
            "vpc_design": {"mode": "new_vpc", "cidr_block": "10.0.0.0/16", "subnets": [
                {"cidr": "10.0.1.0/24", "az": "a", "type": "public"},
                {"cidr": "10.0.2.0/24", "az": "b", "type": "public"}]}}


def heroku_decision_run(parent: Path) -> Path:
    root = parent / "0818-1400"
    shutil.copytree(PLUGIN / "fixtures/heroku-decision-gate/after-decide-complete", root)
    for name in ("preferences.json", "aws-design.json"):
        shutil.copyfile(PLUGIN / "fixtures/heroku-workshop/seed" / name, root / name)
    write_json(root / "heroku-resource-inventory.json", {
        "metadata": {"discovery_timestamp": "2026-08-18T14:00:00Z", "total_apps_discovered": 1,
                     "discovery_sources": ["terraform"], "confidence": "full"},
        "apps": [{"app_name": "example", "app_id": "01234567-89ab-cdef-0123-456789abcdef",
                  "region": "us", "stack": "heroku-22", "heroku_generation": "cedar",
                  "generation_action": "detect_only", "generation_diagnostics": [],
                  "space": None, "discovery_status": "success", "failure_reason": None,
                  "procfile_parse_warning": None, "app_json_parse_warning": None}],
        "resources": [{"resource_id": "formation:example:web", "resource_type": "formation",
                       "heroku_app": "example", "config": {"dyno_type": "standard-1x",
                       "quantity": 1, "process_type": "web"}, "source": "terraform"}],
    })
    return root


def heroku_execution_run(parent: Path) -> Path:
    """Minimal compute-only pack with Heroku's required output names."""
    root = execution_artifacts(heroku_decision_run(parent), gcp=False)
    write_json(root / "aws-design.json", heroku_minimal_design([
        {"aws_service": "Fargate", "source_resource_id": "formation:example:web"},
    ]))
    main = root / "terraform/main.tf"
    main.write_text(main.read_text().replace(
        'resource "aws_s3_bucket" "assets" {\n  bucket = "example-migration-bucket"\n}',
        'resource "aws_ecs_cluster" "example" {\n  name = "example-migration"\n}',
    ))
    for name in ("baseline.tf", "variables.tf", "outputs.tf", "security.tf",
                 ".gitignore", "terraform.tfvars.example"):
        (root / "terraform" / name).write_text("# Minimal acceptance fixture.\n")
    write_json(root / "generation-warnings.json", {"warnings": []})
    write_json(root / "report-validation-status.json", {"report_status": "REPORT_OK"})
    html = (root / "decision-report.html").read_text()
    # Full mode has no decision-cta (the heroku add-on rejects it); the decision
    # fixture's terminal section is deleted rather than renamed.
    cta_start = html.index('<section id="decision-cta">')
    cta_end = html.index("</section>", cta_start) + len("</section>\n")
    html = html[:cta_start] + html[cta_end:]
    # The synthetic full report must satisfy the shared validator's heroku profile in
    # full mode: every required section linked from the TOC, the optimization pair
    # (fallback sentence — the copied estimate has no opportunities), table appendices
    # at the content-depth floor (services >= 2 rows, costs >= 3 rows), the
    # appendix-config provenance columns, a glossary table, captions and scoped
    # headers on every table, and the sections inside the report body.
    html = html.replace(
        '    <li><a href="#decision-cta">Ready to execute?</a></li>\n',
        """    <li><a href="#exec-optimization">Cost optimization</a></li>
    <li><a href="#appendix-services">Appendix A — Service Recommendations</a></li>
    <li><a href="#appendix-costs">Appendix B — Cost Estimates</a></li>
    <li><a href="#appendix-optimization">Appendix B.1 — Savings Plans and Reserved Instances</a></li>
    <li><a href="#appendix-artifacts">Appendix E — Generated Artifacts Catalog</a></li>
    <li><a href="#appendix-config">Appendix F — Your Configuration</a></li>
    <li><a href="#appendix-security">Appendix G — Security Capabilities</a></li>
    <li><a href="#appendix-assumptions">Appendix I — Assumptions, Exclusions, and Validation</a></li>
    <li><a href="#appendix-glossary">Appendix J — Glossary</a></li>
""")
    html = html.replace('<section id="developer-workflow">', """<section id="exec-optimization"><h2>Cost Optimization</h2>
<p>Savings against the Balanced on-demand figure: no 1-year/3-year commitment product applies to this architecture.</p>
</section>
<section id="developer-workflow">""", 1)
    html = html.replace("<footer>", """<div class="appendix-header">Appendix</div>
<section id="appendix-services"><h2>Appendix A — Service Recommendations</h2><table><caption>AWS service per Heroku resource</caption>
<thead><tr><th scope="col">Heroku app</th><th scope="col">Source</th><th scope="col">AWS service</th><th scope="col">Size</th></tr></thead>
<tbody><tr><td>example</td><td>web formation</td><td>Fargate</td><td>0.5 vCPU, 1 GB</td></tr>
<tr><td>example</td><td>Postgres add-on</td><td>RDS PostgreSQL</td><td>db.t4g.micro</td></tr></tbody>
</table></section>
<section id="appendix-costs"><h2>Appendix B — Cost Estimates</h2><table><caption>Estimated monthly cost by tier</caption>
<thead><tr><th scope="col">Line</th><th scope="col">Estimated monthly</th></tr></thead>
<tbody><tr><td>AWS Premium</td><td>Est. $210/mo</td></tr>
<tr><td>AWS Balanced</td><td>Est. $210/mo</td></tr>
<tr><td>AWS Optimized</td><td>Est. $182/mo</td></tr></tbody>
</table></section>
<section id="appendix-optimization"><h2>Appendix B.1 — Savings Plans and Reserved Instances</h2>
<p>No 1-year/3-year commitment product applies to this architecture.</p></section>
<section id="appendix-artifacts"><h2>Appendix E — Generated Artifacts Catalog</h2>
<p>Terraform (core files and the account baseline), the migration guide and the README were generated; the validation report is written after this report.</p></section>
<section id="appendix-config"><h2>Appendix F — Your Configuration</h2><table><caption>Your Clarify answers and what each one changes</caption>
<thead><tr><th scope="col">Question</th><th scope="col">Your choice</th><th scope="col">Source</th><th scope="col">Design consequence</th></tr></thead>
<tbody><tr><td>Which AWS region should your infrastructure be deployed to?</td><td>us-east-1</td><td>User answer</td><td>Every resource is created in this region.</td></tr>
<tr><td>What availability level does your production workload need?</td><td>Single-AZ</td><td>User answer</td><td>RDS PostgreSQL without a standby.</td></tr></tbody>
</table></section>
<section id="appendix-security"><h2>Appendix G — Security Capabilities</h2><table><caption>Account baseline controls</caption><thead><tr><th scope="col">Control</th><th scope="col">Setting</th><th scope="col">What it does</th><th scope="col">Threat mitigated</th></tr></thead><tbody><tr><td>GuardDuty</td><td>Enabled</td><td>Detects unusual API activity</td><td>Credential theft</td></tr></tbody></table></section>
<section id="appendix-assumptions"><h2>Appendix I — Assumptions, Exclusions, and Validation</h2><p>Measured, assumed, and unknown inputs from the estimate.</p></section>
<section id="appendix-glossary"><h2>Appendix J — Glossary</h2><table class="glossary-table"><caption>Terms used in this report</caption>
<thead><tr><th scope="col">Term</th><th scope="col">Meaning</th></tr></thead>
<tbody><tr><td>Estimated monthly run rate</td><td>What the AWS resources cost per month, before credits.</td></tr>
<tr><td>Balanced</td><td>The right-sized on-demand design.</td></tr>
<tr><td>Savings Plan</td><td>A one- or three-year usage commitment in exchange for a lower hourly rate.</td></tr></tbody>
</table></section>
<footer>""")
    (root / "migration-report.html").write_text(html)
    return root


def eks_outputs(root: Path, node_type: str) -> None:
    """Use the producer's managed/self-managed resource and manifest names."""
    nodes = ('resource "aws_eks_node_group" "general" {}\n' if node_type == "managed" else
             'resource "aws_launch_template" "eks_nodes" {\n'
             '  metadata_options { http_tokens = "required" }\n}\n'
             'resource "aws_autoscaling_group" "eks_nodes" {}\n'
             'resource "aws_security_group" "eks_nodes" {}\n')
    (root / "terraform/eks.tf").write_text('resource "aws_eks_cluster" "main" {}\n' + nodes)
    (root / "kubernetes").mkdir()
    (root / "kubernetes/namespace.yaml").write_text(
        "apiVersion: v1\nkind: Namespace\nmetadata:\n  name: example\n")
    (root / "kubernetes/example-web-deployment.yaml").write_text(
        "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n"
        "  name: web\n  namespace: example\nspec:\n  replicas: 1\n")


def by_name(report: dict, name: str) -> dict:
    return next(item for item in report["checks"] if item["name"] == name)


class AcceptanceTests(unittest.TestCase):
    def test_gcp_core_terraform_outputs_must_exist_and_be_nonempty(self):
        for name in (
            "terraform/main.tf", "terraform/variables.tf", "terraform/outputs.tf",
            "terraform/baseline.tf", "terraform/README.md",
        ):
            for empty in (False, True):
                with self.subTest(name=name, empty=empty), tempfile.TemporaryDirectory() as temp:
                    root = execution_run(Path(temp))
                    if empty:
                        (root / name).write_text("")
                    else:
                        (root / name).unlink()
                    report = acceptance.accept(root, "gcp-to-aws")
                    self.assertEqual("FAIL", report["verdict"])
                    self.assertIn(name, by_name(report, "required_outputs")["detail"])

    def test_gcp_requires_a_nonempty_named_domain_file(self):
        for empty in (False, True):
            with self.subTest(empty=empty), tempfile.TemporaryDirectory() as temp:
                root = execution_run(Path(temp))
                if empty:
                    (root / "terraform/storage.tf").write_text("")
                else:
                    (root / "terraform/storage.tf").unlink()
                (root / "terraform/extra.tf").write_text("# Not a generated domain file.\n")
                report = acceptance.accept(root, "gcp-to-aws")
                self.assertEqual("FAIL", report["verdict"])
                self.assertTrue(any("<domain>.tf" in name
                                    for name in by_name(report, "required_outputs")["detail"]))

    def test_gcp_readme_does_not_substitute_for_required_scripts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = execution_run(Path(temp))
            for path in (root / "scripts").glob("*.sh"):
                path.unlink()
            (root / "scripts/README.md").write_text("# Scripts pending\n")
            report = acceptance.accept(root, "gcp-to-aws")
            self.assertEqual("FAIL", report["verdict"])
            self.assertEqual([
                "scripts/01-validate-prerequisites.sh",
                "scripts/02-migrate-data.sh",
                "scripts/05-validate-migration.sh",
            ], by_name(report, "required_outputs")["detail"])

    def test_gcp_always_required_scripts_must_be_nonempty(self):
        for name in ("01-validate-prerequisites.sh", "05-validate-migration.sh"):
            for empty in (False, True):
                with self.subTest(name=name, empty=empty), tempfile.TemporaryDirectory() as temp:
                    root = execution_run(Path(temp))
                    path = root / "scripts" / name
                    if empty:
                        path.write_text("")
                    else:
                        path.unlink()
                    report = acceptance.accept(root, "gcp-to-aws")
                    self.assertEqual("FAIL", report["verdict"])
                    self.assertIn(f"scripts/{name}", by_name(report, "required_outputs")["detail"])

    def test_gcp_script_requirements_follow_current_design_categories(self):
        cases = (
            ({"aws_service": "S3"}, "02-migrate-data.sh"),
            ({"aws_service": "Amazon Aurora"}, "02-migrate-data.sh"),
            ({"gcp_type": "google_firestore_database"}, "02-migrate-data.sh"),
            ({"gcp_type": "google_bigquery_dataset"}, "02-migrate-data.sh"),
            ({"aws_service": "Deferred — specialist engagement"}, "02-migrate-data.sh"),
            ({"aws_service": "AWS Fargate"}, "03-migrate-containers.sh"),
            ({"aws_service": "Elastic Beanstalk"}, "03-migrate-containers.sh"),
            ({"gcp_type": "google_cloud_run_v2_service"}, "03-migrate-containers.sh"),
            ({"gcp_type": "google_container_cluster"}, "03-migrate-containers.sh"),
            ({"aws_service": "AWS Secrets Manager"}, "04-migrate-secrets.sh"),
            ({"gcp_type": "google_secret_manager_secret"}, "04-migrate-secrets.sh"),
        )
        for resource, name in cases:
            for layout in ("clusters", "services"):
                with self.subTest(resource=resource, layout=layout), tempfile.TemporaryDirectory() as temp:
                    root = execution_run(Path(temp))
                    design = ({"clusters": [{"resources": [resource]}]} if layout == "clusters"
                              else {"services": [resource]})
                    write_json(root / "aws-design.json", design)
                    path = root / "scripts" / name
                    path.unlink(missing_ok=True)
                    report = acceptance.accept(root, "gcp-to-aws")
                    self.assertEqual("FAIL", report["verdict"])
                    self.assertIn(f"scripts/{name}", by_name(report, "required_outputs")["detail"])
                    path.write_text("#!/usr/bin/env bash\nset -euo pipefail\n")
                    report = acceptance.accept(root, "gcp-to-aws")
                    self.assertEqual("PASS", by_name(report, "required_outputs")["status"])

    def test_gcp_mixed_design_rejects_each_missing_or_empty_script(self):
        with tempfile.TemporaryDirectory() as temp:
            root = execution_run(Path(temp))
            write_json(root / "aws-design.json", {"clusters": [{"resources": [
                {"aws_service": "S3"}, {"aws_service": "ECS"},
                {"gcp_type": "google_secret_manager_secret"},
            ]}]})
            for name in ("03-migrate-containers.sh", "04-migrate-secrets.sh"):
                (root / "scripts" / name).write_text("#!/usr/bin/env bash\nset -euo pipefail\n")
            self.assertEqual("PASS", by_name(
                acceptance.accept(root, "gcp-to-aws"), "required_outputs")["status"])
            for path in sorted((root / "scripts").glob("*.sh")):
                original = path.read_bytes()
                for empty in (False, True):
                    with self.subTest(script=path.name, empty=empty):
                        if empty:
                            path.write_text("")
                        else:
                            path.unlink()
                        report = acceptance.accept(root, "gcp-to-aws")
                        self.assertEqual("FAIL", report["verdict"])
                        self.assertEqual([f"scripts/{path.name}"],
                                         by_name(report, "required_outputs")["detail"])
                path.write_bytes(original)

    def test_gcp_unrelated_design_and_decision_do_not_require_optional_scripts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = execution_run(Path(temp))
            write_json(root / "aws-design.json", {
                "services": [{"aws_service": "Amazon VPC", "aws_config": {"aws_service": "S3"}}],
                "metadata": {"example": {"aws_service": "EKS"}},
            })
            (root / "scripts/02-migrate-data.sh").unlink()
            report = acceptance.accept(root, "gcp-to-aws")
            self.assertEqual("PASS", by_name(report, "required_outputs")["status"])
        with tempfile.TemporaryDirectory() as temp:
            root = decision_run(Path(temp))
            write_json(root / "aws-design.json", {"services": [
                {"aws_service": "S3"}, {"aws_service": "EKS"}, {"aws_service": "Secrets Manager"},
            ]})
            report = acceptance.accept(root, "gcp-to-aws")
            self.assertEqual("PASS", report["verdict"], report["checks"])
            self.assertFalse((root / "scripts").exists())

    def test_checker_hashes_include_every_loaded_contract_document(self):
        original_read_text = Path.read_text
        for skill, fixture in (("gcp-to-aws", decision_run), ("heroku-to-aws", heroku_decision_run)):
            with self.subTest(skill=skill), tempfile.TemporaryDirectory() as temp:
                root = fixture(Path(temp))
                reads = set()

                def record_read(path, *args, **kwargs):
                    resolved = path.resolve()
                    if resolved.is_relative_to(PLUGIN) and resolved.suffix in (".md", ".json"):
                        reads.add(resolved)
                    return original_read_text(path, *args, **kwargs)

                with patch.object(Path, "read_text", record_read):
                    report = acceptance.accept(root, skill)
                self.assertEqual("PASS", report["verdict"], report["checks"])
                if skill == "heroku-to-aws":
                    self.assertIn(
                        PLUGIN / "skills/heroku-to-aws/references/phases/clarify/clarify-assemble.md",
                        reads,
                    )
                self.assertTrue(reads)
                for path in reads:
                    self.assertEqual(
                        acceptance.hashlib.sha256(path.read_bytes()).hexdigest(),
                        report["checker_sha256"].get(str(path.relative_to(PLUGIN))),
                        str(path),
                    )

    def test_execution_acceptance_rejects_equivalent_literal_passwords(self):
        containers = json.dumps([{"environment": [
            {"name": "DATABASE_URL", "value": "postgres://app:PLACEHOLDER@db/orders"},
        ]}])
        for expression in (f"<<JSON\n{containers}\nJSON", f"(jsonencode({containers}))"):
            with self.subTest(expression=expression), tempfile.TemporaryDirectory() as temp:
                root = execution_run(Path(temp))
                with (root / "terraform/main.tf").open("a") as stream:
                    stream.write(
                        'resource "aws_ecs_task_definition" "api" {\n'
                        f"  container_definitions = {expression}\n}}\n")
                report = acceptance.accept(root, "gcp-to-aws")
                self.assertEqual("FAIL", report["verdict"])
                artifact_check = by_name(report, "generated_artifacts")
                self.assertEqual("FAIL", artifact_check["status"])
                self.assertIn("ecs_database_password_placeholder", [
                    item["rule"] for item in artifact_check["detail"]["findings"]
                ])

    def test_heroku_decision_pack_passes_real_validators(self):
        with tempfile.TemporaryDirectory() as temp:
            report = acceptance.accept(heroku_decision_run(Path(temp)), "heroku-to-aws")
            self.assertEqual("PASS", report["verdict"], report["checks"])
            self.assertEqual("decision", report["scope"])

    def test_heroku_execution_uses_its_own_producer_artifacts_without_postgres(self):
        with tempfile.TemporaryDirectory() as temp:
            root = heroku_execution_run(Path(temp))
            self.assertFalse((root / "generation-infra.json").exists())
            self.assertFalse((root / "scripts/migrate-postgres.sh").exists())
            report = acceptance.accept(root, "heroku-to-aws")
            self.assertEqual("UNVERIFIED", report["verdict"], report["checks"])
            self.assertEqual("PASS", by_name(report, "required_outputs")["status"])
            self.assertEqual("PASS", by_name(report, "generated_artifacts")["status"])
            self.assertEqual("PASS", by_name(report, "rendered_report")["status"])
            self.assertEqual(["terraform"], [item["name"] for item in report["checks"]
                                             if item["status"] != "PASS"])

    def test_gcp_execution_still_requires_generation_plan(self):
        with tempfile.TemporaryDirectory() as temp:
            root = execution_run(Path(temp))
            (root / "generation-infra.json").unlink()
            report = acceptance.accept(root, "gcp-to-aws")
            self.assertIn("generation-infra.json", by_name(report, "required_outputs")["detail"])

    def test_heroku_postgres_design_requires_its_script(self):
        for service in (
            {"aws_service": "RDS PostgreSQL"},
            {"aws_service": "Aurora PostgreSQL"},
            {"aws_service": "RDS", "aws_config": {"engine": "postgres"}},
            {"aws_service": "Aurora", "aws_config": {"engine": "aurora-postgresql"}},
        ):
            with self.subTest(service=service), tempfile.TemporaryDirectory() as temp:
                root = heroku_execution_run(Path(temp))
                write_json(root / "aws-design.json", heroku_minimal_design([service]))
                report = acceptance.accept(root, "heroku-to-aws")
                result = by_name(report, "generated_artifacts")
                self.assertEqual("FAIL", result["status"])
                self.assertIn("postgres_script_missing", [item["rule"] for item in result["detail"]["findings"]])

    def test_non_postgres_designs_do_not_require_a_postgres_script(self):
        for service in (
            {"aws_service": "Fargate"},
            {"aws_service": "ElastiCache Valkey"},
            {"aws_service": "RDS MySQL"},
            {"aws_service": "RDS", "aws_config": {"engine": "mysql"}},
            {"aws_service": "Aurora", "aws_config": {"engine": "aurora-mysql"}},
        ):
            with self.subTest(service=service), tempfile.TemporaryDirectory() as temp:
                root = heroku_execution_run(Path(temp))
                write_json(root / "aws-design.json", heroku_minimal_design([service]))
                result = by_name(acceptance.accept(root, "heroku-to-aws"), "generated_artifacts")
                self.assertNotIn("postgres_script_missing", [item["rule"] for item in result["detail"]["findings"]])

    def test_heroku_eks_missing_conditional_artifacts_cannot_pass(self):
        for design in (
            {"services": [{"aws_service": "EKS"}]},
            {"services": [], "eks_cluster": {"node_group_type": "managed"}},
        ):
            with self.subTest(design=design), tempfile.TemporaryDirectory() as temp:
                root = heroku_execution_run(Path(temp))
                write_json(root / "aws-design.json", design)
                report = acceptance.accept(root, "heroku-to-aws")
                result = by_name(report, "conditional_outputs")
                self.assertEqual("FAIL", report["verdict"])
                self.assertEqual("FAIL", result["status"])
                self.assertEqual(["terraform/eks.tf", "kubernetes/namespace.yaml"],
                                 result["detail"]["missing"])
                self.assertTrue(any("*-deployment.yaml" in item
                                    for item in result["detail"]["errors"]))

    def test_heroku_eks_present_files_do_not_prove_resources_or_manifests(self):
        with tempfile.TemporaryDirectory() as temp:
            root = heroku_execution_run(Path(temp))
            write_json(root / "aws-design.json", {
                "services": [{"aws_service": "EKS"}],
                "eks_cluster": {"node_group_type": "managed"},
            })
            eks_outputs(root, "managed")
            (root / "terraform/eks.tf").write_text(
                '# resource "aws_eks_cluster" "main" {}\n'
                '/* resource "aws_eks_node_group" "general" {} */\n')
            result = by_name(acceptance.accept(root, "heroku-to-aws"), "conditional_outputs")
            self.assertEqual("FAIL", result["status"])
            self.assertEqual([], result["detail"]["missing"])
            self.assertTrue(any("aws_eks_cluster" in item for item in result["detail"]["errors"]))
            self.assertTrue(any("aws_eks_node_group" in item for item in result["detail"]["errors"]))
            (root / "kubernetes/namespace.yaml").write_text("")
            result = by_name(acceptance.accept(root, "heroku-to-aws"), "conditional_outputs")
            self.assertIn("kubernetes/namespace.yaml", result["detail"]["missing"])

    def test_heroku_eks_managed_and_self_managed_outputs_remain_unverified(self):
        for node_type in ("managed", "self-managed"):
            with self.subTest(node_type=node_type), tempfile.TemporaryDirectory() as temp:
                root = heroku_execution_run(Path(temp))
                design = heroku_minimal_design([
                    {"service_id": "eks:example:web", "aws_service": "EKS",
                     "source_resource_id": "formation:example:web", "heroku_app": "example",
                     "aws_config": {"region": "us-east-1", "namespace": "example", "deployment_name": "web",
                                    "process_type": "web", "node_group_type": node_type}}])
                design["eks_cluster"] = {"cluster_name": "heroku-migration-cluster",
                                         "node_group_type": node_type}
                write_json(root / "aws-design.json", design)
                eks_outputs(root, node_type)
                before = acceptance.file_hashes(root)
                report = acceptance.accept(root, "heroku-to-aws")
                result = by_name(report, "conditional_outputs")
                self.assertEqual("UNVERIFIED", result["status"], result)
                self.assertEqual([], result["detail"]["missing"])
                self.assertEqual([], result["detail"]["errors"])
                self.assertEqual("UNVERIFIED", report["verdict"], report["checks"])
                self.assertEqual(before, acceptance.file_hashes(root))

    def test_heroku_eks_node_group_must_match_selected_type(self):
        for selected, emitted in (("managed", "self-managed"), ("self-managed", "managed")):
            with self.subTest(selected=selected), tempfile.TemporaryDirectory() as temp:
                root = heroku_execution_run(Path(temp))
                write_json(root / "aws-design.json", {
                    "services": [{"aws_service": "EKS"}],
                    "eks_cluster": {"node_group_type": selected},
                })
                eks_outputs(root, emitted)
                result = by_name(acceptance.accept(root, "heroku-to-aws"), "conditional_outputs")
                self.assertEqual("FAIL", result["status"], result)
                self.assertTrue(result["detail"]["errors"])

    def test_heroku_redis_requires_nonempty_script_and_accepts_producer_template(self):
        with tempfile.TemporaryDirectory() as temp:
            root = heroku_execution_run(Path(temp))
            write_json(root / "aws-design.json", {
                "services": [{"aws_service": "ElastiCache Valkey"}],
            })
            path = root / "scripts/migrate-redis.sh"
            for exists in (False, True):
                if exists:
                    path.write_text("")
                result = by_name(acceptance.accept(root, "heroku-to-aws"), "conditional_outputs")
                self.assertEqual("FAIL", result["status"])
                self.assertEqual(["scripts/migrate-redis.sh"], result["detail"]["missing"])
            docs = (PLUGIN / "skills/heroku-to-aws/references/phases/generate/generate-docs-data.md").read_text()
            section = docs.split("Write to `$MIGRATION_DIR/scripts/migrate-redis.sh`:", 1)[1]
            path.write_text(section.split("```bash\n", 1)[1].split("\n```", 1)[0] + "\n")
            report = acceptance.accept(root, "heroku-to-aws")
            self.assertEqual("PASS", by_name(report, "conditional_outputs")["status"])
            self.assertEqual("PASS", by_name(report, "shell_syntax")["status"])

    def test_heroku_beanstalk_requires_selected_deploy_artifacts(self):
        github = [".github/workflows/deploy-eb.yml", ".github/workflows/promote.yml"]
        for method, artifacts in ((None, github), ("github_actions", github),
                                  ("codepipeline", ["terraform/pipeline.tf"]), ("manual", [])):
            with self.subTest(method=method), tempfile.TemporaryDirectory() as temp:
                root = heroku_execution_run(Path(temp))
                write_json(root / "aws-design.json", heroku_minimal_design([{"aws_service": "Elastic Beanstalk"}]))
                preferences = {"design_constraints": {}}
                if method:
                    preferences["design_constraints"]["eb_deploy_method"] = {"value": method}
                write_json(root / "preferences.json", preferences)
                result = by_name(acceptance.accept(root, "heroku-to-aws"), "conditional_outputs")
                self.assertEqual(["terraform/beanstalk.tf"] + artifacts, result["detail"]["missing"])
                (root / "terraform/beanstalk.tf").write_text(
                    'resource "aws_elastic_beanstalk_application" "example" { name = "example" }\n'
                    'resource "aws_elastic_beanstalk_environment" "example_worker" {\n'
                    '  name = "example-worker"\n'
                    '  application = aws_elastic_beanstalk_application.example.name\n'
                    '}\n')
                for artifact in artifacts:
                    path = root / artifact
                    path.parent.mkdir(parents=True, exist_ok=True)
                    if method == "codepipeline":
                        path.write_text('resource "aws_codepipeline" "example_deploy" { name = "example" }\n')
                    elif artifact.endswith("deploy-eb.yml"):
                        path.write_text(
                            "name: Deploy\non: push\njobs:\n  deploy:\n    runs-on: ubuntu-latest\n"
                            "    steps:\n      - uses: einaregilsson/beanstalk-deploy@v22\n")
                    else:
                        # The automatic workflow alone must not satisfy the GitHub Actions floor.
                        result = by_name(acceptance.accept(root, "heroku-to-aws"), "conditional_outputs")
                        self.assertEqual("FAIL", result["status"])
                        self.assertEqual([artifact], result["detail"]["missing"])
                        path.write_text(
                            "name: Promote\non: workflow_dispatch\njobs:\n  promote:\n"
                            "    runs-on: ubuntu-latest\n    environment: production\n"
                            "    steps:\n      - uses: einaregilsson/beanstalk-deploy@v22\n")
                report = acceptance.accept(root, "heroku-to-aws")
                result = by_name(report, "conditional_outputs")
                self.assertEqual("PASS", result["status"], result)
                self.assertEqual("PASS", by_name(report, "generated_artifacts")["status"])
                self.assertEqual("UNVERIFIED", report["verdict"], report["checks"])
                self.assertFalse((root / "terraform/pipeline.tf").exists() and
                                 (root / ".github/workflows/deploy-eb.yml").exists())

    def test_two_eb_apps_need_one_deploy_workflow_each(self):
        # With two or more Elastic Beanstalk apps the default workflow is one deploy-eb-<slug>.yml per app
        # (generate-terraform-beanstalk.md, EB name resolution); a single deploy-eb.yml cannot name two applications.
        workflow = ("name: Deploy\non: push\njobs:\n  deploy:\n    runs-on: ubuntu-latest\n"
                    "    steps:\n      - uses: einaregilsson/beanstalk-deploy@v22\n")
        design = {"services": [
            {"aws_service": "Elastic Beanstalk", "heroku_app": "shop-staging"},
            {"aws_service": "Elastic Beanstalk", "heroku_app": "shop-staging"},
            {"aws_service": "Elastic Beanstalk", "heroku_app": "shop-production"},
        ]}
        with tempfile.TemporaryDirectory() as temp:
            root = heroku_execution_run(Path(temp))
            write_json(root / "aws-design.json", design)
            write_json(root / "preferences.json", {"design_constraints": {}})
            (root / "terraform/beanstalk.tf").write_text("# Present\n")
            workflows = root / ".github/workflows"
            workflows.mkdir(parents=True, exist_ok=True)
            # none yet, and a lone deploy-eb.yml is not enough for two apps
            result = by_name(acceptance.accept(root, "heroku-to-aws"), "conditional_outputs")
            self.assertEqual("FAIL", result["status"])
            self.assertTrue(any("2 Elastic Beanstalk apps need one deploy workflow each, found 0" in e
                                for e in result["detail"]["errors"]), result["detail"])
            (workflows / "deploy-eb.yml").write_text(workflow)
            result = by_name(acceptance.accept(root, "heroku-to-aws"), "conditional_outputs")
            self.assertEqual("FAIL", result["status"], "the single shared file must not satisfy two apps")
            # one per app passes; one for only one of the two does not
            (workflows / "deploy-eb-shop-staging.yml").write_text(workflow)
            result = by_name(acceptance.accept(root, "heroku-to-aws"), "conditional_outputs")
            self.assertEqual("FAIL", result["status"])
            self.assertTrue(any("found 1" in e for e in result["detail"]["errors"]), result["detail"])
            (workflows / "deploy-eb-shop-production.yml").write_text(workflow)
            # promote.yml is required next to the per-app deploy workflows
            result = by_name(acceptance.accept(root, "heroku-to-aws"), "conditional_outputs")
            self.assertEqual("FAIL", result["status"])
            self.assertEqual([".github/workflows/promote.yml"], result["detail"]["missing"], result["detail"])
            (workflows / "promote.yml").write_text(workflow)
            result = by_name(acceptance.accept(root, "heroku-to-aws"), "conditional_outputs")
            self.assertEqual("PASS", result["status"], result)

    def test_one_eb_app_still_requires_exactly_deploy_eb_yml(self):
        workflow = ("name: Deploy\non: push\njobs:\n  deploy:\n    runs-on: ubuntu-latest\n"
                    "    steps:\n      - uses: einaregilsson/beanstalk-deploy@v22\n")
        with tempfile.TemporaryDirectory() as temp:
            root = heroku_execution_run(Path(temp))
            write_json(root / "aws-design.json", {"services": [
                {"aws_service": "Elastic Beanstalk", "heroku_app": "shop"},
                {"aws_service": "Elastic Beanstalk", "heroku_app": "shop"},
            ]})
            write_json(root / "preferences.json", {"design_constraints": {}})
            (root / "terraform/beanstalk.tf").write_text("# Present\n")
            result = by_name(acceptance.accept(root, "heroku-to-aws"), "conditional_outputs")
            self.assertEqual([".github/workflows/deploy-eb.yml", ".github/workflows/promote.yml"], result["detail"]["missing"])
            workflows = root / ".github/workflows"
            workflows.mkdir(parents=True, exist_ok=True)
            (workflows / "deploy-eb.yml").write_text(workflow)
            (workflows / "promote.yml").write_text(workflow)
            self.assertEqual("PASS", by_name(acceptance.accept(root, "heroku-to-aws"), "conditional_outputs")["status"])

    def test_unknown_eb_method_is_unverified_and_non_eb_design_is_unaffected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = heroku_execution_run(Path(temp))
            write_json(root / "preferences.json", {
                "design_constraints": {"eb_deploy_method": {"value": "other"}},
            })
            self.assertEqual("PASS", by_name(
                acceptance.accept(root, "heroku-to-aws"), "conditional_outputs")["status"])
            write_json(root / "aws-design.json", heroku_minimal_design([{"aws_service": "Elastic Beanstalk"}]))
            (root / "terraform/beanstalk.tf").write_text("# Present\n")
            result = by_name(acceptance.accept(root, "heroku-to-aws"), "conditional_outputs")
            self.assertEqual("UNVERIFIED", result["status"])

    def test_every_elasticache_engine_label_requires_the_redis_migration_script(self):
        # The default design emits "ElastiCache Valkey"; the Redis OSS exception emits
        # "ElastiCache Redis". Both need scripts/migrate-redis.sh, and a Valkey design
        # without it must FAIL rather than pass by a label mismatch.
        for label in ("ElastiCache Valkey", "ElastiCache Redis", "elasticache valkey"):
            with self.subTest(label=label), tempfile.TemporaryDirectory() as temp:
                root = heroku_execution_run(Path(temp))
                write_json(root / "aws-design.json", heroku_minimal_design([{"aws_service": label}]))
                result = by_name(acceptance.accept(root, "heroku-to-aws"), "conditional_outputs")
                self.assertEqual("FAIL", result["status"])
                self.assertIn("scripts/migrate-redis.sh", result["detail"]["missing"])

    def test_memcached_design_does_not_require_the_redis_migration_script(self):
        # Memcachier maps to ElastiCache Memcached — a different protocol; no Redis script.
        with tempfile.TemporaryDirectory() as temp:
            root = heroku_execution_run(Path(temp))
            write_json(root / "aws-design.json", heroku_minimal_design([{"aws_service": "ElastiCache Memcached"}]))
            result = by_name(acceptance.accept(root, "heroku-to-aws"), "conditional_outputs")
            self.assertNotIn("scripts/migrate-redis.sh", result["detail"].get("missing", []))

    def test_heroku_decision_does_not_require_execution_outputs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = heroku_decision_run(Path(temp))
            write_json(root / "aws-design.json", heroku_minimal_design([
                {"aws_service": "EKS"}, {"aws_service": "ElastiCache Valkey"},
                {"aws_service": "Elastic Beanstalk"}]))
            report = acceptance.accept(root, "heroku-to-aws")
            self.assertEqual("PASS", report["verdict"], report["checks"])
            self.assertNotIn("conditional_outputs", [item["name"] for item in report["checks"]])

    def test_heroku_off_contract_design_stub_fails_the_contract(self):
        # Before the heroku aws-design.json contract existed, {"services": [...]} passed
        # acceptance; it now fails on the published contract, not on a parse error.
        with tempfile.TemporaryDirectory() as temp:
            root = heroku_decision_run(Path(temp))
            write_json(root / "aws-design.json", {"services": [{"aws_service": "EKS"}]})
            report = acceptance.accept(root, "heroku-to-aws")
            self.assertEqual("FAIL", report["verdict"], report["checks"])
            self.assertEqual("FAIL", by_name(report, "artifact_contracts")["status"])

    def test_matching_owner_passes_wrong_owner_fails_and_absent_owner_is_unverified(self):
        with tempfile.TemporaryDirectory() as temp:
            root = decision_run(Path(temp))
            state = json.loads((root / ".phase-status.json").read_text())
            self.assertEqual("PASS", by_name(acceptance.accept(root, "gcp-to-aws"), "owning_skill")["status"])
            state["owning_skill"] = "HEROKU_TO_AWS"
            write_json(root / ".phase-status.json", state)
            report = acceptance.accept(root, "gcp-to-aws")
            self.assertEqual("FAIL", report["verdict"])
            self.assertEqual("FAIL", by_name(report, "owning_skill")["status"])
            del state["owning_skill"]
            write_json(root / ".phase-status.json", state)
            report = acceptance.accept(root, "gcp-to-aws")
            self.assertEqual("UNVERIFIED", report["verdict"], report["checks"])
            self.assertEqual("UNVERIFIED", by_name(report, "owning_skill")["status"])

    def test_heroku_malformed_design_fails_and_is_contract_covered(self):
        with tempfile.TemporaryDirectory() as temp:
            root = heroku_decision_run(Path(temp))
            (root / "aws-design.json").write_text("{ malformed")
            report = acceptance.accept(root, "heroku-to-aws")
            self.assertEqual("FAIL", report["verdict"])
            self.assertEqual("FAIL", by_name(report, "required_json_objects")["status"])
            coverage = by_name(report, "artifact_contracts")["detail"]["coverage_limitations"]
            # aws-design.json now has a published contract, so it must not be listed as uncovered.
            self.assertFalse(any(item["artifact"].endswith("aws-design.json") for item in coverage), coverage)

    def test_heroku_missing_metadata_is_unverified_but_explicit_null_is_valid(self):
        with tempfile.TemporaryDirectory() as temp:
            root = heroku_decision_run(Path(temp))
            inventory = json.loads((root / "heroku-resource-inventory.json").read_text())
            del inventory["apps"][0]["region"]
            del inventory["apps"][0]["stack"]
            write_json(root / "heroku-resource-inventory.json", inventory)
            report = acceptance.accept(root, "heroku-to-aws")
            self.assertEqual("UNVERIFIED", report["verdict"], report["checks"])
            inventory["apps"][0].update(region=None, stack=None)
            write_json(root / "heroku-resource-inventory.json", inventory)
            report = acceptance.accept(root, "heroku-to-aws")
            self.assertEqual("PASS", report["verdict"], report["checks"])

    def test_iac_compute_requires_a_matching_profile_without_overwriting_app_code(self):
        for resource_type in acceptance.IAC_COMPUTE_TYPES:
            with self.subTest(resource_type=resource_type):
                resource = {"type": resource_type, "name": "logical",
                            "address": f"{resource_type}.logical", "config": {"name": "service"}}
                inventory = {"resources": [resource]}
                self.assertEqual("FAIL", acceptance.discovery_facts(inventory, "gcp-to-aws")["status"])
                inventory["graviton_profile"] = [{"service_name": "logical"}]
                self.assertEqual("FAIL", acceptance.discovery_facts(inventory, "gcp-to-aws")["status"])
                for name in ("logical", resource["address"], "service"):
                    profile = {"service_name": name, "source": "app_code", "tier": "conditional",
                               "target_architecture": "arm64", "signals": [], "caveats": []}
                    inventory["graviton_profile"] = [profile]
                    before = json.dumps(inventory, sort_keys=True)
                    self.assertEqual("PASS", acceptance.discovery_facts(inventory, "gcp-to-aws")["status"])
                    self.assertEqual(before, json.dumps(inventory, sort_keys=True))

    def test_non_compute_and_billing_only_do_not_require_iac_profiles(self):
        for inventory in (
            {"resources": [{"type": "google_storage_bucket", "name": "assets"}]},
            {"metadata": {"discovery_sources": ["billing"]},
             "resources": [{"type": "google_compute_instance", "name": "vm"}]},
            {"resources": [{"type": "google_compute_instance", "name": "vm", "source": "billing"}]},
        ):
            with self.subTest(inventory=inventory):
                self.assertEqual("PASS", acceptance.discovery_facts(inventory, "gcp-to-aws")["status"])

    def test_live_only_profile_exemption_and_mixed_iac_obligation(self):
        live = {"type": "google_cloud_run_service", "name": "live", "source": "live"}
        merged = {"type": "google_cloud_run_service", "name": "merged", "source": "live+terraform"}
        for inventory in (
            {"metadata": {"discovery_sources": ["live"]},
             "resources": [{"type": "google_cloud_run_service", "name": "live"}]},
            {"metadata": {"discovery_sources": ["live", "terraform"]}, "resources": [live]},
        ):
            with self.subTest(inventory=inventory):
                self.assertEqual("PASS", acceptance.discovery_facts(inventory, "gcp-to-aws")["status"])
        inventory = {"metadata": {"discovery_sources": ["live", "terraform"]}, "resources": [live, merged]}
        self.assertEqual("FAIL", acceptance.discovery_facts(inventory, "gcp-to-aws")["status"])
        inventory["graviton_profile"] = [{
            "service_name": "merged", "source": "iac", "tier": "unknown",
            "target_architecture": "arm64", "signals": [], "caveats": [],
        }]
        self.assertEqual("PASS", acceptance.discovery_facts(inventory, "gcp-to-aws")["status"])
        inventory["metadata"]["discovery_sources"] = ["live"]
        inventory["graviton_profile"] = []
        self.assertEqual("FAIL", acceptance.discovery_facts(inventory, "gcp-to-aws")["status"])

    def test_heroku_eb_requires_workflow_only_for_selected_or_default_github(self):
        for method in (None, "github_actions", "manual", "codepipeline"):
            with self.subTest(method=method), tempfile.TemporaryDirectory() as temp:
                root = execution_run(Path(temp))
                write_json(root / "aws-design.json", {
                    "services": [{"aws_service": "Elastic Beanstalk"}],
                })
                preferences = {"design_constraints": {}}
                if method is not None:
                    preferences["design_constraints"]["eb_deploy_method"] = {"value": method}
                write_json(root / "preferences.json", preferences)
                report = acceptance.accept(root, "heroku-to-aws")
                check = by_name(report, "generated_artifacts")
                rules = [item["rule"] for item in check["detail"]["findings"]]
                self.assertEqual(method in (None, "github_actions"), "eb_deploy_missing" in rules)

    def test_supported_decision_pack_passes_real_validators_and_is_read_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root = decision_run(Path(temp))
            before = acceptance.file_hashes(root)
            report = acceptance.accept(root, "gcp-to-aws")
            self.assertEqual("PASS", report["verdict"], report["checks"])
            self.assertEqual("decision", report["scope"])
            self.assertEqual(before, acceptance.file_hashes(root))
            self.assertEqual("PASS", by_name(report, "rendered_report")["status"])

    def test_retained_execution_outputs_do_not_change_decision_scope(self):
        with tempfile.TemporaryDirectory() as temp:
            root = decision_run(Path(temp))
            (root / "terraform").mkdir()
            (root / "terraform/old.tf").write_text('module "legacy" { source = "./legacy" }\n')
            report = acceptance.accept(root, "gcp-to-aws")
            self.assertEqual("PASS", report["verdict"], report["checks"])
            self.assertNotIn("terraform", [item["name"] for item in report["checks"]])

    def test_completed_label_does_not_hide_missing_outputs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = execution_run(Path(temp))
            (root / "validation-report.json").unlink()
            report = acceptance.accept(root, "gcp-to-aws")
            self.assertEqual("FAIL", report["verdict"])
            self.assertIn("validation-report.json", by_name(report, "required_outputs")["detail"])
            self.assertEqual("FAIL", by_name(report, "runtime_report_contract")["status"])

    def test_fake_pass_report_does_not_hide_current_policy_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            root = execution_run(Path(temp))
            with (root / "terraform/main.tf").open("a") as stream:
                stream.write('resource "aws_db_instance" "database" { publicly_accessible = true }\n')
            report = acceptance.accept(root, "gcp-to-aws")
            self.assertEqual("FAIL", report["verdict"])
            self.assertEqual("PASS", by_name(report, "runtime_report_contract")["status"])
            self.assertEqual("FAIL", by_name(report, "terraform_policy")["status"])

    def test_valid_static_execution_never_claims_terraform_pass(self):
        with tempfile.TemporaryDirectory() as temp:
            root = execution_run(Path(temp))
            report = acceptance.accept(root, "gcp-to-aws")
            self.assertEqual("UNVERIFIED", report["verdict"], report["checks"])
            self.assertEqual("UNVERIFIED", by_name(report, "terraform")["status"])

    def test_bad_downloaded_estimate_shape_fails_current_schema(self):
        with tempfile.TemporaryDirectory() as temp:
            root = decision_run(Path(temp))
            estimate = json.loads((root / "estimation-infra.json").read_text())
            estimate["projected_costs"]["breakdown"] = [{"service": "S3", "monthly_cost": 1}]
            write_json(root / "estimation-infra.json", estimate)
            report = acceptance.accept(root, "gcp-to-aws")
            self.assertEqual("FAIL", by_name(report, "artifact_contracts")["status"])

    def test_fabricated_or_malformed_check_stamps_fail(self):
        with tempfile.TemporaryDirectory() as temp:
            root = execution_run(Path(temp))
            write_json(root / "artifact-validation-status.json", {"artifact_status": "done"})
            report = acceptance.accept(root, "gcp-to-aws")
            self.assertEqual("FAIL", by_name(report, "reported_check_contracts")["status"])

    def test_unresolved_workshop_is_not_a_completed_decision(self):
        route, errors = acceptance.lifecycle({
            "current_phase": "complete", "run_mode": "decide",
            "phases": {**{phase: "completed" for phase in acceptance.PHASES},
                       "workshop": "pending", "generate": "pending"},
        })
        self.assertEqual("decision", route)
        self.assertTrue(errors)

    def test_declined_feedback_is_not_a_blocker_and_legacy_state_is_unverified(self):
        with tempfile.TemporaryDirectory() as temp:
            root = decision_run(Path(temp))
            state = json.loads((root / ".phase-status.json").read_text())
            state["phases"]["feedback"] = "pending"
            write_json(root / ".phase-status.json", state)
            self.assertEqual("PASS", acceptance.accept(root, "gcp-to-aws")["verdict"])
            del state["run_mode"]
            write_json(root / ".phase-status.json", state)
            report = acceptance.accept(root, "gcp-to-aws")
            self.assertEqual("UNVERIFIED", by_name(report, "lifecycle")["status"])
            state["run_mode"] = "decide"
            del state["current_phase"]
            write_json(root / ".phase-status.json", state)
            report = acceptance.accept(root, "gcp-to-aws")
            self.assertEqual("UNVERIFIED", by_name(report, "lifecycle")["status"])

    def test_symlinks_are_rejected_before_validators(self):
        with tempfile.TemporaryDirectory() as temp:
            root = decision_run(Path(temp))
            (root / "outside").symlink_to(Path(temp))
            with self.assertRaisesRegex(ValueError, "Symlink"):
                acceptance.accept(root, "gcp-to-aws")

    def test_cli_rejects_outputs_inside_input(self):
        with tempfile.TemporaryDirectory() as temp:
            root = decision_run(Path(temp))
            with self.assertRaises(SystemExit) as caught:
                acceptance.main(["--run-dir", str(root), "--skill", "gcp-to-aws",
                                 "--output", str(root / "acceptance.json")])
            self.assertEqual(2, caught.exception.code)
            self.assertFalse((root / "acceptance.json").exists())

    def test_output_is_exclusive_and_machine_readable(self):
        with tempfile.TemporaryDirectory() as temp:
            root = decision_run(Path(temp))
            output = Path(temp) / "acceptance.json"
            self.assertEqual(0, acceptance.main([
                "--run-dir", str(root), "--skill", "gcp-to-aws", "--output", str(output),
            ]))
            self.assertEqual("PASS", json.loads(output.read_text())["verdict"])
            with self.assertRaises(SystemExit):
                acceptance.main(["--run-dir", str(root), "--skill", "gcp-to-aws", "--output", str(output)])

    def test_terraform_safety_allowlist_blocks_untrusted_providers_and_modules(self):
        policy = acceptance.load_module("_test_accept_policy", acceptance.TF_SCRIPTS / "validate-terraform-policy.py")
        for extra in (
            'module "remote" { source = "git::https://example.invalid/module" }',
            'data "external" "run" { program = ["bash", "evil.sh"] }',
            'terraform { required_providers { "evil" = { source = "example/evil" } } }',
            'terraform { required_providers { evil = "example/evil" } }',
            'terraform { required_providers /* comment */ { evil = { source = "example/evil" } } }',
            'module /* comment */ "local" { source = "/tmp/untrusted" }',
            'locals { token = file("/private/credential") }',
            'locals { token = file /* comment */ ("/private/credential") }',
        ):
            with self.subTest(extra=extra), tempfile.TemporaryDirectory() as temp:
                root = execution_run(Path(temp))
                with (root / "terraform/main.tf").open("a") as stream:
                    stream.write(extra + "\n")
                with patch.object(acceptance, "command") as run:
                    result = acceptance.terraform_checks(root, Path("/trusted/terraform"), policy)
                self.assertEqual("UNVERIFIED", result["status"])
                run.assert_not_called()

    def test_terraform_runs_only_bounded_commands_in_copy_with_clean_environment(self):
        policy = acceptance.load_module("_test_accept_policy_copy", acceptance.TF_SCRIPTS / "validate-terraform-policy.py")
        with tempfile.TemporaryDirectory() as temp:
            root = execution_run(Path(temp))
            before = acceptance.file_hashes(root)
            seen = []

            def run(args, cwd, env, timeout=180):
                seen.append(args[1])
                self.assertNotEqual(root / "terraform", cwd)
                self.assertEqual(before["terraform/main.tf"],
                                 acceptance.hashlib.sha256((cwd / "main.tf").read_bytes()).hexdigest())
                self.assertNotIn("AWS_ACCESS_KEY_ID", env)
                self.assertNotIn("TF_CLI_ARGS", env)
                self.assertNotIn("BASH_ENV", env)
                payload = {"terraform_version": "1.13.5"} if args[1] == "version" else {
                    "valid": True, "error_count": 0,
                }
                return {"argv": args, "returncode": 0, "stdout": json.dumps(payload), "stderr": ""}

            with patch.object(acceptance, "command", side_effect=run):
                result = acceptance.terraform_checks(root, Path("/trusted/terraform"), policy)
            self.assertEqual("PASS", result["status"])
            self.assertEqual(["version", "fmt", "init", "validate"], seen)
            self.assertEqual(before, acceptance.file_hashes(root))

    def test_wrong_executable_cannot_claim_terraform_pass(self):
        policy = acceptance.load_module("_test_wrong_binary", acceptance.TF_SCRIPTS / "validate-terraform-policy.py")
        with tempfile.TemporaryDirectory() as temp:
            root = execution_run(Path(temp))
            with patch.object(acceptance, "command", return_value={
                "returncode": 0, "stdout": "", "stderr": "",
            }):
                report = acceptance.terraform_checks(root, Path("/bin/true"), policy)
            self.assertEqual("UNVERIFIED", report["status"])

    def test_runtime_report_rejects_noncanonical_or_wrong_types(self):
        with tempfile.TemporaryDirectory() as temp:
            root = execution_run(Path(temp))
            report = json.loads((root / "validation-report.json").read_text())
            report["status"] = {"claimed": "passed"}
            report["attempts"] = True
            self.assertTrue(acceptance.validation_report_errors(report))

    def test_runtime_report_rejects_unstructured_diagnostics(self):
        with tempfile.TemporaryDirectory() as temp:
            root = execution_run(Path(temp))
            report = json.loads((root / "validation-report.json").read_text())
            report["errors_found"] = ["all good"]
            self.assertIn("errors_found[0] must be an object",
                          acceptance.validation_report_errors(report))

    def test_checker_failure_is_an_unverified_json_verdict(self):
        with tempfile.TemporaryDirectory() as temp:
            root = decision_run(Path(temp))
            output = Path(temp) / "acceptance.json"
            with patch.object(acceptance, "accept", side_effect=RuntimeError("checker did not run")):
                code = acceptance.main(["--run-dir", str(root), "--skill", "gcp-to-aws",
                                        "--output", str(output)])
            self.assertEqual(2, code)
            self.assertEqual("UNVERIFIED", json.loads(output.read_text())["verdict"])

def render_execution_run(parent: Path) -> Path:
    """The committed render acceptance fixture, derived from the skill's Generate golden."""
    root = parent / "after-generate"
    shutil.copytree(PLUGIN / "fixtures/render-generate/after-generate", root)
    return root


def render_decision_run(parent: Path) -> Path:
    """A render 'Done for now' terminal: run_mode decide, Generate pending, no generated files."""
    root = render_execution_run(parent)
    state = json.loads((root / ".phase-status.json").read_text())
    state["run_mode"] = "decide"
    state["phases"]["generate"] = "pending"
    write_json(root / ".phase-status.json", state)
    for name in ("MIGRATION_GUIDE.md", "README.md", "migration-report.html",
                 "generation-warnings.json", "validation-report.json"):
        (root / name).unlink()
    shutil.rmtree(root / "terraform")
    shutil.rmtree(root / "scripts")
    return root


class RenderAcceptanceTests(unittest.TestCase):
    def test_fixture_is_the_derivation_of_the_render_golden(self):
        import subprocess
        import sys

        result = subprocess.run(  # nosec B603 — committed script, list args
            [sys.executable, str(PLUGIN / "fixtures/render-generate/derive_from_golden.py"), "--check"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_render_execution_fixture_passes_every_check_except_the_terraform_opt_in(self):
        with tempfile.TemporaryDirectory() as temp:
            report = acceptance.accept(render_execution_run(Path(temp)), "render-to-aws")
            self.assertEqual("execution", report["scope"])
            self.assertEqual(["terraform"], [item["name"] for item in report["checks"]
                                             if item["status"] != "PASS"], report["checks"])
            names = [item["name"] for item in report["checks"]]
            self.assertIn("render_accounting", names)
            self.assertNotIn("discovery_facts", names)
            self.assertNotIn("generated_artifacts", names)
            self.assertEqual({"shared", "render"}, set(by_name(report, "rendered_report")["detail"]))
            self.assertTrue(any("render-to-aws: generated-artifact shape rules" in item
                                for item in report["limitations"]))
            self.assertIn("skills/render-to-aws/scripts/validate-render-migration-report.py",
                          report["checker_sha256"])

    def test_render_execution_requires_the_scripts_directory_and_each_helper(self):
        helpers = ("promote-image.sh", "migrate-postgres.sh", "migrate-disk.sh")
        for helper in helpers:
            with self.subTest(removed=helper), tempfile.TemporaryDirectory() as temp:
                root = render_execution_run(Path(temp))
                (root / "scripts" / helper).unlink()
                detail = by_name(acceptance.accept(root, "render-to-aws"), "required_outputs")
                self.assertEqual("FAIL", detail["status"])
                self.assertIn("scripts/" + helper, detail["detail"])
        with tempfile.TemporaryDirectory() as temp:
            root = render_execution_run(Path(temp))
            shutil.rmtree(root / "scripts")
            detail = by_name(acceptance.accept(root, "render-to-aws"), "required_outputs")
            self.assertEqual("FAIL", detail["status"])
            self.assertIn("scripts/", detail["detail"])
    def test_render_design_must_account_for_exactly_the_inventory_resources(self):
        with tempfile.TemporaryDirectory() as temp:
            root = render_execution_run(Path(temp))
            inventory = json.loads((root / "render-resource-inventory.json").read_text())
            extra = dict(inventory["resources"][0], id="rr-" + "f" * 24, name="orphan")
            inventory["resources"].append(extra)
            inventory["accounting"]["resource_count"] += 1
            inventory["accounting"]["accounted_resource_ids"].append(extra["id"])
            write_json(root / "render-resource-inventory.json", inventory)
            detail = by_name(acceptance.accept(root, "render-to-aws"), "render_accounting")
            self.assertEqual("FAIL", detail["status"])
            self.assertTrue(any("mappings must cover exactly" in error for error in detail["detail"]["errors"]))
            self.assertTrue(any("inventory_fingerprint" in error for error in detail["detail"]["errors"]))

    def test_render_accounting_names_malformed_shapes_instead_of_crashing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = render_execution_run(Path(temp))
            inventory = json.loads((root / "render-resource-inventory.json").read_text())
            inventory["accounting"] = ["not", "an", "object"]
            write_json(root / "render-resource-inventory.json", inventory)
            detail = by_name(acceptance.accept(root, "render-to-aws"), "render_accounting")
            self.assertEqual("FAIL", detail["status"])
            self.assertEqual(["accounting must be an object"], detail["detail"]["errors"])
            inventory["accounting"] = {"resource_count": "15", "accounted_resource_ids": "rr-x"}
            write_json(root / "render-resource-inventory.json", inventory)
            design = json.loads((root / "aws-design.json").read_text())
            design["mappings"] = {"rr-x": {}}
            write_json(root / "aws-design.json", design)
            detail = by_name(acceptance.accept(root, "render-to-aws"), "render_accounting")
            self.assertEqual("FAIL", detail["status"])
            for fragment in ("accounting.resource_count", "accounted_resource_ids", "mappings must cover"):
                self.assertTrue(any(fragment in error for error in detail["detail"]["errors"]), fragment)

    def test_render_fingerprint_is_the_digest_of_the_inventory_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = render_execution_run(Path(temp))
            # Same object, different bytes: the fingerprint rule is about the exact file.
            inventory = json.loads((root / "render-resource-inventory.json").read_text())
            (root / "render-resource-inventory.json").write_text(json.dumps(inventory, indent=2))
            detail = by_name(acceptance.accept(root, "render-to-aws"), "render_accounting")
            self.assertEqual("FAIL", detail["status"])
            self.assertEqual(2, sum("inventory_fingerprint" in error for error in detail["detail"]["errors"]))

    def test_render_validation_report_follows_its_own_contract(self):
        with tempfile.TemporaryDirectory() as temp:
            root = render_execution_run(Path(temp))
            path = root / "validation-report.json"
            value = json.loads(path.read_text())
            value["checks"]["policy"]["policy_status"] = "POLICY_FAIL"
            write_json(path, value)
            detail = by_name(acceptance.accept(root, "render-to-aws"), "runtime_report_contract")
            self.assertEqual("FAIL", detail["status"])
            self.assertIn("checks.policy.policy_status must be POLICY_OK", detail["detail"])
            value["checks"]["policy"]["policy_status"] = "POLICY_OK"
            value["status"] = "passed_degraded_offline"
            value["offline_fallback_used"] = True
            value["checks"]["terraform_init"]["status"] = "provider_registry_unavailable"
            write_json(path, value)
            self.assertEqual("PASS", by_name(acceptance.accept(root, "render-to-aws"),
                                             "runtime_report_contract")["status"])
            value["offline_fallback_used"] = False
            write_json(path, value)
            detail = by_name(acceptance.accept(root, "render-to-aws"), "runtime_report_contract")
            self.assertIn("offline_fallback_used must be true exactly for passed_degraded_offline", detail["detail"])
            # The shared v2 checker's vocabulary (attempts, errors_found, ...) is never demanded of render.
            self.assertFalse(any("attempts" in error for error in detail["detail"]))
            # schema-validation-report.json requires evidence and an array of violations.
            value["offline_fallback_used"] = True
            value["checks"]["policy"]["violations"] = None
            value["checks"]["secret_scan"].pop("evidence")
            write_json(path, value)
            detail = by_name(acceptance.accept(root, "render-to-aws"), "runtime_report_contract")
            self.assertEqual("FAIL", detail["status"])
            self.assertTrue(any("violations must be an empty array" in error for error in detail["detail"]))
            self.assertTrue(any("secret_scan.evidence" in error for error in detail["detail"]))

    def test_render_validation_report_rejects_keys_the_schema_rejects(self):
        with tempfile.TemporaryDirectory() as temp:
            root = render_execution_run(Path(temp))
            path = root / "validation-report.json"
            value = json.loads(path.read_text())
            value["checks"]["terraform_fmt"]["status_override"] = "user_continue"
            value["unexpected"] = True
            value["timestamp"] = "yesterday"
            value["checks"]["secret_scan"]["evidence"] = "x" * 301
            write_json(path, value)
            detail = by_name(acceptance.accept(root, "render-to-aws"), "runtime_report_contract")
            self.assertEqual("FAIL", detail["status"])
            blob = "\n".join(detail["detail"])
            self.assertIn("status_override", blob)
            self.assertIn("unexpected", blob)
            self.assertIn("date-time", blob)
            self.assertIn("300", blob)

    def test_a_real_report_failure_stays_fail_when_the_addon_cannot_import(self):
        with tempfile.TemporaryDirectory() as temp:
            root = render_execution_run(Path(temp))
            report = (root / "migration-report.html").read_text(encoding="utf-8")
            (root / "migration-report.html").write_text(
                report.replace('id="what-if-scenarios"', 'id="removed"', 1), encoding="utf-8")
            real = acceptance.command

            def addon_missing(args, cwd, env, timeout=180):
                if any(str(arg).endswith("validate-render-migration-report.py") for arg in args):
                    return {"argv": args, "returncode": 1, "stdout": "",
                            "stderr": "ModuleNotFoundError: No module named 'jsonschema'\n"}
                return real(args, cwd, env, timeout)

            with patch.object(acceptance, "command", addon_missing):
                detail = by_name(acceptance.accept(root, "render-to-aws"), "rendered_report")
            self.assertEqual("FAIL", detail["status"])
            self.assertNotEqual(0, detail["detail"]["shared"]["returncode"])
            self.assertIn("ModuleNotFoundError", detail["detail"]["render"]["stderr"])

    def test_render_always_emitted_terraform_files_and_report_are_required(self):
        with tempfile.TemporaryDirectory() as temp:
            root = render_execution_run(Path(temp))
            (root / "terraform/baseline.tf").unlink()
            (root / "generation-warnings.json").unlink()
            detail = by_name(acceptance.accept(root, "render-to-aws"), "required_outputs")["detail"]
            self.assertIn("terraform/baseline.tf", detail)
            self.assertIn("generation-warnings.json", detail)
            self.assertNotIn("artifact-validation-status.json", detail)

    def test_render_report_gate_is_two_commands_and_both_must_pass(self):
        with tempfile.TemporaryDirectory() as temp:
            root = render_execution_run(Path(temp))
            ledger = json.loads((root / "generation-warnings.json").read_text())
            ledger["accounting"]["source_resource_ids"].reverse()
            write_json(root / "generation-warnings.json", ledger)
            detail = by_name(acceptance.accept(root, "render-to-aws"), "rendered_report")
            self.assertEqual("FAIL", detail["status"])
            self.assertEqual(0, detail["detail"]["shared"]["returncode"])
            self.assertNotEqual(0, detail["detail"]["render"]["returncode"])

    def test_render_decision_scope_has_no_decision_pack(self):
        with tempfile.TemporaryDirectory() as temp:
            report = acceptance.accept(render_decision_run(Path(temp)), "render-to-aws")
            self.assertEqual("decision", report["scope"])
            self.assertEqual("PASS", report["verdict"], report["checks"])
            names = [item["name"] for item in report["checks"]]
            self.assertNotIn("rendered_report", names)
            self.assertNotIn("DECISION.md", by_name(report, "required_outputs")["detail"])

    def test_render_owner_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            root = render_execution_run(Path(temp))
            report = acceptance.accept(root, "heroku-to-aws")
            self.assertEqual("FAIL", by_name(report, "owning_skill")["status"])
            self.assertIn("heroku-resource-inventory.json", by_name(report, "required_outputs")["detail"])


if __name__ == "__main__":
    unittest.main()
