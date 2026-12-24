# Changelog

## [0.1.0]

First release prepared for PyPI, as `research-arsenal` (command: `arsenal`).
Nothing before this version was published.

### Added
- `arsenal` command line with zero runtime dependencies, for a workspace of
  research tools that are each both a CLI and an MCP server: `list`, `index`,
  `search`, `run`, `doctor`, `install`, `test`, `verify` and `describe`.
- Registry of eight tools: openalex, scopus, bcrp, inei, mef, undata,
  consultdn and iadetector, across Python, Node, Go and .NET runtimes.
- `arsenal doctor` audits each CLI against the shared output contract and,
  with `--mcp`, checks that its MCP server completes the stdio handshake.
  `--live` adds checks that call the real APIs.
- `arsenal doctor --cmd` (and `--mcp-cmd`) grades any command against the
  contract without registering it.
- Cached tool index (`~/.cache/research-arsenal/index.json`), rebuilt when the
  workspace, the `--prefer` mode or the registered tools change.
- Docs website (`docs/`, Next.js static export) generated from the tools' own
  `describe --json` manifests, now including mef. The generator can refresh a
  single tool from a bare clone with `--only <slug>`.
- GitHub Actions CI on every push and pull request: ruff and mypy, tests on
  Python 3.11 to 3.14 plus Windows and macOS, a built-and-installed package
  smoke test, and the docs site type check and build.
- Release workflow (`release.yml`) that publishes to PyPI by trusted
  publishing (OIDC) from a `v*` tag on main.

### Fixed
- A missing runtime (Go, .NET, Node) no longer crashes `doctor`, `search` or
  `run` with a traceback; the tool is reported as unavailable, with the
  install hint for its own ecosystem.
- Global flags (`-f`, `-o`, `-q`, `--no-color`) given before the subcommand
  are no longer silently ignored.
- The index cache is no longer reused across workspaces, `--prefer` modes or
  changed tool lists.
- `install`/`test` of a project with no checkout fail with a clear message.
- `run` no longer drops every `--`, and arguments passed to Windows `.cmd`/`.bat`
  shims are escaped for `cmd.exe`.
- A checkout that is a symlink is handed to its toolchain by its real path.
  MSBuild given the link built `iadetector` without its embedded resources and
  then failed, so `doctor` graded a healthy tool as broken.
- A failing `--help` now carries the tool's own error, and failure details keep
  the last line of a Python traceback (the cause) instead of its first 200
  characters (the stack).
- `doctor --mcp` flags a server whose announced version differs from its CLI
  manifest (`mcp.version`, a warning), and a failed handshake names the exact
  command that was run and the `arsenal install` step for unbuilt checkouts.
- `arsenal search "exchange rate"`, the README's example, finds `bcrp`, and a
  registry summary or tag change reaches `search` without `index --refresh`.
- An MCP server that writes a lot to stderr is no longer reported as down; a
  quoted `|` no longer skips the `--live` check.
- With no workspace found (the normal state right after installing the
  package), messages no longer tell the user to clone tools into a guessed
  path inside the virtualenv; they say that tools on PATH still work and how
  to point `arsenal` at checkouts.
- The docs generator no longer writes a catalogue with no commands when no
  tool could describe itself.
