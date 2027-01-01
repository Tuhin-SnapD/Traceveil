# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[semantic versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2027-01-01

### Added

- `traceveil audit`: audit every request in a workspace and write a JSON, CSV or HTML report.
- `traceveil validate`: check the workspace inputs and report whether the optional extractors
  (PDF text, screenshot OCR) are usable.
- `traceveil diff`: compare two JSON reports and show what changed.
- `traceveil ui`: a local web console for reading a report.
- Evidence readers for CSV, TSV, JSON, JSONL, SQL, plain text, key-value logs and NDJSON logs, with
  optional `pypdf` and Tesseract extraction.
- Exact identifier matching with provenance, an audit-time filter, per-category `DELETE`, `REDACT`,
  `ANONYMIZE` and `RETAIN` policies, and detection of enabled flows and allowed restore paths.
- Deterministic reports with findings, remediation, verification checks and uncertainty notes.
- A bundled sample corpus of 518 requests over 95 evidence sources, so the audit runs without a
  download.
- Published on PyPI as `traceveil-audit`; the command is `traceveil`.
