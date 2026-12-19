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
_PATH_FLAGS = (
    "-isystem",
    "-iquote",
    "-idirafter",
    "-isysroot",
    "--sysroot",
    "-include",
    "-I",
    "-F",
    "-iframework",
    "-imacros",
)
_PAIR_FLAGS = (
    *_PATH_FLAGS,
    "-D",
    "-U",
    "-target",
    "--target",
    "-arch",
    "-resource-dir",
)
_MSVC = {
    "/external:I": "-isystem",
    "/FI": "-include",
    "/I": "-I",
    "/D": "-D",
    "/U": "-U",
}
_KEEP_SINGLE = (
    "-std=",
    "-stdlib=",
    "-fms-extensions",
    "-fms-compatibility",
    "-fms-compatibility-version=",
    "-fdelayed-template-parsing",
    "-fpack-struct",
    "-fshort-",
    "-fno-short-",
    "-fabi-version=",
    "-fno-rtti",
    "-frtti",
    "-fno-exceptions",
    "-fexceptions",
    "-funsigned-char",
    "-fsigned-char",
    "-fclang-abi-compat=",
    "-m",
    "-pthread",
    "-fvisibility=",
    "-ffast-math",
    "-fno-fast-math",
)


def read_flags_file(path: Path) -> list[str]:
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def _filter(args: list[str], directory: Path) -> list[str]:
    """Preserve paired operands. Canonicalise MSVC and joined path spellings."""
    out: list[str] = []
    it = iter(args)
    for arg in it:
        if arg in ("-o", "-MF", "-MT", "-MQ", "-Xlinker", "-Xassembler"):
            next(it, None)
            continue
        if arg.startswith(("/std:", "-std:")):
            arg = "-std=" + arg[5:].replace("c++latest", "c++2c")
        elif arg.startswith("/Zp") and arg[3:].isdigit():
            arg = "-fpack-struct=" + arg[3:]
        elif arg.startswith("/arch:"):
            arg = "-m" + arg[6:].lower()
        elif arg == "/GR-":
            arg = "-fno-rtti"
        elif arg == "/J":
            arg = "-funsigned-char"
        elif arg.startswith("/"):
            for spelling, flag in _MSVC.items():
                if arg.startswith(spelling) and not arg.startswith(
                    ("/INCREMENTAL", "/DEBUG", "/IMPLIB")
                ):
                    arg = flag + arg[len(spelling) :]
                    break
        if arg.startswith(("--target=", "-target=")):
            out.extend(["-target", arg.split("=", 1)[1]])
            continue
        if arg.startswith(_KEEP_SINGLE):
            out.append(arg)
            continue
        for flag in _PAIR_FLAGS:
            if arg == flag:
                value = next(it, "")
            elif (flag in _PATH_FLAGS or flag in ("-D", "-U")) and arg.startswith(flag):
                if arg.startswith(("-include-pch", "-include-pth")):
                    break
                value = arg[len(flag) :].removeprefix("=")
            else:
                continue
            if not value:
                break
            if flag in _PATH_FLAGS and not Path(value).is_absolute():
                value = str((directory / value).resolve())
            if flag in ("-I", "-D", "-U"):
                out.append(flag + value)
            else:
                out.extend(["-target" if flag == "--target" else flag, value])
            break
    return out


def cmake_options(path: Path) -> list[str]:
    flags: list[str] = []
    for item in read_flags_file(path):
        if item.startswith("SHELL:"):
            flags.extend(shlex.split(item[6:]))
        else:
            flags.append(item)
    return _filter(flags, Path.cwd())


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
    args = chosen.get("arguments")
    if not args:
        command = chosen.get("command", "")
        if platform.system() == "Windows":
            # CMake emits Windows quoting, including /I"directory with spaces".
            # Preserve backslashes before ordinary path characters.
            import re

            command = re.sub(r'\\(?![\\"])', r"\\\\", command)
        args = shlex.split(command)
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
