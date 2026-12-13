from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Policy:
    category: str
    action: str
    allowed_fields: frozenset[str] = frozenset()


@dataclass
class AuditResult:
    request_id: str
    subject_id: str
    decision: str
    audit_at: str
    evidence_count: int
    matched_records: list[dict[str, Any]] = field(default_factory=list)
    findings: list[dict[str, Any]] = field(default_factory=list)
    remediation: list[dict[str, Any]] = field(default_factory=list)
    verification: list[dict[str, Any]] = field(default_factory=list)
    uncertainty: list[str] = field(default_factory=list)
    requested_at: str = ""
    request_text: str = ""
    authorization: str = ""
    severity: str = "NONE"
    risk_score: int = 0
    excluded_post_audit_count: int = 0
    shared_identifier_count: int = 0
    resolved_identifiers: list[dict[str, str]] = field(default_factory=list)
    systems_touched: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "subject_id": self.subject_id,
            "decision": self.decision,
            "audit_at": self.audit_at,
            "requested_at": self.requested_at,
            "authorization": self.authorization,
            "request_text": self.request_text,
            "severity": self.severity,
            "risk_score": self.risk_score,
            "evidence_count": self.evidence_count,
            "excluded_post_audit_count": self.excluded_post_audit_count,
            "shared_identifier_count": self.shared_identifier_count,
            "resolved_identifiers": self.resolved_identifiers,
            "systems_touched": self.systems_touched,
            "matched_records": self.matched_records,
            "findings": self.findings,
            "remediation": self.remediation,
            "verification": self.verification,
            "uncertainty": self.uncertainty,
        }
