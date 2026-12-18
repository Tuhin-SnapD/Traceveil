# AGENTS.md

Working notes for coding agents (and humans) changing Traceveil.

## What this repo is

Traceveil audits whether personal data was actually deleted across distributed systems. It reads a local workspace (`requests.csv`, `identities.csv`, `policies.csv`, `manifest.csv`) plus evidence files, links each request to identifiers, filters evidence to a point-in-time cutoff, applies retention policy, scores residual risk, and exports findings.

Two constraints define the product, and no change may break them:

1. **No network access at runtime.** No HTTP client, no telemetry, no model calls. Evidence never leaves the machine.
2. **No destructive action.** Traceveil reads evidence and produces reports. It never deletes, edits or re-sends anything against a live system.

It runs on the Python standard library. `pypdf` and `pytesseract`/`Pillow` are optional extras for PDF and image evidence.

## Setup, run, test

```bash
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"                    # extras: ".[pdf,ocr]"
python -m pytest
PYTHONPATH=src python -m traceveil audit --workspace examples/minimal
PYTHONPATH=src python -m traceveil ui --workspace examples/minimal   # local console on 127.0.0.1
```

CI runs `pytest` and the shared Python pipeline in `Tuhin-SnapD/github-maintenance`.

## Where things live

- `src/traceveil/engine.py` - audit orchestration: linking, cutoff, policy, risk scoring.
- `src/traceveil/identity.py` - identifier linking and provenance rules.
- `src/traceveil/readers.py` - CSV/TSV/JSON/JSONL/log/SQL/PDF/OCR evidence readers.
- `src/traceveil/models.py` - request, evidence, finding and report types.
- `src/traceveil/reports.py` - JSON, CSV and standalone HTML output.
- `src/traceveil/server.py` - the local console (`http.server`, loopback only).
- `src/traceveil/ui/` - console HTML/CSS/JS.
- `src/traceveil/cli.py` - `audit`, `validate`, `diff`, `ui` commands.
- `examples/minimal/` - the smallest workspace that exercises the full pipeline.
- `tests/` - end-to-end and feature/UI tests.

## Rules that keep the audit honest

1. Uncertainty stays visible. A low-confidence or shared identifier must never silently become a match; ambiguous links surface as uncertainty in the report.
2. Evidence after the audit cutoff never affects a decision; it is counted as excluded, not ignored.
3. Every finding cites the source record and the identifier that produced it.
4. Policy evaluation is deterministic and explained; no heuristics that cannot be described in the report.
5. Do not add a dependency that phones home. If a feature needs one, say so in the pull request and default it off.
6. Do not describe a planned capability as implemented. `PROBLEM_STATEMENT.md` and the README's limits section are the honest baseline.

## Style

- Python 3.10+ (CI targets 3.12). Standard library first; a new dependency needs a reason.
- Tests: end-to-end behaviour in `tests/`, with a small workspace fixture rather than mocks of the pipeline.
- Commits: imperative subject, body explains the audit guarantee affected.
