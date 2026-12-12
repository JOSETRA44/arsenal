# arsenal

One entry point across every research CLI in this workspace — discover them,
search them, run them, and **grade them against `ARSENAL-SPEC.md`**, the shared
contract every tool here follows (output envelope, formats, exit codes, disk
cache, `describe --json` manifest).

Eight tools currently answer research questions here: `openalex`, `scopus`,
`bcrp`, `inei`, `mef`, `undata`, `consultdn`, `iadetector`. An agent handed a
question does not know which one answers it, and a maintainer changing one does
not know whether it still honours the contract. This closes both gaps.

Zero runtime dependencies, on purpose: the arsenal has to run from a bare
checkout in order to audit tools that are not installed yet.

> **Where the spec lives.** `ARSENAL-SPEC.md` sits in the workspace root, next
> to the tool checkouts, not in this repository. The arsenal finds the
> workspace by looking for that file above itself or above the current
> directory; set `ARSENAL_WORKSPACE=/path/to/MCPs` to point at it explicitly.
> [What the doctor checks](#what-the-doctor-checks) below lists every rule the
> audit actually enforces, so this repository is readable on its own.

## Install

```bash
uv tool install git+https://github.com/JOSETRA44/arsenal.git
```

Or run it straight from the checkout:

```bash
PYTHONPATH=src python -m arsenal list
```

Requirements: Python 3.11+. Each tool additionally needs its own runtime to run
from source — `uv` for the Python tools, `node`/`npm` for `consultdn`, `go` for
`mef`, `dotnet` for `iadetector`. A missing runtime only affects the tools that
need it: they are reported as unavailable, with the fix, and everything else
keeps working.

Global flags (`-f/--format`, `-o/--output`, `-q/--quiet`, `--no-color`) work
before or after the subcommand: `arsenal -f json list` and `arsenal list -f json`
are the same.

## Commands

### `arsenal list` — what exists

```
$ arsenal list
tool        status     auth      runtime  tags                                    summary
----------  ---------  --------  -------  --------------------------------------  ---------------------------------
openalex    installed  optional  python   academic, bibliometrics, citations       250M+ scholarly works, authors...
scopus      installed  required  python   academic, bibliometrics, h-index         Elsevier Scopus: papers, abst...
bcrp        installed  none      python   economics, peru, time-series, macro      Peru central bank time series...
```

`status` is one of:

| status | meaning |
|---|---|
| `installed` | the tool's console script is on PATH |
| `source` | not installed, but runnable from its checkout |
| `no-runtime` | the checkout is there, but its launcher (`uv`, `node`, `go`, `dotnet`) is not on PATH |
| `missing` | no checkout under the workspace |

### `arsenal search <term>` — which command answers this?

The index aggregates every tool's `describe --json`, then searches tags,
summaries, command names **and row fields**. Row fields are the point: an agent
asks for `h_index` or `cited_by_count`, and only the manifest knows which
command produces that column.

```bash
arsenal search h_index -f json | jq '.rows[] | {tool, command, example}'
arsenal search "exchange rate"
arsenal search peru
```

Matching is a case-insensitive substring match, so `"exchange rate"` must appear
as written somewhere in a tool's tags or summary, or in a command's name,
summary or row fields.

The index is cached in `~/.cache/research-arsenal/index.json`. The cache
remembers which workspace and which `--prefer` it was built for and is rebuilt
when either changes. Tools added to the registry since the last build, and tools
that were unavailable then but can run now, are probed on the next search
without a full rebuild. What it cannot notice is a tool whose manifest changed
(a new command, a renamed field), because checking would mean running every
tool. Run `arsenal index --refresh` after changing a tool's CLI.

### `arsenal doctor` — is the arsenal actually consistent?

Grades every tool against the spec and exits non-zero if any tool fails.

```bash
arsenal doctor                      # static checks: --help and describe --json
arsenal doctor --live               # also runs one real example per tool
arsenal doctor openalex scopus      # just these
arsenal doctor -f json -o audit.json
```

Two tiers:

| Tier | Cost | Checks |
|---|---|---|
| static (default) | none — no network, no keys | resolvable, `--help` exits 0, `describe --json` parses, manifest keys, all five formats, exit codes documented, commands well-formed, examples present |
| `--live` | network calls + API quota | the envelope is real and complete, `count == len(rows)`, and a repeated call is served from the disk cache |

`--prefer source` (the default) audits the working tree; `--prefer installed`
audits the copy on PATH. An installed console script is a snapshot from
whenever it was last installed, so it will not reflect uncommitted work.

Findings are graded `pass` / `warn` / `fail`. Only `fail` breaks compliance —
a tool with no external API genuinely has no auth or rate-limit exit path, so
an undocumented code 4 is a `warn`, not a defect.

### `arsenal doctor --cmd` — audit a CLI that is not registered

The registry decides what `doctor` audits by default. `--cmd` grades any command
instead, so a new CLI can be checked against the spec *before* it is added to
the registry, or from its own project's CI:

```bash
arsenal doctor --cmd "uv run --directory ../my-mcp my-cli"
arsenal doctor --cmd "node dist/cli.js" --name mytool --live
arsenal doctor --cmd "uv run my-cli" --mcp-cmd "uv run my-mcp" --mcp -f json
```

Every check is the same as for a registered tool. `--name` sets the name used in
the report, which defaults to the command's last word. The live check strips
that name, or the manifest's own `name`, from the front of the documented
example. `--mcp-cmd` is the command that starts the matching MCP server, and
`--mcp` needs it. `--cmd` cannot be combined with registered tool names.

The command is split like a shell would split it (POSIX rules; on Windows,
backslashes are kept and double quotes removed). It is executed directly, not
through a shell, so pipes and redirections do not work.

### What the doctor checks

These are the rules `src/arsenal/doctor.py` enforces, which is the part of
`ARSENAL-SPEC.md` that is checked rather than just promised:

| check | passes when | otherwise |
|---|---|---|
| `available` | the tool can be started (installed, from source, or `--cmd`) | fail, with the install command for that tool's ecosystem |
| `help` | `--help` exits 0 | fail |
| `describe` | `describe --json` exits 0 and prints a JSON object (bare, or inside the envelope's `data`) | fail |
| `manifest.keys` | the manifest has `name`, `version`, `source`, `formats`, `exit_codes`, `commands` | fail |
| `formats` | `formats` includes `table`, `json`, `jsonl`, `csv`, `md` (extras allowed) | fail |
| `exit_codes` | codes 0–6 are all documented | warn |
| `commands` | there is at least one command, and each has `name` and `summary` | fail |
| `examples` | at least one command carries an example | warn |
| `live.envelope` (`--live`) | one example run with `--format json` returns `ok`, `command`, `source`, `fetched_at`, `cached`, `count`, `data`, `rows`, or a well-formed error envelope | fail |
| `live.count` (`--live`) | `count == len(rows)` | fail |
| `live.cache` (`--live`) | the same call repeated reports `cached: true` | warn if `cached` is false; fail if the second call returns no envelope |
| `mcp` (`--mcp`) | `initialize` + `tools/list` succeed over stdio | warn if the server exits 4 (missing credentials); fail otherwise |
| `mcp.tools` (`--mcp`) | the server lists tools and each has a description | warn |

The live check runs the first example of a command that calls the network. A
command opts out with `"network": false` in the manifest; commands such as
`cache`, `describe` or `config` are skipped by name.

### `arsenal install` / `arsenal test` / `arsenal verify` — the whole set at once

Eight projects across four ecosystems means eight install incantations and
eight test runners. These collapse that into one command each:

```bash
arsenal install                  # every CLI and MCP server onto PATH
arsenal install openalex bcrp    # or just these
arsenal test                     # every project's own suite, one table
arsenal verify                   # install, test, then audit — exits non-zero on any failure
arsenal verify --skip-install    # when everything is already installed
```

One project failing never stops the rest: each step is reported with its exit
code and the most useful line of its output, so seven passing and one broken
reads as seven passing and one broken. A project whose checkout is missing is
reported as such instead of being handed to its installer.

What "install" means differs per ecosystem, and only some of them put a command
on PATH:

| runtime | install runs | test runs |
|---|---|---|
| python | `uv tool install --force <dir>` (CLI and MCP server on PATH) | `uv run --directory <dir> --no-sync pytest -q` |
| node | `npm install --prefix <dir>`, then `npm run build --prefix <dir>` (dependencies and `dist/`; nothing goes on PATH) | `npm test --prefix <dir>` |
| go | `go -C <dir> install ./cmd/...` (binaries in `GOPATH/bin`) | `go -C <dir> test ./...` |
| dotnet | `dotnet build <dir>` (nothing goes on PATH) | `dotnet test <dir>` |

Tools that are not on PATH are still run from their checkout, which is why
`list` reports them as `source`.

### `arsenal doctor --mcp` — does a client actually reach it?

The checks above grade the **CLI**. That is the larger half of each project but
not the half an MCP client uses, and the two diverge: a server whose CLI is
flawless still fails to connect if its entry point dies on import, and all the
client reports is `connection closed`.

`--mcp` runs the real handshake over stdio — `initialize`, the
`notifications/initialized` acknowledgement, then `tools/list` — and reports
what the server said about itself:

```bash
arsenal doctor --mcp
arsenal doctor scopus --mcp --prefer installed
```

It distinguishes two failures that need very different fixes. A server that
exits with code 4 (the contract's auth code) is *fine* — the environment simply
has no API key, which is one line for the user to set, so that is a warning. A
server that crashes, hangs, or exits any other way is a defect, and the report
carries its exit code and its own stderr instead of a bare timeout.

### `arsenal run <tool> [args...]` — passthrough

```bash
arsenal run openalex search-works "graph neural networks" -f jsonl --all --max 500
arsenal run bcrp series PN01288PM --years 2015:2025 -f csv -o pbi.csv
```

Verbatim in both directions: stdout, stderr and the tool's own exit code pass
straight through, so wrapping never hides a failure.

### `arsenal describe --json` — the arsenal's own manifest

The arsenal obeys the contract it audits — same flags, same envelope, same exit
codes, and a manifest derived from its own parser. Auditing a spec you do not
follow yourself is how specs rot.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | ok |
| 1 | one or more tools are not spec-compliant |
| 2 | usage error |
| 3 | tool not available (`run`): not installed, no checkout, or its runtime is missing |
| 4–6 | n/a — the arsenal makes no authenticated or network calls of its own |

## Adding a tool

First make the tool satisfy the spec, checking it with
`arsenal doctor --cmd "<how you run it>" --live` while it is still outside the
registry.

Then append one `Tool` entry to `src/arsenal/registry.py`. The registry is data,
not code: the index, the audit and the runner are all driven off that table.
Inside the real workspace, `test_registry_points_at_directories_that_exist`
catches a typo in the path. That test is skipped where there is no workspace,
for example in CI. Confirm with `arsenal doctor <name> --live`. The next
`arsenal search` picks the new tool up without `--refresh`.

## Tests

```bash
uv run --no-project --with pytest python -m pytest -q
```

The suite is hermetic. It never invokes a real research tool and does not
depend on the workspace around the checkout, so it passes from a bare clone.
Rendering, envelope shape, manifest grading, example parsing, index search and
caching are tested against fixtures. The end-to-end tests (`doctor --cmd`, the
MCP handshake, the install/test runners) start real subprocesses: the fixture
CLI and MCP server in `tests/fixtures/`, or throwaway scripts.

CI (`.github/workflows/ci.yml`) runs the suite on Ubuntu and Windows with
Python 3.11 and 3.13, then smoke-tests the CLI from the checkout, including a
full `doctor --cmd ... --mcp` audit of the fixture tool.
