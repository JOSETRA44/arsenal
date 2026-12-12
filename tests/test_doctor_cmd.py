"""``arsenal doctor --cmd``: grade any CLI against the spec, registered or not.

These go end to end - ``cli.main`` spawning a real fixture CLI and a real
fixture MCP server - because the feature is only worth having if the whole
path works: command splitting, ad-hoc resolution, every check, exit codes.
"""

from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path

import pytest

from arsenal import cli

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FAKE_CLI = FIXTURES / "fake_cli.py"
FAKE_MCP = FIXTURES / "fake_mcp.py"


def command(*parts: object) -> str:
    """A --cmd string, quoted for whichever rules cli._split_command applies."""
    if sys.platform == "win32":
        return " ".join('"' + str(p) + '"' for p in parts)
    return shlex.join(str(p) for p in parts)


def doctor_json(capsys, *argv: str) -> tuple[int, dict]:
    code = cli.main(["doctor", "-q", "-f", "json", *argv])
    return code, json.loads(capsys.readouterr().out)


def findings(payload: dict) -> dict[str, str]:
    report = payload["data"]["reports"][0]
    return {f["check"]: f["status"] for f in report["findings"]}


def test_a_compliant_cli_passes_the_static_audit(capsys):
    code, payload = doctor_json(capsys, "--cmd", command(sys.executable, FAKE_CLI))
    assert code == 0
    assert payload["meta"]["cmd"]
    checks = findings(payload)
    assert {checks[c] for c in ("available", "help", "describe", "manifest.keys", "formats",
                                "exit_codes", "commands", "examples")} == {"pass"}


def test_the_name_defaults_to_the_commands_last_word(capsys):
    _, payload = doctor_json(capsys, "--cmd", command(sys.executable, FAKE_CLI))
    assert payload["rows"][0]["tool"] == "fake_cli"


def test_name_overrides_the_reported_tool(capsys):
    _, payload = doctor_json(capsys, "--cmd", command(sys.executable, FAKE_CLI), "--name", "fake")
    assert payload["rows"][0]["tool"] == "fake"


def test_live_audit_runs_an_example_and_sees_the_cache(capsys, tmp_path, monkeypatch):
    # The example is written as "fake search ..." while the tool is reached
    # through `python fake_cli.py`; the manifest's name is what gets stripped.
    monkeypatch.setenv("FAKE_CLI_CACHE", str(tmp_path / "cache"))
    code, payload = doctor_json(capsys, "--cmd", command(sys.executable, FAKE_CLI), "--live")
    checks = findings(payload)
    assert code == 0
    assert checks["live.envelope"] == "pass"
    assert checks["live.count"] == "pass"
    assert checks["live.cache"] == "pass"


def test_a_lying_count_fails_the_live_audit(capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_CLI_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("FAKE_CLI_BREAK", "count")
    code, payload = doctor_json(capsys, "--cmd", command(sys.executable, FAKE_CLI), "--live")
    assert code == 1
    assert findings(payload)["live.count"] == "fail"


def test_a_broken_describe_fails_with_exit_1(capsys, monkeypatch):
    monkeypatch.setenv("FAKE_CLI_BREAK", "describe")
    code, payload = doctor_json(capsys, "--cmd", command(sys.executable, FAKE_CLI))
    assert code == 1
    assert findings(payload)["describe"] == "fail"


def test_a_command_that_cannot_start_is_a_finding_not_a_traceback(capsys, tmp_path):
    code, payload = doctor_json(capsys, "--cmd", command(tmp_path / "nope"))
    assert code == 1
    report = payload["data"]["reports"][0]
    assert report["findings"][0]["check"] == "available"
    assert report["findings"][0]["status"] == "fail"
    assert "--cmd" in report["findings"][0]["hint"]


def test_mcp_cmd_runs_the_real_handshake(capsys):
    code, payload = doctor_json(
        capsys,
        "--cmd", command(sys.executable, FAKE_CLI),
        "--mcp-cmd", command(sys.executable, FAKE_MCP),
        "--mcp",
    )
    checks = findings(payload)
    assert code == 0
    assert checks["mcp"] == "pass"
    assert checks["mcp.tools"] == "pass"


def test_mcp_without_mcp_cmd_says_how_to_supply_one(capsys):
    _, payload = doctor_json(capsys, "--cmd", command(sys.executable, FAKE_CLI), "--mcp")
    mcp = next(f for f in payload["data"]["reports"][0]["findings"] if f["check"] == "mcp")
    assert mcp["status"] == "fail"
    assert "--mcp-cmd" in mcp["hint"]


@pytest.mark.parametrize(
    "argv",
    [
        ["openalex", "--cmd", "x"],          # both a registered tool and --cmd
        ["--mcp-cmd", "x"],                  # --mcp-cmd needs --cmd
        ["--name", "x"],                     # so does --name
        ["--cmd", ""],                       # nothing to run
        ["--cmd", "unterminated 'quote"],    # unparseable
    ],
)
def test_misuse_is_a_usage_error(argv, capsys):
    if sys.platform == "win32" and argv[-1] == "unterminated 'quote":
        pytest.skip("Windows splitting does not treat single quotes as quoting")
    assert cli.main(["doctor", "-q", *argv]) == 2
    assert "error:" in capsys.readouterr().err


def test_table_output_when_piped_carries_no_escape_codes(capfd):
    cli.main(["doctor", "--cmd", command(sys.executable, FAKE_CLI)])
    assert "\033[" not in capfd.readouterr().out
