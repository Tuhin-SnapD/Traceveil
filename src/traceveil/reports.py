from __future__ import annotations

import csv
import html
import io
from collections import Counter
from pathlib import Path
from typing import Any

from .engine import run_audit
from .identity import normalize, parse_time
from .models import Policy
from .readers import get_capabilities

REQUIRED_FILES = {
    "requests.csv": ("request_id", "subject_id", "requested_at", "audit_at", "authorization"),
    "identities.csv": ("subject_id", "identifier_type", "identifier_value", "confidence"),
    "policies.csv": ("category", "required_action", "allowed_fields"),
    "manifest.csv": ("evidence_id", "path", "system_id", "captured_at"),
}


def validate_workspace(workspace: Path) -> dict[str, Any]:
    """Validate workspace structure, CSV schemas, evidence paths, and optional extractors."""
    workspace = workspace.resolve()
    errors: list[str] = []
    warnings: list[str] = []
    stats: dict[str, Any] = {
        "workspace": workspace.name,
        "workspace_path": str(workspace),
        "capabilities": get_capabilities(),
    }
    if not workspace.is_dir():
        return {
            "valid": False,
            "errors": [f"Workspace directory does not exist: {workspace}"],
            "warnings": [],
            "stats": stats,
        }

    loaded_tables: dict[str, list[dict[str, str]]] = {}
    for filename, required_cols in REQUIRED_FILES.items():
        file_path = workspace / filename
        if not file_path.is_file():
            errors.append(f"Missing required control file: {filename}")
            continue
        with file_path.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            fieldnames = set(reader.fieldnames or [])
            missing_cols = [col for col in required_cols if col not in fieldnames]
            if missing_cols:
                errors.append(
                    f"{filename} is missing required column(s): {', '.join(missing_cols)}"
                )
            loaded_tables[filename] = list(reader)

    requests = loaded_tables.get("requests.csv", [])
    identities = loaded_tables.get("identities.csv", [])
    policies = loaded_tables.get("policies.csv", [])
    manifest = loaded_tables.get("manifest.csv", [])

    req_ids = [
        row.get("request_id", "").strip() for row in requests if row.get("request_id", "").strip()
    ]
    dup_requests = [req_id for req_id, count in Counter(req_ids).items() if count > 1]
    if dup_requests:
        warnings.append(f"Duplicate request_id values detected: {', '.join(dup_requests[:5])}")

    bad_timestamps = sum(
        1
        for row in requests
        if row.get("audit_at", "").strip() and parse_time(row.get("audit_at")) is None
    )
    if bad_timestamps:
        warnings.append(f"{bad_timestamps} request(s) have unparseable audit_at timestamps.")

    empty_subjects = sum(1 for row in requests if not row.get("subject_id", "").strip())
    if empty_subjects:
        warnings.append(f"{empty_subjects} request(s) have an empty subject_id.")

    low_confidence = sum(
        1
        for row in identities
        if normalize(row.get("confidence") or "high") not in {"high", "verified", "authoritative"}
    )
    if low_confidence:
        warnings.append(
            f"{low_confidence} identity assertion(s) have non-authoritative confidence and will be skipped."
        )

    valid_actions = {"DELETE", "REDACT", "ANONYMIZE", "RETAIN"}
    invalid_policies = [
        row.get("category", "")
        for row in policies
        if normalize(row.get("required_action")).upper() not in valid_actions
    ]
    if invalid_policies:
        warnings.append(
            f"Unsupported policy actions for categories: {', '.join(invalid_policies[:5])}"
        )

    missing_evidence: list[str] = []
    outside_evidence: list[str] = []
    caps = stats["capabilities"]
    uses_pdf = False
    uses_ocr = False
    for item in manifest:
        rel = item.get("path", "").strip()
        if not rel:
            warnings.append(f"Manifest entry {item.get('evidence_id', '?')} has an empty path.")
            continue
        target = (workspace / rel).resolve()
        if workspace not in target.parents and target != workspace:
            outside_evidence.append(rel)
            continue
        if not target.is_file():
            missing_evidence.append(rel)
            continue
        suffix = target.suffix.casefold()
        if suffix == ".pdf":
            uses_pdf = True
        elif suffix in {".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
            uses_ocr = True

    if outside_evidence:
        errors.append(
            f"{len(outside_evidence)} manifest path(s) point outside the workspace boundary."
        )
    if missing_evidence:
        warnings.append(f"{len(missing_evidence)} manifest evidence file(s) are missing on disk.")
    if uses_pdf and not caps["pdf"]:
        warnings.append("Workspace includes PDF evidence, but pypdf is not installed.")
    if uses_ocr and not caps["ocr"]:
        warnings.append(
            "Workspace includes image evidence, but full OCR (Pillow + pytesseract + tesseract) is unavailable."
        )

    stats.update(
        {
            "requests": len(requests),
            "identities": len(identities),
            "policies": len(policies),
            "manifest_sources": len(manifest),
            "missing_evidence_count": len(missing_evidence),
            "outside_workspace_count": len(outside_evidence),
            "low_confidence_identities": low_confidence,
            "uses_pdf": uses_pdf,
            "uses_ocr": uses_ocr,
        }
    )
    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "stats": stats,
    }


def export_csv(report: dict[str, Any]) -> str:
    """Serialize report results into a flat UTF-8 CSV table."""
    output = io.StringIO()
    fields = [
        "request_id",
        "subject_id",
        "decision",
        "severity",
        "risk_score",
        "audit_at",
        "requested_at",
        "authorization",
        "matched_records_count",
        "findings_count",
        "remediation_count",
        "verification_count",
        "uncertainty_count",
        "excluded_post_audit_count",
        "systems_touched",
        "finding_kinds",
        "remediation_actions",
        "request_text",
    ]
    writer = csv.DictWriter(output, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for row in report.get("results", []):
        writer.writerow(
            {
                "request_id": row.get("request_id", ""),
                "subject_id": row.get("subject_id", ""),
                "decision": row.get("decision", ""),
                "severity": row.get("severity", "NONE"),
                "risk_score": row.get("risk_score", 0),
                "audit_at": row.get("audit_at", ""),
                "requested_at": row.get("requested_at", ""),
                "authorization": row.get("authorization", ""),
                "matched_records_count": len(row.get("matched_records", [])),
                "findings_count": len(row.get("findings", [])),
                "remediation_count": len(row.get("remediation", [])),
                "verification_count": len(row.get("verification", [])),
                "uncertainty_count": len(row.get("uncertainty", [])),
                "excluded_post_audit_count": row.get("excluded_post_audit_count", 0),
                "systems_touched": ";".join(row.get("systems_touched", [])),
                "finding_kinds": ";".join(
                    sorted({f.get("kind", "") for f in row.get("findings", []) if f.get("kind")})
                ),
                "remediation_actions": ";".join(
                    sorted(
                        {r.get("action", "") for r in row.get("remediation", []) if r.get("action")}
                    )
                ),
                "request_text": row.get("request_text", ""),
            }
        )
    return output.getvalue()


def export_html(report: dict[str, Any]) -> str:
    """Render a self-contained HTML executive audit report."""
    esc = html.escape
    summary = report.get("summary", {})
    analytics = report.get("analytics", {})
    systems = analytics.get("system_summary", [])
    results = report.get("results", [])

    system_rows = (
        "\n".join(
            f"<tr><td>{esc(str(s['system_id']))}</td><td>{s['records']}</td><td>{s['present']}</td>"
            f"<td>{s['absent']}</td><td>{s['findings']}</td><td>{s['active_flows']}</td>"
            f"<td>{s['restore_risks']}</td><td>{s['unmapped']}</td></tr>"
            for s in systems
        )
        or "<tr><td colspan='8'>No matched system records.</td></tr>"
    )

    result_rows = "\n".join(
        f"<tr><td><code>{esc(str(r.get('request_id', '')))}</code></td>"
        f"<td><code>{esc(str(r.get('subject_id', '')))}</code></td>"
        f"<td><span class='badge badge-{esc(str(r.get('decision', '')).lower())}'>{esc(str(r.get('decision', '')))}</span></td>"
        f"<td><span class='sev sev-{esc(str(r.get('severity', 'NONE')).lower())}'>{esc(str(r.get('severity', 'NONE')))}</span></td>"
        f"<td>{r.get('risk_score', 0)}</td>"
        f"<td>{len(r.get('matched_records', []))}</td>"
        f"<td>{len(r.get('findings', []))}</td>"
        f"<td>{esc(', '.join(r.get('systems_touched', [])) or '-')}</td>"
        f"<td>{esc(str(r.get('audit_at', '')))}</td></tr>"
        for r in results
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Traceveil Audit Report — {esc(str(report.get("workspace", "")))}</title>
<style>
  :root {{ --bg: #0f172a; --card: #1e293b; --border: #334155; --text: #f8fafc; --muted: #94a3b8; }}
  body {{ font-family: system-ui, -apple-system, Segoe UI, sans-serif; background: var(--bg); color: var(--text); margin: 0; padding: 2rem; line-height: 1.5; }}
  .wrap {{ max-width: 1200px; margin: 0 auto; }}
  h1, h2 {{ margin: 0 0 0.75rem; }}
  .meta {{ color: var(--muted); font-size: 0.9rem; margin-bottom: 1.5rem; }}
  .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 1rem; margin-bottom: 2rem; }}
  .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 1rem; }}
  .card .label {{ color: var(--muted); font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.05em; }}
  .card .val {{ font-size: 1.75rem; font-weight: 700; margin-top: 0.25rem; }}
  table {{ width: 100%; border-collapse: collapse; background: var(--card); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; margin-bottom: 2rem; font-size: 0.88rem; }}
  th, td {{ padding: 0.65rem 0.75rem; text-align: left; border-bottom: 1px solid var(--border); }}
  th {{ background: rgba(15, 23, 42, 0.5); color: var(--muted); font-weight: 600; }}
  .badge, .sev {{ display: inline-block; padding: 0.15rem 0.5rem; border-radius: 999px; font-size: 0.75rem; font-weight: 600; }}
  .badge-clear {{ background: rgba(16, 185, 129, 0.2); color: #34d399; }}
  .badge-action_required {{ background: rgba(239, 68, 68, 0.2); color: #f87171; }}
  .badge-indeterminate {{ background: rgba(245, 158, 11, 0.2); color: #fbbf24; }}
  .badge-not_applicable {{ background: rgba(148, 163, 184, 0.2); color: #cbd5e1; }}
  .sev-critical {{ background: rgba(239, 68, 68, 0.25); color: #fca5a5; }}
  .sev-high {{ background: rgba(249, 115, 22, 0.25); color: #fdba74; }}
  .sev-medium {{ background: rgba(245, 158, 11, 0.2); color: #fde047; }}
  .sev-low {{ background: rgba(56, 189, 248, 0.2); color: #7dd3fc; }}
  .sev-none {{ background: rgba(148, 163, 184, 0.15); color: #94a3b8; }}
  @media print {{ body {{ background: #fff; color: #111; }} .card, table {{ background: #fff; border-color: #cbd5e1; }} }}
</style>
</head>
<body>
<div class="wrap">
  <h1>Traceveil Deletion Audit Report</h1>
  <div class="meta">Workspace: <strong>{esc(str(report.get("workspace", "")))}</strong> &middot; Generated: {esc(str(report.get("generated_at", "")))} &middot; Tool: {esc(str(report.get("tool", {}).get("name", "Traceveil")))} {esc(str(report.get("tool", {}).get("version", "")))}</div>
  <div class="cards">
    <div class="card"><div class="label">Total Requests</div><div class="val">{summary.get("requests", 0)}</div></div>
    <div class="card"><div class="label">Action Required</div><div class="val">{summary.get("action_required", 0)}</div></div>
    <div class="card"><div class="label">Indeterminate</div><div class="val">{summary.get("indeterminate", 0)}</div></div>
    <div class="card"><div class="label">Clear</div><div class="val">{summary.get("clear", 0)}</div></div>
    <div class="card"><div class="label">Not Applicable</div><div class="val">{summary.get("not_applicable", 0)}</div></div>
  </div>
  <h2>System Coverage &amp; Risk Matrix</h2>
  <table>
    <thead><tr><th>System</th><th>Matched</th><th>Present</th><th>Absent</th><th>Findings</th><th>Active Flows</th><th>Restore Risks</th><th>Unmapped</th></tr></thead>
    <tbody>{system_rows}</tbody>
  </table>
  <h2>Request Results</h2>
  <table>
    <thead><tr><th>Request</th><th>Subject</th><th>Decision</th><th>Severity</th><th>Risk</th><th>Matched</th><th>Findings</th><th>Systems</th><th>Audit At</th></tr></thead>
    <tbody>{result_rows}</tbody>
  </table>
</div>
</body>
</html>
"""


def diff_reports(baseline: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """Compare two Traceveil reports and summarize decision & finding transitions."""
    base_summary = baseline.get("summary", {})
    curr_summary = current.get("summary", {})
    summary_delta = {
        key: int(curr_summary.get(key, 0)) - int(base_summary.get(key, 0))
        for key in ("requests", "clear", "action_required", "not_applicable", "indeterminate")
    }
    base_by_id = {
        row.get("request_id", ""): row
        for row in baseline.get("results", [])
        if row.get("request_id")
    }
    curr_by_id = {
        row.get("request_id", ""): row
        for row in current.get("results", [])
        if row.get("request_id")
    }

    transitions: list[dict[str, Any]] = []
    for req_id in sorted(set(base_by_id) | set(curr_by_id)):
        old = base_by_id.get(req_id)
        new = curr_by_id.get(req_id)
        old_dec = old.get("decision", "MISSING") if old else "NEW"
        new_dec = new.get("decision", "MISSING") if new else "REMOVED"
        old_findings = len(old.get("findings", [])) if old else 0
        new_findings = len(new.get("findings", [])) if new else 0
        if old_dec != new_dec or old_findings != new_findings:
            transitions.append(
                {
                    "request_id": req_id,
                    "subject_id": (new or old or {}).get("subject_id", ""),
                    "from_decision": old_dec,
                    "to_decision": new_dec,
                    "from_findings": old_findings,
                    "to_findings": new_findings,
                    "finding_delta": new_findings - old_findings,
                }
            )

    return {
        "baseline_workspace": baseline.get("workspace", ""),
        "baseline_generated_at": baseline.get("generated_at", ""),
        "current_workspace": current.get("workspace", ""),
        "current_generated_at": current.get("generated_at", ""),
        "summary_delta": summary_delta,
        "changed_count": len(transitions),
        "transitions": transitions,
    }


def simulate_policies(workspace: Path, policy_rules: list[dict[str, Any]]) -> dict[str, Any]:
    """Run a non-destructive audit with proposed policy overrides and return the delta."""
    baseline = run_audit(workspace, write_output=False)
    overrides: dict[str, Policy] = {}
    for rule in policy_rules:
        category = normalize(rule.get("category"))
        action = normalize(rule.get("required_action")).upper()
        raw_allowed = rule.get("allowed_fields", "")
        if isinstance(raw_allowed, list):
            allowed_list = [normalize(item) for item in raw_allowed if str(item).strip()]
        else:
            allowed_list = [
                normalize(item)
                for item in str(raw_allowed).replace(",", ";").split(";")
                if item.strip()
            ]
        if category and action in {"DELETE", "REDACT", "ANONYMIZE", "RETAIN"}:
            overrides[category] = Policy(category, action, frozenset(allowed_list))
    simulated = run_audit(workspace, policy_overrides=overrides, write_output=False)
    comparison = diff_reports(baseline, simulated)
    return {
        "applied_rules": [
            {
                "category": p.category,
                "required_action": p.action,
                "allowed_fields": sorted(p.allowed_fields),
            }
            for p in sorted(overrides.values(), key=lambda item: item.category)
        ],
        "baseline_summary": baseline["summary"],
        "simulated_summary": simulated["summary"],
        "diff": comparison,
        "simulated_report": simulated,
    }
