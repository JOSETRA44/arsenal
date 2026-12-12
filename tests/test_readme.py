"""The README is the first thing a user runs commands from, so it is tested.

It drifted once already - it listed seven tools after an eighth (mef) had been
registered - so the tool table and every command example are checked against
the code rather than trusted.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest

from arsenal.cli import build_parser
from arsenal.registry import TOOLS

README = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")


def _command_lines() -> list[str]:
    lines = []
    for block in re.findall(r"```bash\n(.*?)```", README, re.S):
        for line in block.splitlines():
            line = line.split(" #")[0].strip()
            if line.startswith("arsenal "):
                lines.append(line)
    return lines


@pytest.mark.parametrize("line", _command_lines())
def test_every_documented_command_parses(line):
    argv = shlex.split(line.split(" | ")[0])[1:]
    build_parser().parse_args(argv)  # raises SystemExit(2) on a bad flag


def test_the_readme_documents_some_commands():
    assert len(_command_lines()) >= 10


def test_the_tool_table_matches_the_registry():
    # Only the table headed "| Tool |": other tables (list statuses, checks)
    # also start their rows with a backticked word.
    table = re.search(r"^\| Tool \|.*?\n((?:\|.*\n)+)", README, re.M)
    assert table, "README has no tool table"
    listed = re.findall(r"^\| `([a-z]+)` \|", table.group(1), re.M)
    assert listed == [tool.name for tool in TOOLS]


def test_the_author_is_credited_with_a_link():
    assert "José Gabriel Huanaco Muñoz" in README
    assert "https://github.com/JOSETRA44" in README
