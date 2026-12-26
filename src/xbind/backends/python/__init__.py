# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""pybind11 3.x backend (plan section 5.2, phase 5).

Output layout (relative to the output directory)::

    cpp/xbind_runtime.h     fixed support code (``runtime/``), the same for every library
    cpp/xbind_casters.h     VALUE-type converters, included by every source
    cpp/<header id>.cpp           one per public header, so they compile in parallel
                                  (a comment only, if it has nothing to register)
    cpp/module.cpp                PYBIND11_MODULE; registers everything in dependency order
    python/<package>/__init__.py  re-exports the extension, registry clean-up, extensions

Registration runs in phases so cross-header references always resolve: top-level
enums, then every class object (bases before derived, nested enums with their class),
then every class's members, then free functions. Default arguments are therefore only
evaluated once every type they mention is registered.
"""

from __future__ import annotations

import json
import keyword
import warnings
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

import jinja2

from xbind import __version__, plugins
from xbind.backends import GeneratedFile, GenerateOptions, OutputSpec, abi
from xbind.diagnostics import BindError, Diagnostic, Severity
from xbind.model import naming
from xbind.model.api import (
    Class,
    Enum,
    Field,
    Function,
    Module,
    Param,
    TypeIndex,
    TypeRef,
)
from xbind.model.docs import docstring
from xbind.model.lowering import (
    arities,
    exception_mapping,
    forwarded,
    implementation_scope,
    ordered_classes,
    selected,
)
from xbind.model.registry import registrations
from xbind.reference import Reference
from xbind.model.value_kinds import (
    accepts_date_serial,
    accepts_date_text,
    has_invalid,
)

TEMPLATES = Path(__file__).parent / "templates"
RUNTIME = Path(__file__).parent / "runtime" / "xbind_runtime.h"

_BINARY = {
    "==": "__eq__",
    "!=": "__ne__",
    "<": "__lt__",
    "<=": "__le__",
    ">": "__gt__",
    ">=": "__ge__",
    "+": "__add__",
    "-": "__sub__",
    "*": "__mul__",
    "/": "__truediv__",
    "%": "__mod__",
    "+=": "__iadd__",
    "-=": "__isub__",
    "*=": "__imul__",
    "/=": "__itruediv__",
    "[]": "__getitem__",
}
_UNARY = {"-": "__neg__", "+": "__pos__", "~": "__invert__"}


def extension_name(module: Module | str) -> str:
    name = module if isinstance(module, str) else module.name
    return "_" + naming.identifier(name).lower()


def package_name(module: Module) -> str:
    return module.package or module.name.lower()


def _for_python(only: list[str]) -> bool:
    return selected(only, "python")


def _applied_by_cpp(p: Param) -> bool:
    """The default cannot be written in generated code, or has to be evaluated for each call."""
    return p.default_opaque or p.default_call


def _has_opaque(fn: Function) -> bool:
    return any(_applied_by_cpp(p) for p in fn.params)


def _is_getter(m: Function) -> bool:
    return m.property and m.kind == "method" and not m.params


def _guard(m: Function) -> str:
    return ", py::call_guard<py::gil_scoped_release>()" if m.threadsafe else ""


def _cstr(text: str) -> str:
    """C++ raw string literal (docstrings may contain quotes and backslashes)."""
    if not text:
        return '""'
    return f'R"xsbdoc({text})xsbdoc"'


def _pyarg(name: str) -> str:
    return name + "_" if keyword.iskeyword(name) else name


@dataclass(frozen=True)
class _Caster:
    """pybind11 conversion of one wire type (``model.value_kinds.WIRES``)."""

    #: Type shown in signatures.
    type_hint: str
    #: Body of ``bool load(handle src, bool convert)``; sets ``v``, then uses ``{value}``.
    load: str
    #: Body of ``static handle cast(const T& src, ...)``; ``{wire}`` is the wire value.
    cast: str
    includes: tuple[str, ...] = ()
    #: Type shown for arguments, when more is accepted than is returned.
    argument_hint: str = ""


# Fallback for date classes that expose only civil fields.
_EXCEL_DAY = (
    "    if (!(x >= 1 && x < 2958466) || x == 60 || x != std::floor(x))\n"
    "    {\n"
    "        throw value_error(str(src).cast<std::string>() +\n"
    '            " is not an Excel date: expected a whole number from 1 (1900-01-01) to "\n'
    '            "2958465 (9999-12-31), except 60");\n'
    "    }\n"
    "    const std::chrono::year_month_day d{\n"
    "        std::chrono::sys_days{std::chrono::year{1899} / 12 / 31} +\n"
    "        std::chrono::days{static_cast<int>(x) - (x > 60 ? 1 : 0)}};\n"
    "    const int v = static_cast<int>(d.year()) * 10000 +\n"
    "                  static_cast<int>(static_cast<unsigned>(d.month())) * 100 +\n"
    "                  static_cast<int>(static_cast<unsigned>(d.day()));\n"
    "    value = {value};\n"
)

_CASTERS = {
    "date": _Caster(
        type_hint="datetime.date",
        argument_hint="datetime.date | float",
        includes=("<datetime.h>", "<chrono>", "<cmath>", "<cstdlib>"),
        load=(
            "if (!PyDateTimeAPI) { PyDateTime_IMPORT; }\n"
            "// A number is an Excel date, with the rules of the Excel backend: 1 is 1900-01-01,\n"
            "// and 60 (1900-02-29) never existed. Numeric overloads are tried first.\n"
            "if (!PyBool_Check(src.ptr()) && (PyFloat_Check(src.ptr()) || PyIndex_Check(src.ptr())))\n"
            "{\n"
            "    if (!convert) { return false; }\n"
            "    const double x = PyFloat_AsDouble(src.ptr());\n"
            "    if (x == -1.0 && PyErr_Occurred()) { throw error_already_set(); }\n"
            "{serial_load}"
            "    return true;\n"
            "}\n"
            "if (!PyDateTimeAPI || !PyDate_Check(src.ptr())) { PyErr_Clear(); return false; }\n"
            "// datetime.datetime is a datetime.date: refuse it, its time would be lost.\n"
            "if (PyDateTime_Check(src.ptr())) { return false; }\n"
            "const int v = PyDateTime_GET_YEAR(src.ptr()) * 10000 +\n"
            "              PyDateTime_GET_MONTH(src.ptr()) * 100 + PyDateTime_GET_DAY(src.ptr());\n"
            "value = {value};\n"
            "return true;"
        ),
        cast=(
            "if (!PyDateTimeAPI) { PyDateTime_IMPORT; }\n"
            "if (!PyDateTimeAPI) { return handle(); }\n"
            "const int v = {wire};\n"
            "// datetime.date holds years 1 to 9999; say so, rather than let Python's\n"
            "// own error become a TypeError about the return type.\n"
            "if (v < 10000 || v >= 100000000)\n"
            "{\n"
            '    PyErr_Format(PyExc_OverflowError, "%d-%02d-%02d is outside the range of "\n'
            '        "datetime.date (years 1 to 9999)", v / 10000, std::abs(v / 100 % 100),\n'
            "        std::abs(v % 100));\n"
            "    throw error_already_set();\n"
            "}\n"
            "return PyDate_FromDate(v / 10000, v / 100 % 100, v % 100);"
        ),
    ),
    "string": _Caster(
        type_hint="str",
        load=(
            "if (!isinstance<str>(src)) { return false; }\n"
            "const std::string v = src.cast<std::string>();\n"
            "value = {value};\n"
            "return true;"
        ),
        cast="return str({wire}).release();",
    ),
    "double": _Caster(
        type_hint="float",
        load=(
            "if (!PyFloat_Check(src.ptr()) && !(convert && PyLong_Check(src.ptr()))) { return false; }\n"
            "const double v = PyFloat_AsDouble(src.ptr());\n"
            "if (v == -1.0 && PyErr_Occurred()) { PyErr_Clear(); return false; }\n"
            "value = {value};\n"
            "return true;"
        ),
        cast="return PyFloat_FromDouble({wire});",
    ),
}


# ---------------------------------------------------------------------- view model
@dataclass
class _ClassView:
    cls: Class
    py_name: str
    id: str
    scope: str
    holder_args: str
    trampoline: str = ""
    trampoline_code: str = ""
    nested_enums: list[str] = field(default_factory=list)
    members: list[str] = field(default_factory=list)
    extension_hook: str = ""
    doc: str = '""'


@dataclass
class _HeaderView:
    header: str
    id: str
    #: Headers declaring every type the bindings mention (a header may only
    #: forward-declare them, and pybind11 needs complete types).
    includes: list[str] = field(default_factory=list)
    #: Converters of the types the bindings mention (``pybind11::detail::type_caster``).
    converters: list[tuple[str, str]] = field(default_factory=list)
    enums: list[tuple[str, str]] = field(default_factory=list)  # (function name, body)
    classes: list[_ClassView] = field(default_factory=list)
    functions: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        """Nothing to register: the source is a stub (it must exist, see ``outputs``)."""
        return not (self.enums or self.classes or self.functions)


class _Generator:
    def __init__(
        self, module: Module, index: TypeIndex, options: GenerateOptions
    ) -> None:
        self.module = module
        self.index = index
        self.options = options
        self.diags: list[Diagnostic] = []
        self.py_names: dict[str, str] = {}
        self.scopes: dict[str, str] = {}
        for mod in [*index.imported, module]:
            for c in mod.classes:
                self.py_names[c.qualname] = naming.pascal(c.exposed_name)
            for e in mod.enums:
                self.py_names[e.qualname] = naming.pascal(e.exposed_name)

    # ------------------------------------------------------------- helpers
    def handle_class(self, t: TypeRef) -> Class | None:
        if t.category != "record":
            return None
        cls = self.index.classes.get(t.name)
        return cls if cls is not None and cls.kind == "handle" else None

    def scope_of(self, qualname: str) -> str:
        """C++ expression for the Python scope (module or enclosing class) of a type."""
        if qualname in self.scopes:
            return self.scopes[qualname]
        parent = qualname.rsplit("::", 1)[0] if "::" in qualname else ""
        if parent in self.index.classes and self.index.is_local(parent):
            expr = f'{self.scope_of(parent)}.attr("{self.py_names[parent]}")'
        else:
            expr = "m"
        self.scopes[qualname] = expr
        return expr

    def arg_list(self, fn: Function, count: int | None = None) -> list[str]:
        """``py::arg`` for the first ``count`` parameters, or for all. Defaults are only given
        where none of these parameters has a default that C++ must apply."""
        out = []
        params = fn.params if count is None else fn.params[:count]
        defaults = not any(_applied_by_cpp(p) for p in params)
        for p in params:
            text = f'py::arg("{_pyarg(p.name)}")'
            if p.type.category == "shared_ptr" and not p.nullable:
                text += ".none(false)"
            if defaults and p.default is not None:
                text += f" = {p.default}"
            out.append(text)
        return out

    def counts(self, fn: Function) -> list[int]:
        """Numbers of parameters to bind, one overload each. Defaults before the first one
        that C++ must apply are given to pybind11."""
        if not _has_opaque(fn):
            return [len(fn.params)]
        first = next(i for i, p in enumerate(fn.params) if _applied_by_cpp(p))
        return [n for n in arities(fn) if n >= first]

    def policy(self, fn: Function, member: bool) -> str:
        t = fn.returns
        if t.ref in ("lvalue", "pointer") and self.handle_class(t) is not None:
            return (
                "py::return_value_policy::reference_internal"
                if member
                else "py::return_value_policy::reference"
            )
        return ""

    def checks(
        self, fn: Function, count: int | None = None, overloaded: bool = False
    ) -> list[str]:
        """Attributes that run before and after a call (see ``xbind_runtime.h``)."""
        first = 0 if fn.kind in ("static", "function") else 1
        changed = [0] if fn.kind in ("method", "operator") and not fn.const else []
        params = fn.params if count is None else fn.params[:count]
        for i, p in enumerate(params, first):
            t = p.type
            if t.ref in ("lvalue", "pointer") and not t.const and self.handle_class(t):
                changed.append(i)
        out = []
        if changed:
            out.append(
                f"xsb::mutates<{str(overloaded).lower()}, "
                f"{', '.join(map(str, changed))}>()"
            )
        t = fn.returns
        if (t.ref in ("lvalue", "pointer") and self.handle_class(t)) or any(
            x.ref == "pointer" and self.handle_class(x) for x in t.walk()[1:]
        ):
            out.append(f"xsb::returns<{t.cpp}>()")
        # py::keep_alive counts from 1, and 0 is the result.
        owner = 0 if fn.kind in ("static", "function") else 1
        out += [
            f"py::keep_alive<{owner}, {i + 1}>()"
            for i, p in enumerate(params, first)
            if p.kept
        ]
        if fn.threadsafe:
            # THREADSAFE members run without the GIL, so C++ worker threads they start
            # can call script overrides (which take the GIL) without deadlocking.
            out.append("py::call_guard<py::gil_scoped_release>()")
        return out

    def fnptr(self, owner: str, fn: Function, free: bool = False) -> str:
        args = ", ".join(p.type.cpp for p in fn.params)
        target = fn.qualname if free else f"{fn.inherited_from or owner}::{fn.name}"
        if free or fn.kind == "static":
            return f"static_cast<{fn.returns.cpp} (*)({args})>(&{target})"
        cls_name = fn.inherited_from or owner
        const = " const" if fn.const else ""
        return (
            f"static_cast<{fn.returns.cpp} ({cls_name}::*)({args}){const}>(&{target})"
        )

    def function(self, owner: str, fn: Function, free: bool = False) -> str:
        """The C++ callable to bind."""
        prop = self.property_of(fn, owner) if fn.virtual else ""
        if prop:
            call = self.lambda_call(owner, fn, len(fn.params))
            write = ", true" if fn.params else ""
            return call.replace(
                "{ ",
                f'{{ const xsb::native_property xsb_call(xsb_self, "{prop}"{write}); ',
                1,
            )
        if fn.introduced or fn.ref_qualifier:
            return self.lambda_call(owner, fn, len(fn.params))
        return self.fnptr(owner, fn, free)

    def lambda_call(self, owner: str, fn: Function, count: int) -> str:
        """A lambda taking the first ``count`` parameters, so C++ applies the rest of
        the defaults (used when a default cannot be written in generated code)."""
        params = fn.params[:count]
        decl = ", ".join(f"{p.type.cpp} xsb_a{i}" for i, p in enumerate(params))
        fwd = ", ".join(
            f"std::forward<{p.type.cpp}>(xsb_a{i})" for i, p in enumerate(params)
        )
        if fn.kind == "function":
            return f"[]({decl}) -> decltype(auto) {{ return {fn.qualname}({fwd}); }}"
        if fn.kind == "static":
            return (
                f"[]({decl}) -> decltype(auto) {{ return {owner}::{fn.name}({fwd}); }}"
            )
        self_t = f"const {owner}&" if fn.const else f"{owner}&"
        sep = ", " if decl else ""
        return (
            f"[]({self_t} xsb_self{sep}{decl}) -> decltype(auto) "
            f"{{ return xsb_self.{fn.name}({fwd}); }}"
        )

    def def_lines(
        self,
        method: str,
        name: str,
        owner: str,
        fn: Function,
        extra: tuple[str, ...] = (),
        free: bool = False,
        overloaded: bool = False,
    ) -> list[str]:
        doc = _cstr(docstring(fn.doc))
        policy = self.policy(fn, member=not free and fn.kind != "static")
        counts = self.counts(fn)
        lines = []
        for n in counts:
            call = (
                self.lambda_call(owner, fn, n)
                if _has_opaque(fn)
                else self.function(owner, fn, free)
            )
            parts = [
                f'"{name}"',
                call,
                *self.arg_list(fn, n),
                *extra,
                *([policy] if policy else []),
                *self.checks(fn, n, overloaded or len(counts) > 1),
                doc,
            ]
            lines.append(f"{method}({', '.join(parts)});")
        return lines

    # ------------------------------------------------------------- enums
    def enum_code(self, enum: Enum, scope: str) -> str:
        py = naming.pascal(enum.exposed_name)
        lines = [
            (
                f'py::native_enum<{enum.qualname}>({scope}, "{py}", "enum.Enum", '
                f"{_cstr(docstring(enum.doc))})"
            )
        ]
        for v in enum.values:
            doc = f", {_cstr(v.doc)}" if v.doc else ""
            lines.append(f'    .value("{v.name}", {enum.qualname}::{v.name}{doc})')
        lines.append("    .finalize();")
        return "\n".join(lines)

    # ------------------------------------------------------------- classes
    def trampoline(self, cls: Class, tname: str) -> str:
        lines = [
            f"class {tname} : public {cls.qualname}, public py::trampoline_self_life_support",
            "{",
            "public:",
            f"    using xsb_base = {cls.qualname};",
        ]
        declared = False
        for ctor in cls.constructors:
            counts = arities(ctor) if _has_opaque(ctor) else [len(ctor.params)]
            for n in counts:
                params = ctor.params[:n]
                decl = ", ".join(f"{p.type.cpp} xsb_a{i}" for i, p in enumerate(params))
                fwd = ", ".join(
                    f"std::forward<{p.type.cpp}>(xsb_a{i})"
                    for i, p in enumerate(params)
                )
                explicit = "explicit " if n == 1 else ""
                lines.append(f"    {explicit}{tname}({decl}) : xsb_base({fwd}) {{}}")
                declared = True
        if not declared:
            lines.append(f"    {tname}() = default;")
        for i, (m, owner) in enumerate(forwarded(cls, self.index, "python")):
            lines += self.override(cls, i, m, owner)
        lines.append("};")
        return "\n".join(lines)

    def lent(self, p: Param) -> bool:
        """C++ passes this argument by reference, and a copy would not do: it would lose the
        derived class, or the changes that the script makes."""
        t = p.type
        cls = self.handle_class(t)
        return cls is not None and (
            t.ref == "pointer"
            or (
                t.ref == "lvalue"
                and (not t.const or cls.polymorphic or not cls.copyable)
            )
        )

    def override(self, cls: Class, i: int, m: Function, owner: str) -> list[str]:
        """The definition of one virtual method in a forwarding class."""
        decl = ", ".join(f"{p.type.cpp} xsb_a{j}" for j, p in enumerate(m.params))
        plain = [f"xsb_a{j}" for j in range(len(m.params))]
        args = ", ".join(plain)
        const = " const" if m.const else ""
        ref = f" {m.ref_qualifier}" if m.ref_qualifier else ""
        noexcept = " noexcept" if m.noexcept else ""
        base = implementation_scope(cls, m, owner)
        if base == cls.qualname:
            base = "xsb_base"
        passed = [
            f"xsb_lease.pass<{p.type.cpp}>({a})"
            if self.lent(p)
            else f"std::move({a})"
            if self.handle_class(p.type) and not p.type.ref
            else a
            for p, a in zip(m.params, plain)
        ]
        fallback = (
            [
                (
                    f'pybind11::pybind11_fail("Tried to call pure virtual function '
                    f'\\"{cls.qualname}::{m.exposed_name}\\"");'
                )
            ]
            if m.pure
            else [f"return {base}::{m.name}({args});"]
        )
        prop = self.property_of(m, owner)
        if prop:
            write = ", true" if m.params else ""
            call = (
                "xsb_override.set(xsb_a0); return;"
                if m.params
                else f"return xsb_override.get<xsb_ret_{i}>();"
            )
            body = [
                "{",
                (
                    f"    const xsb::property_override xsb_override("
                    f'static_cast<const xsb_base*>(this), "{prop}"{write});'
                ),
                f"    if (xsb_override) {{ {call} }}",
                "}",
                *fallback,
            ]
        elif passed != plain or base != "xsb_base":
            body = [
                *(["xsb::lease xsb_lease;"] if any(map(self.lent, m.params)) else []),
                (
                    f"PYBIND11_OVERRIDE_IMPL(xsb_ret_{i}, xsb_base, "
                    f'"{m.exposed_name}", {", ".join(passed)});'
                ),
                *fallback,
            ]
        else:
            macro = (
                "PYBIND11_OVERRIDE_PURE_NAME" if m.pure else "PYBIND11_OVERRIDE_NAME"
            )
            body = [
                f'{macro}(xsb_ret_{i}, xsb_base, "{m.exposed_name}", {m.name}, {args});'
            ]
        if m.noexcept:
            # An exception cannot leave a noexcept method: report it, then terminate
            # exactly as C++ would, instead of returning a made-up value.
            body = [
                "try",
                "{",
                *(f"    {line}" for line in body),
                "}",
                "catch (py::error_already_set& e)",
                "{",
                "    py::gil_scoped_acquire xsb_gil;",
                f'    e.discard_as_unraisable("{cls.qualname}::{m.name}");',
                "}",
                "std::terminate();",
            ]
        return [
            f"    using xsb_ret_{i} = {m.returns.cpp};",
            f"    {m.returns.cpp} {m.name}({decl}){const}{ref}{noexcept} override",
            "    {",
            *(f"        {line}" for line in body),
            "    }",
        ]

    def property_of(self, m: Function, owner: str) -> str:
        """Name of the Python property that reads or writes through this virtual method."""
        if _is_getter(m):
            return m.exposed_name
        if (
            m.name.startswith("set_")
            and len(m.params) == 1
            and m.returns.category == "void"
        ):
            cls = self.index.classes.get(owner)
            for g in cls.methods if cls else ():
                if _is_getter(g) and "set_" + g.name == m.name:
                    return g.exposed_name
        return ""

    def class_view(self, cls: Class) -> _ClassView:
        cid = naming.identifier(cls.qualname)
        py = self.py_names[cls.qualname]
        tname = f"xsb_trampoline_{cid}" if cls.extensible else ""
        bases = [b for b in cls.effective_bases if b in self.index.classes]
        holder = ", ".join(
            [cls.qualname, *([tname] if tname else []), *bases, "py::smart_holder"]
        )
        view = _ClassView(
            cls=cls,
            py_name=py,
            id=cid,
            scope=self.scope_of(cls.qualname),
            holder_args=holder,
            trampoline=tname,
            doc=_cstr(docstring(cls.doc)),
        )
        if tname:
            view.trampoline_code = self.trampoline(cls, tname)
        for eq in cls.enums:
            enum = self.index.enums[eq]
            if _for_python(enum.only):
                view.nested_enums.append(self.enum_code(enum, "cls"))
        view.members = self.members(cls, view)
        return view

    @staticmethod
    def text_factories(owner: Class) -> list[Function]:
        """The static ``from_string(text, ...)`` methods that make an object of ``owner``
        and so also construct it: ``DayCountFraction("ACT/360")``."""
        q = owner.qualname
        out = []
        for m in owner.methods:
            t = m.returns
            shared = t.category == "shared_ptr" and not t.ref and t.args[0].name == q
            if (
                m.name == "from_string"
                and m.kind == "static"
                and _for_python(m.only)
                and not _has_opaque(m)
                and (shared or (t.category == "record" and t.name == q))
                and m.params
                and m.params[0].type.category in ("string", "string_view")
                and all(p.default is not None for p in m.params[1:])
            ):
                out.append(m)
        return out

    def from_string_constructor(self, cls: Class) -> list[str]:
        """A class whose ``from_string`` makes an object of that class is also constructed
        from the text: ``DayCountFraction("ACT/360")``."""
        q = cls.qualname
        out = []
        factories = self.text_factories(cls)
        # Renamed overloads can have different public names. Keep them together for
        # construction and unpickling so pybind11 still resolves their arguments.
        renamed = any(m.exposed_name != "from_string" for m in factories)
        for m in factories:
            if renamed:
                out += self.def_lines(
                    "cls.def_static",
                    "_xsb_from_text",
                    q,
                    m,
                    overloaded=len(factories) > 1,
                )
            readonly = m.returns.category == "shared_ptr" and m.returns.args[0].const
            # Use the exact function pointer. Calling from_string(x) directly is
            # ambiguous if another overload has the same first type and a default.
            factory = self.function(q, m)
            if m.threadsafe:
                decl = ", ".join(
                    f"{p.type.cpp} xsb_a{i}" for i, p in enumerate(m.params)
                )
                fwd = ", ".join(
                    f"std::forward<{p.type.cpp}>(xsb_a{i})"
                    for i, p in enumerate(m.params)
                )
                factory = (
                    f"[]({decl}) {{ py::gil_scoped_release xsb_release; "
                    f"return ({factory})({fwd}); }}"
                )
            parts = [
                f"py::init({factory})",
                *self.arg_list(m),
                *(["xsb::const_factory{}"] if readonly else []),
                _cstr(docstring(m.doc)),
            ]
            out.append(f"cls.def({', '.join(parts)});")
        return out

    def members(self, cls: Class, view: _ClassView) -> list[str]:
        q = cls.qualname
        out: list[str] = []
        if not cls.abstract or cls.extensible:
            for ctor in cls.constructors:
                if not _for_python(ctor.only):
                    continue
                alias = view.trampoline and (cls.abstract or ctor.access == "protected")
                init = "py::init_alias" if alias else "py::init"
                for n in self.counts(ctor):
                    types = ", ".join(p.type.cpp for p in ctor.params[:n])
                    parts = [
                        f"{init}<{types}>()",
                        *self.arg_list(ctor, n),
                        *self.checks(ctor, n, overloaded=True),
                        _cstr(docstring(ctor.doc)),
                    ]
                    out.append(f"cls.def({', '.join(parts)});")
        if cls.abstract and cls.extensible and view.trampoline:
            # Lets the package tell a script's own subclass (or an object that a factory made)
            # from a direct instance of this abstract class.
            out.append(
                f'cls.def("_xsb_is_trampoline", [](const {q}& self) '
                f"{{ return dynamic_cast<const {view.trampoline}*>(&self) != nullptr; }});"
            )
        out += self.from_string_constructor(cls)
        methods = [
            m for m in cls.methods if not m.override_only and _for_python(m.only)
        ]
        names = {m.name for m in methods}
        setters = {
            m.name: m
            for m in methods
            if m.name.startswith("set_") and len(m.params) == 1
        }
        used_setters: set[str] = set()
        bound = Counter(m.exposed_name for m in methods)
        for m in methods:
            if m.kind == "operator":
                out += self.operator(cls, m, bound[m.exposed_name] > 1)
            elif _is_getter(m):
                setter = setters.get("set_" + m.name)
                if setter is not None:
                    used_setters.add(setter.name)
                out.append(self.property(q, m, setter))
        for m in methods:
            if m.kind == "operator" or _is_getter(m) or m.name in used_setters:
                continue
            method = "cls.def_static" if m.kind == "static" else "cls.def"
            out += self.def_lines(
                method, m.exposed_name, q, m, overloaded=bound[m.exposed_name] > 1
            )
        if "operator<=>" in names:
            for op, dunder in (
                ("<", "__lt__"),
                ("<=", "__le__"),
                (">", "__gt__"),
                (">=", "__ge__"),
            ):
                if f"operator{op}" not in names:
                    out.append(
                        f'cls.def("{dunder}", [](const {q}& a, const {q}& b) '
                        f"{{ return a {op} b; }}, py::is_operator());"
                    )
        for m in methods:
            if (
                m.name == "to_string"
                and m.kind == "method"
                and not m.params
                and m.returns.category in ("string", "string_view")
            ):
                out.append(
                    f'cls.def("__str__", [](const {q}& self) '
                    f"{{ return std::string(self.to_string()); }}{_guard(m)});"
                )
                out.append(
                    f'cls.def("__repr__", [](const {q}& self) '
                    f'{{ return "<{view.py_name} " + std::string(self.to_string()) + ">"; }}'
                    f"{_guard(m)});"
                )
            if m.name == "hash" and m.kind == "method" and not m.params:
                out.append(
                    f'cls.def("__hash__", [](const {q}& self) '
                    f"{{ return static_cast<py::ssize_t>(self.hash()); }}{_guard(m)});"
                )
        for f in cls.fields:
            if not _for_python(f.only):
                continue
            name = naming.strip_member_suffix(f.exposed_name)
            if f.no_pointer:
                out.append(self.accessors(q, f, name))
                continue
            part = (
                f.readonly
                and not f.type.const
                and self.handle_class(f.type) is not None
            )
            if not f.static and (part or not f.readonly):
                out.append(
                    f'xsb::{"def_part" if part else "def_field"}(cls, "{name}", &{q}::{f.name}, '
                    f"{_cstr(docstring(f.doc))});"
                )
                continue
            kind = ("def_readonly" if f.readonly else "def_readwrite") + (
                "_static" if f.static else ""
            )
            out.append(
                f'cls.{kind}("{name}", &{q}::{f.name}, {_cstr(docstring(f.doc))});'
            )
        for fn in self.module.functions:
            if fn.name.startswith("operator") and fn.params and _for_python(fn.only):
                owner = self.handle_class(fn.params[0].type)
                if owner is not None and owner.qualname == q:
                    out += self.free_operator(cls, fn)
        return out

    def property(self, q: str, get: Function, put: Function | None) -> str:
        doc = _cstr(docstring(get.doc))
        call = self.function(q, get)
        checks = self.checks(get)
        tail = [doc]
        if checks:
            call = f"xsb::getter<{q}>({', '.join([call, *checks])})"
            tail = ["py::return_value_policy::reference_internal", doc]
        if put is None:
            return (
                f'cls.def_property_readonly("{get.exposed_name}", '
                f"{', '.join([call, *tail])});"
            )
        none = (
            put.params[0].type.category == "shared_ptr" and not put.params[0].nullable
        )
        extra = ["py::is_method(cls)", 'py::arg("value").none(false)'] if none else []
        write = f"xsb::setter<{q}>({', '.join([self.function(q, put), *extra, *self.checks(put)])})"
        return (
            f'cls.def_property("{get.exposed_name}", '
            f"{', '.join([call, write, *tail])});"
        )

    def accessors(self, q: str, f: Field, name: str) -> str:
        """A data member that has no member pointer."""
        value = f.type.base_cpp
        by_ref = self.handle_class(f.type) is not None
        result = f"{'const ' if f.readonly else ''}{value}&" if by_ref else value
        self_t = f"const {q}&" if f.readonly or not by_ref else f"{q}&"
        part = ", xsb::part_of_self()" if by_ref else ""
        get = (
            f"py::cpp_function([]({self_t} xsb_self) -> {result} {{ return xsb_self.{f.name}; }}, "
            f"py::is_method(cls){part})"
        )
        put = (
            ""
            if f.readonly
            else (
                f"py::cpp_function([]({q}& xsb_self, const {value}& xsb_value) "
                f"{{ xsb_self.{f.name} = xsb_value; }}, py::is_method(cls), xsb::mutates<false, 0>()), "
            )
        )
        kind = "def_property_readonly" if f.readonly else "def_property"
        return (
            f'cls.{kind}("{name}", {get}, {put}'
            f"py::return_value_policy::reference_internal, {_cstr(docstring(f.doc))});"
        )

    def operator(self, cls: Class, m: Function, overloaded: bool) -> list[str]:
        sym = naming.operator_symbol(m.name) or ""
        if sym == "()":
            return self.def_lines(
                "cls.def", "__call__", cls.qualname, m, overloaded=overloaded
            )
        if sym == "<=>":
            return []
        dunder = _UNARY.get(sym) if not m.params else _BINARY.get(sym)
        if dunder is None:
            return []
        return self.def_lines(
            "cls.def",
            dunder,
            cls.qualname,
            m,
            ("py::is_operator()",),
            overloaded=overloaded,
        )

    def free_operator(self, cls: Class, fn: Function) -> list[str]:
        sym = naming.operator_symbol(fn.name) or ""
        dunder = _UNARY.get(sym) if len(fn.params) == 1 else _BINARY.get(sym)
        if dunder is None:
            return []
        policy = self.policy(fn, member=False)
        parts = [
            f'"{dunder}"',
            self.fnptr("", fn, free=True),
            "py::is_operator()",
            *([policy] if policy else []),
            *self.checks(fn, overloaded=True),
            _cstr(docstring(fn.doc)),
        ]
        return [f"cls.def({', '.join(parts)});"]

    # ------------------------------------------------------------- module
    def registries(self) -> list[dict[str, str]]:
        out = []
        for cls in self.module.classes:
            if cls.kind != "handle" or not _for_python(cls.only):
                continue
            for r in registrations(cls):
                if r.unregister is not None:
                    out.append(
                        {
                            "cls": self.py_names[cls.qualname],
                            "register": r.register.name,
                            "unregister": r.unregister.name,
                            "key": _pyarg(r.register.params[0].name),
                            "forget_key": _pyarg(r.unregister.params[0].name),
                        }
                    )
        return out

    def _abstract(self) -> list[Class]:
        return [
            c
            for c in self.module.classes
            if c.kind == "handle"
            and _for_python(c.only)
            and c.abstract
            and c.extensible
            and self.scope_of(c.qualname) == "m"
        ]

    def abstract_classes(self) -> list[str]:
        """Python names of classes that scripts may subclass but not instantiate directly:
        C++ would construct their pure virtual trampoline, and every call would fail much
        later. A factory (``from_string``) that returns a concrete object is still fine."""
        return [self.py_names[c.qualname] for c in self._abstract()]

    def text_keys(self, cls: Class) -> list[str]:
        return sorted({_pyarg(m.params[0].name) for m in self.text_factories(cls)})

    def text_made_classes(self) -> list[dict[str, str]]:
        """Abstract classes constructed from text (``Calendar("NAME")``), with the keyword
        names of that text. The call returns what ``from_string`` returns, so a registered
        object that a script wrote is that object itself, not a second Python object over
        the same C++ one."""
        out = []
        for c in self._abstract():
            keys = self.text_keys(c)
            if keys:
                out.append(
                    {"cls": self.py_names[c.qualname], "names": json.dumps(keys)}
                )
        return out

    def pickles(self) -> list[dict[str, Any]]:
        """How each class is pickled, so that objects can cross processes (multiprocessing,
        Dask, Spark) and be copied. The first rule that fits wins:

        * ``args``: a public constructor whose parameters are all readable under the same
          names (properties or fields). The object is rebuilt by calling it.
        * ``text``: ``to_string()`` and a static ``from_string(text)`` that makes the class.
        * ``fields``: a plain struct (default constructor only) with writable fields.
        * ``script``: an extensible class that has none of the above. Only a script's own
          subclass is pickled (its class called without arguments, then its attributes
          restored); an object C++ made raises ``pickle.PicklingError``.

        A ``text`` class falls back to the same subclass rule when an object has no text.
        Anything else stays unpicklable, with pickle's own error."""
        out = []
        for cls in self.module.classes:
            if (
                cls.kind != "handle"
                or not _for_python(cls.only)
                or self.scope_of(cls.qualname) != "m"
            ):
                continue
            q = cls.qualname
            methods = [
                m for m in cls.methods if not m.override_only and _for_python(m.only)
            ]
            fields = [f for f in cls.fields if _for_python(f.only) and not f.static]
            readable = {m.exposed_name for m in methods if _is_getter(m)} | {
                naming.strip_member_suffix(f.exposed_name) for f in fields
            }
            entry: dict[str, Any] | None = None
            best: list[str] = []
            if not cls.abstract:
                for ctor in cls.constructors:
                    names = [_pyarg(p.name) for p in ctor.params]
                    if (
                        _for_python(ctor.only)
                        and ctor.access == "public"
                        and names
                        and all(n and n in readable for n in names)
                        and len(names) > len(best)
                    ):
                        best = names
            if best:
                entry = {"kind": "args", "names": json.dumps(best)}
            elif any(
                m.name == "to_string"
                and m.kind == "method"
                and not m.params
                and m.returns.category in ("string", "string_view")
                for m in methods
            ) and any(
                m.name == "from_string"
                and m.kind == "static"
                and len(m.params) >= 1
                and m.params[0].type.category in ("string", "string_view")
                and (
                    (m.returns.category == "shared_ptr" and m.returns.args[0].name == q)
                    or (m.returns.category == "record" and m.returns.name == q)
                )
                for m in methods
            ):
                entry = {"kind": "text"}
            elif (
                not cls.abstract
                and fields
                and all(not f.readonly for f in fields)
                and not any(c.params for c in cls.constructors)
                and (cls.default_constructible or cls.constructors)
            ):
                entry = {
                    "kind": "fields",
                    "names": json.dumps(
                        [naming.strip_member_suffix(f.exposed_name) for f in fields]
                    ),
                }
            if entry is None and cls.extensible:
                entry = {"kind": "script"}
            if entry is not None:
                out.append({"cls": self.py_names[q], **entry})
        return out

    def keyword_classes(self) -> list[dict[str, Any]]:
        """Plain structs take their writable fields as keywords: ``Bag(items=[1], scale=2.0)``,
        as Excel's ``.MAKE`` takes them as pairs of a name and a value. A class qualifies when
        it can be made without arguments and has no constructor that takes any (such a
        constructor already names its parameters). Fields of exposed base classes count too."""
        out = []
        for cls in self.module.classes:
            if (
                cls.kind != "handle"
                or not _for_python(cls.only)
                or self.scope_of(cls.qualname) != "m"
                or cls.abstract
                or cls.extensible
                or not cls.default_constructible
                or any(c.params and _for_python(c.only) for c in cls.constructors)
            ):
                continue
            lineage = [
                self.index.classes[a]
                for a in reversed(cls.ancestors)
                if a in self.index.classes
            ]
            names = [
                naming.strip_member_suffix(f.exposed_name)
                for c in [*lineage, cls]
                for f in c.fields
                if _for_python(f.only) and not f.static and not f.readonly
            ]
            if names:
                out.append(
                    {
                        "cls": self.py_names[cls.qualname],
                        "names": json.dumps(names),
                        "text_keys": self.text_keys(cls),
                    }
                )
        return out

    def live_lists(self) -> list[dict[str, Any]]:
        """Writable properties that hold a ``std::vector``: Python gets a copy, so
        ``obj.items.append(x)`` would change nothing. The package returns a list that
        writes itself back instead."""
        return self.list_properties(writable=True)

    def frozen_lists(self) -> list[dict[str, Any]]:
        """Read-only properties that hold a ``std::vector``. There is nothing to write a
        change back to, so the package returns a list that refuses to change: a silent no-op
        (``obj.items.append(x)`` that keeps nothing) would hide the mistake."""
        return self.list_properties(writable=False)

    def list_properties(self, writable: bool) -> list[dict[str, Any]]:
        out = []
        for cls in self.module.classes:
            if (
                cls.kind != "handle"
                or not _for_python(cls.only)
                or self.scope_of(cls.qualname) != "m"
            ):
                continue
            names = {
                naming.strip_member_suffix(f.exposed_name)
                for f in cls.fields
                if _for_python(f.only)
                and not f.static
                and f.readonly != writable
                and f.type.category == "vector"
            }
            methods = [
                m for m in cls.methods if not m.override_only and _for_python(m.only)
            ]
            setters = {
                m.name
                for m in methods
                if m.name.startswith("set_") and len(m.params) == 1
            }
            names |= {
                m.exposed_name
                for m in methods
                if _is_getter(m)
                and ("set_" + m.name in setters) == writable
                and m.returns.category == "vector"
            }
            if names:
                out.append({"cls": self.py_names[cls.qualname], "names": sorted(names)})
        return out

    def casters(self) -> tuple[list[str], list[str]]:
        kinds = plugins.value_kinds()
        includes: list[str] = []
        blocks: list[str] = []
        for mod in [*self.index.imported, self.module]:
            for cls in sorted(mod.classes, key=lambda c: c.qualname):
                if cls.kind != "value":
                    continue
                kind = kinds.get(cls.value_kind or "")
                if kind is None:
                    continue
                caster = _CASTERS[kind.wire]
                for inc in caster.includes:
                    if f"#include {inc}" not in includes:
                        includes.append(f"#include {inc}")
                inc = f'#include "{cls.header}"'
                if inc not in includes:
                    includes.append(inc)
                nullable = has_invalid(cls)
                none_hint = " | None" if nullable else ""
                hint = f'const_name("{caster.type_hint}{none_hint}")'
                argument_hint = caster.argument_hint
                if accepts_date_text(cls):
                    argument_hint += " | str"
                if argument_hint:
                    hint = (
                        f'io_name("{argument_hint}{none_hint}", '
                        f'"{caster.type_hint}{none_hint}")'
                    )
                t = cls.qualname
                load = caster.load
                if kind.wire == "date":
                    serial_load = (
                        f"    value = {t}(x);\n"
                        if accepts_date_serial(cls)
                        else _EXCEL_DAY
                    )
                    load = load.replace("{serial_load}", serial_load)
                    if accepts_date_text(cls):
                        # Give exact string overloads priority in pybind11's first pass.
                        load = (
                            "if (convert && PyUnicode_Check(src.ptr()))\n"
                            "{\n"
                            f"    try {{ value = {t}::from_string(src.cast<std::string>()); }}\n"
                            "    catch (const std::runtime_error& e) { throw value_error(e.what()); }\n"
                            "    return true;\n"
                            "}\n"
                        ) + load
                load = load.replace("{value}", kind.unpack(t, "v"))
                cast = caster.cast.replace("{wire}", kind.pack("src"))
                none_load = (
                    f"if (src.is_none()) {{ value = {t}(); return true; }}\n"
                    if nullable
                    else ""
                )
                none_cast = (
                    "if (src.invalid()) { return none().release(); }\n"
                    if nullable
                    else ""
                )
                blocks.append(
                    _CASTER.format(
                        T=t,
                        hint=hint,
                        load=_indent(none_load + load, 8),
                        cast=_indent(none_cast + cast, 8),
                    )
                )
        return includes, blocks

    def run(self) -> list[GeneratedFile]:
        env = _environment(self.options.templates_dir)
        module = self.module
        ext = extension_name(module)
        headers = {h: _HeaderView(h, naming.header_id(h)) for h in module.headers}
        for enum in module.enums:
            if (
                enum.parent is None
                and _for_python(enum.only)
                and enum.header in headers
            ):
                hv = headers[enum.header]
                hv.enums.append(
                    (
                        f"xsb_enum_{naming.identifier(enum.qualname)}",
                        self.enum_code(enum, "m"),
                    )
                )
        ordered = ordered_classes(module, "python")
        views = {c.qualname: self.class_view(c) for c in ordered}
        ext_hooks = self.extension_hooks()
        for view in views.values():
            view.extension_hook = ext_hooks.get(view.cls.name, "")
            if view.cls.header in headers:
                headers[view.cls.header].classes.append(view)
        bound = Counter(f.exposed_name for f in module.functions if _for_python(f.only))
        for fn in module.functions:
            if not _for_python(fn.only) or fn.location.file not in headers:
                continue
            if fn.name.startswith("operator"):
                owner = self.handle_class(fn.params[0].type) if fn.params else None
                if owner is None or not self.index.is_local(owner.qualname):
                    self.diags.append(
                        Diagnostic(
                            Severity.WARNING,
                            f"{fn.qualname}: free operators are bound on the "
                            "class of their first parameter, which is not an exposed local class; "
                            "skipped for Python",
                            fn.location.file,
                            fn.location.line,
                        )
                    )
                continue
            headers[fn.location.file].functions += self.def_lines(
                "m.def",
                fn.exposed_name,
                "",
                fn,
                free=True,
                overloaded=bound[fn.exposed_name] > 1,
            )
        for hv in headers.values():
            self.add_types(hv)
        includes, casters = self.casters()
        ctx: dict[str, Any] = {"version": __version__, "module": module, "ext": ext}
        files = [
            GeneratedFile(
                "cpp/xbind_runtime.h", RUNTIME.read_text(encoding="utf-8")
            ),
            self.options.source(
                "cpp/xbind_casters.h",
                env.get_template("casters.h.j2").render(
                    ctx, includes=includes, casters=casters
                ),
            ),
        ]
        for hv in headers.values():
            files.append(
                self.options.source(
                    f"cpp/{hv.id}.cpp",
                    env.get_template("header.cpp.j2").render(ctx, h=hv),
                )
            )
        top_enums = [name for hv in headers.values() for name, _ in hv.enums]
        files.append(
            self.options.source(
                "cpp/module.cpp",
                env.get_template("module.cpp.j2").render(
                    ctx,
                    headers=[hv for hv in headers.values() if not hv.empty],
                    top_enums=top_enums,
                    classes=list(views.values()),
                    exceptions=self.exceptions(),
                    modules=[
                        self.build_view(m) for m in [*self.index.imported, module]
                    ],
                    doc=docstring(module_doc(module)),
                ),
            )
        )
        pkg_dir = "python/" + package_name(module).replace(".", "/")
        py_ext = self.python_extensions()
        public = sorted(
            {
                *(v.py_name for v in views.values() if v.scope == "m"),
                *(
                    self.py_names[c.qualname]
                    for c in module.classes
                    if c.kind == "exception" and _for_python(c.only)
                ),
                *(
                    naming.pascal(e.exposed_name)
                    for e in module.enums
                    if e.parent is None and _for_python(e.only)
                ),
                *(
                    f.exposed_name
                    for f in module.functions
                    if _for_python(f.only) and not f.name.startswith("operator")
                ),
            }
        )
        files.append(
            self.options.source(
                f"{pkg_dir}/__init__.py",
                env.get_template("__init__.py.j2").render(
                    ctx,
                    names=public,
                    registries=self.registries(),
                    abstract_classes=self.abstract_classes(),
                    text_made_classes=self.text_made_classes(),
                    live_lists=self.live_lists(),
                    frozen_lists=self.frozen_lists(),
                    keyword_classes=self.keyword_classes(),
                    pickles=self.pickles(),
                    dependencies=[package_name(m) for m in self.index.imported],
                    extensions=py_ext,
                    package=package_name(module),
                ),
            )
        )
        for item in py_ext:
            files.append(
                GeneratedFile(
                    f"{pkg_dir}/_extensions/{item['module']}.py",
                    Path(item["path"]).read_text(encoding="utf-8"),
                )
            )
        if py_ext:
            files.append(GeneratedFile(f"{pkg_dir}/_extensions/__init__.py", ""))
        from xbind.backends.python.stubs import stub

        files += [
            self.options.source(f"{pkg_dir}/__init__.pyi", stub(self, public)),
            # PEP 561: type checkers read the stubs of an installed package with this marker.
            GeneratedFile(f"{pkg_dir}/py.typed", ""),
        ]
        if any(d.severity is Severity.ERROR for d in self.diags):
            raise BindError(self.diags)
        return files

    def add_types(self, hv: _HeaderView) -> None:
        """The headers and the converters of every type the bindings of a header mention."""
        types: list[TypeRef] = []
        fns: list[Function] = []
        for view in hv.classes:
            fns += view.cls.all_functions()
            types += [f.type for f in view.cls.fields]
            for anc in view.cls.ancestors:
                base = self.index.classes.get(anc)
                if base is not None:
                    fns += base.methods  # trampolines override inherited virtuals
        fns += [f for f in self.module.functions if f.location.file == hv.header]
        for fn in fns:
            types += [fn.returns, *(p.type for p in fn.params)]
        found: set[str] = set()
        objects = {v.cls.qualname for v in hv.classes}
        nested: dict[str, TypeRef] = {}
        for t in types:
            for x in t.walk():
                decl = self.index.classes.get(x.name) or self.index.enums.get(x.name)
                if decl is not None and decl.header:
                    found.add(decl.header)
                if self.handle_class(x):
                    objects.add(x.name)
                if x.category in ("function", "variant") or (
                    x.category in ("vector", "map", "optional", "tuple")
                    and any(y.category == "shared_ptr" for y in x.walk())
                ):
                    nested[x.base_cpp] = x
        for view in hv.classes:
            for b in view.cls.effective_bases:
                base = self.index.classes.get(b)
                if base is not None:
                    found.add(base.header)
        found.discard(hv.header)
        hv.includes = sorted(found)
        if hv.empty:
            return
        for name in sorted(objects):
            for q in (name, f"const {name}"):
                hv.converters.append(
                    (f"std::shared_ptr<{q}>", f"xbind::shared_caster<{q}>")
                )
        # A type comes after the types inside it, whose converters it uses.
        for cpp, t in sorted(nested.items(), key=lambda kv: (len(kv[1].walk()), kv[0])):
            args = ", ".join(a.cpp for a in t.args)
            caster = {
                "function": f"function_caster<{args}>",
                "variant": f"variant_caster<{args}>",
                "vector": f"list_caster<{cpp}, {args}>",
                "optional": f"optional_caster<{cpp}>",
                "map": f"map_caster<{cpp}, {args}>",
                "tuple": f"tuple_caster<{cpp.partition('<')[0]}, {args}>",
            }[t.category]
            hv.converters.append(
                (
                    cpp,
                    f"xbind::{caster}"
                    if t.category in ("function", "variant")
                    else f"xbind::container_caster<{cpp}, {caster}>",
                )
            )

    def build_view(self, mod: Module) -> dict[str, Any]:
        """What a module checks when it imports another one."""
        classes = [c for c in mod.classes if c.kind != "exception"]
        return {
            "package": package_name(mod),
            "ext": extension_name(mod),
            "digest": mod.headers_digest,
            "abi": abi.expression(mod),
            "classes": sorted(c.qualname for c in classes),
            "includes": sorted({c.header for c in mod.classes}),
        }

    def exceptions(self) -> list[str]:
        """Statements that register the library's exception classes, bases first: pybind11
        tries the one registered last, the most derived, first."""
        out = []
        local = [
            c
            for c in self.module.classes
            if c.kind == "exception" and _for_python(c.only)
        ]
        for cls in sorted(local, key=lambda c: (len(c.ancestors), c.qualname)):
            base = next(
                (a for a in cls.ancestors if self.index.classes[a].kind == "exception"),
                "",
            )
            if base:
                owner = self.index.owner[base]
                scope = (
                    "m"
                    if owner is self.module
                    else f'py::module_::import("{package_name(owner)}")'
                )
                parent = f'{scope}.attr("{self.py_names[base]}")'
            else:
                parent = exception_mapping(cls).python
            line = (
                f'py::register_exception<{cls.qualname}>(m, "{self.py_names[cls.qualname]}", '
                f"{parent})"
            )
            doc = docstring(cls.doc)
            out.append(f"{line}.doc() = {_cstr(doc)};" if doc else f"{line};")
        return out

    # ------------------------------------------------------------- extensions
    def _ext_dir(self) -> Path | None:
        if self.options.extensions_dir is None:
            return None
        d = self.options.extensions_dir / "python"
        return d if d.is_dir() else None

    def extension_hooks(self) -> dict[str, str]:
        d = self._ext_dir()
        if d is None:
            return {}
        names = {c.name for c in self.module.classes if c.kind == "handle"}
        out = {}
        for f in sorted(d.glob("*.cpp")):
            if f.stem not in names:
                raise BindError(
                    [
                        Diagnostic(
                            Severity.ERROR,
                            f"{f}: no exposed handle class named '{f.stem}' to extend",
                            str(f),
                            1,
                        )
                    ]
                )
            out[f.stem] = f"xsigma_extend_{f.stem}"
        return out

    def python_extensions(self) -> list[dict[str, str]]:
        d = self._ext_dir()
        if d is None:
            return []
        out = []
        for f in sorted(d.glob("*.py")):
            cls = next(
                (
                    c
                    for c in self.module.classes
                    if c.name == f.stem and c.kind == "handle"
                ),
                None,
            )
            if cls is None:
                raise BindError(
                    [
                        Diagnostic(
                            Severity.ERROR,
                            f"{f}: no exposed handle class named '{f.stem}' to extend",
                            str(f),
                            1,
                        )
                    ]
                )
            out.append(
                {"module": f.stem, "cls": self.py_names[cls.qualname], "path": str(f)}
            )
        return out


def module_doc(module: Module) -> Any:
    from xbind.model.api import Doc

    return Doc(brief=f"Python bindings for {module.name}, generated by XBind.")


def _indent(text: str, n: int) -> str:
    pad = " " * n
    return "\n".join(pad + line if line else line for line in text.splitlines())


_CASTER = """template <>
struct type_caster<{T}>
{{
public:
    PYBIND11_TYPE_CASTER({T}, {hint});

    bool load(handle src, bool convert)
    {{
        (void)convert;
{load}
    }}

    static handle cast(const {T}& src, return_value_policy /*policy*/, handle /*parent*/)
    {{
{cast}
    }}
}};
"""


def _environment(override: Path | None) -> jinja2.Environment:
    loaders: list[jinja2.BaseLoader] = []
    if override is not None:
        d = override / "python"
        if d.is_dir() and any(d.glob("*.j2")):
            warnings.warn(
                f"XBind: using template overrides from {d}; they tie the "
                "project to template internals and may break on upgrade",
                stacklevel=2,
            )
            loaders.append(jinja2.FileSystemLoader(str(d)))
    loaders.append(jinja2.FileSystemLoader(str(TEMPLATES)))
    return jinja2.Environment(
        loader=jinja2.ChoiceLoader(loaders),
        autoescape=False,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
        undefined=jinja2.StrictUndefined,
    )


class PythonBackend:
    name: ClassVar[str] = "python"
    schema_versions: ClassVar[tuple[int, ...]] = (1,)
    implemented: ClassVar[bool] = True

    def outputs(self, spec: OutputSpec) -> list[str]:
        pkg_dir = "python/" + (spec.package or spec.module.lower()).replace(".", "/")
        out = [
            "cpp/xbind_runtime.h",
            "cpp/xbind_casters.h",
            "cpp/module.cpp",
        ]
        out += [f"cpp/{naming.header_id(h)}.cpp" for h in sorted(spec.headers)]
        out += [f"{pkg_dir}/__init__.py", f"{pkg_dir}/__init__.pyi", f"{pkg_dir}/py.typed"]
        py_ext = sorted(Path(f).stem for f in spec.extension_files if f.endswith(".py"))
        out += [f"{pkg_dir}/_extensions/{n}.py" for n in py_ext]
        if py_ext:
            out.append(f"{pkg_dir}/_extensions/__init__.py")
        return out

    def generate(
        self, module: Module, index: TypeIndex, options: GenerateOptions
    ) -> list[GeneratedFile]:
        gen = _Generator(module, index, options)
        files = gen.run()
        for d in gen.diags:
            warnings.warn(d.format(), stacklevel=2)
        return files

    def reference(
        self, module: Module, index: TypeIndex, options: GenerateOptions
    ) -> Reference:
        from xbind.backends.python.reference import reference

        return reference(_Generator(module, index, options))
