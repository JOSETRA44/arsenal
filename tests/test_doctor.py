"""The audit must grade a manifest correctly without invoking anything real."""

from __future__ import annotations

from typing import Any

import pytest

from arsenal import doctor
from arsenal.doctor import Report

GOOD_MANIFEST: dict[str, Any] = {
    "name": "openalex",
    "version": "0.2.0",
    "source": {"api": "OpenAlex", "base_url": "https://api.openalex.org", "auth": "optional"},
    "formats": ["table", "json", "jsonl", "csv", "md"],
    "exit_codes": {str(c): "x" for c in range(7)},
    "commands": [
        {
            "name": "search-works",
            "summary": "Search scholarly works",
            "row_fields": ["id", "title", "cited_by_count"],
            "examples": ["openalex search-works 'graphs' -f jsonl"],
        }
    ],
}


def statuses(report: Report) -> dict[str, str]:
    return {f.check: f.status for f in report.findings}


def test_good_manifest_passes_every_check():
    report = Report(tool="openalex")
    doctor._check_manifest(report, GOOD_MANIFEST)
    assert report.compliant
    assert set(statuses(report).values()) == {"pass"}


def test_missing_format_fails():
    manifest = {**GOOD_MANIFEST, "formats": ["table", "json"]}
    report = Report(tool="t")
    doctor._check_manifest(report, manifest)
    assert statuses(report)["formats"] == "fail"
    assert "jsonl" in report.failed[0].detail or "jsonl" in str(report.failed)


def test_extra_format_is_allowed():
    manifest = {**GOOD_MANIFEST, "formats": [*GOOD_MANIFEST["formats"], "parquet"]}
    report = Report(tool="t")
    doctor._check_manifest(report, manifest)
    assert statuses(report)["formats"] == "pass"


def test_undocumented_exit_code_warns_rather_than_fails():
    # A tool with no network genuinely has no code 6 path; that is a doc gap.
    manifest = {**GOOD_MANIFEST, "exit_codes": {"0": "ok", "2": "usage"}}
    report = Report(tool="t")
    doctor._check_manifest(report, manifest)
    assert statuses(report)["exit_codes"] == "warn"
    assert report.compliant


def test_missing_manifest_keys_fail():
    manifest = {k: v for k, v in GOOD_MANIFEST.items() if k != "version"}
    report = Report(tool="t")
    doctor._check_manifest(report, manifest)
    assert statuses(report)["manifest.keys"] == "fail"


def test_command_without_summary_fails():
    manifest = {**GOOD_MANIFEST, "commands": [{"name": "orphan"}]}
    report = Report(tool="t")
    doctor._check_manifest(report, manifest)
    assert statuses(report)["commands"] == "fail"


def test_no_examples_warns():
    manifest = {**GOOD_MANIFEST, "commands": [{"name": "c", "summary": "s"}]}
    report = Report(tool="t")
    doctor._check_manifest(report, manifest)
    assert statuses(report)["examples"] == "warn"
    assert report.compliant


def test_score_excludes_skips():
    report = Report(tool="t")
    report.add("a", "pass", "")
    report.add("b", "fail", "")
    report.add("c", "skip", "")
    assert report.score == (1, 2)


@pytest.mark.parametrize(
    "example,expected",
    [
        ("openalex search-works 'graph nets'", ["search-works", "graph nets"]),
        ("openalex search-works x -f jsonl", ["search-works", "x"]),
        ("openalex search-works x --format=csv", ["search-works", "x"]),
        ("openalex list | jq .rows", ["list"]),
        ("openalex export -o out.csv", ["export"]),
        ("/usr/local/bin/openalex get-work W123", ["get-work", "W123"]),
        # Regression: an operator *inside quotes* used to cut the example in
        # half, leave an unclosed quote, and skip the live check silently.
        (
            "openalex search-works x --filter 'type:article|review' -f csv",
            ["search-works", "x", "--filter", "type:article|review"],
        ),
        ("openalex search-works 'R&&D; policy' ; echo done", ["search-works", "R&&D; policy"]),
        ("openalex list>out.txt", ["list"]),
        ("openalex list && echo ok", ["list"]),
    ],
)
def test_example_args_strips_program_shell_and_pinned_format(example, expected):
    assert doctor._example_args(example, "openalex") == expected


def test_example_args_returns_none_for_bare_program_name():
    assert doctor._example_args("openalex", "openalex") is None


def test_first_example_finds_the_first_non_empty_one():
    manifest = {
        "commands": [
            {"name": "a", "summary": "s", "examples": []},
            {"name": "b", "summary": "s", "examples": ["  ", "tool b --x"]},
        ]
    }
    assert doctor._first_example(manifest) == "tool b --x"


def test_report_to_dict_is_json_shaped():
    report = Report(tool="t")
    report.add("a", "pass", "fine")
    payload = report.to_dict()
    assert payload["tool"] == "t"
    assert payload["compliant"] is True
    assert payload["findings"][0]["check"] == "a"


def test_local_command_example_is_not_chosen_for_the_live_check():
    # `cache stats` is local, so it is correctly never "cached"; grading it
    # would report an audit bug as a tool defect.
    manifest = {
        "commands": [
            {"name": "cache", "summary": "s", "examples": ["t cache stats -f json"]},
            {"name": "search", "summary": "s", "examples": ["t search x"]},
        ]
    }
    assert doctor._first_example(manifest) == "t search x"


def test_network_false_opts_a_command_out_even_with_an_unknown_name():
    manifest = {
        "commands": [
            {"name": "catalog", "summary": "s", "network": False, "examples": ["t catalog"]},
            {"name": "series", "summary": "s", "examples": ["t series X"]},
        ]
    }
    assert doctor._first_example(manifest) == "t series X"


def test_a_local_example_is_still_used_when_it_is_the_only_one():
    manifest = {"commands": [{"name": "cache", "summary": "s", "examples": ["t cache stats"]}]}
    assert doctor._first_example(manifest) == "t cache stats"


def test_an_unbalanced_quote_is_rejected_not_raised():
    assert doctor._example_args("openalex search 'oops", "openalex") is None


# --- the live tier, driven by canned invocations -----------------------------


def _envelope(cached: bool) -> str:
    import json

    return json.dumps({
        "ok": True, "command": "search-works", "source": "openalex",
        "fetched_at": "2026-01-01T00:00:00Z", "cached": cached, "count": 1,
        "data": {}, "rows": [{"id": "W1"}],
    })


def _live_report(monkeypatch, outputs):
    from arsenal.registry import BY_NAME
    from arsenal.runner import Invocation

    calls = iter(outputs)

    def fake_invoke(tool, args, **_kw):
        stdout, code = next(calls)
        return Invocation(tool=tool.name, argv=args, exit_code=code, stdout=stdout, stderr="boom")

    monkeypatch.setattr(doctor, "invoke", fake_invoke)
    report = Report(tool="openalex")
    doctor._check_live(report, BY_NAME["openalex"], GOOD_MANIFEST, 10)
    return report


def test_a_cache_hit_on_the_second_call_passes(monkeypatch):
    report = _live_report(monkeypatch, [(_envelope(False), 0), (_envelope(True), 0)])
    assert statuses(report)["live.cache"] == "pass"
    assert report.compliant


def test_a_second_call_that_breaks_is_a_failure_not_silence(monkeypatch):
    # Regression: a broken cache-read path (first call fine, identical second
    # call crashes) produced no finding at all, so the tool stayed compliant.
    report = _live_report(monkeypatch, [(_envelope(False), 0), ("Traceback ...", 1)])
    assert statuses(report)["live.cache"] == "fail"
    assert not report.compliant


def test_a_timed_out_describe_is_reported_as_a_timeout(monkeypatch):
    from arsenal.registry import BY_NAME
    from arsenal.runner import Invocation

    monkeypatch.setattr(
        doctor, "invoke",
        lambda tool, args, **_kw: Invocation(tool.name, args, 124, "partial", "", timed_out=True),
    )
    report = Report(tool="openalex")
    assert doctor._check_describe(report, BY_NAME["openalex"], 7) is None
    assert "did not finish within 7s" in report.failed[0].detail
