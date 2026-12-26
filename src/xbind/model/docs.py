# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Doxygen comment -> :class:`Doc` (brief, text, per-parameter text, return text)."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import replace

from xbind.model.api import Doc, TypeRef

_TAG = re.compile(r"^[@\\](\w+)\s*(.*)$")
#: Inline Doxygen commands that only change formatting (``@p name`` -> ``name``).
_INLINE = re.compile(r"[@\\](?:p|c|a|e|em|b|ref)\s+")


def _lines(raw: str) -> list[str]:
    out: list[str] = []
    for line in raw.splitlines():
        s = line.strip()
        for start in ("/**<", "///<", "//!<", "/**", "/*!", "///", "//!", "/*", "//"):
            if s.startswith(start):
                s = s[len(start) :]
                break
        s = s.removesuffix("*/").strip()
        if s.startswith("*"):
            s = s[1:].strip()
        out.append(_INLINE.sub("", s))
    while out and not out[0]:
        out.pop(0)
    while out and not out[-1]:
        out.pop()
    return out


def parse_comment(raw: str | None, brief: str | None = None) -> Doc:
    if not raw:
        return Doc(brief=(brief or "").strip())
    doc = Doc()
    text: list[str] = []
    current: tuple[str, str] | None = (
        None  # ("param", name) / ("returns", "") / ("brief", "")
    )
    for line in _lines(raw):
        m = _TAG.match(line)
        if m:
            tag, rest = m.group(1), m.group(2)
            if tag == "brief":
                doc.brief = rest
                current = ("brief", "")
            elif tag in ("param", "tparam"):
                rest = re.sub(r"^\[(in|out|in,out)\]\s*", "", rest)
                name, _, body = rest.partition(" ")
                if tag == "param":
                    doc.params[name] = body.strip()
                    current = ("param", name)
                else:
                    current = None
            elif tag in ("return", "returns"):
                doc.returns = rest
                current = ("returns", "")
            elif tag in ("throws", "throw", "exception"):
                text.append(f"Raises: {rest}")
                current = None
            elif tag in ("note", "warning", "pre", "post", "see", "sa"):
                text.append(f"{tag.capitalize()}: {rest}")
                current = None
            else:
                text.append(rest)
                current = None
            continue
        if not line:
            current = None
            text.append("")
            continue
        if current is not None:
            kind, name = current
            if kind == "param":
                doc.params[name] = (doc.params[name] + " " + line).strip()
            elif kind == "returns":
                doc.returns = (doc.returns + " " + line).strip()
            else:
                doc.brief = (doc.brief + " " + line).strip()
            continue
        text.append(line)
    body = "\n".join(text).strip()
    body = re.sub(r"\n{3,}", "\n\n", body)
    if not doc.brief:
        # The first paragraph is the brief (Doxygen's JAVADOC_AUTOBRIEF behaviour).
        first, _, rest = body.partition("\n\n")
        doc.brief = first.replace("\n", " ").strip() or (brief or "").strip()
        body = rest.strip()
    doc.text = body
    return doc


def docstring(doc: Doc) -> str:
    """Plain-text docstring (Python, Excel help, Javadoc body)."""
    parts = [p for p in (doc.brief, doc.text) if p]
    if doc.params:
        parts.append(
            "Args:\n" + "\n".join(f"    {k}: {v}" for k, v in doc.params.items())
        )
    if doc.returns:
        parts.append(f"Returns:\n    {doc.returns}")
    return "\n\n".join(parts)


def state_alternatives(
    doc: Doc,
    params: Iterable[tuple[str, TypeRef]],
    returns: TypeRef,
    spell: Callable[[TypeRef], str],
) -> Doc:
    """``doc`` with the types that each ``std::variant`` holds, for a language whose own type for
    it (``Object``) does not say them."""

    def types(t: TypeRef) -> str:
        variant = next((x for x in t.walk() if x.category == "variant"), None)
        return " or ".join(spell(a) for a in variant.args) if variant else ""

    given = {
        name: f"{doc.params.get(name, '')} Takes {types(t)}.".strip()
        for name, t in params
        if types(t)
    }
    result = doc.returns
    if types(returns):
        result = f"{result} Is {types(returns)}.".strip()
    return replace(doc, params={**doc.params, **given}, returns=result)
