"""Which research CLIs the arsenal knows about, and how to invoke each one.

The registry is deliberately data, not code: adding a tool to the arsenal means
adding one ``Tool`` entry here. Everything else — the aggregated index, the
conformance audit, the passthrough runner — is driven off this table.

Invocation is a *list* of candidate argv prefixes tried in order. A tool that
has been installed onto PATH (``uv tool install``) is preferred because it is
by far the fastest; a source checkout is the fallback so the arsenal works in a
fresh clone where nothing has been installed yet.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

SPEC_FILE = "ARSENAL-SPEC.md"


def _find_workspace(
    *,
    here: Path | None = None,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> tuple[Path, bool]:
    """Locate the directory holding the research projects.

    Walking up from ``__file__`` works from a source checkout but not once the
    arsenal is installed as a tool, where the package lives under the installer's
    own directory and the projects are nowhere above it. So: an explicit env var
    wins, then the nearest ancestor containing the spec, then the current
    directory's ancestors.

    Returns the path and whether it was actually *found* rather than guessed,
    so callers can say "set ARSENAL_WORKSPACE" instead of reporting every tool
    as missing and leaving the user to figure out why.

    The keyword arguments exist so the search can be tested against a fake
    directory tree instead of whatever happens to sit above the checkout.
    """
    environ = os.environ if env is None else env
    override = environ.get("ARSENAL_WORKSPACE")
    if override:
        return Path(override).expanduser().resolve(), True

    here = (here or Path(__file__)).resolve()
    cwd = (cwd or Path.cwd()).resolve()
    for candidate in (*here.parents, cwd, *cwd.parents):
        if (candidate / SPEC_FILE).is_file():
            return candidate, True

    return (here.parents[3] if len(here.parents) > 3 else cwd), False


WORKSPACE, WORKSPACE_FOUND = _find_workspace()

# Shown when no workspace was found - the normal state right after a plain
# `pip install` / `uv tool install`. It has to say what still works, what is
# missing and how to get it, and must not send the user to the guessed path
# (for an installed package that is somewhere inside site-packages).
WORKSPACE_HINT = (
    "No workspace found: no " + SPEC_FILE + " above this package or the current directory. "
    "Tools installed on PATH are still found and audited; a tool that is neither on PATH "
    "nor checked out shows as missing. To use source checkouts, set "
    "ARSENAL_WORKSPACE=/path/to/the/folder/holding/them (or run from inside it). "
    + SPEC_FILE + " only marks that folder: it is not shipped with this package, and the "
    "doctor's checks are built in (README: 'What the doctor checks')."
)


@dataclass(frozen=True)
class Tool:
    """One research CLI in the arsenal."""

    name: str
    """Short name used as the arsenal subcommand: ``arsenal run openalex ...``."""

    project_dir: str
    """Directory name under the workspace root."""

    script: str
    """Console-script name once installed on PATH."""

    summary: str
    """One line, shown by ``arsenal list``."""

    auth: str = "none"
    """``none`` | ``optional`` | ``required`` — whether an API key is needed."""

    env_keys: tuple[str, ...] = ()
    """Environment variables holding credentials, if any."""

    runtime: str = "python"
    """``python`` | ``node`` | ``dotnet`` | ``go`` — selects the source-checkout fallback."""

    tags: tuple[str, ...] = field(default_factory=tuple)
    """Free-form domain tags, searched by ``arsenal search``."""

    mcp_script: str = ""
    """Console script that starts the MCP *server* (not the CLI), once installed."""

    mcp_source: tuple[str, ...] = ()
    """How to start the MCP server straight from this checkout, when not installed."""

    command: tuple[str, ...] = ()
    """An explicit argv prefix that runs the CLI, bypassing PATH and checkout lookup.

    Set only for ad-hoc tools built from ``arsenal doctor --cmd``, so a CLI can
    be graded against the spec before (or without) being added to this table.
    """

    mcp_command: tuple[str, ...] = ()
    """The same, for the MCP server half (``arsenal doctor --mcp-cmd``)."""

    @property
    def path(self) -> Path:
        """The checkout, with a symlinked checkout followed to where it really is.

        Toolchains are handed this path, and not every one copes with a link:
        MSBuild given ``ws/IAdetector-mcp`` -> ``~/src/iadetector-mcp`` mixes the
        two spellings of the same directory, so it built a binary missing its
        embedded resources and then failed outright on the next build
        (CS0006), and the doctor reported a healthy tool as broken.
        """
        checkout = WORKSPACE / self.project_dir
        return checkout.resolve() if self.project_dir and checkout.is_symlink() else checkout

    def mcp_candidates(self, prefer: str = "installed") -> list[list[str]]:
        """Argv prefixes that start the MCP server, best first.

        Kept separate from ``candidates`` because most projects ship two entry
        points — a CLI and a server — and probing the wrong one produces a
        confusing "it works" for a server that a client cannot actually reach.
        """
        if self.mcp_command:
            return [list(self.mcp_command)]
        installed: list[list[str]] = []
        source: list[list[str]] = []
        if self.mcp_script:
            on_path = shutil.which(self.mcp_script)
            if on_path:
                installed.append([on_path])
        if self.path.is_dir() and self.mcp_source and _launchable(self.mcp_source[0]):
            source.append([part.replace("{dir}", str(self.path)) for part in self.mcp_source])
        return (source + installed) if prefer == "source" else (installed + source)

    def install_command(self) -> list[str]:
        """How to install this project so its scripts land on PATH."""
        if self.runtime == "python":
            return ["uv", "tool", "install", "--force", str(self.path)]
        if self.runtime == "node":
            return ["npm", "install", "--prefix", str(self.path)]
        if self.runtime == "go":
            # `go -C` runs inside the module without changing our cwd; the
            # binaries land in GOPATH/bin, which the Go installer puts on PATH.
            return ["go", "-C", str(self.path), "install", "./cmd/..."]
        return ["dotnet", "build", str(self.path)]

    def build_command(self) -> list[str] | None:
        """A compile step, where the runtime needs one before anything runs.

        Uses the project's own ``build`` script rather than invoking ``npx tsc``
        directly: npx resolves from the *current* directory, so with a
        ``--project`` pointing elsewhere it decides TypeScript is missing and
        offers to install it. ``npm run --prefix`` runs inside the project,
        where its devDependency is already present.
        """
        if self.runtime == "node":
            return ["npm", "run", "build", "--prefix", str(self.path)]
        return None

    def test_command(self) -> list[str]:
        """How to run this project's own test suite."""
        if self.runtime == "python":
            # `--no-sync` because a running MCP server holds an open handle on
            # the console script, and the pre-run sync then fails on Windows.
            return ["uv", "run", "--directory", str(self.path), "--no-sync", "pytest", "-q"]
        if self.runtime == "node":
            return ["npm", "test", "--prefix", str(self.path)]
        if self.runtime == "go":
            return ["go", "-C", str(self.path), "test", "./..."]
        return ["dotnet", "test", str(self.path), "-v", "q", "--nologo"]

    def _source_routes(self) -> list[list[str]]:
        """Every way to run the CLI from the checkout, launcher availability aside."""
        routes: list[list[str]] = []
        if not self.path.is_dir():
            return routes
        if self.runtime == "python":
            # `uv run --directory` resolves the project's own locked env, so a
            # source checkout works without polluting the ambient interpreter.
            routes.append(["uv", "run", "--directory", str(self.path), self.script])
            # On Windows a running MCP server holds an open handle to the
            # project's console script, so the pre-run sync fails to replace it
            # (os error 32). `--no-sync` skips that rebuild; the script is only
            # a launcher, so it still imports the current source.
            routes.append(["uv", "run", "--directory", str(self.path), "--no-sync", self.script])
        elif self.runtime == "node":
            for rel in ("dist/cli.js", "dist/index.js"):
                entry = self.path / rel
                if entry.is_file():
                    routes.append(["node", str(entry)])
        elif self.runtime == "go":
            # `go run` compiles into the build cache, so only the first call
            # after a change pays for compilation.
            routes.append(["go", "-C", str(self.path), "run", "./cmd/" + self.script])
        elif self.runtime == "dotnet":
            for exe in self.path.glob("publish/**/" + self.script + ".exe"):
                routes.append([str(exe)])
                break
            cli_project = self.path / "src" / "IAdetector.Cli"
            if cli_project.is_dir():
                routes.append(["dotnet", "run", "--project", str(cli_project), "--"])
        return routes

    def missing_runtime(self) -> str | None:
        """The launcher this tool's checkout needs but PATH lacks, if that is
        the only thing standing between the user and a working tool."""
        if self.command or shutil.which(self.script):
            return None
        routes = self._source_routes()
        if routes and not any(_launchable(argv[0]) for argv in routes):
            return routes[0][0]
        return None

    def install_hint(self) -> str:
        """What to type to make this tool available, in its own ecosystem."""
        if self.command:
            return "check the command passed to --cmd: " + " ".join(self.command)
        missing = self.missing_runtime()
        if missing:
            return f"install `{missing}` (the {self.runtime} toolchain) and make sure it is on PATH"
        if not self.path.is_dir():
            if not WORKSPACE_FOUND:
                # WORKSPACE is only a guess here; never tell anyone to clone into it.
                return (
                    f"install it so `{self.script}` is on PATH, or clone {self.project_dir} "
                    "and set ARSENAL_WORKSPACE to the folder that holds it"
                )
            return (
                f"clone {self.project_dir} into {WORKSPACE}, or set ARSENAL_WORKSPACE "
                "to the directory that holds it"
            )
        return "install it with:  " + " ".join(self.install_command())

    def candidates(self, prefer: str = "installed") -> list[list[str]]:
        """Candidate argv prefixes, best first.

        ``prefer="source"`` flips the order so the working tree wins over an
        installed copy. That matters constantly during development: an
        installed console script is a snapshot from whenever it was last
        installed, so auditing it would grade yesterday's code.
        """
        if self.command:
            return [list(self.command)]
        installed: list[list[str]] = []
        on_path = shutil.which(self.script)
        if on_path:
            installed.append([on_path])
        # A source route is only a candidate if its launcher (uv, node, go,
        # dotnet) is actually on PATH. Offering one that is not made every
        # caller die with FileNotFoundError - one machine without Go took down
        # `doctor`, `search` and `run` for every tool, not just the Go one.
        source = [argv for argv in self._source_routes() if _launchable(argv[0])]
        return (source + installed) if prefer == "source" else (installed + source)


TOOLS: tuple[Tool, ...] = (
    Tool(
        name="openalex",
        mcp_script="openalex-mcp",
        mcp_source=('uv', 'run', '--directory', '{dir}', '--no-sync', 'openalex-mcp'),
        project_dir="openalex-mcp",
        script="openalex",
        summary="250M+ scholarly works, authors, institutions, sources (OpenAlex).",
        auth="optional",
        env_keys=("OPENALEX_API_KEY", "OPENALEX_EMAIL"),
        tags=("academic", "bibliometrics", "citations", "open-access"),
    ),
    Tool(
        name="scopus",
        mcp_script="scopus-mcp",
        mcp_source=('uv', 'run', '--directory', '{dir}', '--no-sync', 'scopus-mcp'),
        project_dir="scopus-mcp",
        script="scopus",
        summary="Elsevier Scopus: papers, abstracts, author h-index, citation timelines.",
        auth="required",
        env_keys=("SCOPUS_API_KEY", "SCOPUS_INST_TOKEN"),
        tags=("academic", "bibliometrics", "citations", "h-index"),
    ),
    Tool(
        name="bcrp",
        mcp_script="bcrp-mcp",
        mcp_source=('uv', 'run', '--directory', '{dir}', '--no-sync', 'bcrp-mcp'),
        project_dir="BCRP-mcp",
        script="bcrp",
        # "exchange rate" spelled out: the CLI's own manifest is in Spanish, so
        # this summary is the only place `arsenal search "exchange rate"` (the
        # README's example) can find it.
        summary="Peru central bank time series: exchange rate (FX), inflation, GDP, reserves, rates.",
        tags=("economics", "peru", "time-series", "macro"),
    ),
    Tool(
        name="inei",
        mcp_script="inei-mcp",
        mcp_source=('uv', 'run', '--directory', '{dir}', '--no-sync', 'inei-mcp'),
        project_dir="INEI-mcp",
        script="inei",
        summary="Peru national statistics: census, indicators, ubigeo geography.",
        tags=("statistics", "peru", "census", "demography", "geography"),
    ),
    Tool(
        name="mef",
        mcp_script="mef-mcp",
        mcp_source=('go', '-C', '{dir}', 'run', './cmd/mef-mcp'),
        project_dir="MEF-mcp",
        script="mef",
        summary="Peru Ministry of Economy: budget execution, investments, open data, analysis and xlsx/HTML reports.",
        runtime="go",
        tags=("economics", "peru", "budget", "public-spending", "investment", "open-data", "reports", "excel"),
    ),
    Tool(
        name="undata",
        mcp_script="undata-mcp",
        mcp_source=('uv', 'run', '--directory', '{dir}', '--no-sync', 'undata-mcp'),
        project_dir="UNdata-mcp",
        script="undata",
        summary="UN Statistics SDMX: world development indicators, MDG, cross-country.",
        tags=("statistics", "global", "sdmx", "development", "time-series"),
    ),
    Tool(
        name="consultdn",
        mcp_script="mcp-dni",
        mcp_source=('node', '{dir}/dist/mcp.js'),
        project_dir="consultdn-mcp",
        script="consultdn",
        summary="Peru identity and company verification: DNI, RUC, exchange rate.",
        runtime="node",
        tags=("identity", "peru", "company", "verification", "osint"),
    ),
    Tool(
        name="iadetector",
        mcp_script="iadetector-mcp",
        mcp_source=('dotnet', 'run', '--project', '{dir}/src/IAdetector.Mcp', '--no-build'),
        project_dir="IAdetector-mcp",
        script="iadetector",
        summary="Local AI-generated-text detection (ONNX ensemble, no external API).",
        runtime="dotnet",
        tags=("text-analysis", "integrity", "authorship", "local"),
    ),
)

BY_NAME: dict[str, Tool] = {t.name: t for t in TOOLS}


def _launchable(program: str) -> bool:
    """Whether ``program`` can be started: an existing path, or a name on PATH."""
    return Path(program).is_file() or shutil.which(program) is not None


def adhoc(command: list[str], *, name: str = "", mcp_command: list[str] | None = None) -> Tool:
    """A tool that is not in the registry, run through an explicit command.

    ``name`` defaults to the last word of the command with any extension
    dropped (``uv run --directory ../foo foo`` -> ``foo``), which is also how
    documented examples are matched to strip the program name.
    """
    if not name:
        name = Path(command[-1]).stem if command else "adhoc"
    return Tool(
        name=name,
        project_dir="",
        script=name,
        summary="ad-hoc command: " + " ".join(command),
        runtime="adhoc",
        command=tuple(command),
        mcp_command=tuple(mcp_command or ()),
    )
