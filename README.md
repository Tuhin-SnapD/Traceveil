---
title: Traceveil
emoji: 🕵️
colorFrom: indigo
colorTo: gray
sdk: gradio
sdk_version: 6.33.0
app_file: space/app.py
pinned: false
license: mit
short_description: Evidence-first audit console for data-deletion
python_version: "3.12"
---

# Traceveil

A deletion request gets marked complete while the same personal data is still in a replica, a search index, an export, a support attachment or a backup. A workflow status says what a system claims it did. It is not evidence of the state that remains.

[![CI](https://github.com/Tuhin-SnapD/Traceveil/actions/workflows/central-ci.yml/badge.svg)](https://github.com/Tuhin-SnapD/Traceveil/actions/workflows/central-ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/Tuhin-SnapD/Traceveil/blob/main/LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://github.com/Tuhin-SnapD/Traceveil/blob/main/pyproject.toml)
[![Live demo](https://img.shields.io/badge/demo-live%20on%20Hugging%20Face-yellow.svg)](https://tuhin-snapd-traceveil.hf.space)

[Try the live demo in your browser](https://tuhin-snapd-traceveil.hf.space)


Traceveil is a local, evidence-first toolkit and interactive audit console for auditing personal-data deletion across distributed systems. It links each request to trusted current and historical identifiers, evaluates supplied evidence as of a point-in-time cutoff, applies category-specific retention policies, scores residual risk, and produces reviewable reports with findings, proposed remediations, verification checks, and uncertainty notes.

Traceveil runs locally on Python's standard library, never executes destructive actions against live systems, does not call an LLM, and never sends your evidence over the network.

> **Status:** the audit engine, CLI, local web console and JSON/CSV/HTML exports are implemented and covered by end-to-end tests. PDF and OCR readers are optional extras (`pip install -e ".[pdf,ocr]"`). Known limits are in [Trust boundaries and limitations](#trust-boundaries-and-limitations).

![Traceveil Web UI Overview](https://raw.githubusercontent.com/Tuhin-SnapD/Traceveil/main/docs/traceveil-ui-overview.png)

## The short version

**Number.** The bundled corpus (`data/sample-corpus/`): **518 deletion requests** checked against **95 evidence sources** and **4,012 identity assertions**, audited in **about 2 seconds on Python 3.10** on the standard library, with no LLM and no network. It produced **68 findings**, 21 of them data still present, and 12 requests at CRITICAL severity.

Reproduce line for that timing: five consecutive runs of the command below on the prepared corpus, Python 3.10.12, took 1.955 s to 1.976 s, median 1.965 s. The corpus size and the determinism are the claims; the seconds are one machine's.

```bash
python tools/prepare_workspace.py
PYTHONPATH=src python -m traceveil audit --workspace build/sample-corpus-workspace
```

**For.** Privacy engineers, DPOs and backend teams who have to answer "can we show this person's data is actually gone?" with something better than a ticket marked Done.

**Demo.** [tuhin-snapd-traceveil.hf.space](https://tuhin-snapd-traceveil.hf.space), or locally with `python -m traceveil ui --workspace examples/minimal`.

### Instead of

| Instead of | Use it when | This is for |
|---|---|---|
| A privacy platform's deletion module | You need request intake, vendor chasing and attestation collection across a long vendor list | Checking evidence you already hold, offline, and scoring what still remains |
| A spreadsheet per request | There is one system, a handful of requests, and one person doing it | Several systems, replicas, exports and backups, with an audit you can diff and repeat |
| Each vendor's own delete API | You only need to trigger the deletion | Proving the state afterwards, including in systems that have no API |

---

## Why Traceveil?

A deletion job can succeed in one service while a replica, search index, export, support attachment, backup, or enabled sync still contains the same personal data. A workflow status is a claim about work performed; it is not proof of the resulting state. Traceveil separates claims from evidence by recording what each source says, when that source was captured, which exact identifier linked it to a subject, and what the configured policy requires.

## What it does

- **Workspace Ingestion**: Reads `requests.csv`, `identities.csv`, `policies.csv`, and `manifest.csv` from a local workspace directory.
- **Multi-Format Evidence Readers**: Ingests CSV, TSV, JSON, JSONL/NDJSON, SQLite-compatible SQL scripts, plain text, key-value logs, and newline-delimited JSON logs.
- **Optional PDF & Screenshot OCR Extraction**: Extracts PDF text via `pypdf` and image text via `Pillow`, `pytesseract`, and the Tesseract executable (including automatic discovery of standard Windows Tesseract install locations when absent from `PATH`).
- **Exact Identity Linking with Provenance**: Links subjects using high-confidence (`high`, `verified`, `authoritative`) assertions within validity windows; shared identifiers and low-confidence links are never treated as automatic matches.
- **Point-in-Time Cutoff Filtering**: Excludes evidence captured or observed after `audit_at` from decisions while tracking `excluded_post_audit_count`.
- **Policy Evaluation & Risk Scoring**: Applies `DELETE`, `REDACT`, `ANONYMIZE`, and `RETAIN` rules, detects enabled sync/replication flows (`ACTIVE_RECREATION_PATH`) and allowed restore paths (`RESTORE_RISK`), and computes per-request `risk_score` (`0`–`100`) and `severity` (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`, `NONE`).
- **Workspace Validation, Diffing & Multi-Format Exports**: Validates workspace schemas and extractor readiness (`validate`), compares baseline vs. current audit runs (`diff`), and exports reports in JSON, CSV, or standalone printable HTML.
- **Local Web UI & Policy Simulator**: Serves an interactive single-page audit console (`traceveil ui`) on `127.0.0.1` with live filtering, evidence & screenshot/OCR previews, system risk matrices, and a non-destructive What-If Policy Simulator.

## Audit pipeline

```mermaid
flowchart LR
    A[Request] --> B[Identity history]
    C[Evidence manifest] --> D[Format readers & OCR/PDF]
    B --> E[Exact identity linking]
    D --> E
    E --> F[Audit-time cutoff filter]
    F --> G[Policy & risk evaluation]
    G --> H[Analytics, findings & actions]
    H --> I[JSON / CSV / HTML / Web UI]
```

The engine records why each resource matched, which source described its state, and which policy determined its treatment. Ambiguous, unmapped, or missing links remain visible as uncertainty rather than silently passing.

## Quick start

Python 3.10 or newer is required.

```bash
pip install traceveil-audit
traceveil validate --workspace examples/minimal
```

To work on Traceveil itself, from a clone:

```bash
python -m venv .venv
```

Activate the environment, then install Traceveil in editable mode:

```bash
# macOS / Linux
source .venv/bin/activate

# Windows PowerShell
.venv\Scripts\Activate.ps1

python -m pip install -e .
```

If you do not want to install the package, run directly from the repository root with `src` on `PYTHONPATH`:

```bash
# macOS / Linux
PYTHONPATH=src python -m traceveil audit --workspace examples/minimal

# Windows PowerShell
$env:PYTHONPATH = "src"
python -m traceveil audit --workspace examples/minimal
```

Run the included synthetic workspace:

```bash
traceveil audit --workspace examples/minimal
```

This writes `examples/minimal/traceveil-report.json`. Choose another path or format with `--output` and `--format`:

```bash
python -m traceveil audit --workspace examples/minimal --output build/review.json
python -m traceveil audit --workspace examples/minimal --format csv --output build/review.csv
python -m traceveil audit --workspace examples/minimal --format html --output build/review.html
```

Use `--verbose` to display parser and optional extractor warnings.

## Local Web UI Console

Launch the interactive Web UI console (pure Python standard library, bound to `127.0.0.1` by default):

```bash
python -m traceveil ui --workspace examples/minimal --port 8765
```

Or launch it against the prepared sample corpus and pre-generated report:

```bash
python -m traceveil ui \
  --workspace build/sample-corpus-workspace \
  --report build/sample-corpus-report.json \
  --port 8765
```

Pass `--no-open` if you do not want Traceveil to automatically open your default browser.

### Web UI views

1. **Overview**:
   - Interactive KPI cards (**Total Requests**, **Action Required**, **Indeterminate**, **Clear**, **Not Applicable**) — click any card to jump to filtered requests.
   - Decision & Severity distribution charts plus aggregated Findings & Proposed Actions counts.
   - **System Risk Matrix** showing matched records, state counts, findings, active flows, restore risks, and unmapped categories per `system_id` (click any row to filter requests by that system).
   - **Category & Policy Coverage** table highlighting mapped treatments vs. `UNMAPPED` categories.
2. **Requests Explorer**:
   - Instant search across request IDs, subject IDs, request text, systems, and resource IDs, plus filters for Decision, Severity, System, Finding Kind, and Risk/Time sorting.
   - Paginated table paired with a detail drawer showing audit metadata, masked `resolved_identifiers`, **Findings & Actions**, **Matched Records** (with one-click **Inspect Source** modal), and **Uncertainty** notes.
3. **Evidence & Manifest**:
   - Filterable manifest source table (`evidence_id`, `system_id`, `format`, `record_count`, ingestion status, `captured_at`).
   - Path-confined live preview pane rendering CSV/JSON/text/SQL/log files, extracted PDF text, or screenshot `.png`/`.jpg` images alongside their Tesseract OCR text.
4. **Policy Simulator**:
   - Automatically pre-populates rules for `UNMAPPED` categories discovered in the workspace.
   - Add, edit, or remove temporary `DELETE`, `REDACT`, `ANONYMIZE`, or `RETAIN` rules (with `allowed_fields`) and click **Simulate Policy Impact** to preview before/after decision counts and per-request transitions without modifying workspace files.
5. **Diagnostics & Diff**:
   - Live workspace schema, evidence boundary, and PDF/OCR capability validation.
   - Upload any baseline `traceveil-report.json` to compare decision and finding changes against the active audit.

## CLI Reference

| Command | Purpose | Key Options |
| --- | --- | --- |
| `traceveil audit` | Audit every request in a workspace | `--workspace PATH` (required), `--output PATH`, `--format json\|csv\|html`, `--verbose` |
| `traceveil validate` | Validate workspace CSVs, evidence paths, and PDF/OCR readiness | `--workspace PATH` (required), `--json` |
| `traceveil diff` | Compare two JSON audit reports for transitions and deltas | `--baseline PATH` (required), `--current PATH` (required), `--output PATH` |
| `traceveil ui` | Start the local Web UI HTTP server | `--workspace PATH`, `--report PATH`, `--host 127.0.0.1`, `--port 8765`, `--no-open` |

Examples:

```bash
# Validate workspace health and optional extractors
python -m traceveil validate --workspace build/sample-corpus-workspace

# Compare two reports and save diff JSON
python -m traceveil diff --baseline build/old.json --current build/new.json --output build/diff.json
```

## Run the included sample corpus

Traceveil includes a larger fictional deletion-audit corpus under `data/sample-corpus/`. Prepare it into the generic workspace format, validate it, and audit it:

```bash
python tools/prepare_workspace.py
python -m traceveil validate --workspace build/sample-corpus-workspace
python -m traceveil audit \
  --workspace build/sample-corpus-workspace \
  --output build/sample-corpus-report.json
```

The preparation command copies the evidence into a self-contained workspace and normalizes the request, identity history, policy, and evidence-manifest files. It refuses to overwrite an existing destination; remove `build/sample-corpus-workspace` before preparing it again, or choose another destination with `--output`. The corpus is fictional and useful for experimenting with the workflow; its request-language authorization mapping is heuristic, so review those inputs before using any result for real decisions.

To normalize another corpus, use `tools/prepare_workspace.py --source PATH --output PATH` as a reference adapter, or create the four workspace CSV files directly.

## Verify the installation

Run the standard-library unit and integration test suite from the repository root:

```bash
# macOS / Linux
PYTHONPATH=src python -m unittest discover -s tests -v

# Windows PowerShell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

The test suite verifies end-to-end CLI auditing on a fresh copy of `examples/minimal`, analytics and risk scoring, CSV/HTML exports, workspace validation, policy simulation, report diffing, and the Web UI HTTP API endpoints. For a full-corpus smoke run, execute the sample corpus commands above and confirm the CLI reports that it audited `518` requests.

## Workspace format

A workspace is a directory with four CSV control files and the evidence paths they reference:

```text
workspace/
├── requests.csv
├── identities.csv
├── policies.csv
├── manifest.csv
└── evidence/
    ├── records.jsonl
    └── ...
```

Traceveil treats timestamps without an offset as UTC when comparing audit cutoffs,
identity validity windows and evidence times. Use `Z` or an explicit offset such as
`+05:30` to specify the intended instant. The JSON report records this default in
`naive_timestamp_timezone`.

### `requests.csv`

| Column | Purpose |
| --- | --- |
| `request_id` | Unique request identifier |
| `subject_id` | Stable internal subject key |
| `requested_at` | Time the request was received (ISO 8601) |
| `audit_at` | Point-in-time cutoff (ISO 8601) |
| `authorization` | `DELETE`, `DELETION_AUTHORIZED`, or `AUTHORIZED` to authorize a deletion audit; other values produce `NOT_APPLICABLE` |
| `request_text` | Human-readable request context for reviewers |

### `identities.csv`

| Column | Purpose |
| --- | --- |
| `subject_id` | Stable internal key that owns the identity value |
| `identifier_type` | For example `email`, `phone`, `email_hash`, or `subject_id` |
| `identifier_value` | Exact identifier value; never fuzzy-matched |
| `valid_from`, `valid_to` | Optional ISO 8601 validity window |
| `confidence` | Accepts `high`, `verified`, or `authoritative` for automatic matching |
| `source_ref` | Provenance label for the identity assertion |

### `policies.csv`

| Column | Purpose |
| --- | --- |
| `category` | Evidence record category |
| `required_action` | `DELETE`, `REDACT`, `ANONYMIZE`, or `RETAIN` |
| `allowed_fields` | Semicolon-separated field names permitted to remain |

### `manifest.csv`

| Column | Purpose |
| --- | --- |
| `evidence_id` | Stable citation included in the report |
| `path` | Evidence path relative to the workspace |
| `system_id` | Source system label used when a record has none |
| `captured_at` | ISO 8601 capture time; later captures are excluded |

Evidence records should include a `resource_id` (or `id`), `category`, and subject identifiers such as `subject_id`, `email`, or `phone`. Optional fields such as `state`, `enabled`, `restore_allowed`, `observed_at`, `event_time`, and `updated_at` help Traceveil reconstruct state and recreation risk. JSON can nest the record in a larger document; SQL rows may store a JSON string in a column.

See [`examples/minimal`](examples/minimal) for a complete synthetic workspace and [`PROBLEM_STATEMENT.md`](PROBLEM_STATEMENT.md) for the project contract.

## Reading the report

Each request receives one decision:

- **`CLEAR`** — linked records were observed and all discovered records satisfy the configured treatment.
- **`ACTION_REQUIRED`** — evidence shows a policy violation or a process that can recreate data.
- **`NOT_APPLICABLE`** — the request's authorization field does not authorize deletion.
- **`INDETERMINATE`** — evidence is missing, ambiguous, unmapped, or insufficient to support a conclusion.

Each result also includes:

- **`severity` & `risk_score`**: deterministic risk rating (`0`–`100`, `NONE` to `CRITICAL`) weighted by active recreation/restore paths (`40`), remaining data (`30`), retained records with unallowed identifiers (`25`), remaining identifiers (`20`), and uncertainty (`15`–`25`).
- **`findings`, `remediation`, and `verification`**: proposed actions are clearly separated from verified evidence states; Traceveil never executes deletion, redaction, sync changes, or restore blocks.
- **`uncertainty`**: calls out missing policy mappings, unknown states, shared identifiers, and lack of linked evidence instead of treating silence as proof.
- **`analytics` & `manifest_summary`**: top-level aggregations across systems, categories, findings, source load status, and extractor capabilities.

## Trust boundaries and limitations

Traceveil is a deterministic audit aid, not a legal determination or a guarantee that every system has been searched. Its conclusions are only as complete as the workspace manifest, source evidence, identity history, and policy supplied by the operator. Exact matching avoids risky fuzzy attribution but can miss transformed, tokenized, or unrecorded identifiers. Shared identifiers are excluded from automatic matches. The Web UI binds only to `127.0.0.1` by default and confines evidence previews strictly within the active workspace directory. For production use, review the report, validate source coverage, define your own authorization and retention policy, and protect the workspace because evidence may contain personal data.

PDF and image extraction are best-effort optional capabilities. Install the relevant Python extras; image OCR also requires a separately installed Tesseract executable. Extraction warnings mean the relevant artifact may not have contributed evidence.

## Project layout

```text
src/traceveil/       CLI, readers, identity matcher, audit engine, exports, and Web UI server
src/traceveil/ui/    Static local Web UI assets (HTML, CSS, vanilla JS)
docs/                Documentation assets and UI screenshots
examples/minimal/    Synthetic end-to-end workspace
data/sample-corpus/  Fictional sample input corpus and evidence files
tools/               Corpus-to-workspace preparation utility
tests/               Standard-library unit, CLI, and Web UI API tests
PROBLEM_STATEMENT.md Generic product problem and output contract
```

## Development

Install optional extractors as needed:

```bash
python -m pip install -e ".[pdf,ocr]"
```

The `ocr` extra installs Python packages only (`Pillow`, `pytesseract`). Image OCR also requires the Tesseract executable (`tesseract`) installed on the operating system (available on `PATH` or, on Windows, in standard `Tesseract-OCR` installation directories). If Tesseract is missing, Traceveil logs that OCR was skipped and continues with the other evidence.

The project has no required third-party runtime dependencies. Keep personal workspaces, generated reports, secrets, and real customer data out of version control. See [`.gitignore`](.gitignore).

## License

MIT. See [`LICENSE`](https://github.com/Tuhin-SnapD/Traceveil/blob/main/LICENSE).
