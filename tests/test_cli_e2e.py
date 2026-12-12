"""``arsenal`` driven end to end as a subprocess, against a fake tool.

The other suites test the pieces; this one runs the real entry point the way a
user does - separate process, real exit codes, real stdout/stderr split - over
``tests/fixtures``, where ``bcrp`` and ``bcrp-mcp`` are a stand-in that honours
the spec. No network, no API keys, no sibling repositories.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fixtures import fake_workspace

SRC = Path(__file__).resolve().parents[1] / "src"


@pytest.fixture
def env(tmp_path):
    environment = fake_workspace.build(tmp_path)
    # Run the source tree under test, whatever happens to be installed.
    environment["PYTHONPATH"] = str(SRC) + os.pathsep + environment.get("PYTHONPATH", "")
    return environment


def arsenal(env, *argv, timeout=120):
    return subprocess.run(
        [sys.executable, "-m", "arsenal", *argv],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=env, timeout=timeout, stdin=subprocess.DEVNULL,
    )


def test_root_level_format_flag_is_honoured(env):
    # Regression: `arsenal -f json list` printed a table.
    result = arsenal(env, "-f", "json", "list")
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["ok"] is True and payload["command"] == "list"


def test_root_level_quiet_flag_is_honoured(env, tmp_path):
    # Regression: the subparser's default reset `-q` to False.
    out = tmp_path / "list.csv"
    result = arsenal(env, "-q", "-o", str(out), "list", "-f", "csv")
    assert result.returncode == 0
    assert result.stderr == ""
    assert out.read_text(encoding="utf-8").startswith("tool,status")


def test_list_resolves_the_faked_tool_as_installed_and_the_rest_as_missing(env):
    rows = json.loads(arsenal(env, "list", "-f", "json").stdout)["rows"]
    status = {row["tool"]: row["status"] for row in rows}
    assert status.pop("bcrp") == "installed"
    assert set(status.values()) == {"missing"}


def test_doctor_grades_a_compliant_tool_through_every_tier(env):
    result = arsenal(env, "doctor", "bcrp", "--live", "--mcp", "-f", "json")
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)["data"]["reports"][0]
    statuses = {f["check"]: f["status"] for f in report["findings"]}
    assert report["compliant"] is True
    # The example carries a quoted `|`; it must run, not be skipped as unparsable.
    assert statuses["live.envelope"] == "pass"
    assert statuses["live.count"] == "pass"
    assert statuses["live.cache"] == "pass"
    assert statuses["mcp"] == "pass"
    assert statuses["mcp.tools"] == "pass"


def test_doctor_fails_a_missing_tool_with_exit_code_one(env):
    result = arsenal(env, "doctor", "scopus", "-f", "json")
    assert result.returncode == 1
    report = json.loads(result.stdout)["data"]["reports"][0]
    first = report["findings"][0]
    assert (first["check"], first["status"]) == ("available", "fail")


def test_doctor_reports_a_hung_tool_instead_of_crashing(env):
    # Regression: a tool that printed something and then hung crashed the
    # whole audit with a TypeError traceback.
    env["FAKE_TOOL_HANG"] = "6"
    result = arsenal(env, "doctor", "bcrp", "--timeout", "2", "-f", "json")
    assert "Traceback" not in result.stderr, result.stderr
    assert result.returncode == 1
    report = json.loads(result.stdout)["data"]["reports"][0]
    details = {f["check"]: f["detail"] for f in report["findings"] if f["status"] == "fail"}
    assert "timeout" in details["help"]
    assert "did not finish" in details["describe"]


def test_doctor_rejects_an_unknown_tool_with_a_usage_envelope(env):
    result = arsenal(env, "doctor", "nope", "-f", "json")
    assert result.returncode == 2
    assert json.loads(result.stdout)["error"]["code"] == "usage"


def test_search_finds_a_command_by_the_row_field_it_produces(env):
    result = arsenal(env, "search", "fixture_value", "-f", "json")
    assert result.returncode == 0
    hits = json.loads(result.stdout)["rows"]
    assert [(h["tool"], h["command"]) for h in hits] == [("bcrp", "series")]


def test_run_passes_arguments_and_exit_code_through_verbatim(env):
    # Regression: every `--` was stripped, not just the leading separator.
    env["FAKE_TOOL_EXIT"] = "5"
    result = arsenal(env, "run", "bcrp", "echo", "a", "--", "-b", "c d")
    assert json.loads(result.stdout) == ["a", "--", "-b", "c d"]
    assert result.returncode == 5


HOSTILE_ARGS = [
    "a&echo injected",
    "type:article|review",
    "%PATH%",
    "50%",
    'say "hi"',
    "<in>out^(x)!",
    "C:\\trailing\\",
    "",
    "Perú",
]


def test_run_passes_shell_metacharacters_through_untouched(env):
    # On Windows the fake tool is a `.cmd` shim, so these go through cmd.exe;
    # unescaped, `&` would start a second command and `%PATH%` would expand.
    result = arsenal(env, "run", "bcrp", "echo", *HOSTILE_ARGS)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == HOSTILE_ARGS
    assert "injected" not in result.stderr


def test_run_reports_a_missing_runtime_as_not_installed(env, tmp_path):
    # A checkout exists but its runtime is not on PATH: exit 3, no traceback.
    workspace = Path(env["ARSENAL_WORKSPACE"])
    (workspace / "MEF-mcp").mkdir()
    env["PATH"] = str(tmp_path / "empty-bin")
    result = arsenal(env, "run", "mef", "--help")
    assert result.returncode == 3, result.stderr
    assert "Traceback" not in result.stderr
    assert "go is not installed" in result.stderr


def test_run_an_unknown_tool_is_a_usage_error(env):
    assert arsenal(env, "run", "nope").returncode == 2


def test_describe_is_the_arsenals_own_valid_manifest(env):
    result = arsenal(env, "describe", "--json")
    manifest = json.loads(result.stdout)
    assert manifest["name"] == "arsenal"
    assert "SUPPRESS" not in result.stdout


def test_no_command_prints_help_and_exits_two(env):
    result = arsenal(env)
    assert result.returncode == 2
    assert "usage: arsenal" in result.stdout
