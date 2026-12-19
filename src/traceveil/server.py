from __future__ import annotations

import json
import mimetypes
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

from . import __version__
from .engine import run_audit
from .readers import get_capabilities, read_csv
from .reports import (
    diff_reports,
    export_csv,
    export_html,
    simulate_policies,
    validate_workspace,
)

UI_DIR = Path(__file__).resolve().parent / "ui"
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff"}


def discover_workspaces(search_root: Path) -> list[dict[str, str]]:
    """Locate valid Traceveil workspace directories under the given root."""
    root = search_root.resolve()
    candidates: list[Path] = []
    for base in (root, root / "examples", root / "build"):
        if not base.is_dir():
            continue
        if (base / "requests.csv").is_file() and (base / "manifest.csv").is_file():
            candidates.append(base)
        for child in sorted(base.iterdir()):
            if (
                child.is_dir()
                and (child / "requests.csv").is_file()
                and (child / "manifest.csv").is_file()
            ):
                candidates.append(child)
    seen: set[Path] = set()
    workspaces: list[dict[str, str]] = []
    for path in candidates:
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        try:
            label = str(resolved.relative_to(root)).replace("\\", "/")
        except ValueError:
            label = resolved.name
        workspaces.append({"name": resolved.name, "label": label, "path": str(resolved)})
    return workspaces


class AuditServerState:
    """Thread-safe shared state for the local Traceveil Web UI server."""

    def __init__(
        self,
        *,
        workspace: Path | None = None,
        report_path: Path | None = None,
        search_root: Path | None = None,
    ) -> None:
        self.lock = threading.Lock()
        self.search_root = (search_root or Path.cwd()).resolve()
        self.workspace: Path | None = workspace.resolve() if workspace else None
        self.report_path: Path | None = report_path.resolve() if report_path else None
        self.report: dict[str, Any] | None = None
        self.last_duration_ms: int = 0

        if self.report_path and self.report_path.is_file():
            self.report = json.loads(self.report_path.read_text(encoding="utf-8"))
            if not self.workspace and self.report.get("workspace_path"):
                candidate = Path(self.report["workspace_path"])
                if candidate.is_dir():
                    self.workspace = candidate.resolve()
        if not self.workspace:
            found = discover_workspaces(self.search_root)
            if found:
                self.workspace = Path(found[0]["path"]).resolve()

    def ensure_report(self) -> dict[str, Any]:
        with self.lock:
            if self.report is not None:
                return self.report
            if not self.workspace:
                raise FileNotFoundError("No workspace selected or discovered.")
            started = time.perf_counter()
            self.report = run_audit(self.workspace, write_output=False)
            self.last_duration_ms = int((time.perf_counter() - started) * 1000)
            return self.report

    def run_for_workspace(self, workspace: Path, *, write_output: bool = False) -> dict[str, Any]:
        resolved = workspace.resolve()
        started = time.perf_counter()
        report = run_audit(resolved, write_output=write_output)
        elapsed = int((time.perf_counter() - started) * 1000)
        with self.lock:
            self.workspace = resolved
            self.report = report
            self.last_duration_ms = elapsed
        return report


def _make_handler(state: AuditServerState) -> type[BaseHTTPRequestHandler]:
    class TraceveilHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_bytes(
            self, status: int, content_type: str, data: bytes, filename: str | None = None
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            if filename:
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.end_headers()
            self.wfile.write(data)

        def _send_json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status, "application/json; charset=utf-8", body)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("JSON request body must be an object.")
            return data

        def _resolve_workspace(self, raw_path: str | None) -> Path:
            if raw_path:
                candidate = Path(raw_path).expanduser()
                if not candidate.is_absolute():
                    candidate = state.search_root / candidate
                resolved = candidate.resolve()
            elif state.workspace:
                resolved = state.workspace
            else:
                raise FileNotFoundError("No workspace configured.")
            if not resolved.is_dir():
                raise FileNotFoundError(f"Workspace not found: {resolved}")
            return resolved

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)

            if path in STATIC_FILES:
                fname, ctype = STATIC_FILES[path]
                asset = UI_DIR / fname
                if not asset.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"UI asset missing: {fname}"})
                    return
                self._send_bytes(HTTPStatus.OK, ctype, asset.read_bytes())
                return

            try:
                if path == "/api/health":
                    with state.lock:
                        ws = str(state.workspace) if state.workspace else ""
                        duration = state.last_duration_ms
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "status": "ok",
                            "tool": "Traceveil",
                            "version": __version__,
                            "workspace": ws,
                            "last_duration_ms": duration,
                            "capabilities": get_capabilities(),
                        },
                    )
                    return

                if path == "/api/workspaces":
                    workspaces = discover_workspaces(state.search_root)
                    with state.lock:
                        active = str(state.workspace) if state.workspace else ""
                    self._send_json(HTTPStatus.OK, {"active": active, "workspaces": workspaces})
                    return

                if path == "/api/audit":
                    report = state.ensure_report()
                    with state.lock:
                        duration = state.last_duration_ms
                    self._send_json(HTTPStatus.OK, {"duration_ms": duration, "report": report})
                    return

                if path == "/api/validate":
                    ws = self._resolve_workspace(query.get("workspace", [None])[0])
                    self._send_json(HTTPStatus.OK, validate_workspace(ws))
                    return

                if path == "/api/evidence/preview":
                    ws = self._resolve_workspace(query.get("workspace", [None])[0])
                    evidence_id = query.get("evidence_id", [""])[0]
                    raw_mode = query.get("raw", ["0"])[0] == "1"
                    manifest_path = ws / "manifest.csv"
                    if not manifest_path.is_file():
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "manifest.csv not found"})
                        return
                    entry = next(
                        (r for r in read_csv(manifest_path) if r.get("evidence_id") == evidence_id),
                        None,
                    )
                    if not entry:
                        self._send_json(
                            HTTPStatus.NOT_FOUND, {"error": f"Unknown evidence_id: {evidence_id}"}
                        )
                        return
                    target = (ws / entry["path"]).resolve()
                    if ws not in target.parents and target != ws:
                        self._send_json(
                            HTTPStatus.FORBIDDEN,
                            {"error": "Evidence path escapes workspace boundary."},
                        )
                        return
                    if not target.is_file():
                        self._send_json(
                            HTTPStatus.NOT_FOUND,
                            {"error": f"Evidence file missing: {entry['path']}"},
                        )
                        return
                    suffix = target.suffix.casefold()
                    if raw_mode and suffix in IMAGE_SUFFIXES:
                        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                        self._send_bytes(HTTPStatus.OK, ctype, target.read_bytes())
                        return
                    if suffix in IMAGE_SUFFIXES:
                        ocr_text = ""
                        ocr_error = ""
                        try:
                            import pytesseract
                            from PIL import Image

                            from .readers import _configure_tesseract

                            _configure_tesseract(pytesseract)
                            ocr_text = pytesseract.image_to_string(Image.open(target))
                        except Exception as exc:
                            ocr_error = str(exc)
                        self._send_json(
                            HTTPStatus.OK,
                            {
                                "evidence_id": evidence_id,
                                "path": entry["path"],
                                "system_id": entry.get("system_id", ""),
                                "captured_at": entry.get("captured_at", ""),
                                "kind": "image",
                                "image_url": f"/api/evidence/preview?workspace={quote(str(ws))}&evidence_id={quote(evidence_id)}&raw=1",
                                "ocr_text": ocr_text,
                                "ocr_error": ocr_error,
                                "size_bytes": target.stat().st_size,
                            },
                        )
                        return
                    if suffix == ".pdf":
                        pdf_text = ""
                        pdf_error = ""
                        try:
                            from pypdf import PdfReader

                            pdf_text = "\n".join(
                                page.extract_text() or "" for page in PdfReader(str(target)).pages
                            )
                        except Exception as exc:
                            pdf_error = str(exc)
                        self._send_json(
                            HTTPStatus.OK,
                            {
                                "evidence_id": evidence_id,
                                "path": entry["path"],
                                "system_id": entry.get("system_id", ""),
                                "captured_at": entry.get("captured_at", ""),
                                "kind": "pdf",
                                "content": pdf_text[:20000],
                                "truncated": len(pdf_text) > 20000,
                                "error": pdf_error,
                                "size_bytes": target.stat().st_size,
                            },
                        )
                        return
                    raw_text = target.read_text(encoding="utf-8-sig", errors="replace")
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "evidence_id": evidence_id,
                            "path": entry["path"],
                            "system_id": entry.get("system_id", ""),
                            "captured_at": entry.get("captured_at", ""),
                            "kind": "text",
                            "format": suffix.lstrip("."),
                            "content": raw_text[:25000],
                            "truncated": len(raw_text) > 25000,
                            "size_bytes": target.stat().st_size,
                        },
                    )
                    return

                if path == "/api/export/json":
                    report = state.ensure_report()
                    ws_name = report.get("workspace", "traceveil")
                    payload = (json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode(
                        "utf-8"
                    )
                    self._send_bytes(
                        HTTPStatus.OK,
                        "application/json; charset=utf-8",
                        payload,
                        f"{ws_name}-report.json",
                    )
                    return

                if path == "/api/export/csv":
                    report = state.ensure_report()
                    ws_name = report.get("workspace", "traceveil")
                    self._send_bytes(
                        HTTPStatus.OK,
                        "text/csv; charset=utf-8",
                        export_csv(report).encode("utf-8"),
                        f"{ws_name}-report.csv",
                    )
                    return

                if path == "/api/export/html":
                    report = state.ensure_report()
                    ws_name = report.get("workspace", "traceveil")
                    self._send_bytes(
                        HTTPStatus.OK,
                        "text/html; charset=utf-8",
                        export_html(report).encode("utf-8"),
                        f"{ws_name}-report.html",
                    )
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown endpoint: {path}"})
            except FileNotFoundError as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            except (ValueError, KeyError, OSError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

        def do_POST(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            try:
                body = self._read_json_body()
                if path == "/api/audit/run":
                    ws = self._resolve_workspace(body.get("workspace"))
                    write_out = bool(body.get("save_to_workspace", False))
                    report = state.run_for_workspace(ws, write_output=write_out)
                    with state.lock:
                        duration = state.last_duration_ms
                    self._send_json(HTTPStatus.OK, {"duration_ms": duration, "report": report})
                    return

                if path == "/api/policy/simulate":
                    ws = self._resolve_workspace(body.get("workspace"))
                    rules = body.get("rules", [])
                    if not isinstance(rules, list):
                        raise ValueError("'rules' must be a list of policy objects.")
                    simulation = simulate_policies(ws, rules)
                    self._send_json(HTTPStatus.OK, simulation)
                    return

                if path == "/api/diff":
                    baseline = body.get("baseline")
                    if not isinstance(baseline, dict):
                        raise ValueError(
                            "'baseline' must be a parsed Traceveil JSON report object."
                        )
                    current = body.get("current")
                    if not isinstance(current, dict):
                        current = state.ensure_report()
                    self._send_json(HTTPStatus.OK, diff_reports(baseline, current))
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown endpoint: {path}"})
            except FileNotFoundError as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            except (ValueError, KeyError, json.JSONDecodeError, OSError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    return TraceveilHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    *,
    workspace: Path | None = None,
    report_path: Path | None = None,
    search_root: Path | None = None,
) -> ThreadingHTTPServer:
    """Create a configured local Traceveil Web UI HTTP server."""
    state = AuditServerState(workspace=workspace, report_path=report_path, search_root=search_root)
    return ThreadingHTTPServer((host, port), _make_handler(state))
