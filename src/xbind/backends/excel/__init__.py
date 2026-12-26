# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Excel backend (plan section 9.10, phase 9): the sources of a native ``.xll`` add-in.

The add-in calls the C++ library directly; only the object model is shared with the C ABI
(``xsigma_capi_runtime.h``). Which functions exist, and their names, is decided in
``xbind.model.excel``.

Output layout (relative to the output directory)::

    cpp/<module>_xll.cpp        one exported function per Excel function, and their table
    cpp/xsigma_xll.{h,cpp}      fixed support code
    cpp/xsigma_log_window.{h,cpp}
    cpp/xsigma_capi{,_runtime}.h
"""

from __future__ import annotations

import json
import warnings
from dataclasses import replace
from pathlib import Path
from typing import ClassVar

from xbind import __version__
from xbind.backends import GeneratedFile, GenerateOptions, OutputSpec
from xbind.backends.capi import RUNTIME as CAPI_RUNTIME
from xbind.backends.capi import factory_object, object_support, storage
from xbind.diagnostics import BindError, DiagnosticSink
from xbind.model import naming
from xbind.model.api import Class, Doc, Function, Module, Param, TypeIndex, TypeRef
from xbind.model.excel import (
    ExcelFunction,
    handle_parts,
    plan_excel,
    text_factory,
)
from xbind.model.lowering import assigned_type, selected
from xbind.model.value_kinds import (
    accepts_date_serial,
    accepts_date_text,
    has_invalid,
)
from xbind.plugins import value_kinds
from xbind.reference import Entry, Member, Reference, RefParam, cpp_name

RUNTIME = Path(__file__).parent / "runtime"
_XL = "xsigma_xll"
_RT = "xsigma_capi"


def _quote(text: str) -> str:
    text = " ".join(text.split())
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


class _Writer:
    def __init__(
        self, module: Module, index: TypeIndex, functions: list[ExcelFunction]
    ) -> None:
        self.module = module
        self.index = index
        self.functions = functions
        self.id = naming.identifier(module.name).lower()

    # ------------------------------------------------------------- conversions
    def value_class(self, cls: Class) -> list[str]:
        kind = value_kinds()[cls.value_kind or ""]
        q = cls.qualname
        take, give = {
            "date": ("to_date(v[0])", "from_date({})"),
            "string": ("to_text(v[0])", "{}"),
            "double": ("to_number(v[0])", "convert<double>::write({})"),
        }[kind.wire]
        wire = {"date": "int", "string": "std::string", "double": "double"}[kind.wire]
        none = has_invalid(cls)
        read = []
        if accepts_date_text(cls):
            read.append(
                f"        if ((v[0].type & TYPE_BITS) == TEXT) {{ return {q}::from_string(to_text(v[0])); }}"
            )
        if accepts_date_serial(cls):
            read.append(f"        return {q}(to_number(v[0]));")
        else:
            read.extend(
                [
                    f"        const {wire} x = {take};",
                    f"        return {kind.unpack(q, 'x')};",
                ]
            )
        return [
            "template <>",
            f"struct convert<{q}>",
            "{",
            "    static constexpr int rank = 0;",
            f"    static {q} read(const view& v)",
            "    {",
            *(
                [f"        if (v.size() == 1 && blank(v[0])) {{ return {q}(); }}"]
                if none
                else []
            ),
            "        one_value(v);",
            *read,
            "    }",
            f"    static output write(const {q}& v)",
            "    {",
            *(["        if (v.invalid()) { return nothing{}; }"] if none else []),
            f"        return {give.format(kind.pack('v'))};",
            "    }",
            "};",
        ]

    def text_object(self, cls: Class, factory: Function) -> list[str]:
        """How the runtime makes an object of ``cls`` from the text of a cell."""
        q = cls.qualname
        make = factory_object(q, factory, "text")
        return [
            "template <>",
            f"struct text_object<{q}>",
            "{",
            "    static constexpr bool available = true;",
            f"    static auto make(const std::string& text) {{ return {make}; }}",
            "};",
        ]

    def is_object(self, t: TypeRef) -> bool:
        return t.category == "record" and self.index.classes[t.name].kind == "handle"

    def argument(self, p: Param, cell: str) -> str:
        t, name = p.type, _quote(p.name or cell)
        if self.is_object(t):
            const = "const " if t.const or not t.ref else ""
            if t.ref == "pointer":
                return f"{_XL}::pointer<{const}{t.name}>({cell}, {name}).get()"
            return f"*{_XL}::argument<std::shared_ptr<{const}{t.name}>>({cell}, {name})"
        if p.nullable and t.category == "shared_ptr":
            return f"{_XL}::pointer<{t.args[0].cpp}>({cell}, {name})"
        value = f"{_XL}::argument<{storage(t)}>({cell}, {name})"
        return f"{value}.c_str()" if t.cpp == "const char*" else value

    def result(
        self, t: TypeRef, call: str, owner: str, part: bool = False
    ) -> list[str]:
        if t.category == "void":
            return [f"{call};", f"return {_XL}::put(true);"]
        if self.is_object(t) and part:
            return [
                (
                    f"return {_XL}::put({_XL}::keep({_RT}::wrap_part({owner}.get(), "
                    f"std::addressof({call}))));"
                )
            ]
        if self.is_object(t):
            const = "const " if t.const else ""
            if t.ref in ("lvalue", "pointer"):
                take = f"{const}{t.name}* r = " + (
                    call if t.ref == "pointer" else f"std::addressof({call})"
                )
                wrapped = (
                    f"{_RT}::wrap_inner({owner}.get(), r)"
                    if owner
                    else f"{_RT}::wrap({_RT}::borrow(r))"
                )
                return [
                    f"{take};",
                    f"if (r == nullptr) {{ return {_XL}::put({_XL}::nothing{{}}); }}",
                    f"return {_XL}::put({_XL}::keep({wrapped}));",
                ]
            return [
                f"return {_XL}::result(std::shared_ptr<{t.name}>(new {t.name}({call})));"
            ]
        if t.category == "span":
            return [
                f"const auto r = {call};",
                f"return {_XL}::result({storage(t)}(r.begin(), r.end()));",
            ]
        if t.category == "string_view" or t.cpp == "const char*":
            call = f"std::string({call})"
        return [f"return {_XL}::result<{storage(t)}>({call});"]

    # ------------------------------------------------------------- functions
    def call(self, fn: ExcelFunction, n: int, cells: list[str]) -> list[str]:
        src = fn.overloads[n]
        q = fn.cls.qualname if fn.cls else ""
        owner = "made" if fn.kind == "new" else "self->owner"
        # An argument that C++ refers to is read once: the call and the object that keeps it must
        # get the same object, which matters when the cell holds the text that makes it.
        held: list[str] = []
        kept: list[str] = []
        given: list[str] = []
        for i, (p, c) in enumerate(zip(src.params[:n], cells, strict=False)):
            if p.kept and p.type.category == "record":
                const = "const " if p.type.const or not p.type.ref else ""
                held.append(
                    f"const auto kept{i} = {_XL}::argument<std::shared_ptr<{const}"
                    f"{p.type.name}>>({c}, {_quote(p.name or c)});"
                )
                kept.append(f"{_RT}::keep({owner}, kept{i});")
                given.append(f"*kept{i}")
            else:
                given.append(self.argument(p, c))
        args = ", ".join(given)
        if fn.kind == "new":
            made = f"std::make_shared<{q}>({args})"
            if src.kind == "static":
                made = factory_object(q, src, args)
            return [
                *held,
                f"auto made = {made};",
                *kept,
                f"return {_XL}::result(made);",
            ]
        if fn.kind == "method":
            const = "const " if src.const else ""
            return [*held, *kept] + self.result(
                src.returns,
                f"{_RT}::get<{const}{q}>(self.get()).{src.name}({args})",
                "self",
            )
        target = src.qualname if fn.kind == "function" else f"{q}::{src.name}"
        return self.result(src.returns, f"{target}({args})", "")

    def function(self, fn: ExcelFunction, number: int) -> tuple[list[str], str]:
        """(definition, entry in the table of functions)."""
        has_self = _has_self(fn)
        cells = [f"a{i}" for i in range(len(fn.params))]
        symbol = f"{self.id}_xll_{number}"
        params = ", ".join(
            f"const {_XL}::cell* {c}"
            for c in [*(["object"] if has_self else []), *cells]
        )
        body: list[str] = []
        if has_self:
            assert fn.cls is not None
            body.append(f"const auto self = {_XL}::self<{fn.cls.qualname}>(object);")
        if fn.kind == "get":
            assert fn.member is not None and fn.cls is not None
            place = (
                f"{_RT}::get<const {fn.cls.qualname}>(self.get()).{fn.member.name}"
                if has_self
                else f"{fn.cls.qualname}::{fn.member.name}"
            )
            t = fn.member.type
            part = has_self and t.ref != "pointer"  # held by value: refer to it
            if self.is_object(t) and not t.ref:
                t = replace(t, ref="lvalue")
            body += self.result(t, place, "self" if has_self else "", part)
        elif fn.kind == "make":
            assert fn.cls is not None
            names = [naming.strip_member_suffix(f.exposed_name) for f in fn.fields]
            body += [
                (
                    f"const {_XL}::fields given({{{', '.join(cells)}}}, "
                    f"{{{', '.join(map(_quote, names))}}});"
                ),
                f"auto made = std::make_shared<{fn.cls.qualname}>();",
            ]
            for f, name in zip(fn.fields, names, strict=True):
                p = Param(name, assigned_type(f), nullable=True)
                body.append(
                    f"if (const auto* v = given.value({_quote(name)})) "
                    f"{{ made->{f.name} = {self.argument(p, 'v')}; }}"
                )
            body.append(f"return {_XL}::result(made);")
        elif len(fn.overloads) == 1:
            body += self.call(fn, next(iter(fn.overloads)), cells)
        else:
            counts = list(fn.overloads)
            body.append(
                f"switch ({_XL}::count({{{', '.join(cells)}}}, "
                f"{{{', '.join(map(str, counts))}}}))"
            )
            body.append("{")
            for n in counts:
                body += [
                    f"{'default' if n == counts[-1] else f'case {n}'}:",
                    "{",
                    *(f"    {x}" for x in self.call(fn, n, cells)),
                    "}",
                ]
            body.append("}")
        out = [
            f"// {fn.name}",
            f"XSIGMA_XLL_NAME({symbol}, {4 * (has_self + len(cells))})",  # x86 bytes
            f"XSIGMA_XLL_EXPORT {_XL}::cell* XSIGMA_XLL_CALL {symbol}({params})",
            "{",
            f"    return {_XL}::finish({_quote(fn.name)}, [&]() -> {_XL}::table",
            "    {",
            *(f"        {x}" for x in body),
            "    });",
            "}",
        ]
        return out, self.entry(fn, symbol, has_self)

    def entry(self, fn: ExcelFunction, symbol: str, has_self: bool) -> str:
        help_ = self.arguments(fn, has_self)
        listed = ", ".join(f"{{{_quote(n)}, {_quote(t)}}}" for n, t in help_)
        brief = _brief(fn)
        safe = "true" if fn.threadsafe else "false"
        return (
            f"{{{_quote(symbol)}, {_quote(fn.name)}, {_quote(brief)}, {safe}, false, "
            f"{{{listed}}}}},"
        )

    def arguments(self, fn: ExcelFunction, has_self: bool) -> list[tuple[str, str]]:
        """(name, help) of each argument, as the Function Wizard shows them."""
        required = min(fn.overloads, default=0)
        help_: list[tuple[str, str]] = []
        if has_self and fn.cls is not None:
            by_text = fn.cls.kind == "handle" and text_factory(fn.cls) is not None
            help_.append(
                (
                    fn.cls.exposed_name,
                    f"Object made by another cell{' or its text' if by_text else ''}: {fn.cls.exposed_name}.",
                )
            )
        for i, p in enumerate(fn.params):
            text = fn.doc.params.get(p.name, "")
            enum = next(
                (
                    self.index.enums[t.name]
                    for t in p.type.walk()
                    if t.category == "enum"
                ),
                None,
            )
            if enum is not None:
                text = (
                    f"{text} One of {', '.join(v.name for v in enum.values)}.".strip()
                )
            if i >= required and fn.kind != "get":
                text = f"(optional) {text}".strip()
            help_.append((p.name or f"arg{i + 1}", text or p.name))
        return help_

    def source(self) -> str:
        mods = [*self.index.imported, self.module]
        out = [
            (
                f"// Generated by XBind {__version__} from {self.module.name}'s api.json. "
                "Do not edit."
            ),
            f'#include "{_XL}.h"',
            "",
            *object_support(mods, self.index, self.module),
            "",
            f"namespace {_XL}",
            "{",
        ]
        for m in mods:
            for e in m.enums:
                items = ", ".join(
                    f'{{"{v.name}", {e.qualname}::{v.name}}}' for v in e.values
                )
                out += [
                    "template <>",
                    f"struct names<{e.qualname}>",
                    "{",
                    (
                        "    static constexpr std::array<std::pair<const char*, "
                        f"{e.qualname}>, {len(e.values)}> all{{{{{items}}}}};"
                    ),
                    "};",
                ]
            for c in m.classes:
                if c.kind == "value" and (c.value_kind or "") in value_kinds():
                    out += self.value_class(c)
                elif c.kind == "handle" and (factory := text_factory(c)) is not None:
                    out += self.text_object(c, factory)
        out += ["std::string handle_label(const xsigma_object* object)", "{"]
        for module in mods:
            for cls in module.classes:
                if not cls.excel_handle:
                    continue
                q = cls.qualname
                out += [
                    f"    if (std::string_view(object->type) == {_quote(q)})",
                    "    {",
                    "        std::string label;",
                ]
                parts = handle_parts(cls)
                if any(name == "time" for _, name in parts):
                    out.append("        const auto timestamp = handle_time();")
                for literal, name in parts:
                    if literal:
                        out.append(
                            f"        label += {json.dumps(literal, ensure_ascii=False)};"
                        )
                    if name == "time":
                        out.append("        label += timestamp;")
                    elif name:
                        out.append(
                            f"        label += {_RT}::get<const {q}>(object).{name}();"
                        )
                out += ["        return label;", "    }"]
        out += [
            "    return default_label(object);",
            "}",
            f"}}  // namespace {_XL}",
            "",
        ]
        entries = []
        for i, fn in enumerate(self.functions):
            text, entry = self.function(fn, i)
            out += [*text, ""]
            entries.append(f"        {entry}")
        prefix = (self.module.excel_prefix or self.module.prefix).upper()
        return (
            "\n".join(
                [
                    *out,
                    f"namespace {_XL}",
                    "{",
                    f"const char* addin_title() {{ return {_quote(self.module.name)}; }}",
                    f"const char* addin_prefix() {{ return {_quote(prefix)}; }}",
                    "const std::vector<function_info>& functions()",
                    "{",
                    "    static const std::vector<function_info> all{",
                    *entries,
                    "    };",
                    "    return all;",
                    "}",
                    f"}}  // namespace {_XL}",
                ]
            )
            + "\n"
        )


def _has_self(fn: ExcelFunction) -> bool:
    """The first argument is the cell with the object."""
    return fn.kind == "method" or (
        fn.kind == "get" and fn.member is not None and not fn.member.static
    )


def _brief(fn: ExcelFunction) -> str:
    return fn.doc.brief or (
        f"New object: {fn.cls.exposed_name}." if fn.kind == "new" and fn.cls else ""
    )


def _cell(t: TypeRef, index: TypeIndex, result: bool = False) -> str:
    """What a cell holds for a value of type ``t``."""
    c = t.category
    if c == "builtin":
        return "TRUE or FALSE" if t.base_cpp == "bool" else "number"
    if c in ("string", "string_view"):
        return "text"
    if c == "enum":
        return "text: the name of a value"
    if c == "optional":
        inner = _cell(t.args[0], index, result)
        return f"{inner}, {'#N/A' if result else 'or empty'}"
    if c == "variant":
        return " or ".join(dict.fromkeys(_cell(a, index, result) for a in t.args))
    if c in ("vector", "span"):
        if t.args and t.args[0].category in ("tuple", "vector"):
            return "table"
        return "column" if result else "row or column"
    if c == "map":
        return "table: key, value"
    if c == "tuple":
        return "row"
    if c == "shared_ptr":
        return _cell(t.args[0], index, result)
    if c == "record":
        cls = index.classes.get(t.name)
        if cls is not None and cls.kind == "value":
            return {"date": "date", "string": "text", "double": "number"}.get(
                value_kinds()[cls.value_kind or ""].wire, "value"
            )
        name = cls.exposed_name if cls else t.name
        return f"object: {name}"
    return t.base_cpp


_EXCEL_KINDS = {"new": "constructor", "make": "constructor", "get": "field"}


def _reference(
    module: Module, index: TypeIndex, functions: list[ExcelFunction], notes: list[str]
) -> Reference:
    writer = _Writer(module, index, functions)
    prefix = (module.excel_prefix or module.prefix).upper()
    owners: dict[str, list[ExcelFunction]] = {}
    for fn in functions:
        owners.setdefault(fn.cls.qualname if fn.cls else "", []).append(fn)

    def member(fn: ExcelFunction) -> Member:
        has_self = _has_self(fn)
        args = writer.arguments(fn, has_self)
        required = min(fn.overloads, default=len(fn.params)) + has_self
        if fn.kind in ("get", "make"):
            required = len(args) if fn.kind == "get" else 0
        shown = [n if i < required else f"[{n}]" for i, (n, _) in enumerate(args)]
        params = []
        types = [*([None] if has_self else []), *(p.type for p in fn.params)]
        for (name, text), t in zip(args, types, strict=True):
            kind = (
                f"object: {fn.cls.exposed_name}"
                if t is None and fn.cls is not None
                else _cell(t, index)
                if t is not None
                else ""
            )
            params.append(RefParam(name, kind, text if text != name else ""))
        if fn.kind == "make":
            names = ", ".join(
                naming.strip_member_suffix(f.exposed_name) for f in fn.fields
            )
            shown = ["field1", "value1", "[field2]", "[value2]", "..."]
            params = [
                RefParam("field1, field2, ...", "text", f"Name of a field: {names}."),
                RefParam("value1, value2, ...", "value", "Its value."),
            ]
        result = (
            f"object: {fn.cls.exposed_name}"
            if fn.kind in ("new", "make") and fn.cls is not None
            else _cell(fn.member.type, index, True)
            if fn.member is not None
            else _cell(next(iter(fn.overloads.values())).returns, index, True)
            if fn.overloads
            else ""
        )
        cpp = cpp_name(next(iter(fn.overloads.values()))) if fn.overloads else ""
        if fn.member is not None:
            cpp = fn.member.name
        doc = replace(fn.doc, brief=_brief(fn), params={})
        notes = []
        if fn.kind in ("new", "make"):
            notes.append(
                "The cell shows a handle; other cells pass that cell where they need the object."
            )
        if fn.threadsafe:
            notes.append("Calculated on several threads.")
        return Member(
            _EXCEL_KINDS.get(fn.kind, fn.kind),
            fn.name,
            f"={fn.name}({', '.join(shown)})",
            doc,
            params,
            "" if result == "void" else result,
            cpp,
            notes,
        )

    entries = []
    for cls in index.module.classes:
        fns = owners.get(cls.qualname, [])
        if fns:
            entries.append(
                Entry(
                    "class",
                    f"{prefix}.{cls.exposed_name.upper()}.*",
                    cls.qualname,
                    doc=cls.doc,
                    members=[member(fn) for fn in fns],
                    location=cls.location,
                )
            )
    for enum in module.enums:
        if selected(enum.only, "excel"):
            entries.append(
                Entry(
                    "enum",
                    enum.exposed_name,
                    enum.qualname,
                    doc=enum.doc,
                    members=[
                        Member("value", v.name, f'"{v.name}"', Doc(brief=v.doc))
                        for v in enum.values
                    ],
                    notes=["A cell gives the name of the value, in any case."],
                    location=enum.location,
                )
            )
    if owners.get(""):
        entries.append(
            Entry("functions", prefix, "", members=[member(f) for f in owners[""]])
        )
    sample = next((f for f in functions if f.kind == "new" and 0 in f.overloads), None)
    example = []
    if sample is not None:
        example.append(f"A1: ={sample.name}()")
        method = next(
            (
                f
                for f in functions
                if f.kind == "method" and f.cls is sample.cls and not f.params
            ),
            None,
        )
        if method is not None:
            example.append(f"A2: ={method.name}(A1)")
    example.append(f"A3: ={prefix}.LASTERROR()")
    return Reference(
        "excel",
        "Excel",
        "",
        usage=[
            f"Load the add-in (`.xll`). Its functions are named `{prefix}.<CLASS>.<METHOD>`. "
            "A method takes the cell that holds the object as its first argument. `.NEW` "
            "calls a constructor; `.MAKE` builds an object from pairs of a field name and a "
            "value, in any order.",
            "An object belongs to the cell that made it and is replaced when that cell is "
            f"calculated again. `={prefix}.HANDLES()` lists the live ones. Pasting an object "
            "as a value breaks it sooner or later.",
            f"A failed call returns `#VALUE!`; `={prefix}.LASTERROR()` gives the reason and "
            f"`={prefix}.SHOWLOG()` shows the log window. An error value in an argument is "
            "passed on. Dates are date serials (1900 date system).",
            "Functions that only change an object are left out, because Excel would not "
            "calculate the cells that use it again.",
        ],
        example="\n".join(example),
        entries=entries,
        omitted=notes,
    )


class ExcelBackend:
    name: ClassVar[str] = "excel"
    schema_versions: ClassVar[tuple[int, ...]] = (1,)
    implemented: ClassVar[bool] = True

    _FIXED: ClassVar[dict[str, Path]] = {
        "cpp/xsigma_xll.cpp": RUNTIME / "xsigma_xll.cpp",
        "cpp/xsigma_xll.h": RUNTIME / "xsigma_xll.h",
        "cpp/xsigma_log_window.cpp": RUNTIME / "xsigma_log_window.cpp",
        "cpp/xsigma_log_window.h": RUNTIME / "xsigma_log_window.h",
        "cpp/xsigma_capi_runtime.h": CAPI_RUNTIME / "xsigma_capi_runtime.h",
        "cpp/xsigma_capi.h": CAPI_RUNTIME / "xsigma_capi.h",
    }

    def outputs(self, spec: OutputSpec) -> list[str]:
        return [f"cpp/{naming.identifier(spec.module).lower()}_xll.cpp", *self._FIXED]

    def generate(
        self, module: Module, index: TypeIndex, options: GenerateOptions
    ) -> list[GeneratedFile]:
        sink = DiagnosticSink()
        functions, notes = plan_excel(module, index, sink)
        if sink.errors:
            raise BindError(sink.errors)
        for note in notes:
            warnings.warn(note, stacklevel=1)
        writer = _Writer(module, index, functions)
        return [
            options.source(f"cpp/{writer.id}_xll.cpp", writer.source()),
            *(
                GeneratedFile(path, file.read_text(encoding="utf-8"))
                for path, file in self._FIXED.items()
            ),
        ]

    def reference(
        self, module: Module, index: TypeIndex, options: GenerateOptions
    ) -> Reference:
        sink = DiagnosticSink()
        functions, notes = plan_excel(module, index, sink)
        if sink.errors:
            raise BindError(sink.errors)
        return _reference(module, index, functions, notes)
