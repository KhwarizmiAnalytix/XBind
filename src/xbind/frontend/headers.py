# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Find the public headers, and the ones that expose something.

Only annotated headers are parsed. A public include directory often also holds headers
that cannot be compiled on every machine (AVX intrinsics, CUDA, platform back-ends), and
one such header would otherwise fail the parse of the whole library. Whatever an
annotated header needs reaches the parser through its own ``#include`` lines.
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

from xbind.annotations import PREFIX

_DEFINE = re.compile(r"^[ \t]*#[ \t]*define[ \t]+(\w+)(.*)$", re.MULTILINE)
_WORD = re.compile(r"\w+")


def write_depfile(path: Path, target: Path, dependencies: set[Path]) -> None:
    """Write a Make-style rule for CMake DEPFILE, including headers outside the project."""

    def escape(file: Path) -> str:
        name = file.absolute().as_posix()
        return name.replace("$", "$$").replace("#", r"\#").replace(" ", r"\ ")

    inputs = " ".join(sorted({escape(item) for item in dependencies}))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{escape(target)}: {inputs}\n", encoding="utf-8")


def discover_headers(include_dirs: list[Path]) -> list[Path]:
    out: list[Path] = []
    for root in include_dirs:
        for dirpath, _dirs, files in os.walk(root):
            for name in files:
                if name.endswith((".h", ".hpp", ".hh", ".hxx")):
                    out.append(Path(dirpath, name).resolve())
    return sorted(out)


def annotated_headers(headers: list[Path], prefix: str) -> list[Path]:
    """The headers that use ``<prefix>_EXPOSE``, directly or through a macro of theirs.

    This is a text search, so it may keep a header that only mentions the macro in a
    comment (harmless); it must never drop one that exposes a declaration.
    """
    macros = {f"{prefix}_EXPOSE"}
    defines: list[tuple[str, str]] = []
    bodies: dict[Path, str] = {}
    for header in headers:
        text = header.read_text(encoding="utf-8", errors="replace").replace("\\\n", " ")
        defines += _DEFINE.findall(text)
        bodies[header] = _DEFINE.sub("", text)  # a definition alone exposes nothing
    # A library may wrap the macro: `#define LIB_CLASS LIB_VISIBILITY LIB_EXPOSE`.
    grew = True
    while grew:
        found = {
            name
            for name, body in defines
            if f"{PREFIX}expose" in body or not macros.isdisjoint(_WORD.findall(body))
        }
        grew = not found <= macros
        macros |= found
    return [
        h
        for h in headers
        if f'"{PREFIX}' in bodies[h] or not macros.isdisjoint(_WORD.findall(bodies[h]))
    ]


def digest(roots: list[Path], headers: list[str]) -> str:
    """Fingerprint of the named headers, each taken from the first of ``roots`` that has it;
    empty if one is missing.

    Modules exchange C++ objects, so each must be compiled against the same class layouts.
    Versions are too coarse to tell: two commits of "1.0.0" may differ.
    """
    out = hashlib.sha256()
    for name in sorted(headers):
        path = next((r / name for r in roots if (r / name).is_file()), None)
        if path is None:
            return ""
        out.update(name.encode() + b"\0")
        out.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return out.hexdigest()
