"""Build a throwaway workspace where ``bcrp`` and ``bcrp-mcp`` are the fake tool.

Shared by the end-to-end tests and ``scripts/smoke_installed.py`` so both
exercise exactly the same fixture. Nothing here touches the network.

The workspace holds only ``ARSENAL-SPEC.md`` — no project checkouts — so every
registered tool except the faked one resolves as missing, and the faked one
resolves through its console-script shim on PATH, the way an installed tool
does.
"""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

FAKE_TOOL = Path(__file__).resolve().parent / "fake_tool.py"


def _write_shim(bin_dir: Path, name: str, mode: str, python: str) -> None:
    if os.name == "nt":
        # PATHEXT makes shutil.which find `bcrp.cmd` for a bare `bcrp`.
        (bin_dir / (name + ".cmd")).write_text(
            f'@"{python}" "{FAKE_TOOL}" {mode} %*\r\n', encoding="utf-8"
        )
        return
    shim = bin_dir / name
    shim.write_text(f'#!/bin/sh\nexec "{python}" "{FAKE_TOOL}" {mode} "$@"\n', encoding="utf-8")
    shim.chmod(shim.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def build(root: Path, python: str | None = None) -> dict[str, str]:
    """Create the fixture under ``root`` and return the environment that uses it.

    The returned mapping is a full environment: the current one plus
    ``ARSENAL_WORKSPACE``, a PATH with the shims first, an isolated HOME so the
    index cache never touches the real one, and the fake tool's cache dir.
    """
    python = python or sys.executable
    workspace = root / "workspace"
    bin_dir = root / "bin"
    home = root / "home"
    for directory in (workspace, bin_dir, home):
        directory.mkdir(parents=True, exist_ok=True)
    (workspace / "ARSENAL-SPEC.md").write_text("# fixture spec\n", encoding="utf-8")
    _write_shim(bin_dir, "bcrp", "cli", python)
    _write_shim(bin_dir, "bcrp-mcp", "mcp", python)

    env = dict(os.environ)
    env.update(
        {
            "ARSENAL_WORKSPACE": str(workspace),
            "PATH": str(bin_dir) + os.pathsep + env.get("PATH", ""),
            "HOME": str(home),
            "USERPROFILE": str(home),  # what Path.home() reads on Windows
            "FAKE_TOOL_STATE": str(root / "state"),
            "NO_COLOR": "1",
            "PYTHONIOENCODING": "utf-8",
        }
    )
    return env
