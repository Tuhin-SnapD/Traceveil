from __future__ import annotations

import csv
import json
import logging
import os
import re
import shutil
import sqlite3
from collections.abc import Iterable
from pathlib import Path
from typing import Any

logger = logging.getLogger("traceveil.ingest")

RECORD_IDENTIFIER_KEYS = ("resource_id", "id", "record_id", "customer_id", "account_id")
_UNIDENTIFIED_RECORD = "_unidentified_record"


def read_csv(path: Path, delimiter: str = ",") -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream, delimiter=delimiter))


def _json_records(
    value: Any, context: dict[str, Any] | None = None, in_collection: bool = False
) -> Iterable[dict[str, Any]]:
    context = context or {}
    if isinstance(value, dict):
        inherited = dict(context)
        for key in (
            "system",
            "system_id",
            "data_store",
            "category",
            "data_category",
            "captured_at",
            "observed_at",
        ):
            if key in value:
                inherited[key] = value[key]
        if any(value.get(key) for key in RECORD_IDENTIFIER_KEYS):
            yield {**inherited, **value}
        elif in_collection and not any(isinstance(item, (dict, list)) for item in value.values()):
            yield {**inherited, **value, _UNIDENTIFIED_RECORD: True}
        for child in value.values():
            yield from _json_records(child, inherited)
    elif isinstance(value, list):
        for child in value:
            yield from _json_records(child, context, in_collection=True)


def _decode_json_columns(record: dict[str, Any]) -> dict[str, Any]:
    decoded = dict(record)
    for key, value in list(record.items()):
        if not isinstance(value, str) or not value.lstrip().startswith(("{", "[")):
            continue
        try:
            decoded[key] = json.loads(value)
        except json.JSONDecodeError:
            continue
    return decoded


def _parse_log_line(line: str) -> dict[str, Any]:
    record: dict[str, Any] = {"_text": line.strip()}
    timestamp = re.match(r"^(\d{4}-\d\d-\d\dT[^\s]+)", line.strip())
    if timestamp:
        record["event_time"] = timestamp.group(1)
    payload = re.search(r"\s(\{.*\})\s*$", line.strip())
    if payload:
        try:
            obj = json.loads(payload.group(1))
            if isinstance(obj, dict):
                record.update(obj)
                if obj.get("subject_ref") and not obj.get("subject_id"):
                    record["subject_id"] = obj["subject_ref"]
                return record
        except json.JSONDecodeError:
            pass
    for match in re.finditer(r'([A-Za-z_][\w.-]*)=(?:"([^"]*)"|\'([^\']*)\'|([^\s]+))', line):
        key = match.group(1)
        value = next((part for part in match.groups()[1:] if part is not None), "")
        if value.casefold() == "null":
            parsed: Any = None
        elif value.casefold() in {"true", "false"}:
            parsed = value.casefold() == "true"
        else:
            parsed = value
        record[key] = parsed
    if record.get("subject_ref") and not record.get("subject_id"):
        record["subject_id"] = record["subject_ref"]
    return record


def _read_sql(path: Path) -> list[dict[str, Any]]:
    connection = sqlite3.connect(":memory:")
    try:
        connection.executescript(path.read_text(encoding="utf-8-sig", errors="replace"))
        output: list[dict[str, Any]] = []
        tables = connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        for (table,) in tables:
            cursor = connection.execute(f'SELECT * FROM "{table.replace(chr(34), chr(34) * 2)}"')
            names = [column[0] for column in cursor.description or ()]
            for row in cursor:
                record = _decode_json_columns(dict(zip(names, row)))
                record.setdefault("category", record.get("data_category") or table)
                output.append(record)
        return output
    finally:
        connection.close()


def resolve_tesseract_cmd() -> str | None:
    """Return the Tesseract executable path if present on PATH or standard Windows locations."""
    found = shutil.which("tesseract")
    if found:
        return found
    if os.name != "nt":
        return None
    roots = [
        os.environ.get("LOCALAPPDATA", ""),
        os.environ.get("ProgramFiles", ""),
        os.environ.get("ProgramFiles(x86)", ""),
    ]
    for root in roots:
        if not root:
            continue
        for suffix in ("Programs\\Tesseract-OCR\\tesseract.exe", "Tesseract-OCR\\tesseract.exe"):
            candidate = Path(root) / suffix
            if candidate.is_file():
                return str(candidate)
    return None


def _configure_tesseract(pytesseract_module: Any) -> None:
    """Resolve Tesseract executable from standard Windows locations when absent from PATH."""
    current = getattr(pytesseract_module.pytesseract, "tesseract_cmd", "tesseract")
    if current != "tesseract" or shutil.which("tesseract") is not None:
        return
    resolved = resolve_tesseract_cmd()
    if resolved:
        pytesseract_module.pytesseract.tesseract_cmd = resolved


def get_capabilities() -> dict[str, Any]:
    """Report optional extractor availability for PDF and OCR evidence sources."""
    pypdf_available = False
    pillow_available = False
    pytesseract_available = False
    try:
        import pypdf  # noqa: F401

        pypdf_available = True
    except ImportError:
        pass
    try:
        from PIL import Image  # noqa: F401

        pillow_available = True
    except ImportError:
        pass
    try:
        import pytesseract  # noqa: F401

        pytesseract_available = True
    except ImportError:
        pass
    tesseract_path = resolve_tesseract_cmd()
    return {
        "pdf": pypdf_available,
        "pillow": pillow_available,
        "pytesseract": pytesseract_available,
        "tesseract_path": tesseract_path,
        "ocr": pillow_available and pytesseract_available and bool(tesseract_path),
    }


def read_evidence_with_status(
    manifest: dict[str, str], workspace: Path
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    evidence_id = manifest["evidence_id"]
    relative_path = Path(manifest["path"])
    path = (workspace / relative_path).resolve()
    workspace_resolved = workspace.resolve()
    suffix = path.suffix.casefold()
    meta: dict[str, Any] = {
        "evidence_id": evidence_id,
        "path": manifest["path"],
        "system_id": manifest.get("system_id", "unknown"),
        "captured_at": manifest.get("captured_at", ""),
        "format": suffix.lstrip(".") or "unknown",
        "status": "ok",
        "record_count": 0,
        "warning": "",
    }
    if workspace_resolved not in path.parents and path != workspace_resolved:
        warning = f"Skipping evidence path outside workspace: {relative_path}"
        logger.warning(warning)
        meta["status"] = "outside_workspace"
        meta["warning"] = warning
        return [], meta
    if not path.is_file():
        warning = f"Evidence file is missing: {relative_path}"
        logger.warning(warning)
        meta["status"] = "missing"
        meta["warning"] = warning
        return [], meta

    records: list[dict[str, Any]] = []
    try:
        if suffix == ".csv":
            records = read_csv(path)
        elif suffix == ".tsv":
            records = read_csv(path, "\t")
        elif suffix in {".json", ".jsonl", ".ndjson"}:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            if suffix in {".jsonl", ".ndjson"}:
                for line in text.splitlines():
                    if line.strip():
                        try:
                            records.extend(_json_records(json.loads(line)))
                        except json.JSONDecodeError:
                            records.append(_parse_log_line(line))
            else:
                records = list(_json_records(json.loads(text)))
        elif suffix == ".sql":
            records = _read_sql(path)
        elif suffix in {".txt", ".log"}:
            for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
                if line.strip():
                    records.append(_parse_log_line(line))
        elif suffix == ".pdf":
            try:
                from pypdf import PdfReader

                text = "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)
                records = [{"_text": line} for line in text.splitlines() if line.strip()]
            except Exception as exc:
                warning = f"PDF text extraction unavailable for {relative_path}: {exc}"
                logger.warning(warning)
                meta["status"] = "warning"
                meta["warning"] = warning
        elif suffix in {".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
            try:
                import pytesseract
                from PIL import Image

                _configure_tesseract(pytesseract)
                text = pytesseract.image_to_string(Image.open(path))
                records = [{"_text": line} for line in text.splitlines() if line.strip()]
            except Exception as exc:
                warning = f"Image OCR unavailable for {relative_path}: {exc}"
                logger.warning(warning)
                meta["status"] = "warning"
                meta["warning"] = warning
        else:
            warning = f"Unsupported evidence format {suffix}: {relative_path}"
            logger.warning(warning)
            meta["status"] = "unsupported"
            meta["warning"] = warning
    except Exception as exc:
        warning = f"Could not parse evidence {relative_path}: {exc}"
        logger.warning(warning)
        meta["status"] = "error"
        meta["warning"] = warning
    enriched = []
    unidentified_count = 0
    for record in records:
        row = _decode_json_columns(record)
        unidentified_count += int(row.pop(_UNIDENTIFIED_RECORD, False))
        row.setdefault("system_id", manifest.get("system_id", "unknown"))
        row.setdefault("source_evidence", evidence_id)
        row.setdefault("source_captured_at", manifest.get("captured_at", ""))
        enriched.append(row)
    meta["record_count"] = len(enriched)
    if unidentified_count and meta["status"] == "ok":
        warning = (
            f"{unidentified_count} JSON record(s) had no identifier key; "
            "they were kept but cannot be linked to a subject"
        )
        logger.warning(warning)
        meta["status"] = "warning"
        meta["warning"] = warning
    return enriched, meta


def read_evidence(manifest: dict[str, str], workspace: Path) -> list[dict[str, Any]]:
    records, _ = read_evidence_with_status(manifest, workspace)
    return records
