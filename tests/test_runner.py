"""The runner must report a hung tool, never crash on it."""

from __future__ import annotations

import sys

from arsenal import runner
from arsenal.registry import BY_NAME


def test_a_timed_out_tool_yields_text_not_bytes(monkeypatch):
    # Regression: `TimeoutExpired` carries the partial output as *bytes* even
    # with text=True, and every caller that formatted it (doctor, index, run)
    # crashed with "can only concatenate str (not bytes)".
    tool = BY_NAME["bcrp"]
    hang = [
        sys.executable, "-c",
        "import sys, time; print('starting', flush=True); "
        "print('still starting', file=sys.stderr, flush=True); time.sleep(20)",
    ]
    monkeypatch.setattr(type(tool), "candidates", lambda self, prefer="installed": [hang])
    run = runner.invoke(tool, [], timeout=2)
    assert run.timed_out
    assert run.exit_code == 124
    assert isinstance(run.stdout, str) and "starting" in run.stdout
    assert isinstance(run.stderr, str) and "still starting" in run.stderr


def test_decode_accepts_every_shape_timeout_expired_can_carry():
    assert runner._decode(None) == ""
    assert runner._decode(b"caf\xc3\xa9") == "café"
    assert runner._decode(b"\xff") == "�"
    assert runner._decode("text") == "text"


def test_a_missing_runtime_is_reported_not_raised(monkeypatch):
    # Regression: a source checkout whose runtime (go, dotnet, uv) was not
    # installed raised FileNotFoundError out of `arsenal doctor` and `search`.
    tool = BY_NAME["mef"]
    monkeypatch.setattr(
        type(tool), "candidates",
        lambda self, prefer="installed": [["definitely-not-a-real-runtime", "run"]],
    )
    run = runner.invoke(tool, ["--help"], timeout=10)
    assert run.launcher_missing
    assert run.exit_code == 127
    assert "definitely-not-a-real-runtime is not installed" in run.stderr


def test_a_missing_launcher_falls_through_to_the_next_candidate(monkeypatch):
    tool = BY_NAME["mef"]
    monkeypatch.setattr(
        type(tool), "candidates",
        lambda self, prefer="installed": [
            ["definitely-not-a-real-runtime"],
            [sys.executable, "-c", "print('second candidate')"],
        ],
    )
    run = runner.invoke(tool, [], timeout=10)
    assert run.exit_code == 0
    assert "second candidate" in run.stdout
