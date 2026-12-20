# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Compare exposed declarations with a released API, independently of build fingerprints."""

from __future__ import annotations

from dataclasses import dataclass

from xbind.backends.capi.plan import LANGUAGES, CFunction, make_plan
from xbind.diagnostics import BindError, Diagnostic, DiagnosticSink
from xbind.model import naming
from xbind.model.api import Class, Function, Location, Module, TypeIndex
from xbind.model.lowering import selected


def _signature(fn: Function) -> str:
    args = ", ".join(p.type.cpp for p in fn.params)
    const = " const" if fn.const else ""
    return f"{fn.qualname or fn.name}({args}){const}{fn.ref_qualifier}"


def breaking_changes(
    previous: Module,
    current: Module,
    languages: tuple[str, ...],
    imported: list[Module] | None = None,
) -> list[Diagnostic]:
    """Require every previous overload and caller capability in each requested language."""
    sink = DiagnosticSink()
    if not languages:
        sink.error("API comparison requires at least one language in --languages")
        return sink.items
    if previous.name != current.name:
        sink.error(
            f"cannot compare different modules {previous.name} and {current.name}"
        )
        return sink.items
    for language in languages:
        _Comparison(language, sink).compare(previous, current)
    if not set(languages).isdisjoint(LANGUAGES):
        _compare_symbols(previous, current, imported or [], languages, sink)
    return sink.items


def _contract(fn: CFunction) -> tuple[str, str, bool, tuple[str, ...], str]:
    return (
        fn.kind,
        fn.cls.qualname if fn.cls else "",
        bool(fn.member and fn.member.static),
        tuple(p.form for p in fn.params),
        fn.result,
    )


def _compare_symbols(
    old: Module,
    new: Module,
    imported: list[Module],
    languages: tuple[str, ...],
    sink: DiagnosticSink,
) -> None:
    """Check the exports the native library actually provides, including default arities."""
    try:
        before = make_plan(old, TypeIndex(old, imported))
        after = make_plan(new, TypeIndex(new, imported))
    except BindError as exc:
        sink.extend(exc.diagnostics)
        return
    except KeyError as exc:
        sink.error(f"cannot compare C ABI symbols: unresolved type or value kind {exc}")
        return
    now = {fn.name: fn for fn in after.functions}
    consumers = tuple(lang for lang in languages if lang in LANGUAGES)
    for fn in before.functions:
        decl = fn.source or fn.member
        # The C library exports the union. A managed-only check needs just its bindings.
        if "capi" not in consumers and (
            (fn.cls and not selected(fn.cls.only, *consumers))
            or (decl and not selected(decl.only, *consumers))
        ):
            continue
        match = now.get(fn.name)
        if match is not None and _contract(fn) == _contract(match):
            continue
        reason = "removed" if match is None else "changed signature"
        loc = decl.location if decl else Location()
        sink.error(
            f"capi API break: C ABI symbol {fn.name} {reason}", loc.file, loc.line
        )


@dataclass
class _Comparison:
    lang: str
    sink: DiagnosticSink

    def report(self, where: str, reason: str, loc: Location) -> None:
        self.sink.error(f"{self.lang} API break: {where} {reason}", loc.file, loc.line)

    def functions(
        self,
        owner: str,
        before: list[Function],
        after: list[Function],
        extensible: bool = False,
    ) -> None:
        lang = self.lang
        prior = {_signature(f): f for f in before if selected(f.only, lang)}
        now = {_signature(f): f for f in after if selected(f.only, lang)}
        for sig, fn in prior.items():
            where = owner + sig
            match = now.get(sig)
            if match is None:
                self.report(where, "removed or signature changed", fn.location)
                continue
            if (fn.exposed_name, fn.kind, fn.property) != (
                match.exposed_name,
                match.kind,
                match.property,
            ) or (lang == "excel" and fn.excel != match.excel):
                self.report(where, "changed binding name or kind", match.location)
            if fn.returns != match.returns:
                self.report(
                    where,
                    f"return changed from {fn.returns.cpp} to {match.returns.cpp}",
                    match.location,
                )
            if (not fn.override_only and match.override_only) or (
                fn.access == "public" and match.access != "public"
            ):
                self.report(where, "no longer public", match.location)
            if (
                extensible
                and fn.virtual
                and (not match.virtual or (match.final and not fn.final))
            ):
                self.report(where, "no longer overridable", match.location)
            for p, q in zip(fn.params, match.params, strict=True):
                param = f"{where} parameter {p.name}"
                if p.name != q.name and lang in ("python", "csharp", "excel"):
                    self.report(param, f"renamed to {q.name}", match.location)
                if p.nullable and not q.nullable:
                    self.report(param, "no longer accepts null", match.location)
                if p.default is not None or p.default_opaque:
                    default = p.default_spelling if p.default_opaque else p.default
                    replacement = q.default_spelling if q.default_opaque else q.default
                    if default != replacement or (
                        q.default is None and not q.default_opaque
                    ):
                        self.report(param, "default changed or removed", match.location)
        if extensible:
            for sig, fn in now.items():
                if fn.pure and (sig not in prior or not prior[sig].pure):
                    self.report(owner + sig, "requires a new override", fn.location)

    def compare(self, old: Module, new: Module) -> None:
        lang = self.lang
        if lang in ("python", "java", "csharp"):
            default = (
                old.name.lower()
                if lang == "python"
                else naming.identifier(old.name).lower()
            )
            if (old.package or default) != (new.package or default):
                self.report(old.name, "changed package", Location())
        if (
            lang == "excel"
            and (old.excel_prefix or old.prefix).upper()
            != (new.excel_prefix or new.prefix).upper()
        ):
            self.report(old.name, "changed Excel prefix", Location())
        self.functions("", old.functions, new.functions)
        self.enums(old, new)
        self.classes(old, new)

    def enums(self, old: Module, new: Module) -> None:
        lang = self.lang
        enums = new.enum_map()
        for enum in old.enums:
            if not selected(enum.only, lang):
                continue
            replacement = enums.get(enum.qualname)
            if replacement is None or not selected(replacement.only, lang):
                self.report(enum.qualname, "removed", enum.location)
                continue
            if (enum.exposed_name, enum.underlying, enum.parent) != (
                replacement.exposed_name,
                replacement.underlying,
                replacement.parent,
            ):
                self.report(
                    enum.qualname,
                    "changed name, parent or underlying type",
                    replacement.location,
                )
            values = {v.name: v.value for v in replacement.values}
            for v in enum.values:
                if values.get(v.name) != v.value:
                    self.report(
                        f"{enum.qualname}::{v.name}",
                        "removed or renumbered",
                        replacement.location,
                    )

    def classes(self, old: Module, new: Module) -> None:
        lang = self.lang
        classes = new.class_map()
        for cls in old.classes:
            if not selected(cls.only, lang):
                continue
            name = cls.qualname
            other = classes.get(name)
            if other is None or not selected(other.only, lang):
                self.report(name, "removed", cls.location)
                continue
            if (cls.exposed_name, cls.kind, cls.value_kind, cls.exception_base) != (
                other.exposed_name,
                other.kind,
                other.value_kind,
                other.exception_base,
            ):
                self.report(name, "changed name or type mapping", other.location)
            if cls.extensible and not other.extensible:
                self.report(name, "no longer extensible", other.location)
            if not cls.abstract and other.abstract:
                self.report(name, "became abstract", other.location)
            if cls.default_constructible and not other.default_constructible:
                self.report(name, "lost default construction", other.location)
            if lang == "python" and cls.buffer and cls.buffer != other.buffer:
                self.report(name, "changed buffer layout", other.location)
            for base in cls.effective_bases:
                if base not in other.ancestors and base not in other.effective_bases:
                    self.report(name, f"lost base {base}", other.location)
            self.functions(
                name + "::", cls.all_functions(), other.all_functions(), cls.extensible
            )
            self.fields(cls, other)

    def fields(self, cls: Class, other: Class) -> None:
        name = cls.qualname
        lang = self.lang
        fields = {f.name: f for f in other.fields if selected(f.only, lang)}
        for field in cls.fields:
            if not selected(field.only, lang):
                continue
            where = name + "::" + field.name
            found = fields.get(field.name)
            if found is None:
                self.report(where, "removed", field.location)
            elif (field.exposed_name, field.type, field.static) != (
                found.exposed_name,
                found.type,
                found.static,
            ):
                self.report(where, "changed name, type or storage", found.location)
            elif found.readonly and not field.readonly:
                self.report(where, "became read-only", found.location)
