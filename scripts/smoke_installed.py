"""Smoke test of an *installed* research-arsenal, the way a user gets it.

Run it with the interpreter of a clean virtualenv where only the built wheel
was installed, from a directory outside the repository:

    /path/to/venv/bin/python -I scripts/smoke_installed.py

It drives the ``arsenal`` console script of that virtualenv against the fake
tool in ``tests/fixtures`` - no network, no API keys, no sibling repositories -
and checks what a user would notice: the script exists and starts, the package
really has zero runtime dependencies, discovery and search find the tool, the
audit grades it through the CLI, live and MCP tiers - both as a registered tool
and through ``doctor --cmd`` - and the arsenal passes its own audit.
"""

from __future__ import annotations

import importlib.util
import json
import shlex
import subprocess
import sys
import sysconfig
import tempfile
from importlib.metadata import requires, version
from pathlib import Path

PACKAGE = "research-arsenal"
FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"


def check(condition: bool, message: str) -> None:
    if not condition:
        print(f"FAIL: {message}", file=sys.stderr)
        sys.exit(1)
    print(f"ok   {message}")


def load_fixture_builder():
    spec = importlib.util.spec_from_file_location("fake_workspace", FIXTURES / "fake_workspace.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def arsenal_executable() -> str:
    # Console scripts land in the venv's scripts dir (bin/ or Scripts\).
    scripts = Path(sysconfig.get_path("scripts"))
    for name in ("arsenal", "arsenal.exe"):
        if (scripts / name).is_file():
            return str(scripts / name)
    check(False, f"`arsenal` console script is installed in {scripts}")
    raise AssertionError  # unreachable


def main() -> int:
    # The package under test must come from site-packages, not a checkout.
    import arsenal

    location = Path(arsenal.__file__).resolve()
    check("site-packages" in location.parts, f"arsenal imports from site-packages ({location})")
    check(not requires(PACKAGE), "the installed package declares zero runtime dependencies")

    exe = arsenal_executable()
    with tempfile.TemporaryDirectory(prefix="arsenal-smoke-") as tmp:
        env = load_fixture_builder().build(Path(tmp))

        def run(*argv: str, expect: int = 0) -> subprocess.CompletedProcess[str]:
            result = subprocess.run(
                [exe, *argv], capture_output=True, text=True, encoding="utf-8",
                errors="replace", env=env, cwd=tmp, timeout=180, stdin=subprocess.DEVNULL,
                check=False,
            )
            if result.returncode != expect:
                print(result.stdout, result.stderr, sep="\n", file=sys.stderr)
            check(result.returncode == expect,
                  f"`arsenal {' '.join(argv)}` exits {expect} (got {result.returncode})")
            return result

        out = run("--version").stdout.strip()
        check(out == "arsenal " + version(PACKAGE), f"--version reports the installed version ({out})")
        check("usage: arsenal" in run("--help").stdout, "--help prints usage")

        manifest = json.loads(run("describe", "--json").stdout)
        check(manifest["name"] == "arsenal" and manifest["commands"], "describe --json is a manifest")

        rows = json.loads(run("-f", "json", "list").stdout)["rows"]
        status = {row["tool"]: row["status"] for row in rows}
        check(status.get("bcrp") == "installed", "list finds the fixture tool on PATH")

        hits = json.loads(run("search", "fixture_value", "-f", "json").stdout)["rows"]
        check([(h["tool"], h["command"]) for h in hits] == [("bcrp", "series")],
              "search finds a command by a row field from its manifest")

        doctor = json.loads(run("doctor", "bcrp", "--live", "--mcp", "-f", "json").stdout)
        report = doctor["data"]["reports"][0]
        statuses = {f["check"]: f["status"] for f in report["findings"]}
        check(report["compliant"], "doctor grades the fixture tool compliant")
        for name in ("help", "describe", "live.envelope", "live.cache", "mcp", "mcp.tools"):
            check(statuses.get(name) == "pass", f"doctor check {name} passes")

        run("doctor", "scopus", "-f", "json", expect=1)

        # `doctor --cmd` grades a CLI that is not in the registry, through the
        # same shims a user's PATH would hold.
        windows = sys.platform == "win32"

        def as_cmd(path: Path | str) -> str:
            # --cmd is split like a shell would, so quote paths with spaces.
            return f'"{path}"' if windows else shlex.quote(str(path))

        bin_dir = Path(tmp) / "bin"
        suffix = ".cmd" if windows else ""
        adhoc = json.loads(run(
            "doctor", "--cmd", as_cmd(bin_dir / ("bcrp" + suffix)),
            "--mcp-cmd", as_cmd(bin_dir / ("bcrp-mcp" + suffix)),
            "--live", "--mcp", "-f", "json",
        ).stdout)["data"]["reports"][0]
        check(adhoc["compliant"], "doctor --cmd grades the fixture tool compliant")

        # The arsenal obeys the contract it audits.
        run("doctor", "--cmd", as_cmd(exe), "--name", "arsenal", "-f", "json")
        check(True, "the installed arsenal passes its own audit")

        env["FAKE_TOOL_EXIT"] = "5"
        echoed = run("run", "bcrp", "echo", "a", "--", "b c", expect=5).stdout
        check(json.loads(echoed) == ["a", "--", "b c"], "run passes arguments through verbatim")

    print("smoke test passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
