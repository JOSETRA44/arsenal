"""A stand-in research tool that honours ARSENAL-SPEC, for hermetic end-to-end runs.

The real tools live in sibling repositories and call real APIs, so neither the
test suite nor CI can use them. This script plays one of them — it answers
``--help`` and ``describe --json``, serves one "network" command with a disk
cache, and speaks the MCP stdio handshake — so ``arsenal`` can be driven through
its real subprocess paths without a network or an API key.

    python fake_tool.py cli [args...]   the CLI half
    python fake_tool.py mcp             the MCP server half

``FAKE_TOOL_STATE`` names a directory for the disk cache; without it nothing is
cached, which is itself a useful failure to audit. ``FAKE_TOOL_HANG=<seconds>``
makes the CLI print a line and then stall, to exercise timeouts.
``FAKE_TOOL_BREAK=count`` reports a count that disagrees with the rows, and
``FAKE_TOOL_BREAK=describe`` makes ``describe --json`` fail, so the audit can be
shown to catch both. ``FAKE_TOOL_BREAK=crash`` makes every CLI call die at
start-up with a deep Python traceback, as a tool with a broken import does, and
``FAKE_TOOL_SERVER_VERSION`` makes the MCP server announce a version other than
the manifest's. Stdlib only.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path

NAME = "bcrp"
VERSION = "9.9.9"
FORMATS = ["table", "json", "jsonl", "csv", "md"]

MANIFEST = {
    "name": NAME,
    "version": VERSION,
    "source": {"api": "fixture", "base_url": None, "auth": "none"},
    "formats": FORMATS,
    "exit_codes": {
        "0": "ok",
        "1": "api",
        "2": "usage",
        "3": "not_found",
        "4": "n/a - fixture",
        "5": "n/a - fixture",
        "6": "n/a - fixture",
    },
    "commands": [
        {
            "name": "cache",
            "summary": "Local cache statistics.",
            "network": False,
            "row_fields": ["entries"],
            "examples": ["bcrp cache stats"],
        },
        {
            "name": "series",
            "summary": "Fetch a monthly exchange-rate series.",
            "row_fields": ["code", "period", "fixture_value"],
            # The quoted pipe is deliberate: it must reach the tool as one
            # argument instead of being mistaken for a shell pipe.
            "examples": ["bcrp series PN01288PM --label 'buy|sell' -f csv | head"],
        },
    ],
}

USAGE = "usage: bcrp [-f FORMAT] {describe,series,cache} ...\n"


def _envelope(command: str, rows: list[dict], cached: bool) -> dict:
    return {
        "ok": True,
        "command": command,
        "source": NAME,
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "cached": cached,
        "count": len(rows) + (1 if os.environ.get("FAKE_TOOL_BREAK") == "count" else 0),
        "meta": {},
        "data": {},
        "rows": rows,
    }


def _series(args: list[str]) -> int:
    positional = [a for a in args if not a.startswith("-")]
    if not positional:
        sys.stderr.write(USAGE)
        return 2
    label = args[args.index("--label") + 1] if "--label" in args else ""
    if label and label != "buy|sell":
        sys.stderr.write("error: label arrived mangled: " + repr(label) + "\n")
        return 2
    code = positional[0]
    rows = [
        {"code": code, "period": "2026-01", "fixture_value": 3.71},
        {"code": code, "period": "2026-02", "fixture_value": 3.69},
    ]
    cached = False
    state = os.environ.get("FAKE_TOOL_STATE")
    if state:
        key = hashlib.sha256(code.encode()).hexdigest()[:16]
        marker = Path(state) / ("series-" + key + ".json")
        cached = marker.is_file()
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps(rows), encoding="utf-8")
    sys.stdout.write(json.dumps(_envelope("series", rows, cached)) + "\n")
    return 0


def _crash(depth: int) -> None:
    if depth:
        _crash(depth - 1)
    raise ModuleNotFoundError("No module named 'fixture_dependency'")


def cli(args: list[str]) -> int:
    if os.environ.get("FAKE_TOOL_BREAK") == "crash":
        # Deep enough that the stack alone outgrows any detail limit.
        _crash(40)
    hang = os.environ.get("FAKE_TOOL_HANG")
    if hang:
        # A tool that starts talking and then never finishes.
        print("starting up", flush=True)
        time.sleep(float(hang))
        return 0
    if not args or args[0] in ("-h", "--help"):
        sys.stdout.write(USAGE)
        return 0
    command, rest = args[0], args[1:]
    if command == "describe":
        if os.environ.get("FAKE_TOOL_BREAK") == "describe":
            sys.stderr.write("error: describe is broken\n")
            return 1
        sys.stdout.write(json.dumps(MANIFEST) + "\n")
        return 0
    if command == "series":
        return _series(rest)
    if command == "cache":
        sys.stdout.write(json.dumps(_envelope("cache", [{"entries": 0}], False)) + "\n")
        return 0
    if command == "echo":
        # Passthrough probe: report argv exactly as received, then exit with
        # the code requested by FAKE_TOOL_EXIT.
        sys.stdout.write(json.dumps(rest) + "\n")
        return int(os.environ.get("FAKE_TOOL_EXIT", "0"))
    sys.stderr.write("error: unknown command " + repr(command) + "\n" + USAGE)
    return 2


def mcp() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        message = json.loads(line)
        method = message.get("method")
        if "id" not in message:
            continue  # a notification needs no answer
        if method == "initialize":
            result = {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {
                    "name": "bcrp-fixture",
                    "version": os.environ.get("FAKE_TOOL_SERVER_VERSION", VERSION),
                },
            }
        elif method == "tools/list":
            result = {
                "tools": [
                    {"name": "get_series", "description": "Fetch a monthly series."},
                    {"name": "search_catalog", "description": "Search the series catalogue."},
                ]
            }
        else:
            reply = {"jsonrpc": "2.0", "id": message["id"],
                     "error": {"code": -32601, "message": "method not found"}}
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()
            continue
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}) + "\n")
        sys.stdout.flush()
    return 0


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] not in ("cli", "mcp"):
        sys.stderr.write("usage: fake_tool.py cli|mcp [args...]\n")
        return 2
    return cli(sys.argv[2:]) if sys.argv[1] == "cli" else mcp()


if __name__ == "__main__":
    raise SystemExit(main())
