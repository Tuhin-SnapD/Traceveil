# API

The command line is the supported surface. The modules below are the ones the CLI uses and can be
imported directly; their names are stable within a major version.

## Command line

```console
traceveil audit --workspace DIR [--output PATH] [--format json|csv|html] [--verbose]
traceveil validate --workspace DIR [--json]
traceveil diff --baseline OLD.json --current NEW.json [--output PATH]
traceveil ui [--workspace DIR] [--report PATH] [--host 127.0.0.1] [--port 8765] [--no-open]
```

`audit` reads four inputs from the workspace (`requests.csv`, `identities.csv`, `policies.csv`,
`manifest.csv`) plus the evidence files the manifest names, and writes
`<workspace>/traceveil-report.<format>` unless `--output` says otherwise. `--verbose` prints evidence
extraction warnings that are otherwise kept in the report's uncertainty notes.

## `traceveil.engine`

```python
from pathlib import Path
from traceveil.engine import run_audit

report = run_audit(Path("workspace"), write_output=False)
for result in report["results"]:
    print(result["request_id"], result["decision"], result["severity"])
```

`run_audit(workspace, output=None, *, policy_overrides=None, write_output=True)` returns the report
as a dict. `policy_overrides` maps a category to a `Policy`, which is how you try a stricter rule
without editing `policies.csv`.

## `traceveil.models`

`Policy(category, action, allowed_fields=frozenset())` and `AuditResult`, the per-request result:
`request_id`, `subject_id`, `decision`, `audit_at`, `evidence_count`, `matched_records`, `findings`,
`remediation`, `verification`, `uncertainty`, `severity` and `risk_score`.

## `traceveil.reports`

| Function | What it does |
| --- | --- |
| `validate_workspace(path)` | Checks the four inputs and whether the optional extractors are available. |
| `export_csv(report)` | Renders a report as CSV. |
| `export_html(report)` | Renders a report as a self-contained HTML page. |
| `diff_reports(baseline, current)` | Compares two reports: new, resolved and changed findings. |
| `simulate_policies(workspace, rules)` | Re-runs policy evaluation with candidate rules and reports the difference. |

## `traceveil.readers`

`read_evidence(manifest, workspace)` reads every source the manifest names.
`read_evidence_with_status` returns the records plus per-source metadata. `get_capabilities()` reports
whether `pypdf` and Tesseract are available, which is what `traceveil validate` prints.

## `traceveil.identity`

`exact_matches(records, identifiers)` returns the records that contain an identifier exactly, with the
field and the identifier that matched. Normalization and identifier masking live here too, so a report
never prints a full identifier it did not have to.
