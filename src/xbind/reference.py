# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""API reference for the people who call the bindings (``xbind docs``).

Each backend describes its own language's view of a module as a :class:`Reference`: the
names, signatures and types a caller writes, which only that backend knows. This module
turns those descriptions into Markdown, one page per language and an index that maps every
C++ declaration to its name in each language. The pages are generated from ``api.json``
like the bindings, so they cannot drift apart from them.

A backend offers a reference with an optional method::

    def reference(self, module, index, options) -> Reference: ...
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from xbind import __version__
from xbind.backends import GeneratedFile
from xbind.model import naming
from xbind.model.api import Doc, Function, Location, Module
from xbind.model.lowering import EXCEPTIONS, ExceptionMapping


@dataclass
class RefParam:
    #: The name a caller sees (``radius``, ``a0_radius``, ``field1``).
    name: str
    #: Its type, written in the language.
    type: str
    doc: str = ""
    #: The C++ default, as written in the header ("" when there is none).
    default: str = ""


@dataclass
class Member:
    #: "constructor", "method", "static", "property", "field", "operator", "override",
    #: "function", "value" or "view".
    kind: str
    #: Name a caller uses, for the index and the heading.
    name: str
    #: The declaration a caller writes against, in the language.
    signature: str
    doc: Doc = field(default_factory=Doc)
    params: list[RefParam] = field(default_factory=list)
    #: Type of the result, in the language ("" when there is none).
    returns: str = ""
    #: The C++ member name, or the qualified name for a free function.
    cpp: str = ""
    #: Short facts about the call: "read-only", "used as a + b".
    notes: list[str] = field(default_factory=list)


@dataclass
class Entry:
    #: "class", "enum", "exception" or "functions".
    kind: str
    #: Name in the language (``Circle``, ``demo_circle_*``, ``DEMO.CIRCLE.*``).
    name: str
    #: Qualified C++ name ("" for the free functions).
    cpp: str
    #: How the type is declared in the language (``class Circle(Shape)``).
    declaration: str = ""
    doc: Doc = field(default_factory=Doc)
    members: list[Member] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    location: Location = field(default_factory=Location)


@dataclass
class Reference:
    #: Backend name (``python``).
    language: str
    #: Heading (``Python``).
    title: str
    #: Language of the code blocks (``python``, ``java``, ``c``).
    fence: str
    #: How a caller loads the library, reports errors and owns objects (Markdown).
    usage: list[str] = field(default_factory=list)
    #: A short program that uses the module (code in ``fence``).
    example: str = ""
    entries: list[Entry] = field(default_factory=list)
    #: Declarations left out of this language, and why.
    omitted: list[str] = field(default_factory=list)


def cpp_name(fn: Function) -> str:
    """Keep the namespace of free functions, even when a binding renames them."""
    return fn.qualname or fn.name


def exception_table(language: str, name: Callable[[ExceptionMapping], str]) -> str:
    """Show the standard exception mappings in the binding's public vocabulary."""
    return "\n".join(
        [
            f"| C++ exception | {language} exception |",
            "| --- | --- |",
            *(
                f"| `{cpp}` | `{name(mapping)}` |"
                for cpp, mapping in EXCEPTIONS.items()
            ),
        ]
    )


def anchor(cpp: str, kind: str = "") -> str:
    """Stable HTML anchor for a C++ declaration (``demo::circle`` -> ``demo-circle``)."""
    text = naming.identifier(cpp or kind).strip("_").replace("__", "-")
    return text.replace("_", "-").lower() or "functions"


_SPAN = re.compile(r"(`+)(.*?)\1", re.DOTALL)


def _escape(text: str, table: bool = False) -> str:
    """Text from C++ comments, safe in Markdown prose (and in a table cell).

    ``<`` and ``>`` outside code spans would start HTML; ``|`` would end a table cell even
    inside a code span."""
    out, last = [], 0
    for m in _SPAN.finditer(text):
        out.append(text[last : m.start()].replace("<", "&lt;").replace(">", "&gt;"))
        out.append(m.group(0))
        last = m.end()
    out.append(text[last:].replace("<", "&lt;").replace(">", "&gt;"))
    joined = "".join(out)
    return joined.replace("|", "\\|") if table else joined


def _code(text: str) -> str:
    """Inline code that may contain backticks."""
    ticks = "``" if "`" in text else "`"
    pad = " " if ticks == "``" else ""
    return f"{ticks}{pad}{text}{pad}{ticks}"


def _doc_lines(doc: Doc) -> list[str]:
    out = []
    for part in (doc.brief, doc.text):
        if part:
            out += [_escape(part), ""]
    return out


def _member(ref: Reference, m: Member) -> list[str]:
    out = [f"#### {_code(m.name)}", "", f"```{ref.fence}", m.signature, "```", ""]
    out += _doc_lines(m.doc)
    if m.params:
        out += ["| Parameter | Type | Description |", "| --- | --- | --- |"]
        for p in m.params:
            text = p.doc
            if p.default:
                text = f"{text} Default in C++: {_code(p.default)}.".strip()
            cells = [_code(p.name), _code(p.type), _escape(text, table=True)]
            out.append(
                "| "
                + " | ".join(
                    c.replace("|", "\\|") if i < 2 else c for i, c in enumerate(cells)
                )
                + " |"
            )
        out.append("")
    label = "Type" if m.kind in ("property", "field") else "Returns"
    if m.returns or m.doc.returns:
        kind = _code(m.returns) if m.returns else ""
        sep = ": " if kind and m.doc.returns else ""
        out += [f"**{label}** {kind}{sep}{_escape(m.doc.returns)}".rstrip(), ""]
    out += [f"- {n}" for n in m.notes]
    if m.notes:
        out.append("")
    return out


_KIND_TITLES = {
    "constructor": "Constructors",
    "property": "Properties",
    "field": "Fields",
    "value": "Values",
    "static": "Static methods",
    "method": "Methods",
    "operator": "Operators",
    "override": "Methods to override",
    "view": "Other bases",
    "function": "Functions",
}


def _entry(ref: Reference, e: Entry) -> list[str]:
    title = "Functions" if e.kind == "functions" else _code(e.name)
    out = [f'<a id="{anchor(e.cpp, e.kind)}"></a>', "", f"### {title}", ""]
    if e.declaration:
        out += [f"```{ref.fence}", e.declaration, "```", ""]
    out += _doc_lines(e.doc)
    if e.cpp:
        where = f" ({e.location})" if e.location.file else ""
        out += [f"C++: {_code(e.cpp)}{where}", ""]
    out += [f"- {n}" for n in e.notes]
    if e.notes:
        out.append("")
    for kind, heading in _KIND_TITLES.items():
        members = [m for m in e.members if m.kind == kind]
        if not members:
            continue
        if e.kind != "functions":
            out += [f"**{heading}**", ""]
        if kind == "value":
            out += ["| Name | In code | Description |", "| --- | --- | --- |"]
            out += [
                f"| {_code(m.name)} | {_code(m.signature)} | "
                f"{_escape(m.doc.brief, table=True)} |"
                for m in members
            ]
            out.append("")
            continue
        for m in members:
            out += _member(ref, m)
    return out


_SECTIONS = (
    ("class", "Classes"),
    ("exception", "Exceptions"),
    ("enum", "Enumerations"),
    ("functions", "Free functions"),
)


def page(module: Module, ref: Reference) -> str:
    """One language's reference, as Markdown."""
    version = f" {module.version}" if module.version else ""
    out = [
        f"# {module.name}{version} for {ref.title}",
        "",
        f"<!-- Generated by XBind {__version__} from {module.name}'s api.json. Do not edit. -->",
        "",
        "[All languages](index.md)",
        "",
        "## Using the library",
        "",
    ]
    for para in ref.usage:
        out += [para, ""]
    if ref.example:
        out += [f"```{ref.fence}", ref.example.rstrip(), "```", ""]
    contents = []
    for kind, heading in _SECTIONS:
        entries = [e for e in ref.entries if e.kind == kind]
        if entries:
            links = ", ".join(
                f"[{'functions' if e.kind == 'functions' else _code(e.name)}]"
                f"(#{anchor(e.cpp, e.kind)})"
                for e in entries
            )
            contents.append(f"- {heading}: {links}")
    if contents:
        out += ["## Contents", "", *contents, ""]
    for kind, heading in _SECTIONS:
        entries = [e for e in ref.entries if e.kind == kind]
        if not entries:
            continue
        out += [f"## {heading}", ""]
        for e in entries:
            out += _entry(ref, e)
    if ref.omitted:
        out += [
            f"## Not available in {ref.title}",
            "",
            *(f"- {_escape(x)}" for x in ref.omitted),
            "",
        ]
    return "\n".join(out).rstrip() + "\n"


def index_page(module: Module, refs: list[Reference]) -> str:
    """Which name each C++ declaration has in each language."""
    version = f" {module.version}" if module.version else ""
    out = [
        f"# {module.name}{version} API reference",
        "",
        f"<!-- Generated by XBind {__version__} from {module.name}'s api.json. Do not edit. -->",
        "",
        "The same C++ library, as each language calls it:",
        "",
        *(f"- [{r.title}]({r.language}.md)" for r in refs),
        "",
    ]
    values = [c for c in module.classes if c.kind == "value"]
    if values:
        from xbind.plugins import value_kinds

        out += [
            "## Value types",
            "",
            "These C++ classes have no page of their own: each language converts them to "
            "a native type.",
            "",
            "| C++ | Kind | Native types |",
            "| --- | --- | --- |",
        ]
        for c in values:
            kind = value_kinds().get(c.value_kind or "")
            text = kind.description if kind else ""
            out.append(
                f"| {_code(c.qualname)} | {c.value_kind} | {_escape(text, True)} |"
            )
        out.append("")
    rows: dict[str, dict[str, list[str]]] = {}
    for r in refs:
        for e in r.entries:
            if e.kind != "functions":
                rows.setdefault(e.cpp, {}).setdefault(r.language, []).append(
                    f"[{_code(e.name)}]({r.language}.md#{anchor(e.cpp)})"
                )
                continue
            for m in e.members:
                link = f"[{_code(m.name)}]({r.language}.md#{anchor('', 'functions')})"
                cell = rows.setdefault(m.cpp, {}).setdefault(r.language, [])
                if link not in cell:
                    cell.append(link)
    if rows:
        out += [
            "## Names in each language",
            "",
            "| C++ | " + " | ".join(r.title for r in refs) + " |",
            "| --- | " + " | ".join("---" for _ in refs) + " |",
        ]
        for cpp in sorted(rows):
            cells = [", ".join(rows[cpp].get(r.language, [])) or "-" for r in refs]
            out.append(f"| {_code(cpp)} | " + " | ".join(cells) + " |")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def render(module: Module, refs: list[Reference]) -> list[GeneratedFile]:
    """``index.md`` and ``<language>.md`` for each reference."""
    return [
        GeneratedFile("index.md", index_page(module, refs)),
        *(GeneratedFile(f"{r.language}.md", page(module, r)) for r in refs),
    ]


def param_doc(doc: Doc, cpp_name: str) -> str:
    return doc.params.get(cpp_name, "")
