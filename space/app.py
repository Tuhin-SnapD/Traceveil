"""Traceveil audit console, hosted on a Hugging Face Space.

The Space is linked to github.com/Tuhin-SnapD/Traceveil, so this launcher runs
from a checkout of that repository: every push to ``main`` rebuilds the Space.
It copies the checkout to a writable directory, prepares the sample corpus into
a Traceveil workspace, and serves the project's own console
(``src/traceveil/server.py``) on the port the Space expects.

Nothing here reimplements Traceveil: the audit engine, the readers, the report
builders and the single-page UI are the repository's own files.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent  # the repository checkout this Space is linked to
REPO = Path(os.environ.get("TRACEVEIL_REPO", "/tmp/traceveil-repo"))
PORT = int(os.environ.get("PORT") or os.environ.get("GRADIO_SERVER_PORT") or 7860)

# A free Hugging Face account can only host a Gradio Space on ZeroGPU hardware, and
# ZeroGPU refuses to start a Space that has no @spaces.GPU function, even when the app
# never wants a GPU. Traceveil is pure Python on the CPU, so this probe exists only to
# satisfy that check. ZeroGPU claims a GPU (and spends quota) only when a decorated
# function is actually called, and this one never is.
try:
    import spaces
except ImportError:  # plain CPU host, e.g. running this launcher locally
    spaces = None

if spaces is not None:

    @spaces.GPU
    def _zerogpu_probe(*args, **kwargs):
        """Never called. Exists only to satisfy ZeroGPU's startup detection."""
        raise RuntimeError("_zerogpu_probe is a never-called startup probe")


def zerogpu_startup_report() -> None:
    """Report startup to the ZeroGPU supervisor, which a Gradio app does for us.

    The ``spaces`` package sends that report from inside ``Blocks.launch``, which it
    monkey-patches. This launcher serves the console with the standard library instead
    of calling ``launch()``, so the report has to be sent here; without it the Space is
    stopped with "No @spaces.GPU function detected during startup" even though the probe
    is registered. On a non-ZeroGPU host this does nothing.
    """
    if spaces is None:
        return
    try:
        from spaces.zero import startup as zero_startup
    except ImportError:
        return
    try:
        zero_startup()
        print("ZeroGPU startup report sent", flush=True)
    except Exception as exc:  # never take the process down over the report
        print(f"ZeroGPU startup report failed: {exc!r}", flush=True)


def stage_repo() -> None:
    """Copy the repository checkout into a writable directory.

    The Space serves the code from the checkout itself; the copy exists because
    the console builds its sample-corpus workspace and report inside the
    repository at runtime, and the checkout should stay pristine.
    """
    if (REPO / "src" / "traceveil" / "server.py").is_file():
        return
    if not (SOURCE / "src" / "traceveil" / "server.py").is_file():
        raise SystemExit(f"no Traceveil source found at {SOURCE}")
    REPO.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        SOURCE,
        REPO,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns(".git", "space", "__pycache__", "*.pyc"),
    )


def prepare_workspace() -> Path:
    """Build the sample-corpus workspace with the project's own preparation tool."""
    workspace = REPO / "build" / "sample-corpus-workspace"
    if not (workspace / "manifest.csv").is_file():
        subprocess.run(
            [sys.executable, str(REPO / "tools" / "prepare_workspace.py")],
            check=True,
        )
    return workspace


stage_repo()
sys.path.insert(0, str(REPO / "src"))

from traceveil.server import AuditServerState, _make_handler  # noqa: E402

WORKSPACE = prepare_workspace()
STATE = AuditServerState(workspace=WORKSPACE, search_root=REPO)
_BASE_HANDLER = _make_handler(STATE)


class DemoSandbox(_BASE_HANDLER):
    """Keep every workspace path inside the unpacked demo repository.

    The console is built to run on 127.0.0.1 for one analyst, so it accepts an
    arbitrary workspace directory. On a public Space that would let a visitor point the
    audit at any directory the container can read, so the hosted demo confines workspace
    paths to the bundled repository.
    """

    def _resolve_workspace(self, raw_path):  # type: ignore[override]
        resolved = super()._resolve_workspace(raw_path)
        if resolved != REPO and REPO not in resolved.parents:
            raise ValueError(
                "This hosted demo only audits workspaces inside the bundled repository."
            )
        return resolved


if __name__ == "__main__":
    STATE.ensure_report()
    print(f"Traceveil console listening on http://0.0.0.0:{PORT}", flush=True)
    server = ThreadingHTTPServer(("0.0.0.0", PORT), DemoSandbox)
    zerogpu_startup_report()
    server.serve_forever()
