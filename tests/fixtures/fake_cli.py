"""A tiny research CLI that honours ARSENAL-SPEC, for end-to-end tests.

It is run as a real subprocess, exactly like the registered tools, so the
audit, the runner and ``doctor --cmd`` are exercised through the same code
path a user hits. Behaviour knobs come from the environment:

``FAKE_CLI_CACHE``  directory for the disk cache (required for ``cached=true``)
``FAKE_CLI_BREAK``  ``count``    - report a count that disagrees with the rows
                    ``describe`` - make ``describe --json`` exit 1
"""

import json
import os
import sys
import time
from pathlib import Path

MANIFEST = {
    "name": "fake",
    "version": "1.2.3",
    "source": {"api": "Fixture", "base_url": None, "auth": "none"},
    "formats": ["table", "json", "jsonl", "csv", "md"],
    "exit_codes": {str(code): "documented" for code in range(7)},
    "commands": [
        {
            "name": "search",
            "summary": "Search the fixture corpus",
            "row_fields": ["id", "title", "cited_by_count"],
            "examples": ["fake search graphs -f jsonl"],
        },
        {
            "name": "cache",
            "summary": "Inspect the local cache",
            "network": False,
            "examples": ["fake cache stats"],
        },
    ],
}


def envelope(command, rows, cached):
    count = len(rows) + (1 if os.environ.get("FAKE_CLI_BREAK") == "count" else 0)
    return {
        "ok": True,
        "command": command,
        "source": "fake",
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "cached": cached,
        "count": count,
        "meta": {},
        "data": {},
        "rows": rows,
    }


def search(term):
    cache_dir = os.environ.get("FAKE_CLI_CACHE")
    marker = Path(cache_dir) / ("search-" + term) if cache_dir else None
    cached = bool(marker and marker.exists())
    if marker and not cached:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("1")
    rows = [{"id": "W1", "title": "On " + term, "cited_by_count": 3}]
    return envelope("search", rows, cached)


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print("usage: fake <command> [args]\n\ncommands: search, cache, describe")
        return 0
    if argv[0] == "describe":
        if os.environ.get("FAKE_CLI_BREAK") == "describe":
            print("describe is broken", file=sys.stderr)
            return 1
        print(json.dumps(MANIFEST))
        return 0
    if argv[0] == "search" and len(argv) > 1:
        print(json.dumps(search(argv[1])))
        return 0
    print("error: unknown command " + argv[0], file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
