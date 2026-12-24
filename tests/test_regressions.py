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
from arsenal.runner import Invocation, ToolUnavailable, _run_once, invoke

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


# --- found 2026-12-24 by running the doctor against the real checkouts -------


def fake_cli_tool(monkeypatch, *, env: dict[str, str] | None = None, mcp: bool = False) -> Tool:
    for key, value in (env or {}).items():
        monkeypatch.setenv(key, value)
    return registry.adhoc(
        [sys.executable, str(FAKE_TOOL), "cli"],
        name="fake",
        mcp_command=[sys.executable, str(FAKE_TOOL), "mcp"] if mcp else None,
    )


class TestRealWorldDoctor:
    def test_a_symlinked_checkout_is_handed_to_toolchains_by_its_real_path(self, workspace, tmp_path_factory):
        # MSBuild given the link spelling built iadetector without its embedded
        # resources, then failed (CS0006): a healthy tool graded broken.
        real = tmp_path_factory.mktemp("elsewhere") / "IAdetector-mcp"
        (real / "src" / "IAdetector.Cli").mkdir(parents=True)
        (real / "src" / "IAdetector.Mcp").mkdir(parents=True)
        (workspace / "IAdetector-mcp").symlink_to(real, target_is_directory=True)
        tool = registry.BY_NAME["iadetector"]
        assert tool.path == real.resolve()
        assert tool.install_command()[-1] == str(real.resolve())
        routes = [*tool._source_routes(), [part.replace("{dir}", str(tool.path)) for part in tool.mcp_source]]
        assert routes and all(str(workspace) not in part for argv in routes for part in argv)

    def test_a_crash_at_startup_names_its_cause_in_every_finding(self, monkeypatch):
        # `--help` used to say only "exited 1", and `describe` kept the first
        # 200 characters of the traceback, which are the stack, not the cause.
        report = doctor.audit(fake_cli_tool(monkeypatch, env={"FAKE_TOOL_BREAK": "crash"}))
        by_check = {f.check: f for f in report.findings}
        for check in ("help", "describe"):
            assert by_check[check].status == "fail"
            assert "No module named 'fixture_dependency'" in by_check[check].detail, check

    def test_an_mcp_server_announcing_another_version_is_flagged(self, monkeypatch):
        # openalex-mcp 0.2.0 introduced itself as v1.30.0 - the mcp SDK's
        # version - and the doctor relayed that as a plain pass.
        tool = fake_cli_tool(monkeypatch, env={"FAKE_TOOL_SERVER_VERSION": "1.30.0"}, mcp=True)
        report = doctor.audit(tool, mcp=True)
        finding = next(f for f in report.findings if f.check == "mcp.version")
        assert finding.status == "warn"
        assert "1.30.0" in finding.detail and "9.9.9" in finding.detail
        assert report.compliant  # a misreported version is not a broken server

    def test_an_mcp_server_agreeing_with_its_cli_passes_the_version_check(self, monkeypatch):
        report = doctor.audit(fake_cli_tool(monkeypatch, mcp=True), mcp=True)
        assert {f.check: f.status for f in report.findings}["mcp.version"] == "pass"

    def test_a_failed_handshake_names_the_command_and_the_build_step(self, workspace, monkeypatch):
        # iadetector's server route is `dotnet run --no-build`; on an unbuilt
        # checkout the only advice was "run the server command by hand".
        (workspace / "srv").mkdir()
        tool = Tool(
            name="srv", project_dir="srv", script="no-such-srv-cli", summary="s",
            mcp_source=(sys.executable, "-c", "import sys; sys.exit('not built')"),
        )
        doctor._check_mcp(report := doctor.Report(tool="srv"), tool, timeout=30, prefer="source")
        finding = report.failed[0]
        assert finding.check == "mcp"
        assert sys.executable in finding.hint
        assert "arsenal install srv" in finding.hint

    def test_the_readme_search_example_finds_the_tool_the_readme_says_answers_it(self):
        # bcrp's manifest is in Spanish ("tipo de cambio") and its summary said
        # "FX", so `arsenal search "exchange rate"` found nothing for it.
        document = {
            "tools": [
                {"tool": t.name, "available": True, "summary": t.summary, "tags": list(t.tags),
                 "auth": t.auth, "manifest": {"commands": [{"name": "x", "summary": "x"}]}}
                for t in registry.TOOLS
            ]
        }
        assert "bcrp" in {hit["tool"] for hit in index.search(document, "exchange rate")}

    def test_a_dotnet_four_part_version_is_not_a_mismatch(self, monkeypatch):
        # IAdetector.Mcp announces its assembly version 1.0.0.0 for 1.0.0.
        tool = fake_cli_tool(monkeypatch, env={"FAKE_TOOL_SERVER_VERSION": "9.9.9.0"}, mcp=True)
        report = doctor.audit(tool, mcp=True)
        assert {f.check: f.status for f in report.findings}["mcp.version"] == "pass"

    def test_a_typer_error_box_does_not_crowd_out_the_error(self):
        # undata's real reply to `describe --json`, verbatim.
        stderr = (
            "Usage: undata [OPTIONS] COMMAND [ARGS]...\n"
            "Try 'undata --help' for help.\n"
            "╭─ Error " + "─" * 70 + "╮\n"
            "│ No such command 'describe'." + " " * 50 + "│\n"
            "╰" + "─" * 78 + "╯\n"
        )
        run = Invocation(tool="undata", argv=["undata"], exit_code=2, stdout="", stderr=stderr)
        assert "No such command 'describe'." in doctor._cause(run)

    def test_a_reworded_registry_summary_reaches_search_without_refresh(self, workspace, monkeypatch):
        # bcrp's summary gained "exchange rate"; the cached index kept the old
        # wording, so the README's `arsenal search "exchange rate"` stayed empty.
        import dataclasses

        old = _manifest_tool(workspace, "fake")
        index.load(tools=[old])
        new = dataclasses.replace(old, summary="exchange rate series", tags=("fx",))
        monkeypatch.setattr(index, "probe", lambda *a, **k: pytest.fail("should not probe"))
        document = index.load(tools=[new])
        assert index.search(document, "exchange rate")
        assert index.load(tools=[new])["tools"][0]["tags"] == ["fx"]  # and it was saved
