"""Quoting for Windows batch files (the BatBadBut class, CVE-2024-24576).

These are pure-string tests and run everywhere; the end-to-end suite then
pushes the same hostile arguments through a real ``.cmd`` shim on Windows CI.
"""

from __future__ import annotations

import pytest

from arsenal import process


@pytest.mark.parametrize(
    "arg,quoted",
    [
        ("plain", "plain"),
        ("W123/x-y.z:@", "W123/x-y.z:@"),
        ("Perú", "Perú"),  # non-ASCII letters are not special to cmd.exe
        ("", '""'),  # an empty argument must not vanish
        ("a b", '"a b"'),
        ("type:article|review", '"type:article|review"'),
        ("A&calc", '"A&calc"'),
        ("<in>out^(x)!", '"<in>out^(x)!"'),
        ('say "hi"', '"say ""hi"""'),
        ("50%", '"50%%cd:~,%"'),
        ("%PATH%", '"%%cd:~,%PATH%%cd:~,%"'),
        ("C:\\dir\\", '"C:\\dir\\\\"'),  # a trailing backslash must not eat the quote
        ('a\\"b', '"a\\\\""b"'),
    ],
)
def test_quote_batch_arg(arg, quoted):
    assert process.quote_batch_arg(arg) == quoted


@pytest.mark.parametrize("arg", ["a\nb", "a\rb", "a\0b"])
def test_line_breaks_are_refused_rather_than_passed_on(arg):
    with pytest.raises(process.UnsafeBatchArgument):
        process.quote_batch_arg(arg)


def test_the_batch_command_line_wraps_everything_for_cmd_exe():
    line = process.batch_command_line(["C:\\bin\\tool.cmd", "search", "a|b"], "C:\\cmd.exe")
    assert line == '"C:\\cmd.exe" /d /e:ON /v:OFF /c ""C:\\bin\\tool.cmd" search "a|b""'


@pytest.mark.parametrize("path", ["x.cmd", "X.CMD", "C:\\a\\b.Bat"])
def test_batch_files_are_recognised_case_insensitively(path):
    assert process.is_batch_file(path)


def test_ordinary_programs_are_passed_through_as_a_list():
    argv = ["python", "-c", "print('a|b')"]
    assert process.command(argv) == argv
