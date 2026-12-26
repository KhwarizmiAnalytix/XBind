# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""What every backend needs to know about a model, independent of the target language."""

from __future__ import annotations

from dataclasses import dataclass, replace

from xbind import plugins
from xbind.model.api import Class, Field, Function, Module, TypeIndex, TypeRef
from xbind.model.value_kinds import FLOATING


@dataclass(frozen=True)
class ExceptionMapping:
    """What a standard exception becomes outside C++."""

    python: str
    capi: str
    java: str
    csharp: str


#: One table for all languages. A class is mapped like its nearest base listed here; the
#: order puts derived classes first.
EXCEPTIONS = {
    "std::invalid_argument": ExceptionMapping(
        "PyExc_ValueError",
        "XSIGMA_INVALID_ARGUMENT",
        "IllegalArgumentException",
        "ArgumentException",
    ),
    "std::domain_error": ExceptionMapping(
        "PyExc_ValueError",
        "XSIGMA_INVALID_ARGUMENT",
        "IllegalArgumentException",
        "ArgumentException",
    ),
    "std::length_error": ExceptionMapping(
        "PyExc_ValueError",
        "XSIGMA_INVALID_ARGUMENT",
        "IllegalArgumentException",
        "ArgumentException",
    ),
    "std::range_error": ExceptionMapping(
        "PyExc_ValueError",
        "XSIGMA_INVALID_ARGUMENT",
        "IllegalArgumentException",
        "ArgumentException",
    ),
    "std::out_of_range": ExceptionMapping(
        "PyExc_IndexError",
        "XSIGMA_OUT_OF_RANGE",
        "IndexOutOfBoundsException",
        "IndexOutOfRangeException",
    ),
    "std::overflow_error": ExceptionMapping(
        "PyExc_OverflowError",
        "XSIGMA_OVERFLOW",
        "ArithmeticException",
        "OverflowException",
    ),
    "std::bad_alloc": ExceptionMapping(
        "PyExc_MemoryError",
        "XSIGMA_OUT_OF_MEMORY",
        "OutOfMemoryError",
        "OutOfMemoryException",
    ),
    "std::exception": ExceptionMapping(
        "PyExc_RuntimeError", "XSIGMA_ERROR", "NativeException", "NativeException"
    ),
}


def exception_mapping(cls: Class) -> ExceptionMapping:
    return EXCEPTIONS.get(cls.exception_base, EXCEPTIONS["std::exception"])


def selected(only: list[str], *languages: str) -> bool:
    """Whether a declaration limited by ``ONLY(...)`` is bound for one of ``languages``."""
    return not only or not set(only).isdisjoint(languages)


def arities(fn: Function) -> list[int]:
    """How many arguments a caller may pass; C++ fills in the other defaults."""
    required = 0
    for i, p in enumerate(fn.params):
        if p.default is None and not p.default_opaque:
            required = i + 1
    return list(range(required, len(fn.params) + 1))


def text_factory(cls: Class, *languages: str) -> Function | None:
    """The ``from_string`` that makes an object of ``cls`` from text, if there is one.

    The method must be public and static, take the text and nothing else that C++ does not
    default, and return the class itself, by value or as a shared pointer. Every language then
    builds the object from the text: ``DayCountFraction("ACT/360")`` in Python, a constructor in
    Java and C#, ``.NEW`` in Excel when the class has no public constructor there, and the text
    of a cell wherever Excel expects an object of the class.
    """
    for m in cls.methods:
        t = m.returns
        makes = (
            t.category == "shared_ptr"
            and not t.ref
            and t.args[0].name == cls.qualname
            or t.category == "record"
            and not t.ref
            and t.name == cls.qualname
        )
        if (
            m.name == "from_string"
            and m.kind == "static"
            and m.access == "public"
            and not m.override_only
            and selected(m.only, *languages)
            and makes
            and m.params
            and m.params[0].type.category in ("string", "string_view")
            and arities(m)[0] == 1
        ):
            return m
    return None


def virtuals(cls: Class, index: TypeIndex) -> list[tuple[Function, str]]:
    """Virtual methods that a class derived from ``cls`` may or must override, each with the
    class it belongs to, most-derived first."""
    out: list[tuple[Function, str]] = []
    seen: set[tuple[str, tuple[str, ...], bool]] = set()
    for owner_name in [cls.qualname, *cls.ancestors]:
        owner = index.classes.get(owner_name)
        if owner is None:
            continue
        for m in owner.methods:
            if not m.virtual or m.kind == "static":
                continue
            key = signature(m)
            if key in seen:
                continue
            seen.add(key)
            if m.final:
                continue
            if m.access == "private" and not m.pure:
                continue
            out.append((m, owner_name))
    return out


def signature(fn: Function) -> tuple[str, tuple[str, ...], bool]:
    """What tells two members with the same name apart."""
    return fn.name, tuple(p.type.cpp for p in fn.params), fn.const


def virtual_problem(m: Function, index: TypeIndex, language: str) -> str:
    """Why a script cannot implement a virtual method; "" when it can."""
    for p in m.params:
        why = (
            unknown_type(p.type, index)
            or crossing_problem(p.type, False, index, language)
            or (
                ""
                if language == "python"
                else crossing_problem(p.type, True, index, language)
            )
        )
        if why:
            return f"parameter {p.name} ({p.type.cpp}): {why}"
    t = m.returns
    why = unknown_type(t, index)
    if not why and (t.category in ("string_view", "span") or t.cpp == "const char*"):
        why = "the text or array that a script returns is gone when C++ reads it"
    if not why and t.ref in ("lvalue", "rvalue") and language != "python":
        why = "a reference would have to outlive the call that produced it"
    if not why and t.category != "void" and language != "python":
        why = crossing_problem(t, True, index, language)
    return f"result ({t.cpp}): {why}" if why else ""


def forwarded(
    cls: Class, index: TypeIndex, language: str
) -> list[tuple[Function, str]]:
    """The virtual methods that scripts can override. A method whose types cannot cross is
    left to its C++ implementation; validation reports the ones that have none."""
    return [
        (m, owner)
        for m, owner in virtuals(cls, index)
        if not virtual_problem(m, index, language)
    ]


def implementation_scope(cls: Class, m: Function, owner: str) -> str:
    """Class that names the C++ implementation of a virtual method inside a class derived from
    ``cls``: ``cls`` itself, unless a method of the same name there hides it."""
    if (
        not m.introduced
        and (m.inherited_from or owner != cls.qualname)
        and any(x.name == m.name and x is not m for x in cls.methods)
    ):
        return m.inherited_from or owner
    return cls.qualname


def ordered_classes(module: Module, *languages: str) -> list[Class]:
    local = {
        c.qualname: c
        for c in module.classes
        if c.kind == "handle" and selected(c.only, *languages)
    }
    done: list[str] = []

    def visit(name: str, stack: tuple[str, ...]) -> None:
        if name in done or name not in local or name in stack:
            return
        cls = local[name]
        parent = name.rsplit("::", 1)[0] if "::" in name else ""
        for dep in [*cls.effective_bases, parent]:
            visit(dep, (*stack, name))
        done.append(name)

    for name in sorted(local):
        visit(name, ())
    return [local[n] for n in done]


def unknown_type(t: TypeRef, index: TypeIndex) -> str:
    """Why the bindings cannot represent a ``t`` at all; "" when they can."""
    for x in t.walk():
        if x.category == "unsupported":
            return x.reason
        if (
            x.category in ("record", "enum")
            and x.name not in index.classes
            and x.name not in index.enums
        ):
            return f"{x.name} is not exposed"
    return ""


def _seen_as(t: TypeRef, index: TypeIndex) -> str:
    """What a script sees of a type: by this it chooses an alternative of a variant."""
    if t.category in ("shared_ptr", "optional"):
        return _seen_as(t.args[0], index)
    if t.category == "builtin" and t.base_cpp != "bool":
        return "double" if t.base_cpp in FLOATING else "int"
    if t.category == "string_view":
        return "string"
    cls = index.classes.get(t.name) if t.category == "record" else None
    if cls is not None and cls.kind == "value":
        kind = plugins.value_kinds().get(cls.value_kind or "")
        return kind.wire if kind else t.name
    return t.name or (t.base_cpp if t.category == "builtin" else t.category)


def _alike(t: TypeRef, index: TypeIndex) -> str:
    """Two alternatives of a variant that a script cannot tell apart; "" when there are none."""
    seen: dict[str, TypeRef] = {}
    for a in t.args:
        other = seen.setdefault(_seen_as(a, index), a)
        if other is not a:
            return f"{other.cpp} and {a.cpp}"
    return ""


def crossing_problem(t: TypeRef, result: bool, index: TypeIndex, language: str) -> str:
    """Why a caller outside C++ cannot pass (or get) a ``t``; "" when it can."""
    python = language == "python"
    cls = index.classes.get(t.name) if t.category == "record" else None
    is_object = cls is not None and cls.kind == "handle"
    if cls is not None and cls.kind == "exception":
        return "an exception class can only be thrown"
    if t.ref == "pointer" and not is_object and t.category != "string":
        return "pointers are only supported to exposed classes"
    if not result and not is_object and t.ref == "lvalue" and not t.const:
        return "the caller would not see changes made through a non-const reference"
    if not result and t.category == "span" and not t.args[0].const:
        return (
            "the caller would not see changes made through a span of non-const elements"
        )
    if not result and is_object and t.ref == "rvalue":
        return "an object shared with the caller cannot be moved from"
    if not result and is_object and not t.ref and cls is not None and not cls.copyable:
        return f"{t.name} cannot be copied; pass it by reference or std::shared_ptr"
    if result and t.category == "function" and not python:
        return "returning a function is not supported"
    if t.category == "span" and t.args[0].base_cpp == "bool":
        return "std::span<bool> is not supported"
    for x in t.walk() if not result else []:
        if x.category == "variant" and (alike := _alike(x, index)):
            return f"a script cannot tell the alternatives {alike} apart"
    for x in t.walk()[1:]:
        if x.category == "span" or (
            not python
            and t.category != "function"
            and x.category in ("function", "string_view")
        ):
            return f"{x.category} inside {t.category} is not supported"
        if x.category == "shared_ptr" and x.args[0].category != "record":
            return "std::shared_ptr is only supported to exposed classes"
        if (
            x.ref == "pointer"
            and x.category == "record"
            and not python
            and t.category != "function"
        ):
            return f"a raw pointer inside {t.category} is not supported; use std::shared_ptr"
        inner = index.classes.get(x.name) if x.category == "record" else None
        if inner is not None and inner.kind == "exception":
            return "an exception class can only be thrown"
    if t.category != "function":
        held = _held_by_value(t)
        for x in held if t.category != "record" else []:
            inner = index.classes.get(x.name)
            if inner is not None and inner.kind == "handle" and not inner.copyable:
                return f"{x.name} cannot be copied; hold it in a std::shared_ptr"
    if t.category == "shared_ptr" and t.args[0].category != "record":
        return "std::shared_ptr is only supported to exposed classes"
    return ""


def assigned_type(f: Field) -> TypeRef:
    """Type of the value that a data member is assigned: not a reference."""
    return replace(f.type, cpp=f.type.base_cpp, ref="", const=False)


def field_problem(f: Field, index: TypeIndex, language: str) -> str:
    """Why a data member cannot be read (or written, when it is not read-only)."""
    return crossing_problem(f.type, True, index, language) or (
        "" if f.readonly else crossing_problem(assigned_type(f), False, index, language)
    )


def _held_by_value(t: TypeRef) -> list[TypeRef]:
    """Classes that a ``t`` contains, not counting the ones it points to."""
    if t.category == "shared_ptr" or t.ref == "pointer":
        return []
    if t.category == "record":
        return [t]
    return [x for a in t.args for x in _held_by_value(a)]


def fixed_field(t: TypeRef, index: TypeIndex) -> bool:
    """Whether a data member of type ``t`` can only be read: it cannot be assigned, or it would
    refer to something of the script's that nothing keeps alive."""
    if (
        t.category in ("string_view", "span")
        or t.cpp == "const char*"
        or t.ref == "pointer"
    ):
        return True
    return any(
        x.name in index.classes and not index.classes[x.name].assignable
        for x in _held_by_value(t)
    )
