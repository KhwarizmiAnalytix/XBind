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
from xbind.model.api import Class, Function, Module, Param, TypeIndex, TypeRef
from xbind.model.excel import (
    ExcelFunction,
    handle_parts,
    plan_excel,
    text_factory,
)
from xbind.model.lowering import assigned_type
from xbind.model.value_kinds import (
    accepts_date_serial,
    accepts_date_text,
    has_invalid,
)
from xbind.plugins import value_kinds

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
        has_self = fn.kind == "method" or (
            fn.kind == "get" and fn.member is not None and not fn.member.static
        )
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
        listed = ", ".join(f"{{{_quote(n)}, {_quote(t)}}}" for n, t in help_)
        brief = fn.doc.brief or (
            f"New object: {fn.cls.exposed_name}." if fn.kind == "new" and fn.cls else ""
        )
        safe = "true" if fn.threadsafe else "false"
        return (
            f"{{{_quote(symbol)}, {_quote(fn.name)}, {_quote(brief)}, {safe}, false, "
            f"{{{listed}}}}},"
        )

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
