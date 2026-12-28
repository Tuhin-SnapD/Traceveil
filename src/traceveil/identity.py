from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Any


def parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed
    except (TypeError, ValueError):
        return None


def normalize(value: Any, identifier_type: str = "") -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).strip().casefold()
    kind = identifier_type.casefold()
    if kind in {"phone", "telephone", "mobile"}:
        return "".join(character for character in text if character.isdigit() or character == "+")
    if kind in {"email", "email_address"}:
        return text.replace(" ", "")
    if kind in {"hash", "email_hash", "subject_id", "account_id"}:
        return re.sub(r"\s+", "", text)
    return text


def scalar_fields(value: Any, field_name: str = "") -> Iterable[tuple[str, Any]]:
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key).startswith("_"):
                continue
            yield from scalar_fields(item, str(key))
    elif isinstance(value, list):
        for item in value:
            yield from scalar_fields(item, field_name)
    else:
        yield field_name, value


FIELD_TYPES = {
    "email": "email",
    "email_address": "email",
    "phone": "phone",
    "telephone": "phone",
    "mobile": "phone",
    "email_hash": "email_hash",
    "subject_id": "subject_id",
    "customer_id": "subject_id",
    "account_id": "account_id",
}


class IndexedRecord:
    """Pre-normalized representation of an evidence record for fast exact matching."""

    __slots__ = ("scalar_entries", "scalar_tokens", "norm_text")

    def __init__(self, record: dict[str, Any]) -> None:
        entries: list[tuple[str, str, str]] = []
        tokens: set[str] = set()
        for field_name, value in scalar_fields(record):
            if not isinstance(value, (str, int, float)) or value is None:
                continue
            kind = FIELD_TYPES.get(field_name.casefold(), "")
            typed_norm = normalize(value, kind)
            generic_norm = normalize(value)
            entries.append((field_name, typed_norm, generic_norm))
            tokens.add(typed_norm)
            tokens.add(generic_norm)
        self.scalar_entries = entries
        self.scalar_tokens = frozenset(tokens)
        self.norm_text = normalize(record.get("_text", ""))

    def match(
        self, identifiers: dict[str, tuple[str, str]], long_tokens: list[str]
    ) -> list[dict[str, str]]:
        matches: list[dict[str, str]] = []
        if not self.scalar_tokens.isdisjoint(identifiers):
            for field_name, typed_norm, generic_norm in self.scalar_entries:
                identity = identifiers.get(typed_norm) or identifiers.get(generic_norm)
                if identity:
                    identifier_type, source_ref = identity
                    matches.append(
                        {
                            "field": field_name,
                            "identifier_type": identifier_type,
                            "source_ref": source_ref,
                        }
                    )
        text = self.norm_text
        if text:
            for token in long_tokens:
                if token not in text:
                    continue
                if re.search(
                    r"(?<![A-Za-z0-9@._+-])" + re.escape(token) + r"(?![A-Za-z0-9@._+-])", text
                ):
                    identifier_type, source_ref = identifiers[token]
                    matches.append(
                        {
                            "field": "document_text",
                            "identifier_type": identifier_type,
                            "source_ref": source_ref,
                        }
                    )
        return matches


def exact_matches(
    record: dict[str, Any], identifiers: dict[str, tuple[str, str]]
) -> list[dict[str, str]]:
    long_tokens = [token for token in identifiers if len(token) >= 5]
    return IndexedRecord(record).match(identifiers, long_tokens)


def contains_identifier_text(value: Any, identifiers: set[str]) -> bool:
    text = normalize(value)
    for token in identifiers:
        if len(token) < 5 or token not in text:
            continue
        if re.search(r"(?<![A-Za-z0-9@._+-])" + re.escape(token) + r"(?![A-Za-z0-9@._+-])", text):
            return True
    return False
