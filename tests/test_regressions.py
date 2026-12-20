"""Regression tests for defects found on 2026-12-12, one per bug.

Each test failed on the code before its fix. They run hermetically: fake tools
point at checkouts under ``tmp_path``, and ``shutil.which`` is narrowed so a
runtime can be made to look absent regardless of what this machine has.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from arsenal import cli, doctor, index, lifecycle, registry
from arsenal.registry import Tool
from arsenal.runner import ToolUnavailable, _run_once, invoke

REAL_WHICH = shutil.which
FAKE_TOOL = Path(__file__).resolve().parent / "fixtures" / "fake_tool.py"


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """An empty fake workspace, and an index cache that lives inside it."""
    monkeypatch.setattr(registry, "WORKSPACE", tmp_path)
    monkeypatch.setattr(registry, "WORKSPACE_FOUND", True)
    monkeypatch.setattr(index, "cache_path", lambda: tmp_path / ".cache" / "index.json")
    return tmp_path


def hide(monkeypatch, *programs: str) -> None:
    """Make ``programs`` look absent from PATH, everything else untouched."""
    monkeypatch.setattr(
        registry.shutil, "which", lambda name, *a, **k: None if name in programs else REAL_WHICH(name, *a, **k)
    )


def go_tool(workspace) -> Tool:
    (workspace / "MEF-mcp").mkdir()
    return Tool(name="mef", project_dir="MEF-mcp", script="mef-test-script", summary="s", runtime="go")


# --- a missing runtime used to crash every command with a traceback ---------


class TestMissingRuntime:
    def test_source_route_is_not_offered_without_its_launcher(self, workspace, monkeypatch):
        hide(monkeypatch, "go")
        assert go_tool(workspace).candidates("source") == []

    def test_invoke_raises_tool_unavailable_not_file_not_found(self, workspace, monkeypatch):
        hide(monkeypatch, "go")
        with pytest.raises(ToolUnavailable, match="go is not installed or not on PATH"):
            invoke(go_tool(workspace), ["--help"])

    def test_a_launcher_that_vanishes_is_reported_not_raised(self, workspace):
        # Even if a candidate slips through (PATH changed, a stale exe), the
        # runner reports it as data rather than raising FileNotFoundError.
        tool = Tool(name="t", project_dir="x", script="t", summary="s")
        run = _run_once(tool, [str(workspace / "no-such-launcher")], ["--help"], timeout=10, env=None)
        assert run.exit_code == 127
        assert run.launcher_missing
        assert "not installed or not on PATH" in run.stderr

    def test_doctor_grades_it_as_unavailable_with_the_right_fix(self, workspace, monkeypatch):
        hide(monkeypatch, "go")
        report = doctor.audit(go_tool(workspace), prefer="source")
        assert not report.compliant
        finding = report.failed[0]
        assert finding.check == "available"
        # The hint used to say `uv tool install` for every tool, Go included.
        assert "uv tool install" not in finding.hint
        assert "go" in finding.hint

    def test_index_build_survives_it_and_still_probes_the_rest(self, workspace, monkeypatch):
        hide(monkeypatch, "go")
        fake = registry.adhoc([sys.executable, str(FAKE_TOOL), "cli"], name="fake")
        document = index.build([go_tool(workspace), fake], timeout=30)
        by_tool = {e["tool"]: e for e in document["tools"]}
        assert by_tool["mef"]["available"] is False
        assert "go" in by_tool["mef"]["error"]
        assert by_tool["fake"]["manifest"]["name"] == "bcrp"

    def test_run_exits_3_instead_of_crashing(self, workspace, monkeypatch, capsys):
        hide(monkeypatch, "go")
        monkeypatch.setitem(cli.BY_NAME, "mef", go_tool(workspace))
        assert cli.main(["run", "mef", "--help"]) == 3
        assert "go is not installed or not on PATH" in capsys.readouterr().err

    def test_list_says_no_runtime_rather_than_source(self, workspace, monkeypatch, capsys):
        hide(monkeypatch, "go")
        monkeypatch.setattr(cli, "TOOLS", (go_tool(workspace),))
        assert cli.main(["list", "-f", "json", "-q"]) == 0
        rows = json.loads(capsys.readouterr().out)["rows"]
        assert rows[0]["status"] == "no-runtime"


def test_install_hint_matches_the_tools_ecosystem(workspace):
    for runtime, expected in (("node", "npm install"), ("go", "go -C"), ("python", "uv tool install")):
        (workspace / runtime).mkdir()
        tool = Tool(name=runtime, project_dir=runtime, script="no-such-" + runtime, summary="s", runtime=runtime)
        if tool.missing_runtime() is None:
            assert expected in tool.install_hint()


# --- root-level global flags were silently discarded ------------------------


class TestRootLevelFlags:
    def test_root_format_reaches_the_subcommand(self, capsys):
        assert cli.main(["-q", "-f", "json", "describe"]) == 0
        # describe emits the bare manifest in JSON mode; table mode would not parse.
        assert json.loads(capsys.readouterr().out)["name"] == "arsenal"

    def test_root_quiet_reaches_the_subcommand(self, capsys):
        cli.main(["-q", "list", "-f", "csv"])
        assert capsys.readouterr().err == ""

    def test_root_output_reaches_the_subcommand(self, tmp_path, capsys):
        target = tmp_path / "list.csv"
        cli.main(["-q", "-o", str(target), "list", "-f", "csv"])
        assert target.read_text(encoding="utf-8").startswith("tool,status")
        assert capsys.readouterr().out == ""

    def test_subcommand_flag_still_wins_over_the_root(self, capsys):
        cli.main(["-q", "-f", "csv", "list", "-f", "json"])
        assert json.loads(capsys.readouterr().out)["command"] == "list"


# --- the arsenal's own manifest had no real summaries ------------------------


def test_manifest_summaries_are_the_help_text_not_the_command_name():
    commands = cli.build_manifest()["commands"]
    lazy = [c["name"] for c in commands if c["summary"] == c["name"]]
    assert lazy == []
    by_name = {c["name"]: c["summary"] for c in commands}
    assert "ARSENAL-SPEC" in by_name["doctor"]


# --- the index cache ignored --prefer, the workspace and new tools ----------


def _manifest_tool(workspace, name: str) -> Tool:
    return registry.adhoc([sys.executable, str(FAKE_TOOL), "cli"], name=name)


class TestIndexCache:
    def test_a_cache_built_for_another_prefer_is_not_reused(self, workspace, monkeypatch):
        tools = [_manifest_tool(workspace, "fake")]
        first = index.load(tools=tools, prefer="source")
        probes = []
        monkeypatch.setattr(index, "probe", lambda t, **k: probes.append(t.name) or index.Entry(
            tool=t.name, available=False, summary="", tags=(), auth="none", error="probed"))
        second = index.load(tools=tools, prefer="installed")
        assert probes == ["fake"]
        assert second["built_from"]["prefer"] == "installed"
        assert first["built_from"]["prefer"] == "source"

    def test_a_cache_built_for_another_workspace_is_not_reused(self, workspace, monkeypatch, tmp_path_factory):
        tools = [_manifest_tool(workspace, "fake")]
        index.load(tools=tools)
        monkeypatch.setattr(registry, "WORKSPACE", tmp_path_factory.mktemp("other"))
        probes = []
        monkeypatch.setattr(index, "probe", lambda t, **k: probes.append(t.name) or index.Entry(
            tool=t.name, available=False, summary="", tags=(), auth="none"))
        index.load(tools=tools)
        assert probes == ["fake"]

    def test_a_newly_registered_tool_is_probed_without_refresh(self, workspace, monkeypatch):
        index.load(tools=[_manifest_tool(workspace, "fake")])
        probes = []
        real_probe = index.probe
        monkeypatch.setattr(index, "probe", lambda t, **k: probes.append(t.name) or real_probe(t, **k))
        document = index.load(tools=[_manifest_tool(workspace, "fake"), _manifest_tool(workspace, "newcomer")])
        # Only the new tool costs a subprocess; the cached one is reused.
        assert probes == ["newcomer"]
        assert [e["tool"] for e in document["tools"]] == ["fake", "newcomer"]
        assert index.search(document, "fixture_value")

    def test_an_unchanged_cache_is_served_without_probing(self, workspace, monkeypatch):
        tools = [_manifest_tool(workspace, "fake")]
        index.load(tools=tools)
        monkeypatch.setattr(index, "probe", lambda *a, **k: pytest.fail("should not probe"))
        assert index.load(tools=tools)["tools"][0]["tool"] == "fake"

    def test_a_removed_tool_drops_out_of_the_index(self, workspace):
        index.load(tools=[_manifest_tool(workspace, "fake"), _manifest_tool(workspace, "gone")])
        document = index.load(tools=[_manifest_tool(workspace, "fake")])
        assert [e["tool"] for e in document["tools"]] == ["fake"]


# --- install/test of a project that is not on disk ---------------------------


def test_install_and_test_name_a_missing_checkout(workspace):
    tool = Tool(name="ghost", project_dir="ghost-mcp", script="ghost", summary="s")
    for result in (*lifecycle.install_all([tool]), *lifecycle.test_all([tool])):
        assert not result.ok
        assert "no checkout at" in result.detail


# --- the live cache check vanished when the second call broke ----------------


def test_live_cache_check_reports_a_broken_second_call(monkeypatch):
    from arsenal.runner import Invocation

    first = json.dumps({"ok": True, "command": "c", "source": "s", "fetched_at": "t",
                        "cached": False, "count": 1, "data": {}, "rows": [{"a": 1}]})
    outputs = iter([first, "Traceback: boom"])
    monkeypatch.setattr(doctor, "invoke", lambda tool, args, **k: Invocation(
        "t", args, 0, next(outputs), ""))
    report = doctor.Report(tool="t")
    tool = Tool(name="t", project_dir="t", script="t", summary="s")
    doctor._check_live(report, tool, {"commands": [{"name": "c", "summary": "s", "examples": ["t c"]}]}, 10)
    checks = {f.check: f.status for f in report.findings}
    assert checks.get("live.cache") == "fail"


# --- with no workspace, the fix pointed at a guessed path inside site-packages


class TestNoWorkspaceFound:
    """Right after `pip install research-arsenal` there is no ARSENAL-SPEC.md
    anywhere, so WORKSPACE is a guess (inside the venv). Every message used to
    say "clone X into <that guess>"; they must instead say what still works and
    how to get the rest, without naming the guess as a place to clone into."""

    def tool(self) -> Tool:
        return Tool(name="ghost", project_dir="Ghost-mcp", script="no-such-ghost", summary="s")

    def test_install_hint_offers_path_or_workspace_not_the_guess(self, workspace, monkeypatch):
        monkeypatch.setattr(registry, "WORKSPACE_FOUND", False)
        hint = self.tool().install_hint()
        assert "`no-such-ghost` is on PATH" in hint
        assert "ARSENAL_WORKSPACE" in hint
        assert str(workspace) not in hint

    def test_a_found_workspace_still_names_the_clone_target(self, workspace, monkeypatch):
        monkeypatch.setattr(registry, "WORKSPACE_FOUND", True)
        assert f"into {workspace}" in self.tool().install_hint()

    def test_doctor_reports_no_workspace_instead_of_a_bogus_path(self, workspace, monkeypatch):
        monkeypatch.setattr(registry, "WORKSPACE_FOUND", False)
        report = doctor.audit(self.tool())
        detail = " ".join(f"{f.detail} {f.hint}" for f in report.findings)
        assert "no workspace was found" in detail
        assert str(workspace) not in detail

    def test_lifecycle_does_not_point_at_the_guess(self, workspace, monkeypatch):
        monkeypatch.setattr(registry, "WORKSPACE_FOUND", False)
        result = lifecycle._no_checkout(self.tool(), "test")
        assert result is not None and not result.ok
        assert "ARSENAL_WORKSPACE" in result.detail
        assert str(workspace) not in result.detail

    def test_the_hint_says_the_spec_is_not_shipped_and_path_tools_still_work(self):
        hint = registry.WORKSPACE_HINT
        assert "not shipped with this package" in hint
        assert "on PATH are still found" in hint
