# Contributing to Traceveil

Traceveil exists because "the deletion job succeeded" is not evidence that the data is gone. Contributions that sharpen that distinction are the most useful ones.

## Good first contributions

- A reader for another evidence format (CAMT.053, Salesforce export, S3 inventory manifest) with a fixture and a test.
- A policy case: a retention rule with a sync or restore path that the current engine classifies wrongly.
- A workspace validation rule that catches a mistake early (duplicate identifier, unparseable manifest row, missing timestamp).

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
python -m pip install -e ".[dev]"
python -m pytest
PYTHONPATH=src python -m traceveil audit --workspace examples/minimal
```

## Pull requests

- One change per pull request. Explain the audit behaviour that changes and how you verified it.
- `python -m pytest` must pass. Add a fixture under `examples/` or `tests/` for new behaviour.
- No new runtime dependency without a reason, and nothing that makes a network call at audit time.
- Never weaken identity linking or cutoff filtering to make a test pass; those are the guarantees the tool sells.
- If you used an AI assistant, say so and verify its output. You are responsible for the change.

## Reporting bugs

Include the workspace shape (column names, not real personal data), the command, the expected classification and what you got. Redact real identifiers before pasting anything.

## Code of conduct

Be direct and be kind. Critique the design, not the person.
