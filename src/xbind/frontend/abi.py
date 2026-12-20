# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Record the ABI inputs of an independently packaged model."""

from __future__ import annotations

import hashlib
import json
import re

from xbind.frontend.parser import ParseOptions, ParseResult
from xbind.model.api import Module


def include_guard(text: str) -> str | None:
    """X when a header opens with ``#ifndef X`` then ``#define X`` (no value). Such a guard
    is defined in a translation unit only if that header was included, which says nothing
    about class layouts: counting it would make two modules that include different headers of
    a library look incompatible. A guard-like default with a value (``#define SIZE 16``) is
    kept, as it can change a layout."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    directives = re.findall(r"(?m)^\s*#\s*(\w+)[ \t]*([^\n]*)", text)
    if (
        len(directives) < 2
        or directives[0][0] != "ifndef"
        or directives[1][0] != "define"
    ):
        return None
    name = directives[0][1].partition("//")[0].strip()
    value = directives[1][1].partition("//")[0].split()
    return name if value == [name] else None


def record(result: ParseResult, opts: ParseOptions, imports: list[Module]) -> None:
    module = result.module
    conditions: set[str] = set()
    guards: set[str] = set()
    words: set[str] = set()
    for name in module.headers:
        path = next(
            (root / name for root in opts.include_dirs if (root / name).is_file()), None
        )
        if path is None:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        guard = include_guard(text)
        if guard:
            guards.add(guard)
        words.update(re.findall(r"\b[A-Za-z_]\w*\b", text))
        for expr in re.findall(
            r"(?m)^\s*#\s*(?:if|ifdef|ifndef|elif)\b([^\n]*)", text.replace("\\\n", " ")
        ):
            expr = expr.partition("//")[0].partition("/*")[0]
            conditions.update(re.findall(r"\b[A-Za-z_][a-zA-Z0-9_]*\b", expr))
    conditions -= {
        "defined",
        "and",
        "or",
        "not",
        "true",
        "false",
        "__has_include",
        "__has_feature",
        "__has_attribute",
    }
    conditions -= guards
    settings: list[str] = []
    flags = iter(opts.flags)
    for arg in flags:
        if arg in ("-target", "--target", "-arch"):
            settings.extend([arg, next(flags, "")])
        elif arg.startswith(("-D", "-U")):
            define = arg[2:] or next(flags, "")
            key = define.split("=")[0]
            if key in words and re.fullmatch(r"[A-Za-z_][a-zA-Z0-9_]*", key):
                settings.append(arg[:2] + define)
                conditions.add(key)
        elif arg.startswith(
            (
                "-m",
                "-fpack",
                "-fshort",
                "-fno-short",
                "-fabi",
                "-fclang-abi",
                "-stdlib=",
                "-std=",
                "--target=",
            )
        ):
            settings.append(arg)
    module.abi_macros = sorted(conditions)
    dependencies = sorted((m.name, m.headers_digest, m.abi_digest) for m in imports)
    identity = [opts.std, settings, result.layouts, dependencies]
    module.abi_digest = hashlib.sha256(
        json.dumps(identity, sort_keys=True).encode()
    ).hexdigest()
