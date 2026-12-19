# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Match TOML rules against actual declarations in the initial translation unit."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import clang.cindex as ci  # type: ignore[import-untyped]

from xsigma_bind import annotations as annot
from xsigma_bind.diagnostics import DiagnosticSink
from xsigma_bind.frontend.probes import CLASS_KINDS
from xsigma_bind.frontend.types import qualname

C = ci.CursorKind


def _declarations(
    scope: Any, local: Callable[[Any], str | None]
) -> Iterator[tuple[str, Any]]:
    for c in scope.get_children():
        if c.kind == C.LINKAGE_SPEC:
            yield from _declarations(c, local)
        elif local(c) is not None:
            if c.kind == C.NAMESPACE and c.spelling != "std":
                yield from _declarations(c, local)
            elif (c.kind in CLASS_KINDS and c.is_definition()) or c.kind in (
                C.TYPE_ALIAS_DECL,
                C.TYPEDEF_DECL,
            ):
                yield "classes", c
            elif c.kind == C.ENUM_DECL and c.is_definition():
                yield "enums", c
            elif c.kind == C.FUNCTION_DECL:
                yield "functions", c


def select(
    scope: Any,
    local: Callable[[Any], str | None],
    rules: dict[str, list[str]],
    namespace: str,
    path: Path,
    sink: DiagnosticSink,
    annotations: dict[str, list[str]],
) -> tuple[set[str], dict[str, list[str]]]:
    # Store USRs only. Probing templates reparses the TU and invalidates cursors.
    candidates: dict[tuple[str, str], dict[str, str]] = {}

    def add(kind: str, name: str, c: Any) -> None:
        signature = name
        if c.kind in (C.FUNCTION_DECL, C.CXX_METHOD, C.CONSTRUCTOR):
            signature += (
                "(" + ",".join(a.type.spelling for a in c.get_arguments()) + ")"
            )
        for key in {signature, name}:
            candidates.setdefault((kind, "".join(key.split())), {})[c.get_usr()] = (
                signature
            )

    for kind, c in _declarations(scope, local):
        name = "::".join(filter(None, (qualname(c.semantic_parent), c.spelling)))
        add(kind, name, c)
        if annotations:
            add("annotations", name, c)
            if c.kind in CLASS_KINDS:
                for member in c.get_children():
                    if member.kind in (
                        C.CXX_METHOD,
                        C.FUNCTION_TEMPLATE,
                        C.CONSTRUCTOR,
                        C.FIELD_DECL,
                        C.VAR_DECL,
                        C.ENUM_DECL,
                        C.CONVERSION_FUNCTION,
                    ):
                        add("annotations", name + "::" + member.spelling, member)
    selected: set[str] = set()
    lines = path.read_text("utf-8-sig").splitlines()
    metadata: dict[str, list[str]] = {}
    for kind, items in {**rules, "annotations": list(annotations)}.items():
        for raw in items:
            key = "".join(raw.split())
            if namespace and (
                "::" not in key.partition("(")[0]
                or (
                    kind == "annotations"
                    and not key.startswith(("::", namespace + "::"))
                )
            ):
                key = namespace + "::" + key
            matches = candidates.get((kind, key.removeprefix("::")), {})
            line = next(
                (
                    i
                    for i, s in enumerate(lines, 1)
                    if re.search(r"""["']""" + re.escape(raw) + r"""["']""", s)
                ),
                1,
            )
            if len(matches) == 1:
                if kind != "annotations":
                    selected.update(matches)
                    continue
                tags = annotations[raw]
                problems = annot.parse([annot.PREFIX + tag for tag in tags]).problems
                if not tags or "expose" in tags:
                    problems.append(
                        "use [expose] to select declarations and [annotations] for nonempty metadata"
                    )
                for problem in problems:
                    sink.error(
                        problem, str(path), line, hint="check the tags in [annotations]"
                    )
                if not problems:
                    metadata.setdefault(next(iter(matches)), []).extend(tags)
            elif not matches:
                sink.error(
                    f"no matching declaration for {kind} entry '{raw}'",
                    str(path),
                    line,
                    hint="check the namespace, spelling and library.headers",
                )
            else:
                sink.error(
                    f"ambiguous overload '{raw}'",
                    str(path),
                    line,
                    hint="specify a signature: " + ", ".join(sorted(matches.values())),
                )
    return selected, metadata
