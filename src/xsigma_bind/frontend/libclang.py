# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Locate and configure libclang.

The pinned ``libclang`` wheel ships the Python bindings and a libclang. A libclang
older than the system C++ standard library cannot parse it (e.g. libclang 18 against
a current Xcode libc++), so a system LLVM is preferred when one is found:

1. ``--libclang`` / ``XSIGMA_BIND_LIBCLANG``: an explicit libclang shared library.
2. A system LLVM: ``llvm-config``, Homebrew, the Xcode toolchain, ``/usr/lib/llvm-*``,
   ``C:\\Program Files\\LLVM``, the LLVM of ``clang-cl``/``clang`` on ``PATH`` (Windows).
   The first found is used.
3. The libclang bundled in the pinned wheel.

The Clang resource directory (``stddef.h``, ``stdarg.h``, ...) must match the libclang
version. It is found next to the library, or set with ``XSIGMA_BIND_RESOURCE_DIR``.
"""

from __future__ import annotations

import glob
import os
import platform
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

ENV_LIBCLANG = "XSIGMA_BIND_LIBCLANG"
ENV_RESOURCE_DIR = "XSIGMA_BIND_RESOURCE_DIR"


@dataclass(frozen=True)
class LibclangInfo:
    library: str  # "" = the wheel's bundled library
    resource_dir: str
    version: str
    source: str


_configured: LibclangInfo | None = None


def _lib_names() -> tuple[str, ...]:
    system = platform.system()
    if system == "Darwin":
        return ("libclang.dylib",)
    if system == "Windows":
        return ("libclang.dll",)
    return ("libclang.so", "libclang.so.1")


def _version_key(path: str) -> tuple[int, ...]:
    nums = re.findall(r"(\d+)", path)
    return tuple(int(n) for n in nums[-3:]) if nums else (0,)


def _run(cmd: list[str]) -> str:
    try:
        return subprocess.run(
            cmd, capture_output=True, text=True, check=True, timeout=20
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def system_candidates() -> list[str]:
    """System libclang libraries, newest first."""
    found: list[str] = []
    config = shutil.which("llvm-config")
    if config:
        libdir = _run([config, "--libdir"])
        found += [str(Path(libdir) / n) for n in _lib_names()]
    system = platform.system()
    if system == "Darwin":
        found += [
            "/opt/homebrew/opt/llvm/lib/libclang.dylib",
            "/usr/local/opt/llvm/lib/libclang.dylib",
        ]
        clang = _run(["xcrun", "--find", "clang"])
        if clang:
            found.append(str(Path(clang).parent.parent / "lib" / "libclang.dylib"))
        found.append("/Library/Developer/CommandLineTools/usr/lib/libclang.dylib")
    elif system == "Windows":
        # The LLVM of the compiler on PATH (clang-cl, clang), wherever it is installed:
        # it is the one the build uses, so its libclang parses the same system headers.
        for tool in ("clang-cl", "clang"):
            compiler = shutil.which(tool)
            if compiler:
                found.append(str(Path(compiler).parent / "libclang.dll"))
        for base in (
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        ):
            found.append(str(Path(base) / "LLVM" / "bin" / "libclang.dll"))
    else:
        found += sorted(
            glob.glob("/usr/lib/llvm-*/lib/libclang.so*"),
            key=_version_key,
            reverse=True,
        )
        found += sorted(
            glob.glob("/usr/lib/x86_64-linux-gnu/libclang-*.so*"),
            key=_version_key,
            reverse=True,
        )
        found += sorted(
            glob.glob("/usr/lib64/libclang.so*"), key=_version_key, reverse=True
        )
    seen: list[str] = []
    for cand in found:
        real = os.path.realpath(cand)
        if Path(real).is_file() and real not in seen:
            seen.append(real)
    return seen


def _resource_dir_for(library: str) -> str:
    """``<prefix>/lib/clang/<ver>`` for a libclang in ``<prefix>/lib`` or ``<prefix>/bin``."""
    if not library:
        return ""
    lib = Path(library).resolve()
    roots = [lib.parent / "clang", lib.parent.parent / "lib" / "clang"]
    dirs: list[Path] = []
    for root in roots:
        if root.is_dir():
            dirs += [
                d for d in root.iterdir() if (d / "include" / "stddef.h").is_file()
            ]
    if not dirs:
        return ""
    return str(max(dirs, key=lambda d: _version_key(d.name)))


def _compiler_resource_dir() -> str:
    for compiler in ("clang", "clang++"):
        exe = shutil.which(compiler)
        if exe:
            out = _run([exe, "-print-resource-dir"])
            if out and Path(out, "include", "stddef.h").is_file():
                return out
    return ""


def configure(explicit: str | None = None) -> LibclangInfo:
    """Point ``clang.cindex`` at a libclang. Safe to call more than once."""
    global _configured
    if _configured is not None:
        return _configured

    import clang.cindex as ci  # type: ignore[import-untyped]

    library, source = "", "libclang wheel"
    chosen = explicit or os.environ.get(ENV_LIBCLANG, "")
    if chosen:
        if not Path(chosen).is_file():
            raise FileNotFoundError(
                f"libclang not found at {chosen} (from "
                f"{'--libclang' if explicit else ENV_LIBCLANG})"
            )
        library, source = chosen, ("--libclang" if explicit else ENV_LIBCLANG)
    else:
        cands = system_candidates()
        if cands:
            library, source = cands[0], "system LLVM"
    if library:
        ci.Config.set_library_file(library)

    resource = (
        os.environ.get(ENV_RESOURCE_DIR, "")
        or _resource_dir_for(library)
        or _compiler_resource_dir()
    )
    get_version = ci.conf.lib.clang_getClangVersion
    get_version.restype = ci._CXString  # not registered by the 18.x bindings
    version = str(ci._CXString.from_result(get_version()))
    _configured = LibclangInfo(library, resource, version, source)
    return _configured
