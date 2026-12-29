from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from . import __version__
from .identity import (
    IndexedRecord,
    contains_identifier_text,
    normalize,
    parse_time,
    scalar_fields,
)
from .models import AuditResult, Policy
from .readers import get_capabilities, read_csv, read_evidence_with_status

logger = logging.getLogger("traceveil.engine")


def _load_policies(path: Path) -> dict[str, Policy]:
    policies: dict[str, Policy] = {}
    for row in read_csv(path):
        category = normalize(row.get("category"))
        action = normalize(row.get("required_action")).upper()
        allowed = frozenset(
            normalize(item) for item in row.get("allowed_fields", "").split(";") if item.strip()
        )
        if category and action:
            policies[category] = Policy(category, action, allowed)
    return policies


def _present(record: dict[str, Any]) -> bool | None:
    for key in ("state", "record_state", "result", "status", "account_status"):
        value = normalize(record.get(key))
        if value in {"absent", "deleted", "purged", "not_found", "missing", "404", "false"}:
            return False
        if value in {"present", "found", "active", "enabled", "true", "200"}:
            return True
    if record.get("rows") is not None:
        try:
            return int(record["rows"]) > 0
        except (TypeError, ValueError):
            pass
    if str(record.get("status_code", record.get("http_status", ""))) == "404":
        return False
    if str(record.get("status_code", record.get("http_status", ""))) == "200":
        return True
    if "profile" in record and record.get("profile") is None:
        return False
    if (
        any(key in record for key in ("resource_id", "id", "record_id"))
        and not record.get("event")
        and not record.get("_text")
    ):
        return True
    return None


def _is_active_flow(record: dict[str, Any], category: str) -> bool:
    enabled = normalize(record.get("enabled")) in {"true", "1", "yes", "active", "enabled"}
    return enabled and any(
        word in category for word in ("flow", "sync", "connector", "import", "replication")
    )


def _is_restore_risk(record: dict[str, Any], category: str) -> bool:
    allowed = normalize(record.get("restore_allowed")) in {"true", "1", "yes", "active"}
    return allowed and any(
        word in category for word in ("backup", "restore", "snapshot", "archive")
    )


def _field_violations(
    record: dict[str, Any], allowed_fields: frozenset[str], identity_values: set[str]
) -> list[str]:
    violations = []
    direct_identifier_fields = {
        "name",
        "full_name",
        "email",
        "email_address",
        "phone",
        "telephone",
        "mobile",
        "email_hash",
        "postal_address",
        "street_address",
    }
    for field_name, value in scalar_fields(record):
        if not isinstance(value, (str, int, float)) or value is None:
            continue
        field = normalize(field_name)
        if field not in allowed_fields and (
            normalize(value) in identity_values
            or contains_identifier_text(value, identity_values)
            or field in direct_identifier_fields
        ):
            violations.append(field)
    return sorted(set(violations))


def _record_max_timestamp(record: dict[str, Any]) -> datetime | None:
    latest: datetime | None = None
    for key in ("source_captured_at", "observed_at", "event_time", "updated_at", "captured_at"):
        timestamp = parse_time(record.get(key))
        if timestamp and (latest is None or timestamp > latest):
            latest = timestamp
    return latest


def _evidence_before_audit(
    record: dict[str, Any], audit_at: datetime | None, precomputed: datetime | None = None
) -> bool:
    if not audit_at:
        return True
    latest = precomputed if precomputed is not None else _record_max_timestamp(record)
    return latest is None or latest <= audit_at


def _mask_identifier(value: str, kind: str) -> str:
    text = value.strip()
    if not text:
        return ""
    norm_kind = kind.casefold()
    if norm_kind in {"subject_id", "account_id", "customer_id"}:
        return text
    if "@" in text:
        local, _, domain = text.partition("@")
        prefix = local[:1] + "***" if len(local) > 1 else "***"
        return f"{prefix}@{domain}"
    if len(text) <= 4:
        return "*" * len(text)
    if norm_kind in {"phone", "telephone", "mobile"}:
        return f"***{text[-4:]}"
    return f"{text[:2]}***{text[-2:]}"


def _dedupe_strings(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _score_request(
    decision: str, findings: list[dict[str, Any]], uncertainty: list[str]
) -> tuple[int, str]:
    if decision in {"CLEAR", "NOT_APPLICABLE"}:
        return 0, "NONE"
    weights = {
        "ACTIVE_RECREATION_PATH": 40,
        "RESTORE_RISK": 40,
        "DATA_REMAINS": 30,
        "RETAINED_RECORD_HAS_UNALLOWED_IDENTIFIERS": 25,
        "IDENTIFIERS_REMAIN": 20,
    }
    score = sum(weights.get(item.get("kind", ""), 15) for item in findings)
    if not findings and uncertainty:
        has_unmapped = any(
            "No policy maps category" in msg or "State is unknown" in msg for msg in uncertainty
        )
        score = 25 if has_unmapped else 15
    score = min(100, score)
    if score >= 75:
        severity = "CRITICAL"
    elif score >= 45:
        severity = "HIGH"
    elif score >= 20:
        severity = "MEDIUM"
    elif score > 0:
        severity = "LOW"
    else:
        severity = "NONE"
    return score, severity


def _build_analytics(results: list[dict[str, Any]], policies: dict[str, Policy]) -> dict[str, Any]:
    findings_by_kind: dict[str, int] = defaultdict(int)
    remediation_by_action: dict[str, int] = defaultdict(int)
    severity_counts: dict[str, int] = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0, "NONE": 0}
    system_summary: dict[str, dict[str, Any]] = {}
    category_summary: dict[str, dict[str, Any]] = {}
    unmapped_categories: set[str] = set()

    for res in results:
        sev = res.get("severity", "NONE")
        severity_counts[sev] = severity_counts.get(sev, 0) + 1
        for finding in res.get("findings", []):
            kind = finding.get("kind", "UNKNOWN")
            findings_by_kind[kind] += 1
            sys_id = finding.get("system_id", "unknown")
            sys_entry = system_summary.setdefault(
                sys_id,
                {
                    "system_id": sys_id,
                    "records": 0,
                    "present": 0,
                    "absent": 0,
                    "unknown": 0,
                    "findings": 0,
                    "active_flows": 0,
                    "restore_risks": 0,
                    "unmapped": 0,
                },
            )
            sys_entry["findings"] += 1
            if kind == "ACTIVE_RECREATION_PATH":
                sys_entry["active_flows"] += 1
            elif kind == "RESTORE_RISK":
                sys_entry["restore_risks"] += 1
        for step in res.get("remediation", []):
            remediation_by_action[step.get("action", "UNKNOWN")] += 1
        for rec in res.get("matched_records", []):
            sys_id = rec.get("system_id", "unknown")
            cat = rec.get("category", "unclassified")
            state = rec.get("state", "UNKNOWN")
            treatment = rec.get("treatment", "UNMAPPED")
            sys_entry = system_summary.setdefault(
                sys_id,
                {
                    "system_id": sys_id,
                    "records": 0,
                    "present": 0,
                    "absent": 0,
                    "unknown": 0,
                    "findings": 0,
                    "active_flows": 0,
                    "restore_risks": 0,
                    "unmapped": 0,
                },
            )
            sys_entry["records"] += 1
            if state == "PRESENT":
                sys_entry["present"] += 1
            elif state == "ABSENT":
                sys_entry["absent"] += 1
            else:
                sys_entry["unknown"] += 1
            if treatment == "UNMAPPED":
                sys_entry["unmapped"] += 1
                unmapped_categories.add(cat)
            cat_entry = category_summary.setdefault(
                cat,
                {
                    "category": cat,
                    "records": 0,
                    "treatment": treatment,
                    "present": 0,
                    "absent": 0,
                    "unknown": 0,
                },
            )
            cat_entry["records"] += 1
            if state == "PRESENT":
                cat_entry["present"] += 1
            elif state == "ABSENT":
                cat_entry["absent"] += 1
            else:
                cat_entry["unknown"] += 1

    return {
        "findings_by_kind": dict(sorted(findings_by_kind.items())),
        "remediation_by_action": dict(sorted(remediation_by_action.items())),
        "severity_counts": severity_counts,
        "system_summary": sorted(
            system_summary.values(),
            key=lambda row: (-row["findings"], -row["records"], row["system_id"]),
        ),
        "category_summary": sorted(
            category_summary.values(), key=lambda row: (-row["records"], row["category"])
        ),
        "unmapped_categories": sorted(unmapped_categories),
        "policies": [
            {
                "category": p.category,
                "required_action": p.action,
                "allowed_fields": sorted(p.allowed_fields),
            }
            for p in sorted(policies.values(), key=lambda item: item.category)
        ],
    }


def run_audit(
    workspace: Path,
    output: Path | None = None,
    *,
    policy_overrides: dict[str, Policy] | None = None,
    write_output: bool = True,
) -> dict[str, Any]:
    workspace = workspace.resolve()
    requests_path = workspace / "requests.csv"
    identities_path = workspace / "identities.csv"
    policies_path = workspace / "policies.csv"
    manifest_path = workspace / "manifest.csv"
    for path in (requests_path, identities_path, policies_path, manifest_path):
        if not path.is_file():
            raise FileNotFoundError(f"Required workspace input is missing: {path.name}")

    requests = read_csv(requests_path)
    identity_rows = read_csv(identities_path)
    policies = _load_policies(policies_path)
    if policy_overrides:
        policies.update(policy_overrides)
    manifest = read_csv(manifest_path)
    evidence: list[dict[str, Any]] = []
    manifest_sources: list[dict[str, Any]] = []
    for item in manifest:
        records, meta = read_evidence_with_status(item, workspace)
        evidence.extend(records)
        manifest_sources.append(meta)
    evidence_max_times = [_record_max_timestamp(record) for record in evidence]
    indexed_evidence = [IndexedRecord(record) for record in evidence]

    identifiers_by_subject: dict[str, list[dict[str, str]]] = defaultdict(list)
    shared_identifiers: dict[str, set[str]] = defaultdict(set)
    for row in identity_rows:
        subject = row.get("subject_id", "").strip()
        value = row.get("identifier_value", "").strip()
        kind = row.get("identifier_type", "identifier").strip()
        confidence = normalize(row.get("confidence") or "high")
        if subject and value and confidence in {"high", "verified", "authoritative"}:
            identifiers_by_subject[subject].append(
                {
                    "value": value,
                    "type": kind,
                    "source_ref": row.get("source_ref", "").strip(),
                    "valid_from": row.get("valid_from", "").strip(),
                    "valid_to": row.get("valid_to", "").strip(),
                }
            )
            shared_identifiers[normalize(value, kind)].add(subject)
            shared_identifiers[normalize(value)].add(subject)

    results: list[dict[str, Any]] = []
    for request in requests:
        request_id = request.get("request_id", "").strip()
        subject_id = request.get("subject_id", "").strip()
        requested_at = request.get("requested_at", "").strip()
        audit_text = request.get("audit_at", "")
        request_text = request.get("request_text", "").strip()
        raw_authorization = request.get("authorization", "").strip()
        audit_at = parse_time(audit_text)
        authorization = normalize(raw_authorization)
        if authorization not in {"delete", "deletion_authorized", "authorized"}:
            results.append(
                AuditResult(
                    request_id,
                    subject_id,
                    "NOT_APPLICABLE",
                    audit_text,
                    0,
                    requested_at=requested_at,
                    request_text=request_text,
                    authorization=raw_authorization,
                ).to_dict()
            )
            continue

        candidates: dict[str, tuple[str, str]] = {}
        resolved_identifiers: list[dict[str, str]] = []
        if subject_id:
            candidates[normalize(subject_id, "subject_id")] = ("subject_id", "request.subject_id")
            resolved_identifiers.append(
                {
                    "identifier_type": "subject_id",
                    "masked_value": _mask_identifier(subject_id, "subject_id"),
                    "source_ref": "request.subject_id",
                }
            )
        if subject_id in identifiers_by_subject:
            for identity in identifiers_by_subject[subject_id]:
                start, end = parse_time(identity["valid_from"]), parse_time(identity["valid_to"])
                if start and audit_at and start > audit_at:
                    continue
                if end and audit_at and end < audit_at:
                    continue
                normalized = normalize(identity["value"], identity["type"])
                generic = normalize(identity["value"])
                if (
                    len(shared_identifiers.get(normalized, set())) > 1
                    or len(shared_identifiers.get(generic, set())) > 1
                ):
                    continue
                candidates[normalized] = (identity["type"], identity["source_ref"])
                candidates[generic] = (identity["type"], identity["source_ref"])
                resolved_identifiers.append(
                    {
                        "identifier_type": identity["type"],
                        "masked_value": _mask_identifier(identity["value"], identity["type"]),
                        "source_ref": identity["source_ref"],
                    }
                )
        candidate_values = set(candidates)
        long_tokens = [token for token in candidates if len(token) >= 5]
        matched: list[dict[str, Any]] = []
        findings: list[dict[str, Any]] = []
        remediation: list[dict[str, Any]] = []
        verification: list[dict[str, Any]] = []
        uncertainty: list[str] = []
        excluded_post_audit = 0

        for record, max_ts, idx_rec in zip(evidence, evidence_max_times, indexed_evidence):
            before_audit = _evidence_before_audit(record, audit_at, max_ts)
            matches = idx_rec.match(candidates, long_tokens)
            if not matches:
                continue
            if not before_audit:
                excluded_post_audit += 1
                continue
            resource_id = str(
                record.get("resource_id")
                or record.get("record_id")
                or record.get("id")
                or "unlabeled-resource"
            )
            system = str(
                record.get("system_id")
                or record.get("system")
                or record.get("data_store")
                or "unknown"
            )
            category = normalize(
                record.get("category") or record.get("data_category") or record.get("record_type")
            )
            state_present = _present(record)
            policy = policies.get(category)
            provenance = {
                "evidence_id": record.get("source_evidence", ""),
                "captured_at": record.get("source_captured_at", ""),
                "matched_identifiers": matches,
            }
            observed = {
                "system_id": system,
                "resource_id": resource_id,
                "category": category or "unclassified",
                "state": "PRESENT"
                if state_present
                else "ABSENT"
                if state_present is False
                else "UNKNOWN",
                "treatment": policy.action if policy else "UNMAPPED",
                "provenance": provenance,
            }
            matched.append(observed)
            if not policy:
                uncertainty.append(
                    f"No policy maps category '{category or 'unclassified'}' for resource {resource_id}."
                )
                continue

            if _is_active_flow(record, category):
                issue = {
                    "kind": "ACTIVE_RECREATION_PATH",
                    "resource_id": resource_id,
                    "system_id": system,
                    "evidence_id": provenance["evidence_id"],
                    "details": "An enabled data flow can copy or recreate subject data.",
                }
                findings.append(issue)
                remediation.append(
                    {"action": "DISABLE_FLOW", "resource_id": resource_id, "system_id": system}
                )
                verification.append(
                    {"check": "FLOW_DISABLED", "resource_id": resource_id, "system_id": system}
                )
                continue
            if _is_restore_risk(record, category):
                issue = {
                    "kind": "RESTORE_RISK",
                    "resource_id": resource_id,
                    "system_id": system,
                    "evidence_id": provenance["evidence_id"],
                    "details": "A restore path is allowed for data associated with the subject.",
                }
                findings.append(issue)
                remediation.append(
                    {"action": "BLOCK_RESTORE", "resource_id": resource_id, "system_id": system}
                )
                verification.append(
                    {"check": "RESTORE_BLOCKED", "resource_id": resource_id, "system_id": system}
                )
                continue

            field_violations = _field_violations(record, policy.allowed_fields, candidate_values)
            if policy.action == "DELETE":
                if state_present is True:
                    findings.append(
                        {
                            "kind": "DATA_REMAINS",
                            "resource_id": resource_id,
                            "system_id": system,
                            "evidence_id": provenance["evidence_id"],
                            "category": category,
                        }
                    )
                    remediation.append(
                        {"action": "DELETE_RECORD", "resource_id": resource_id, "system_id": system}
                    )
                    verification.append(
                        {"check": "RECORD_ABSENT", "resource_id": resource_id, "system_id": system}
                    )
                elif state_present is False:
                    verification.append(
                        {
                            "check": "RECORD_ABSENT",
                            "resource_id": resource_id,
                            "system_id": system,
                            **provenance,
                        }
                    )
                else:
                    uncertainty.append(f"State is unknown for {system}/{resource_id}.")
            elif policy.action in {"REDACT", "ANONYMIZE"}:
                if field_violations:
                    action = "REDACT_RECORD" if policy.action == "REDACT" else "ANONYMIZE_RECORD"
                    findings.append(
                        {
                            "kind": "IDENTIFIERS_REMAIN",
                            "resource_id": resource_id,
                            "system_id": system,
                            "evidence_id": provenance["evidence_id"],
                            "fields": field_violations,
                        }
                    )
                    remediation.append(
                        {
                            "action": action,
                            "resource_id": resource_id,
                            "system_id": system,
                            "fields": field_violations,
                        }
                    )
                    verification.append(
                        {
                            "check": "IDENTIFIERS_REMOVED",
                            "resource_id": resource_id,
                            "system_id": system,
                            "fields": field_violations,
                        }
                    )
                else:
                    verification.append(
                        {
                            "check": "TREATMENT_CONFIRMED",
                            "resource_id": resource_id,
                            "system_id": system,
                            "treatment": policy.action,
                            **provenance,
                        }
                    )
            elif policy.action == "RETAIN":
                if state_present:
                    if field_violations:
                        findings.append(
                            {
                                "kind": "RETAINED_RECORD_HAS_UNALLOWED_IDENTIFIERS",
                                "resource_id": resource_id,
                                "system_id": system,
                                "evidence_id": provenance["evidence_id"],
                                "fields": field_violations,
                            }
                        )
                        remediation.append(
                            {
                                "action": "REDACT_RECORD",
                                "resource_id": resource_id,
                                "system_id": system,
                                "fields": field_violations,
                            }
                        )
                        verification.append(
                            {
                                "check": "IDENTIFIERS_REMOVED",
                                "resource_id": resource_id,
                                "system_id": system,
                                "fields": field_violations,
                            }
                        )
                    else:
                        verification.append(
                            {
                                "check": "REQUIRED_RECORD_PRESERVED",
                                "resource_id": resource_id,
                                "system_id": system,
                                **provenance,
                            }
                        )
                else:
                    uncertainty.append(
                        f"Required retained record {system}/{resource_id} was not observed as present."
                    )
            else:
                uncertainty.append(
                    f"Unsupported action '{policy.action}' for category '{category}'."
                )

        shared = [value for value, owners in shared_identifiers.items() if subject_id in owners]
        if shared:
            uncertainty.append(
                f"{len(shared)} identifier value(s) are shared across subjects and were excluded from matching."
            )
        if not matched:
            uncertainty.append(
                "No evidence record could be linked with high-confidence identifiers; absence of matches is not proof of deletion."
            )
        uncertainty = _dedupe_strings(uncertainty)
        if findings or remediation:
            decision = "ACTION_REQUIRED"
        elif uncertainty or not verification:
            decision = "INDETERMINATE"
        else:
            decision = "CLEAR"
        risk_score, severity = _score_request(decision, findings, uncertainty)
        systems_touched = sorted({item["system_id"] for item in matched})
        results.append(
            AuditResult(
                request_id,
                subject_id,
                decision,
                audit_text,
                len(evidence),
                matched,
                findings,
                remediation,
                verification,
                uncertainty,
                requested_at=requested_at,
                request_text=request_text,
                authorization=raw_authorization,
                severity=severity,
                risk_score=risk_score,
                excluded_post_audit_count=excluded_post_audit,
                shared_identifier_count=len(shared),
                resolved_identifiers=resolved_identifiers,
                systems_touched=systems_touched,
            ).to_dict()
        )

    format_counts: dict[str, int] = defaultdict(int)
    for src in manifest_sources:
        format_counts[src["format"]] += 1
    manifest_summary = {
        "total_sources": len(manifest_sources),
        "loaded_sources": sum(1 for src in manifest_sources if src["status"] == "ok"),
        "warning_sources": sum(1 for src in manifest_sources if src["status"] != "ok"),
        "total_records": len(evidence),
        "formats": dict(sorted(format_counts.items())),
        "capabilities": get_capabilities(),
        "sources": manifest_sources,
    }
    report = {
        "schema_version": "1.0",
        "tool": {"name": "Traceveil", "version": __version__},
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "naive_timestamp_timezone": "UTC",
        "workspace": workspace.name,
        "workspace_path": str(workspace),
        "summary": {
            "requests": len(results),
            "clear": sum(row["decision"] == "CLEAR" for row in results),
            "action_required": sum(row["decision"] == "ACTION_REQUIRED" for row in results),
            "not_applicable": sum(row["decision"] == "NOT_APPLICABLE" for row in results),
            "indeterminate": sum(row["decision"] == "INDETERMINATE" for row in results),
        },
        "analytics": _build_analytics(results, policies),
        "manifest_summary": manifest_summary,
        "results": results,
    }
    if write_output:
        target = output or (workspace / "traceveil-report.json")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report
