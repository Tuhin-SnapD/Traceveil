from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from traceveil.engine import run_audit  # noqa: E402
from traceveil.reports import (  # noqa: E402
    diff_reports,
    export_csv,
    export_html,
    simulate_policies,
    validate_workspace,
)
from traceveil.server import create_server  # noqa: E402


class FeatureAndUiTests(unittest.TestCase):
    def _copy_minimal(self, dest: Path) -> Path:
        workspace = dest / "minimal"
        shutil.copytree(ROOT / "examples" / "minimal", workspace)
        return workspace

    def test_analytics_risk_scoring_and_exports(self) -> None:
        with tempfile.TemporaryDirectory(prefix="traceveil-feat-") as tmp:
            workspace = self._copy_minimal(Path(tmp))
            report = run_audit(workspace, write_output=False)

            self.assertIn("analytics", report)
            self.assertIn("manifest_summary", report)
            self.assertEqual(report["manifest_summary"]["total_sources"], 1)
            self.assertEqual(report["analytics"]["findings_by_kind"]["DATA_REMAINS"], 1)
            self.assertEqual(report["analytics"]["severity_counts"]["CRITICAL"], 1)

            req1 = report["results"][0]
            self.assertEqual(req1["severity"], "CRITICAL")
            self.assertEqual(req1["risk_score"], 90)
            self.assertIn("account-api", req1["systems_touched"])
            self.assertTrue(req1["resolved_identifiers"])

            csv_text = export_csv(report)
            self.assertIn("request_id,subject_id,decision,severity,risk_score", csv_text)
            self.assertIn("req-1001,person-001,ACTION_REQUIRED,CRITICAL,90", csv_text)

            html_text = export_html(report)
            self.assertIn("Traceveil Deletion Audit Report", html_text)
            self.assertIn("req-1001", html_text)

    def test_validate_workspace_and_policy_simulation_and_diff(self) -> None:
        with tempfile.TemporaryDirectory(prefix="traceveil-sim-") as tmp:
            workspace = self._copy_minimal(Path(tmp))
            validation = validate_workspace(workspace)
            self.assertTrue(validation["valid"])
            self.assertEqual(validation["stats"]["requests"], 2)

            # Policy simulation changing customer_profile from DELETE to RETAIN with all profile fields allowed
            sim = simulate_policies(
                workspace,
                [
                    {
                        "category": "customer_profile",
                        "required_action": "RETAIN",
                        "allowed_fields": "subject_id;email;phone;full_name",
                    }
                ],
            )
            self.assertEqual(sim["baseline_summary"]["action_required"], 1)
            self.assertEqual(sim["diff"]["baseline_workspace"], "minimal")
            self.assertEqual(sim["diff"]["transitions"][0]["from_findings"], 3)
            self.assertEqual(sim["diff"]["transitions"][0]["to_findings"], 2)

            # Direct diff_reports verification
            baseline = run_audit(workspace, write_output=False)
            identical = diff_reports(baseline, baseline)
            self.assertEqual(identical["changed_count"], 0)

    def test_cli_validate_export_formats_and_diff(self) -> None:
        with tempfile.TemporaryDirectory(prefix="traceveil-cli-") as tmp:
            temp = Path(tmp)
            workspace = self._copy_minimal(temp)
            env = os.environ.copy()
            env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")

            val_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "traceveil",
                    "validate",
                    "--workspace",
                    str(workspace),
                    "--json",
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(val_proc.returncode, 0, val_proc.stderr)
            self.assertTrue(json.loads(val_proc.stdout)["valid"])

            csv_out = temp / "out.csv"
            csv_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "traceveil",
                    "audit",
                    "--workspace",
                    str(workspace),
                    "--format",
                    "csv",
                    "--output",
                    str(csv_out),
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(csv_proc.returncode, 0, csv_proc.stderr)
            self.assertIn("req-1001", csv_out.read_text(encoding="utf-8"))

            html_out = temp / "out.html"
            html_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "traceveil",
                    "audit",
                    "--workspace",
                    str(workspace),
                    "--format",
                    "html",
                    "--output",
                    str(html_out),
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(html_proc.returncode, 0, html_proc.stderr)
            self.assertIn("<html", html_out.read_text(encoding="utf-8"))

            r1 = temp / "r1.json"
            r2 = temp / "r2.json"
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "traceveil",
                    "audit",
                    "--workspace",
                    str(workspace),
                    "--output",
                    str(r1),
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            shutil.copy2(r1, r2)
            diff_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "traceveil",
                    "diff",
                    "--baseline",
                    str(r1),
                    "--current",
                    str(r2),
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(diff_proc.returncode, 0, diff_proc.stderr)
            self.assertIn("Changed requests: 0", diff_proc.stdout)

    def test_web_ui_server_endpoints_and_path_safety(self) -> None:
        with tempfile.TemporaryDirectory(prefix="traceveil-ui-") as tmp:
            workspace = self._copy_minimal(Path(tmp))
            server = create_server("127.0.0.1", 0, workspace=workspace, search_root=ROOT)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                html_body = urllib.request.urlopen(f"{base}/").read().decode("utf-8")
                self.assertIn("Traceveil", html_body)

                health = json.loads(
                    urllib.request.urlopen(f"{base}/api/health").read().decode("utf-8")
                )
                self.assertEqual(health["status"], "ok")

                audit = json.loads(
                    urllib.request.urlopen(f"{base}/api/audit").read().decode("utf-8")
                )
                self.assertEqual(audit["report"]["summary"]["requests"], 2)

                preview_url = f"{base}/api/evidence/preview?workspace={urllib.parse.quote(str(workspace))}&evidence_id=snapshot-2026-03-04"
                preview = json.loads(urllib.request.urlopen(preview_url).read().decode("utf-8"))
                self.assertEqual(preview["kind"], "text")
                self.assertIn("profile-001", preview["content"])

                # Simulate policy over POST
                sim_req = urllib.request.Request(
                    f"{base}/api/policy/simulate",
                    data=json.dumps(
                        {
                            "workspace": str(workspace),
                            "rules": [
                                {
                                    "category": "customer_profile",
                                    "required_action": "RETAIN",
                                    "allowed_fields": "subject_id",
                                }
                            ],
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                sim_resp = json.loads(urllib.request.urlopen(sim_req).read().decode("utf-8"))
                self.assertIn("simulated_summary", sim_resp)

                # Exports
                csv_export = urllib.request.urlopen(f"{base}/api/export/csv").read().decode("utf-8")
                self.assertIn("req-1001", csv_export)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
