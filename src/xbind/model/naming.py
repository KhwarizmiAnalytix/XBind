# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Naming rules (plan section 6).

The model stores one language-neutral ``exposed_name`` per entity (the C++ name, or
the ``NAME(...)`` override); each backend applies its language's case convention.
"""

from __future__ import annotations

import re

_SPLIT = re.compile(r"_+")


def pascal(snake: str) -> str:
    """``day_count_fraction`` -> ``DayCountFraction``; already-Pascal names are kept."""
    parts = [p for p in _SPLIT.split(snake) if p]
    return "".join(p[:1].upper() + p[1:] for p in parts) or snake


def camel(snake: str) -> str:
    """``is_business_day`` -> ``isBusinessDay`` (Java methods)."""
    name = pascal(snake)
    return name[:1].lower() + name[1:]


def strip_member_suffix(name: str) -> str:
    """Data members end with ``_`` in the fleet; bindings drop it (``holidays_`` -> ``holidays``)."""
    return name[:-1] if name.endswith("_") and len(name) > 1 else name


def enum_base_name(name: str) -> str:
    """``frequency_enum`` -> ``frequency``."""
    return name[: -len("_enum")] if name.endswith("_enum") and len(name) > 5 else name


def enum_class_name(name: str, taken: set[str]) -> str:
    """Pascal name for an enum: ``X_enum`` -> ``X``, or ``XType`` when ``X`` is a class name."""
    base = pascal(enum_base_name(name))
    return base + "Type" if base in taken else base


def csharp_interface(name: str) -> str:
    return "I" + pascal(name)


_OPERATOR_TOKENS = {
    "==": "eq",
    "!=": "ne",
    "<": "lt",
    "<=": "le",
    ">": "gt",
    ">=": "ge",
    "+": "add",
    "-": "sub",
    "*": "mul",
    "/": "div",
    "%": "mod",
    "+=": "iadd",
    "-=": "isub",
    "*=": "imul",
    "/=": "idiv",
    "[]": "getitem",
    "()": "call",
    "<=>": "cmp",
    "!": "not",
    "~": "invert",
}


def operator_symbol(name: str) -> str | None:
    """``operator==`` -> ``==``; None for non-operators and conversion functions."""
    if not name.startswith("operator"):
        return None
    sym = name[len("operator") :].strip()
    if not sym or sym[0].isalpha() or sym[0] == "_":
        return None
    return sym


def operator_word(name: str) -> str:
    sym = operator_symbol(name)
    return "op_" + _OPERATOR_TOKENS.get(sym or "", "x")


#: Method names for languages without operator overloading.
_OPERATOR_NAMES = {
    "==": "equal_to",
    "!=": "not_equal_to",
    "<": "less_than",
    "<=": "less_or_equal",
    ">": "greater_than",
    ">=": "greater_or_equal",
    "+": "add",
    "-": "subtract",
    "*": "multiply",
    "/": "divide",
    "%": "remainder",
    "+=": "add_assign",
    "-=": "subtract_assign",
    "*=": "multiply_assign",
    "/=": "divide_assign",
    "[]": "get_item",
    "()": "call",
    "<=>": "compare",
    "!": "not",
    "~": "invert",
}


def operator_name(name: str, operands: int) -> str:
    """``operator+`` -> ``add``; with one operand, ``operator-`` -> ``negate``."""
    sym = operator_symbol(name) or ""
    unary = {"-": "negate", "+": "plus", "*": "dereference"}
    return (
        unary[sym] if operands == 1 and sym in unary else _OPERATOR_NAMES.get(sym, "")
    )


def identifier(text: str) -> str:
    """A C identifier built from arbitrary text (``datetime::date`` -> ``datetime__date``)."""
    out = re.sub(r"[^0-9A-Za-z_]", "_", text.replace("::", "__"))
    return out if not out[:1].isdigit() else "_" + out


def header_id(header: str) -> str:
    """Stable identifier for a header path (``calendar/calendar.h`` -> ``calendar__calendar_h``)."""
    return identifier(header.replace("/", "::").replace("\\", "::"))
