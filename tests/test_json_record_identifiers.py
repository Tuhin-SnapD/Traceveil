from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from traceveil.engine import run_audit  # noqa: E402
from traceveil.readers import read_evidence_with_status  # noqa: E402

SOURCE_ID = "extra-records"


class JsonRecordIdentifierTests(unittest.TestCase):
    def _workspace(self, temporary: str, records: list[dict]) -> Path:
        workspace = Path(temporary) / "workspace"
        shutil.copytree(ROOT / "examples" / "minimal", workspace)
        (workspace / "evidence" / "extra.json").write_text(
            json.dumps(records), encoding="utf-8"
        )
        with (workspace / "manifest.csv").open("a", encoding="utf-8") as stream:
            stream.write(
                f"{SOURCE_ID},evidence/extra.json,crm,2026-03-04T11:30:00Z\n"
            )
        return workspace

    def _manifest(self) -> dict[str, str]:
        return {
            "evidence_id": SOURCE_ID,
            "path": "evidence/extra.json",
            "system_id": "crm",
        }

    def test_record_id_and_id_exports_are_loaded(self) -> None:
        records = [
            {"record_id": "rec-1", "email": "alice@example.test", "category": "profile"},
            {"id": "rec-2", "email": "bob@example.test", "category": "profile"},
        ]
        with tempfile.TemporaryDirectory(prefix="traceveil-json-") as temporary:
            loaded, meta = read_evidence_with_status(
                self._manifest(), self._workspace(temporary, records)
            )
            self.assertEqual(meta["status"], "ok")
            self.assertEqual(meta["record_count"], 2)
            self.assertEqual(
                [record.get("record_id") for record in loaded], ["rec-1", None]
            )
            self.assertEqual([record.get("id") for record in loaded], [None, "rec-2"])

    def test_record_id_export_is_matched_and_audited(self) -> None:
        records = [
            {
                "record_id": "rec-1",
                "system_id": "account-api",
                "category": "customer_profile",
                "state": "ABSENT",
                "subject_id": "person-001",
                "email": "ava.chen@example.test",
            },
            {
                "id": "rec-2",
                "system_id": "account-api",
                "category": "customer_profile",
                "state": "ABSENT",
                "subject_id": "person-001",
                "email": "ava.chen@example.test",
            },
        ]
        with tempfile.TemporaryDirectory(prefix="traceveil-json-") as temporary:
            workspace = self._workspace(temporary, records)
            report = run_audit(workspace, write_output=False)
            source = next(
                item
                for item in report["manifest_summary"]["sources"]
                if item["evidence_id"] == SOURCE_ID
            )
            self.assertEqual(source["status"], "ok")
            self.assertEqual(source["record_count"], 2)
            matched = [
                record["resource_id"]
                for result in report["results"]
                for record in result.get("matched_records", [])
            ]
            self.assertIn("rec-1", matched)
            self.assertIn("rec-2", matched)

    def test_unidentified_json_records_are_kept_with_warning(self) -> None:
        records = [
            {"email": "ava.chen@example.test", "category": "customer_profile", "state": "ABSENT"}
        ]
        with tempfile.TemporaryDirectory(prefix="traceveil-json-") as temporary:
            loaded, meta = read_evidence_with_status(
                self._manifest(), self._workspace(temporary, records)
            )
            self.assertEqual(meta["record_count"], 1)
            self.assertEqual(meta["status"], "warning")
            self.assertIn("identifier", meta["warning"])
            self.assertEqual(len(loaded), 1)


if __name__ == "__main__":
    unittest.main()
