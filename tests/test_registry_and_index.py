"""Registry resolution, invocation bookkeeping, and index search."""

from __future__ import annotations

import json

import pytest

from arsenal import index, registry
from arsenal.cli import build_manifest, build_parser
from arsenal.registry import BY_NAME, TOOLS, Tool
from arsenal.runner import Invocation


def test_every_tool_name_is_unique_and_indexed():
    names = [t.name for t in TOOLS]
    assert len(names) == len(set(names))
    assert set(BY_NAME) == set(names)


needs_real_workspace = pytest.mark.skipif(
    not registry.WORKSPACE_FOUND,
    reason="no ARSENAL-SPEC.md workspace around this checkout: the sibling tool "
    "repositories are not here (e.g. in CI), so there is nothing to compare against",
)


@needs_real_workspace
def test_registry_points_at_directories_that_exist():
    # A typo in project_dir would silently downgrade a tool to "missing". This
    # can only be judged against the real workspace on a maintainer's machine.
    missing = [t.name for t in TOOLS if not t.path.is_dir()]
    assert missing == [], "registry references non-existent directories: " + str(missing)


def test_source_preference_reorders_candidates(tmp_path, monkeypatch):
    # Hermetic: a fake checkout plus a fake installed script, so both routes
    # exist regardless of what is on this machine. The old version read the
    # real workspace and failed whenever the tool was not also installed.
    (tmp_path / "demo-mcp").mkdir()
    installed = str(tmp_path / "bin" / "demo")
    monkeypatch.setattr(registry, "WORKSPACE", tmp_path)
    monkeypatch.setattr(
        registry.shutil, "which", lambda name: installed if name == "demo" else "/usr/bin/" + name
    )
    tool = Tool(name="demo", project_dir="demo-mcp", script="demo", summary="s")
    installed_first = tool.candidates("installed")
    source_first = tool.candidates("source")
    assert installed_first[0] == [installed]
    assert source_first[0][:2] == ["uv", "run"]
    assert sorted(map(tuple, installed_first)) == sorted(map(tuple, source_first))


def test_invocation_json_returns_none_for_table_output():
    run = Invocation(tool="t", argv=[], exit_code=0, stdout="a plain table\n", stderr="")
    assert run.json() is None


def test_invocation_json_parses_an_envelope():
    run = Invocation(tool="t", argv=[], exit_code=0, stdout='{"ok": true}', stderr="")
    assert run.json() == {"ok": True}


def test_invocation_jsonl_skips_blank_lines():
    run = Invocation(tool="t", argv=[], exit_code=0, stdout='{"a":1}\n\n{"a":2}\n', stderr="")
    assert run.jsonl() == [{"a": 1}, {"a": 2}]


def test_invocation_jsonl_raises_on_a_malformed_line():
    run = Invocation(tool="t", argv=[], exit_code=0, stdout='{"a":1}\nnope\n', stderr="")
    with pytest.raises(ValueError, match="line 2"):
        run.jsonl()


def test_exit_meaning_names_known_codes_and_flags_unknown_ones():
    assert Invocation("t", [], 4, "", "").exit_meaning == "auth"
    assert "undefined" in Invocation("t", [], 99, "", "").exit_meaning


# --- index -----------------------------------------------------------------

DOCUMENT = {
    "index_version": index.INDEX_VERSION,
    "built_at": "2026-08-20T00:00:00Z",
    "tools": [
        {
            "tool": "openalex",
            "available": True,
            "summary": "scholarly works",
            "tags": ["academic", "citations"],
            "auth": "optional",
            "manifest": {
                "commands": [
                    {
                        "name": "search-works",
                        "summary": "Search works",
                        "row_fields": ["cited_by_count", "title"],
                        "examples": ["openalex search-works x"],
                    },
                    {"name": "get-author", "summary": "Author profile", "row_fields": ["h_index"]},
                ]
            },
        },
        {
            "tool": "bcrp",
            "available": True,
            "summary": "Peru macro series",
            "tags": ["economics", "peru"],
            "auth": "none",
            "manifest": {"commands": [{"name": "series", "summary": "Fetch a time series"}]},
        },
    ],
}


def test_search_matches_a_row_field():
    # "h_index" appears only as a row field - this is the case that makes the
    # index worth building at all.
    hits = index.search(DOCUMENT, "h_index")
    assert [h["command"] for h in hits] == ["get-author"]


def test_search_matches_a_tool_tag_and_returns_all_its_commands():
    hits = index.search(DOCUMENT, "peru")
    assert {h["tool"] for h in hits} == {"bcrp"}


def test_search_is_case_insensitive():
    assert index.search(DOCUMENT, "CITED_BY_COUNT")


def test_search_returns_empty_for_no_match():
    assert index.search(DOCUMENT, "zzzz") == []


def test_search_surfaces_auth_so_a_caller_knows_the_cost():
    hits = index.search(DOCUMENT, "cited_by_count")
    assert hits[0]["auth"] == "optional"


def test_entry_round_trips_through_dict():
    entry = index.entries(DOCUMENT)[0]
    assert index.Entry.from_dict(entry.to_dict()).tool == entry.tool


# --- the arsenal's own manifest --------------------------------------------


def test_manifest_lists_every_registered_subcommand():
    parser = build_parser()
    registered = set()
    for action in parser._subparsers._group_actions:
        registered |= set(getattr(action, "choices", {}))
    described = {c["name"] for c in build_manifest()["commands"]}
    assert described == registered


def test_manifest_declares_the_five_required_formats():
    assert set(build_manifest()["formats"]) >= {"table", "json", "jsonl", "csv", "md"}


def test_manifest_documents_all_seven_exit_codes():
    assert set(build_manifest()["exit_codes"]) == {str(c) for c in range(7)}


def test_manifest_is_json_serialisable():
    json.dumps(build_manifest())


def test_every_manifest_command_carries_an_example():
    for command in build_manifest()["commands"]:
        assert command["examples"], command["name"] + " has no example"


def test_workspace_env_override_wins(monkeypatch, tmp_path):
    # Once the arsenal is installed as a tool its package lives nowhere near the
    # projects, so an explicit override has to be honoured.
    import importlib

    from arsenal import registry

    monkeypatch.setenv("ARSENAL_WORKSPACE", str(tmp_path))
    reloaded = importlib.reload(registry)
    try:
        assert reloaded.WORKSPACE == tmp_path.resolve()
    finally:
        # Restore the caller's value rather than deleting it: run inside a real
        # workspace named by ARSENAL_WORKSPACE, deleting it re-resolved the
        # registry to a guess and failed the workspace checks that follow.
        monkeypatch.undo()
        importlib.reload(registry)


def test_workspace_is_found_by_the_spec_file(tmp_path):
    # Hermetic: the package and the current directory are placed in a fake
    # tree, instead of asserting on whatever happens to sit above the checkout.
    workspace = tmp_path / "MCPs"
    package = workspace / "arsenal" / "src" / "arsenal" / "registry.py"
    package.parent.mkdir(parents=True)
    package.write_text("")
    (workspace / registry.SPEC_FILE).write_text("# spec")
    found, ok = registry._find_workspace(here=package, cwd=tmp_path, env={})
    assert ok and found == workspace.resolve()


def test_workspace_is_found_from_the_current_directory(tmp_path):
    # Installed as a tool, the package lives far from the projects; running
    # from inside the workspace must still find it.
    workspace = tmp_path / "MCPs"
    inner = workspace / "openalex-mcp" / "src"
    inner.mkdir(parents=True)
    (workspace / registry.SPEC_FILE).write_text("# spec")
    elsewhere = tmp_path / "site-packages" / "a" / "b" / "arsenal" / "registry.py"
    elsewhere.parent.mkdir(parents=True)
    found, ok = registry._find_workspace(here=elsewhere, cwd=inner, env={})
    assert ok and found == workspace.resolve()


def test_workspace_reports_a_guess_when_no_spec_exists(tmp_path):
    here = tmp_path / "a" / "b" / "c" / "d" / "registry.py"
    here.parent.mkdir(parents=True)
    _, ok = registry._find_workspace(here=here, cwd=tmp_path, env={})
    assert not ok


@needs_real_workspace
def test_the_real_workspace_holds_the_spec_file():
    from arsenal.registry import SPEC_FILE, WORKSPACE

    assert (WORKSPACE / SPEC_FILE).is_file(), (
        "workspace resolved to " + str(WORKSPACE) + ", which has no " + SPEC_FILE
    )


# --- regressions -------------------------------------------------------------


@pytest.mark.parametrize(
    "argv,expected",
    [
        (["-f", "json", "list"], "json"),
        (["list", "-f", "json"], "json"),
        (["-f", "json", "list", "-f", "csv"], "csv"),  # the subcommand wins
        (["list"], None),
    ],
)
def test_global_format_works_before_and_after_the_subcommand(argv, expected):
    # Regression: the subparser's default of None overwrote a root-level
    # `-f json`, so `arsenal -f json list` silently printed a table.
    assert build_parser().parse_args(argv).format == expected


def test_root_level_quiet_survives_the_subparser():
    args = build_parser().parse_args(["-q", "doctor"])
    assert args.quiet is True


def test_manifest_never_leaks_argparse_internals():
    assert "SUPPRESS" not in json.dumps(build_manifest())


def _cache_doc(tools, prefer="source", workspace=None):
    return {
        "index_version": index.INDEX_VERSION,
        "built_at": "x",
        "built_from": {
            "workspace": str(workspace or registry.WORKSPACE),
            "prefer": prefer,
            "tools": list(tools),
        },
        "tools": [],
    }


class TestIndexCache:
    """The cache must be rebuilt when what it was built from changes."""

    @pytest.fixture
    def cache(self, monkeypatch, tmp_path):
        path = tmp_path / "index.json"
        monkeypatch.setattr(index, "cache_path", lambda: path)
        builds = []

        def fake_build(tools, *, timeout, prefer):
            builds.append(prefer)
            return _cache_doc([t.name for t in tools], prefer)

        monkeypatch.setattr(index, "build", fake_build)
        probes = []

        def fake_probe(tool, *, timeout, prefer):
            probes.append(tool.name)
            return index.Entry(tool=tool.name, available=False, summary="", tags=(), auth="none")

        monkeypatch.setattr(index, "probe", fake_probe)
        self.probes = probes
        return path, builds

    def test_a_matching_cache_is_reused(self, cache):
        path, builds = cache
        path.write_text(json.dumps(_cache_doc([t.name for t in TOOLS])), encoding="utf-8")
        index.load(prefer="source")
        assert builds == []

    def test_a_tool_added_to_the_registry_is_probed_without_a_rebuild(self, cache):
        # Regression: the cache was trusted forever, so a newly registered
        # tool never appeared in `arsenal search`. Only the newcomer is probed;
        # the tools already cached are not asked again.
        path, builds = cache
        older = [t.name for t in TOOLS][:-1]
        doc = _cache_doc(older)
        doc["tools"] = [{"tool": name, "available": True} for name in older]
        path.write_text(json.dumps(doc), encoding="utf-8")
        document = index.load(prefer="source")
        assert builds == []
        assert self.probes == [TOOLS[-1].name]
        assert [e["tool"] for e in document["tools"]] == [t.name for t in TOOLS]
        assert document["built_from"]["tools"] == [t.name for t in TOOLS]

    def test_a_different_prefer_mode_rebuilds_the_index(self, cache):
        path, builds = cache
        path.write_text(json.dumps(_cache_doc([t.name for t in TOOLS], "source")), encoding="utf-8")
        index.load(prefer="installed")
        assert builds == ["installed"]

    def test_a_different_workspace_rebuilds_the_index(self, cache, tmp_path):
        path, builds = cache
        doc = _cache_doc([t.name for t in TOOLS], workspace=tmp_path / "elsewhere")
        path.write_text(json.dumps(doc), encoding="utf-8")
        index.load(prefer="source")
        assert builds == ["source"]

    def test_a_corrupt_cache_is_rebuilt_not_raised(self, cache):
        path, builds = cache
        path.write_text("{not json", encoding="utf-8")
        index.load(prefer="source")
        assert builds == ["source"]
