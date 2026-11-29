"""Where the architecture spec lives: the consuming repository's root, not this tool's folder.

The tool is generic and is usually consumed from a pinned checkout (for example a git submodule at
`.kit/harness`), so its own location says nothing about where `docs/architecture/` and
`config/arch-doc.data.json` are. Order: `$ARCH_DOC_ROOT`; else the git top level of the current
directory; else the folder two levels above this file (the tool vendored at `tools/arch-doc`).
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path


def repo_root() -> Path:
    env = os.environ.get("ARCH_DOC_ROOT")
    if env:
        return Path(env).resolve()
    try:
        out = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                             check=False, timeout=10)
        if out.returncode == 0 and out.stdout.strip():
            return Path(out.stdout.strip()).resolve()
    except (OSError, subprocess.SubprocessError):
        pass
    return Path(__file__).resolve().parents[2]
