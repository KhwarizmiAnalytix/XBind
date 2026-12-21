# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""The C functions generated for a module.

The C ABI backend writes them in C++; a language built on the C ABI (Java, C#) calls
them. Both read this plan, so names, argument order and packing cannot drift apart.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from xbind import plugins
from xbind.diagnostics import BindError, DiagnosticSink
from xbind.model import naming
from xbind.model.api import (
    Class,
    Field,
    Function,
    Module,
    Param,
    TypeIndex,
    TypeRef,
)
from xbind.model.lowering import (
    arities,
    assigned_type,
    crossing_problem,
    field_problem,
    forwarded,
    ordered_classes,
    selected,
    text_factory,
    virtual_problem,
    virtuals,
)
from xbind.model.resolve import overload_suffix

#: The C ABI itself and the languages that call it.
LANGUAGES = ("capi", "java", "csharp")

#: How a value crosses: (C type as an argument, C type as a result).
DIRECT = {
    "bool": ("int32_t", "int32_t"),
    "int": ("int64_t", "int64_t"),
    "double": ("double", "double"),
    "enum": ("int32_t", "int32_t"),
    "date": ("int32_t", "int32_t"),
    "string": ("const char*", "char*"),
    "object": ("const xsigma_object*", "xsigma_object*"),
}


@dataclass(frozen=True)
class CParam:
    name: str
    type: TypeRef
    #: A key of ``DIRECT``, "packed" or "callback".
    form: str
    #: Null stands for "no object"; otherwise the call fails.
    nullable: bool = False
    #: C++ stores a reference to the object.
    kept: bool = False


@dataclass
class CFunction:
    name: str
    #: "constructor", "script", "method", "base", "static", "operator", "function", "get" or
    #: "set". "script" builds an EXTENSIBLE class around a callback; "base" calls the C++
    #: implementation of a virtual method even when a script overrides it.
    kind: str
    params: list[CParam]
    returns: TypeRef
    #: "void", a key of ``DIRECT`` or "packed".
    result: str
    cls: Class | None = None
    source: Function | None = None
    member: Field | None = None


@dataclass
class Plan:
    module: Module
    prefix: str
    classes: list[Class]
    functions: list[CFunction] = field(default_factory=list)
    #: EXTENSIBLE class -> its overridable methods; the index is the callback's `method`.
    overridable: dict[str, list[tuple[Function, str]]] = field(default_factory=dict)


def form(t: TypeRef, index: TypeIndex) -> str:
    """How ``t`` is passed: a key of ``DIRECT``, "packed", "callback" or "void"."""
    if t.category == "builtin":
        cpp = t.base_cpp
        return (
            "bool"
            if cpp == "bool"
            else "double"
            if cpp in ("float", "double", "long double")
            else "int"
        )
    if t.category in ("string", "string_view"):
        return "string"
    if t.category == "enum":
        return "enum"
    if t.category == "function":
        return "callback"
    if t.category == "shared_ptr":
        return "object"
    if t.category == "record":
        cls = index.classes[t.name]
        return (
            plugins.value_kinds()[cls.value_kind or ""].wire
            if cls.kind == "value"
            else "object"
        )
    return "void" if t.category == "void" else "packed"


def class_stem(module: Module, cls: Class) -> str:
    """Part of the C names of a class's functions (``demo::circle`` -> ``circle``)."""
    name = cls.qualname
    if module.namespace and name.startswith(module.namespace + "::"):
        name = name[len(module.namespace) + 2 :]
    return naming.identifier(name if cls.exposed_name == cls.name else cls.exposed_name)


class _Planner:
    def __init__(self, module: Module, index: TypeIndex) -> None:
        self.module = module
        self.index = index
        self.sink = DiagnosticSink()
        self.prefix = naming.identifier(module.name).lower()
        self.plan = Plan(module, self.prefix, ordered_classes(module, *LANGUAGES))
        self.names: dict[str, CFunction] = {}

    def check(self, fn: Function, owner: str) -> bool:
        name = f"{owner}::{fn.name}" if owner else fn.qualname
        types = [(p.type, False) for p in fn.params]
        if fn.kind != "constructor":
            types.append((fn.returns, True))
        for t, result in types:
            why = crossing_problem(t, result, self.index, "capi")
            if why:
                self.sink.error(
                    f"{name} cannot be called through the C ABI: {t.cpp}: {why}",
                    fn.location.file,
                    fn.location.line,
                    hint=f'limit it to Python with {self.module.prefix}_ONLY("python"), or '
                    f"{self.module.prefix}_HIDE it",
                )
                return False
        return True

    # ------------------------------------------------------------- functions
    def add(
        self,
        stem: str,
        kind: str,
        params: list[Param],
        returns: TypeRef,
        result: str,
        cls: Class | None = None,
        source: Function | None = None,
        member: Field | None = None,
    ) -> None:
        probe = Function("", "", "", params=params)
        name = f"{self.prefix}_{stem}" + (
            "" if member else f"__{overload_suffix(probe)}"
        )
        fn = CFunction(
            name,
            kind,
            [
                CParam(
                    p.name,
                    p.type,
                    form(p.type, self.index),
                    p.nullable or kind == "set",
                    p.kept,
                )
                for p in params
            ],
            returns,
            result,
            cls,
            source,
            member,
        )
        other = self.names.get(name)
        if other is None:
            self.names[name] = fn
            self.plan.functions.append(fn)
            return
        same = [p.type.cpp for p in other.params] == [p.type.cpp for p in params]
        if not same or source is None or other.source is None:
            loc = source.location if source else cls.location if cls else self.module
            file, line = (
                (loc.file, loc.line) if not isinstance(loc, Module) else ("", 0)
            )
            self.sink.error(
                f"two functions need the C name {name}",
                file,
                line,
                hint=f'rename one with {self.module.prefix}_NAME("...")',
            )
        elif source.const and not other.source.const:
            other.source, other.returns, other.result = source, returns, result

    def class_stem(self, cls: Class) -> str:
        return class_stem(self.module, cls)

    def add_class(self, cls: Class) -> None:
        stem = self.class_stem(cls)
        me = TypeRef("record", cls.qualname, name=cls.qualname)
        if cls.extensible:
            methods = forwarded(cls, self.index, "capi")
            for m, owner in virtuals(cls, self.index):
                if m.pure and (m, owner) not in methods:
                    self.sink.error(
                        f"{owner}::{m.name} cannot be implemented through the C ABI: "
                        f"{virtual_problem(m, self.index, 'capi')}",
                        m.location.file,
                        m.location.line,
                        hint="change the type, for example to a value or a std::shared_ptr",
                    )
            if len(methods) > 64:
                self.sink.error(
                    f"{cls.qualname} has more than 64 overridable methods",
                    cls.location.file,
                    cls.location.line,
                )
            self.plan.overridable[cls.qualname] = methods
        for ctor in cls.constructors:
            if not selected(ctor.only, *LANGUAGES) or not self.check(
                ctor, cls.qualname
            ):
                continue
            for n in arities(ctor):
                params = ctor.params[:n]
                if not cls.abstract and ctor.access == "public":
                    self.add(
                        f"{stem}_new", "constructor", params, me, "object", cls, ctor
                    )
                if cls.extensible:
                    self.add(
                        f"{stem}_script", "script", params, me, "object", cls, ctor
                    )
        factory = text_factory(cls, *LANGUAGES)
        if (
            factory is not None
            and not cls.extensible  # a script's subclass needs a constructor of its own
            and not any(
                crossing_problem(p.type, False, self.index, "capi")
                for p in factory.params
            )  # else the static method reports it
        ):
            # Made from its text, as in Python: a constructor that calls from_string. A public
            # constructor with the same parameters keeps the name.
            for n in arities(factory):
                self.add(
                    f"{stem}_new",
                    "constructor",
                    factory.params[:n],
                    me,
                    "object",
                    cls,
                    factory,
                )
        for m in cls.methods:
            if (
                m.override_only
                or not selected(m.only, *LANGUAGES)
                or not self.check(m, cls.qualname)
            ):
                continue
            name = m.exposed_name
            if m.kind == "operator":
                name = naming.operator_word(m.name)
                if name == "op_x":
                    continue
            for n in arities(m):
                result = form(m.returns, self.index)
                self.add(
                    f"{stem}_{name}", m.kind, m.params[:n], m.returns, result, cls, m
                )
                if cls.extensible and m.virtual and not m.pure:
                    self.add(
                        f"{stem}_{name}_base",
                        "base",
                        m.params[:n],
                        m.returns,
                        result,
                        cls,
                        m,
                    )
        for f in cls.fields:
            if not selected(f.only, *LANGUAGES):
                continue
            why = field_problem(f, self.index, "capi")
            if why:
                self.sink.error(
                    f"{cls.qualname}::{f.name} cannot be read through the C ABI: "
                    f"{f.type.cpp}: {why}",
                    f.location.file,
                    f.location.line,
                    hint=f'limit it with {self.module.prefix}_ONLY("python")',
                )
                continue
            name = naming.strip_member_suffix(f.exposed_name)
            self.add(
                f"{stem}_get_{name}",
                "get",
                [],
                f.type,
                form(f.type, self.index),
                cls,
                member=f,
            )
            if not f.readonly:
                self.add(
                    f"{stem}_set_{name}",
                    "set",
                    [Param("value", assigned_type(f))],
                    TypeRef("void", "void"),
                    "void",
                    cls,
                    member=f,
                )

    def run(self) -> Plan:
        for cls in self.plan.classes:
            self.add_class(cls)
        for fn in self.module.functions:
            if not selected(fn.only, *LANGUAGES) or not self.check(fn, ""):
                continue
            name = (
                naming.operator_word(fn.name)
                if naming.operator_symbol(fn.name)
                else fn.exposed_name
            )
            for n in arities(fn):
                self.add(
                    name,
                    "function",
                    fn.params[:n],
                    fn.returns,
                    form(fn.returns, self.index),
                    source=fn,
                )
        if self.sink.errors:
            raise BindError(self.sink.errors)
        return self.plan


def make_plan(module: Module, index: TypeIndex) -> Plan:
    return _Planner(module, index).run()
