# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Compiler flags for the parse: the same include paths and defines as the real build.

Flags come from any mix of:

* ``--flags-file``: one flag per line. ``xsigma_add_bindings()`` writes it from the
  target's ``INCLUDE_DIRECTORIES`` / ``COMPILE_DEFINITIONS`` generator expressions, which
  works with every CMake generator (Xcode and Visual Studio write no compile database).
* ``--compile-commands``: a ``compile_commands.json``; the flags of the first entry
  under the include directory's project are used.
* ``-I`` / ``-D`` given directly on the command line.
"""

from __future__ import annotations

import json
import platform
import shlex
import subprocess
from pathlib import Path

#: Flags worth forwarding from a real compile command; everything else (optimisation,
#: warnings, output files) is irrelevant to the parse.
_KEEP_WITH_VALUE = (
    "-I",
    "-isystem",
    "-iquote",
    "-D",
    "-U",
    "-include",
    "-isysroot",
    "--sysroot",
    "-idirafter",
)
_KEEP_SINGLE = (
    "-std=",
    "-stdlib=",
    "-fms-extensions",
    "-fms-compatibility",
    "-fdelayed-template-parsing",
    "--target=",
    "-target",
)


def read_flags_file(path: Path) -> list[str]:
    out: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        # Empty generator-expression lists leave a bare "-I" or "-D"; drop them.
        if line in ("-I", "-D", "-isystem"):
            continue
        out.append(line)
    return out


def _filter(args: list[str], directory: Path) -> list[str]:
    out: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        matched = False
        for flag in _KEEP_WITH_VALUE:
            if arg == flag and i + 1 < len(args):
                value = args[i + 1]
                if (
                    flag in ("-I", "-isystem", "-iquote", "-idirafter")
                    and not Path(value).is_absolute()
                ):
                    value = str((directory / value).resolve())
                out += [flag, value]
                i += 2
                matched = True
                break
            if (
                arg.startswith(flag)
                and len(arg) > len(flag)
                and flag.startswith("-")
                and flag not in ("-include",)
            ):
                value = arg[len(flag) :]
                if (
                    flag in ("-I", "-isystem", "-iquote")
                    and not Path(value).is_absolute()
                ):
                    value = str((directory / value).resolve())
                out.append(flag + value)
                i += 1
                matched = True
                break
        if matched:
            continue
        if any(arg.startswith(k) for k in _KEEP_SINGLE):
            out.append(arg)
        elif arg.startswith(("/I", "/D")):  # MSVC spelling
            out.append("-" + arg[1:])
        i += 1
    return out


def from_compile_commands(path: Path, prefer_under: Path | None = None) -> list[str]:
    entries = json.loads(path.read_text(encoding="utf-8"))
    if not entries:
        return []
    chosen = entries[0]
    if prefer_under is not None:
        root = prefer_under.resolve().parent
        for entry in entries:
            if str(Path(entry["directory"], entry["file"]).resolve()).startswith(
                str(root)
            ):
                chosen = entry
                break
    args = chosen.get("arguments") or shlex.split(chosen.get("command", ""))
    return _filter(list(args[1:]), Path(chosen["directory"]))


def platform_defaults(flags: list[str]) -> list[str]:
    """Flags the parse needs on this host that a real compiler driver adds implicitly."""
    extra: list[str] = []
    if platform.system() == "Darwin" and not any(
        f.startswith(("-isysroot", "--sysroot")) for f in flags
    ):
        try:
            sdk = subprocess.run(
                ["xcrun", "--show-sdk-path"],
                capture_output=True,
                text=True,
                check=True,
                timeout=20,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            sdk = ""
        if sdk:
            extra += ["-isysroot", sdk]
    return extra
