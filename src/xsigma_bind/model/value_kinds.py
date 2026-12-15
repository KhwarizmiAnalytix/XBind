# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""``VALUE(kind)`` types: converted to a native type in every language (plan section 2.3).

A kind says which *wire* type its values travel as and how to convert to and from it in
C++, using only members the class already has. Each backend knows the native type of each
wire, so a new kind (e.g. ``isin``, registered by a plugin under the
``xsigma_bind.value_kinds`` entry-point group) works in every language at once.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from xsigma_bind.model.api import Class, Function, TypeRef

#: Wire type -> the C++ type that holds it. ``date`` is the integer yyyymmdd.
WIRES = {"date": "int", "string": "std::string", "double": "double"}

INTEGRAL = {
    "int",
    "long",
    "long long",
    "short",
    "unsigned int",
    "unsigned long",
    "unsigned long long",
    "unsigned short",
    "std::int32_t",
    "std::int64_t",
    "std::int16_t",
    "std::uint32_t",
    "std::uint64_t",
    "std::uint16_t",
}
FLOATING = {"double", "float", "long double"}


def _required_params(fn: Function) -> list[TypeRef]:
    return [p.type for p in fn.params if p.default is None and not p.default_opaque]


def _is_int(t: TypeRef) -> bool:
    return t.category == "builtin" and t.base_cpp in INTEGRAL


def _is_float(t: TypeRef) -> bool:
    return t.category == "builtin" and t.base_cpp in FLOATING


def _is_text(t: TypeRef) -> bool:
    return t.category in ("string", "string_view")


def _accessor(cls: Class, name: str, ok: object) -> bool:
    check = ok if callable(ok) else (lambda _t: True)
    return any(
        m.name == name
        and m.kind == "method"
        and not _required_params(m)
        and check(m.returns)
        for m in cls.methods
    )


def has_invalid(cls: Class) -> bool:
    """``invalid()`` maps an invalid value to None / null / an empty cell."""
    return any(
        m.name == "invalid"
        and m.kind == "method"
        and not _required_params(m)
        and m.returns.base_cpp == "bool"
        for m in cls.methods
    )


def accepts_date_serial(cls: Class) -> bool:
    """A ymd type can provide its own Excel serial conversion, including time."""
    return cls.value_kind == "ymd" and any(
        c.access == "public" and len(c.params) == 1 and c.params[0].type.cpp == "double"
        for c in cls.constructors
    )


def accepts_date_text(cls: Class) -> bool:
    """Only use a public date parser that can be called without a reference date."""
    return cls.value_kind == "ymd" and any(
        m.name == "from_string"
        and m.kind == "static"
        and m.access == "public"
        and m.returns.base_cpp == cls.qualname
        and len(_required_params(m)) == 1
        and _is_text(m.params[0].type)
        for m in cls.methods
    )


@dataclass(frozen=True)
class ValueKind:
    name: str
    description: str
    #: A key of ``WIRES``.
    wire: str
    #: C++ expression building the value: ``{T}`` is the class, ``{v}`` the wire value.
    to_cpp: str
    #: C++ expression giving the wire value: ``{v}`` is the object.
    from_cpp: str
    #: Members the kind needs that the class lacks.
    check: Callable[[Class], list[str]] = lambda _cls: []
    #: State of the class that the wire cannot carry ("" when none).
    lossy: Callable[[Class], str] = lambda _cls: ""

    def missing(self, cls: Class) -> list[str]:
        """Members the kind needs that the class lacks (empty when usable)."""
        default = (
            []
            if cls.default_constructible
            else [f"{cls.name}() default constructor (used as the converter's storage)"]
        )
        return [*default, *self.check(cls)]

    def unpack(self, cpp: str, value: str) -> str:
        return self.to_cpp.replace("{T}", cpp).replace("{v}", value)

    def pack(self, value: str) -> str:
        return self.from_cpp.replace("{v}", value)


def _check_ymd(cls: Class) -> list[str]:
    out = []
    if not any(
        len(_required_params(c)) == 3 and all(_is_int(t) for t in _required_params(c))
        for c in cls.constructors
    ):
        out.append(f"{cls.name}(int year, int month, int day) constructor")
    for acc in ("year", "month", "day"):
        if not _accessor(cls, acc, _is_int):
            out.append(f"int {acc}() const")
    return out


def _check_string(cls: Class) -> list[str]:
    out = []
    if not any(
        m.name == "from_string"
        and m.kind == "static"
        and len(_required_params(m)) == 1
        and _is_text(_required_params(m)[0])
        for m in cls.methods
    ):
        out.append(
            f"static {cls.name} from_string(std::string_view or const std::string&)"
        )
    if not _accessor(cls, "to_string", _is_text):
        out.append("std::string to_string() const")
    return out


def _check_real(cls: Class) -> list[str]:
    out = []
    if not any(
        len(_required_params(c)) == 1 and _is_float(_required_params(c)[0])
        for c in cls.constructors
    ):
        out.append(f"{cls.name}(double) constructor")
    if not _accessor(cls, "value", _is_float):
        out.append("double value() const")
    return out


YMD = ValueKind(
    name="ymd",
    description="calendar date: datetime.date / LocalDate / DateOnly / Excel serial",
    wire="date",
    to_cpp="{T}({v} / 10000, {v} / 100 % 100, {v} % 100)",
    from_cpp="static_cast<int>({v}.year()) * 10000 + static_cast<int>({v}.month()) * 100 + "
    "static_cast<int>({v}.day())",
    check=_check_ymd,
    lossy=lambda cls: "a time of day" if _accessor(cls, "hour", _is_int) else "",
)

STRING = ValueKind(
    name="string",
    description="parsed from / printed to text: str / String / string / Excel text",
    wire="string",
    to_cpp="{T}::from_string({v})",
    from_cpp="std::string({v}.to_string())",
    check=_check_string,
)

REAL = ValueKind(
    name="real",
    description="wrapped floating-point number: float / double / double / Excel number",
    wire="double",
    to_cpp="{T}({v})",
    from_cpp="static_cast<double>({v}.value())",
    check=_check_real,
)

BUILTIN_KINDS = {k.name: k for k in (YMD, STRING, REAL)}
