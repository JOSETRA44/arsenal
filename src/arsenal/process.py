"""Turn an argv into something safe to hand to ``subprocess`` on every OS.

On POSIX, and for real executables on Windows, an argv list is passed through
untouched. The exception is a Windows batch file (``.cmd``/``.bat``) - which is
what ``npm install -g`` puts on PATH, and what ``shutil.which`` returns for it.
Windows cannot execute a batch file directly, so ``CreateProcess`` silently runs
it through ``cmd.exe``, and ``subprocess`` quotes arguments for the C runtime,
not for ``cmd.exe``. An argument such as ``type:article|review`` then reaches
``cmd.exe`` unquoted and the ``|`` becomes a pipe; ``A&calc`` starts a second
command. This is the "BatBadBut" class of bugs (CVE-2024-24576), which CPython
documents rather than fixes.

:func:`command` builds the ``cmd.exe`` command line explicitly, quoting each
argument the way Rust's standard library does since that CVE: anything outside
a small safe set is double-quoted, ``"`` is doubled, ``%`` is neutralised so
``%VAR%`` is never expanded, and characters that cannot be made safe are
refused with :class:`UnsafeBatchArgument` instead of being passed on.
"""

from __future__ import annotations

import os
from collections.abc import Sequence

_BATCH_SUFFIXES = (".bat", ".cmd")

#: ASCII characters that never need quoting for cmd.exe. Everything else ASCII
#: that is not alphanumeric is quoted - an allowlist, because the set of
#: characters cmd.exe treats specially is larger than anyone remembers.
_SAFE_ASCII = set("#$*+-./:?@\\_")


class UnsafeBatchArgument(ValueError):
    """An argument that cannot be passed to a batch file without being altered."""


def is_batch_file(path: str) -> bool:
    return path.lower().endswith(_BATCH_SUFFIXES)


def quote_batch_arg(arg: str) -> str:
    """Quote one argument for a command line that ``cmd.exe`` will parse."""
    if "\0" in arg or "\n" in arg or "\r" in arg:
        # cmd.exe ends the command at a line break; no quoting survives that.
        raise UnsafeBatchArgument(
            "argument contains a line break or NUL, which cannot be passed to a "
            "Windows batch file intact: " + repr(arg)
        )
    quote = not arg or arg.endswith("\\") or any(
        (ch.isascii() and not (ch.isalnum() or ch in _SAFE_ASCII)) or not ch.isprintable()
        for ch in arg
    )
    out: list[str] = ['"'] if quote else []
    backslashes = 0
    for ch in arg:
        if ch == "\\":
            backslashes += 1
            out.append(ch)
            continue
        if ch == '"':
            # Backslashes before a quote are doubled, then the quote is
            # escaped by doubling it.
            out.append("\\" * backslashes)
            out.append('"')
        elif ch == "%":
            # `%cd:~,%` is an empty substring of a variable that always exists,
            # so it expands to nothing - and stops `%VAR%` from expanding.
            out.append("%%cd:~,")
        backslashes = 0
        out.append(ch)
    if quote:
        out.append("\\" * backslashes)
        out.append('"')
    return "".join(out)


def command(argv: Sequence[str]) -> list[str] | str:
    """What to pass to ``subprocess`` to run ``argv`` exactly as given.

    Returns ``argv`` as a list everywhere except for a batch file on Windows,
    where it returns a complete ``cmd.exe`` command line string.
    """
    argv = list(argv)
    if os.name != "nt" or not argv or not is_batch_file(argv[0]):
        return argv
    return batch_command_line(argv, os.environ.get("COMSPEC", "cmd.exe"))


def batch_command_line(argv: Sequence[str], comspec: str = "cmd.exe") -> str:
    """The ``cmd.exe`` command line that runs batch file ``argv[0]`` with ``argv[1:]``.

    ``/d`` skips AutoRun commands, ``/e:ON`` keeps command extensions on (the
    ``%cd:~,%`` trick needs them) and ``/v:OFF`` keeps ``!`` literal. The whole
    command after ``/c`` is wrapped in one more pair of quotes, which cmd.exe
    strips before parsing the rest.
    """
    script = argv[0]
    if '"' in script:
        raise UnsafeBatchArgument("batch file path contains a quote: " + repr(script))
    parts = ['"' + script + '"', *(quote_batch_arg(arg) for arg in argv[1:])]
    return '"' + comspec + '" /d /e:ON /v:OFF /c "' + " ".join(parts) + '"'
