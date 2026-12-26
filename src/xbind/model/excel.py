# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Which Excel functions a module gets (plan section 9.10).

Excel has no overloading, no methods and no callbacks, and calculates cells in an order of
its own. So:

* Names are ``<PREFIX>.<CLASS>.<METHOD>``; a constructor is ``.NEW``; ``EXCEL("...")`` wins.
* Overloads that only add parameters at the end become one function. Any others need a name.
* ``.MAKE`` builds a class with public fields from pairs of a name and a value, so that a
  formula keeps its meaning when the fields move in the C++ class.
* What only changes an object (setters, non-const methods without a result) is left out: the
  cells that use the object would not know that it changed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from string import Formatter

from xbind.diagnostics import DiagnosticSink
from xbind.model import naming
from xbind.model.api import (
    Class,
    Doc,
    Field,
    Function,
    Location,
    Module,
    Param,
    TypeIndex,
    TypeRef,
)
from xbind.model.lowering import (
    arities,
    assigned_type,
    crossing_problem,
    ordered_classes,
    selected,
)
from xbind.model.lowering import text_factory as any_text_factory

MAX_ARGUMENTS = 255


@dataclass
class ExcelFunction:
    name: str
    #: "new", "make", "method" (and operators), "static", "function" or "get".
    kind: str
    params: list[Param]
    #: Number of arguments -> the C++ overload that takes them.
    overloads: dict[int, Function] = field(default_factory=dict)
    cls: Class | None = None
    member: Field | None = None
    #: For "make": the fields that can be set. ``params`` are pairs of a name and a value.
    fields: list[Field] = field(default_factory=list)
    threadsafe: bool = False
    doc: Doc = field(default_factory=Doc)
    location: Location = field(default_factory=Location)


def rank(t: TypeRef) -> int:
    """0: one cell; 1: a row or column; 2: a table; 9: does not fit on a sheet."""
    if t.category in (
        "builtin",
        "string",
        "string_view",
        "enum",
        "record",
        "shared_ptr",
    ):
        return 0
    inner = [rank(a) for a in t.args]
    if t.category == "optional":
        return inner[0]
    if t.category == "variant":  # of several sizes: nothing can hold it
        return max(2, *inner) if any(inner) else 0
    if t.category in ("tuple", "pair"):
        return 1 if not any(inner) else 9
    if t.category in ("vector", "span"):
        return inner[0] + 1 if inner[0] < 2 else 9
    if t.category in ("map", "unordered_map"):
        return 2 if inner[0] == 0 and inner[1] < 2 else 9
    return 9


def text_factory(cls: Class) -> Function | None:
    """The ``from_string`` that makes an object of ``cls`` from text, if there is one.

    Excel accepts that text wherever an object of the class is expected (``"3M"`` for a tenor),
    so a formula needs no cell that makes the object first. It is also ``.NEW`` of a class that
    has no public constructor. The rule is ``lowering.text_factory``, the one that makes
    ``DayCountFraction("ACT/360")`` work in Python.
    """
    if not selected(cls.only, "excel"):
        return None
    return any_text_factory(cls, "excel")


def _problem(t: TypeRef, result: bool, index: TypeIndex) -> str:
    if t.category == "void":
        return ""
    if t.category == "function":
        return "a cell cannot hold a function"
    return crossing_problem(t, result, index, "excel") or (
        "it does not fit in rows and columns" if rank(t) > 2 else ""
    )


def handle_parts(cls: Class) -> list[tuple[str, str | None]]:
    """Parse literal text and validated C++ method names for an Excel handle."""
    if cls.kind != "handle":
        raise ValueError("excel_handle requires a handle class")
    parts = []
    for literal, name, spec, conversion in Formatter().parse(cls.excel_handle or ""):
        if spec or conversion:
            raise ValueError("excel_handle does not support format specifications")
        if (
            name is not None
            and name != "time"
            and not any(
                m.name == name
                and m.kind == "method"
                and m.const
                and not m.params
                and m.access == "public"
                and m.returns.category in ("string", "string_view")
                for m in cls.methods
            )
        ):
            raise ValueError(
                f"invalid Excel handle placeholder {{{name}}} on {cls.qualname}"
            )
        parts.append((literal, name))
    return parts


class _Planner:
    def __init__(self, module: Module, index: TypeIndex, sink: DiagnosticSink) -> None:
        self.module = module
        self.index = index
        self.sink = sink
        self.prefix = (module.excel_prefix or module.prefix).upper()
        self.functions: list[ExcelFunction] = []
        #: What was left out, and why.
        self.notes: list[str] = []

    def usable(self, fn: Function, owner: str) -> bool:
        if fn.override_only or not selected(fn.only, "excel"):
            return False
        if fn.kind == "operator" and not fn.const:
            return False
        if fn.kind == "method" and not fn.const and fn.returns.category == "void":
            return False
        if fn.kind in ("static", "function") and any(p.kept for p in fn.params):
            self.notes.append(
                f"{fn.location.file}:{fn.location.line}: {owner}::{fn.name} has no "
                "Excel function: no cell would own the argument that C++ keeps"
            )
            return False
        types = [(p.type, False) for p in fn.params]
        if fn.kind != "constructor":
            types.append((fn.returns, True))
        for t, result in types:
            why = _problem(t, result, self.index)
            if why:
                self.notes.append(
                    f"{fn.location.file}:{fn.location.line}: {owner}::{fn.name} has "
                    f"no Excel function: {t.cpp}: {why}"
                )
                return False
        return True

    def merge(
        self, name: str, kind: str, fns: list[Function], cls: Class | None
    ) -> None:
        """One function for overloads that only add parameters; else an error."""
        fns = sorted(fns, key=lambda f: (-len(f.params), not f.const))
        longest = fns[0]
        wanted = [p.type.cpp for p in longest.params]
        overloads: dict[int, Function] = {}
        for fn in fns:
            types = [p.type.cpp for p in fn.params]
            twin = (
                types == wanted
                and fn.name == longest.name
                and fn.const != longest.const
            )  # the non-const version
            if types != wanted[: len(types)] or (
                not twin and any(n in overloads for n in arities(fn))
            ):
                for f in fns:
                    self.sink.error(
                        f"{cls.qualname if cls else self.module.namespace}::{f.name} is overloaded; "
                        "Excel has no overloading",
                        f.location.file,
                        f.location.line,
                        hint=f'give each overload a name with {self.module.prefix}_EXCEL("...")',
                    )
                return
            if not twin:
                overloads.update(dict.fromkeys(arities(fn), fn))
        self.functions.append(
            ExcelFunction(
                name,
                kind,
                longest.params,
                dict(sorted(overloads.items())),
                cls,
                threadsafe=all(f.threadsafe for f in fns),
                doc=longest.doc,
                location=longest.location,
            )
        )

    def group(self, scope: str, fns: list[Function], cls: Class | None) -> None:
        groups: dict[str, list[Function]] = {}
        for fn in fns:
            if not self.usable(fn, cls.qualname if cls else self.module.namespace):
                continue
            if fn.introduced and fn.excel and fn.inherited_from in self.index.classes:
                # `using Base::f` repeats a method whose Excel name is fixed and that
                # the exposed base already provides under that name.
                continue
            name = fn.exposed_name
            if fn.kind == "constructor":
                name = "new"
            elif naming.operator_symbol(fn.name):
                name = naming.operator_name(fn.name, len(fn.params) + (cls is not None))
                if not name:
                    continue
            groups.setdefault(fn.excel or f"{scope}.{name}".upper(), []).append(fn)
        for name, group in groups.items():
            kind = {"constructor": "new", "operator": "method"}.get(
                group[0].kind, group[0].kind
            )
            self.merge(name, kind, group, cls)

    def add_class(self, cls: Class) -> None:
        if cls.excel_handle:
            try:
                handle_parts(cls)
            except ValueError as exc:
                self.sink.error(
                    str(exc),
                    cls.location.file,
                    cls.location.line,
                    hint="use {time} or a public const method returning a string with no arguments",
                )
        scope = f"{self.prefix}.{cls.exposed_name}"
        instances = (
            cls.in_hierarchy
            or any(m.kind != "static" for m in cls.methods)
            or any(not f.static for f in cls.fields)
        )
        public = [
            c
            for c in cls.constructors
            if c.access == "public" and selected(c.only, "excel")
        ]
        if not cls.abstract and instances:  # else there is nothing to do with an object
            self.group(scope, public, cls)
        factory = text_factory(cls)
        if (
            instances
            and factory is not None
            and (cls.abstract or not public)
            and self.usable(factory, cls.qualname)
        ):
            # No constructor: .NEW makes the object from its text, as Python's constructor does.
            self.merge(f"{scope}.NEW".upper(), "new", [factory], cls)
        self.group(scope, cls.methods, cls)
        for f in cls.fields:
            if not selected(f.only, "excel"):
                continue
            why = _problem(f.type, True, self.index)
            if why:
                self.notes.append(
                    f"{f.location.file}:{f.location.line}: {cls.qualname}::{f.name} "
                    f"has no Excel function: {f.type.cpp}: {why}"
                )
                continue
            name = naming.strip_member_suffix(f.exposed_name)
            self.functions.append(
                ExcelFunction(
                    f"{scope}.{name}".upper(),
                    "get",
                    [],
                    {},
                    cls,
                    f,
                    doc=f.doc,
                    location=f.location,
                )
            )
        self.add_make(cls, scope)

    def add_make(self, cls: Class, scope: str) -> None:
        lineage = [
            self.index.classes[a]
            for a in reversed(cls.ancestors)
            if a in self.index.classes
        ]
        fields = [
            f
            for c in [*lineage, cls]
            for f in c.fields
            if not f.static
            and not f.readonly
            and selected(f.only, "excel")
            and not _problem(assigned_type(f), False, self.index)
        ]
        if cls.abstract or not cls.default_constructible or not fields:
            return
        text = TypeRef("string", "std::string")
        names = ", ".join(naming.strip_member_suffix(f.exposed_name) for f in fields)
        pairs = range(1, min(len(fields), MAX_ARGUMENTS // 2) + 1)
        params = [
            Param(f"{what}{i}", text, default="")
            for i in pairs
            for what in ("field", "value")
        ]
        self.functions.append(
            ExcelFunction(
                f"{scope}.MAKE".upper(),
                "make",
                params,
                {},
                cls,
                fields=fields,
                doc=Doc(
                    brief=f"New object: {cls.exposed_name} with these values; the others keep "
                    "their default.",
                    params={
                        p.name: f"Name of a field: {names}."
                        if p.name.startswith("field")
                        else "Its value."
                        for p in params
                    },
                ),
                location=cls.location,
            )
        )

    def run(self) -> None:
        for cls in ordered_classes(self.module, "excel"):
            self.add_class(cls)
        self.group(self.prefix, self.module.functions, None)
        names: dict[str, ExcelFunction] = {}
        for fn in self.functions:
            other = names.setdefault(fn.name.upper(), fn)
            if other is not fn:
                self.sink.error(
                    f"two Excel functions would be called {fn.name}",
                    fn.location.file,
                    fn.location.line,
                    hint=f'rename one with {self.module.prefix}_EXCEL("...")',
                )
            if len(fn.params) + (fn.kind in ("method", "get")) > MAX_ARGUMENTS:
                self.sink.error(
                    f"{fn.name} has more than {MAX_ARGUMENTS} arguments",
                    fn.location.file,
                    fn.location.line,
                )


def plan_excel(
    module: Module, index: TypeIndex, sink: DiagnosticSink
) -> tuple[list[ExcelFunction], list[str]]:
    """(the functions, notes about what was left out); problems go to ``sink``."""
    planner = _Planner(module, index, sink)
    planner.run()
    return planner.functions, planner.notes
