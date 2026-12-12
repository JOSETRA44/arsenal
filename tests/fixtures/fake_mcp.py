"""A minimal stdio MCP server for end-to-end tests of ``doctor --mcp-cmd``."""

import json
import sys

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    message = json.loads(line)
    method = message.get("method")
    if method == "initialize":
        result = {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "fake-mcp", "version": "1.2.3"},
        }
    elif method == "tools/list":
        result = {"tools": [{"name": "search", "description": "Search the fixture corpus."}]}
    else:
        continue  # notifications get no reply
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}) + "\n")
    sys.stdout.flush()
