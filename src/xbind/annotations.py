# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""The ``xsigma:`` annotation vocabulary.

Each library defines its own macro family (``DATETIME_EXPOSE``, ``LINALG_EXPOSE``, ...)
in its export header. While XBind parses, the macros expand to
``__attribute__((annotate("xsigma:<tag>[=<value>]")))``; the generator only ever reads
these strings, so the libraries share no header and gain no dependency.
"""

from __future__ import annotations

from dataclasses import dataclass, field

PREFIX = "xsigma:"

#: Tags that take no value.
FLAG_TAGS = frozenset(
    {"expose", "hide", "property", "threadsafe", "extensible", "nullable", "kept"}
)
#: Tags written as ``tag=value``.
VALUE_TAGS = frozenset({"name", "excel", "excel_handle", "only", "value", "buffer"})

#: Languages accepted by ``only=``.
LANGUAGES = ("python", "capi", "csharp", "java", "excel")


@dataclass
class Annotations:
    expose: bool = False
    hide: bool = False
    property: bool = False
    threadsafe: bool = False
    extensible: bool = False
    nullable: bool = False
    kept: bool = False
    name: str | None = None
    excel: str | None = None
    only: list[str] = field(default_factory=list)
    value: str | None = None
    buffer: str | None = None
    excel_handle: str | None = None
    #: Problems found while reading the strings (unknown tag, bad value).
    problems: list[str] = field(default_factory=list)


def parse(strings: list[str]) -> Annotations:
    """Read the ``annotate`` strings attached to one declaration.

    Strings without the ``xsigma:`` prefix belong to other tools and are ignored.
    """
    ann = Annotations()
    for raw in strings:
        if not raw.startswith(PREFIX):
            continue
        body = raw[len(PREFIX) :]
        tag, sep, value = body.partition("=")
        tag = tag.strip()
        value = value.strip().strip('"')
        if tag in FLAG_TAGS:
            if sep:
                ann.problems.append(f"'{PREFIX}{tag}' takes no value (got '{raw}')")
            setattr(ann, tag, True)
        elif tag in VALUE_TAGS:
            if not sep or not value:
                ann.problems.append(
                    f"'{PREFIX}{tag}' needs a value, e.g. '{PREFIX}{tag}=...'"
                )
                continue
            if tag == "only":
                langs = [lang.strip() for lang in value.split(",") if lang.strip()]
                unknown = [lang for lang in langs if lang not in LANGUAGES]
                if unknown:
                    ann.problems.append(
                        f"unknown language(s) {', '.join(unknown)} in '{raw}'; "
                        f"expected a subset of {', '.join(LANGUAGES)}"
                    )
                ann.only = [lang for lang in langs if lang in LANGUAGES]
            else:
                setattr(ann, tag, value)
        else:
            ann.problems.append(
                f"unknown annotation '{raw}'; known tags: "
                + ", ".join(sorted(FLAG_TAGS | VALUE_TAGS))
            )
    if ann.expose and ann.hide:
        ann.problems.append("a declaration cannot be both EXPOSE and HIDE")
    return ann
