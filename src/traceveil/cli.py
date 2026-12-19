from __future__ import annotations

import argparse
import json
import logging
import webbrowser
from pathlib import Path

from . import __version__
from .engine import run_audit
from .reports import diff_reports, export_csv, export_html, validate_workspace
from .server import create_server


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="traceveil", description="Evidence-first privacy deletion auditing"
    )
    parser.add_argument("--version", action="version", version=f"Traceveil {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    audit = subparsers.add_parser("audit", help="audit every request in a workspace")
    audit.add_argument(
        "--workspace",
        type=Path,
        required=True,
        help="directory containing the four CSV inputs and evidence files",
    )
    audit.add_argument(
        "--output", type=Path, help="report path (default: <workspace>/traceveil-report.<format>)"
    )
    audit.add_argument(
        "--format",
        choices=("json", "csv", "html"),
        default="json",
        help="output format (default: json)",
    )
    audit.add_argument("--verbose", action="store_true", help="show evidence extraction warnings")

    validate = subparsers.add_parser(
        "validate", help="validate workspace inputs and optional extractor readiness"
    )
    validate.add_argument(
        "--workspace", type=Path, required=True, help="workspace directory to validate"
    )
    validate.add_argument(
        "--json", action="store_true", dest="as_json", help="emit validation output as JSON"
    )

    diff = subparsers.add_parser("diff", help="compare two Traceveil JSON reports")
    diff.add_argument("--baseline", type=Path, required=True, help="baseline JSON report path")
    diff.add_argument("--current", type=Path, required=True, help="current JSON report path")
    diff.add_argument("--output", type=Path, help="optional path to write the diff JSON")

    ui = subparsers.add_parser("ui", help="launch the local Traceveil Web UI console")
    ui.add_argument(
        "--workspace", type=Path, help="initial workspace directory to audit and display"
    )
    ui.add_argument("--report", type=Path, help="existing JSON report to load on startup")
    ui.add_argument("--host", default="127.0.0.1", help="bind host (default: 127.0.0.1)")
    ui.add_argument("--port", type=int, default=8765, help="bind port (default: 8765)")
    ui.add_argument("--no-open", action="store_true", help="do not open the browser automatically")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    verbose = getattr(args, "verbose", False)
    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )

    if args.command == "audit":
        try:
            if args.format == "json":
                report = run_audit(args.workspace, args.output)
                destination = args.output or (args.workspace / "traceveil-report.json")
            else:
                report = run_audit(args.workspace, write_output=False)
                destination = args.output or (args.workspace / f"traceveil-report.{args.format}")
                destination.parent.mkdir(parents=True, exist_ok=True)
                content = export_csv(report) if args.format == "csv" else export_html(report)
                destination.write_text(content, encoding="utf-8")
        except (OSError, ValueError, KeyError) as exc:
            parser.error(str(exc))
        print(f"Audited {report['summary']['requests']} requests; report: {destination}")
        print(json.dumps(report["summary"], indent=2))
        return 0

    if args.command == "validate":
        result = validate_workspace(args.workspace)
        if args.as_json:
            print(json.dumps(result, indent=2))
        else:
            status = "VALID" if result["valid"] else "INVALID"
            print(f"Workspace {result['stats']['workspace']}: {status}")
            for err in result["errors"]:
                print(f"  ERROR: {err}")
            for warn in result["warnings"]:
                print(f"  WARNING: {warn}")
            print(json.dumps(result["stats"], indent=2))
        return 0 if result["valid"] else 1

    if args.command == "diff":
        try:
            baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
            current = json.loads(args.current.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            parser.error(str(exc))
        result = diff_reports(baseline, current)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(
                json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
        print(f"Changed requests: {result['changed_count']}")
        print(json.dumps(result["summary_delta"], indent=2))
        return 0

    if args.command == "ui":
        server = create_server(
            host=args.host,
            port=args.port,
            workspace=args.workspace,
            report_path=args.report,
        )
        bound_host, bound_port = server.server_address[:2]
        url = f"http://{bound_host}:{bound_port}/"
        print(f"Traceveil UI running at {url} (Press Ctrl+C to stop)")
        if not args.no_open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nShutting down Traceveil UI.")
        finally:
            server.server_close()
        return 0

    return 2
