# arsenal: run and audit research MCP servers from one command line

[![CI](https://github.com/JOSETRA44/arsenal/actions/workflows/ci.yml/badge.svg)](https://github.com/JOSETRA44/arsenal/actions/workflows/ci.yml)

`arsenal` is a small Python command-line tool for a folder of research tools
that are each both a CLI and an MCP (Model Context Protocol) server. From one
place it lets you see which tools are installed, find the command that answers
a question, run any of them, install and test all of them, and audit each one:
does its CLI follow the shared output contract, and does its MCP server
actually complete the handshake an MCP client performs?

Made by **José Gabriel Huanaco Muñoz** ([@JOSETRA44](https://github.com/JOSETRA44)).

*En español:* `arsenal` es una CLI en Python para descubrir, buscar, ejecutar y
auditar desde un solo comando los servidores MCP de investigación de un
workspace (datos académicos, del BCRP, del INEI, de la ONU y más).

It currently knows eight tools, registered in
[`src/arsenal/registry.py`](src/arsenal/registry.py):

| Tool | What it answers | Runtime |
|---|---|---|
| `openalex` | scholarly works, authors and institutions (OpenAlex) | Python |
| `scopus` | Elsevier Scopus papers, abstracts, h-index, citations | Python |
| `bcrp` | Peru central bank time series: exchange rate, inflation, GDP | Python |
| `inei` | Peru national statistics: census, indicators, geography | Python |
| `mef` | Peru Ministry of Economy: budget execution and investment | Go |
| `undata` | UN Statistics (SDMX) indicators across countries | Python |
| `consultdn` | Peru identity and company lookups: DNI, RUC | Node |
| `iadetector` | local detection of AI-generated text | .NET |

An agent handed a question does not know which of them answers it, and someone
changing one of them does not know whether it still honours the shared
contract. `arsenal` closes both gaps.

It has zero runtime dependencies, on purpose: it has to run from a bare
checkout in order to audit tools that are not installed yet.

## Install

Requires Python 3.11 or newer.

```bash
uv tool install git+https://github.com/JOSETRA44/arsenal.git
```

Or run it straight from a clone, with nothing installed:

```bash
git clone https://github.com/JOSETRA44/arsenal.git
cd arsenal
PYTHONPATH=src python -m arsenal list
```

### Point it at your workspace

`arsenal` expects the tools to sit side by side in one workspace folder, next
to a file named `ARSENAL-SPEC.md` (the shared contract the audit grades
against; it lives in the workspace, not in this repository):

```
MCPs/
├── ARSENAL-SPEC.md
├── arsenal/
├── openalex-mcp/
├── BCRP-mcp/
└── ...
```

It finds that folder by looking for `ARSENAL-SPEC.md` above the package and
above the current directory. Once installed as a tool it lives elsewhere, so
either run it from inside the workspace or say where it is:

```bash
export ARSENAL_WORKSPACE=/path/to/MCPs
```

Without a workspace every tool shows as `missing` (unless it is installed on
PATH) and `arsenal` prints a note saying how to fix it.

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

`status` is `installed` (on PATH), `source` (checkout only), or `missing`.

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

`arsenal index` shows the aggregated manifest itself, and `arsenal index
--refresh` rebuilds it. The index is cached in `~/.cache/research-arsenal/` and
rebuilt automatically when the registered tools, the workspace or `--prefer`
change; after changing a tool's own commands, pass `--refresh`.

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

### `arsenal install` / `arsenal test` / `arsenal verify` — the whole set at once

Eight projects across four ecosystems (Python, Node, .NET, Go) means eight
install incantations and eight test runners. These collapse that into one
command each:

```bash
arsenal install                  # every CLI and MCP server onto PATH
arsenal install openalex bcrp    # or just these
arsenal test                     # every project's own suite, one table
arsenal verify                   # install, test, then audit — exits non-zero on any failure
arsenal verify --skip-install    # when everything is already installed
```

One project failing never stops the rest: each step is reported with its exit
code and the most useful line of its output, so seven passing and one broken reads
as seven passing and one broken.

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
straight through, so wrapping never hides a failure. Only a leading `--` is
consumed as a separator; anything after it reaches the tool unchanged. On
Windows, a tool installed as a `.cmd`/`.bat` shim (as `npm install -g` does) is
run through `cmd.exe` with every argument escaped for it, so characters such as
`|`, `&` or `%` arrive as text instead of being run as shell syntax.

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
| 3 | tool not installed |
| 4–6 | n/a — the arsenal makes no authenticated or network calls of its own |

## Adding a tool

Append one `Tool` entry to `src/arsenal/registry.py`. The registry is data, not
code: the index, the audit and the runner are all driven off that table, and
`test_registry_points_at_directories_that_exist` will catch a typo in the path.

Then make the tool itself satisfy `ARSENAL-SPEC.md`, and confirm it with
`arsenal doctor <name> --live`.

## Development

```bash
uv sync                 # locked dev environment: pytest, ruff, mypy
uv run pytest -q        # the whole suite
uv run ruff check .
uv run mypy
```

The suite is hermetic: it never calls a real tool or the network. Rendering,
manifest grading, example parsing and index search are tested as units;
`tests/test_cli_e2e.py` then runs the real `arsenal` entry point as a separate
process against `tests/fixtures/fake_tool.py`, a stand-in tool that follows the
contract and speaks MCP over stdio. Two checks need the real workspace (that
every registered project directory exists) and are skipped elsewhere, with the
reason shown by `pytest -rs`.

CI (`.github/workflows/ci.yml`) runs on every push and pull request: ruff and
mypy; the suite on Python 3.11 to 3.14 on Linux plus Windows and macOS; a build
of the sdist and wheel that installs the wheel alone into a clean virtualenv and
smoke-tests the installed `arsenal` (`scripts/smoke_installed.py`); and a type
check and static build of the docs site in `docs/`.

## License

MIT, see [LICENSE](LICENSE).
