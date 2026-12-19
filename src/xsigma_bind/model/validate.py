# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Build-time checks (plan sections 2.5, 4.1 and 4.2).

These checks are what keep the bindings in sync with the C++ API: an exposed member
that starts using a type the bindings cannot represent fails the build with the
annotation to add, instead of silently disappearing from one language.
"""

from __future__ import annotations

from xsigma_bind import plugins
from xsigma_bind.diagnostics import Diagnostic, DiagnosticSink
from xsigma_bind.model import naming
from xsigma_bind.model.api import Class, Function, Location, Module, TypeIndex, TypeRef
from xsigma_bind.model.excel import plan_excel
from xsigma_bind.model.lowering import (
    crossing_problem,
    field_problem,
    selected,
    unknown_type,
    virtual_problem,
    virtuals,
)
from xsigma_bind.model.registry import keeps_script_object, registrations

#: Pure-virtual methods beyond which a script subclass becomes tedious to write.
MAX_PURE_VIRTUALS = 3


def check_type(
    t: TypeRef,
    where: str,
    loc: Location,
    index: TypeIndex,
    prefix: str,
    sink: DiagnosticSink,
) -> None:
    hide = f"{prefix}_HIDE the member"
    for x in t.walk():
        if x.category == "unsupported":
            if x.reason == "auto return type":
                sink.error(
                    f"{where} has an `auto` return type",
                    loc.file,
                    loc.line,
                    hint=f"declare a concrete return type, or {hide}",
                )
            else:
                sink.error(
                    f"{where} uses {x.cpp}: {x.reason}", loc.file, loc.line, hint=hide
                )
            return
        if (
            x.category in ("record", "enum")
            and x.name not in index.classes
            and x.name not in index.enums
        ):
            if x.name.startswith("std::"):
                sink.error(
                    f"{where} uses {x.name}, which the bindings do not support",
                    loc.file,
                    loc.line,
                    hint=hide,
                )
            else:
                short = x.name.split("::")[-1]
                sink.error(
                    f"{where} uses {short}, which is not exposed",
                    loc.file,
                    loc.line,
                    hint=f"mark {x.name} {prefix}_EXPOSE or {hide}",
                )
            return
        if x.category == "record" and x.ref == "pointer":
            target = index.classes.get(x.name)
            if target is not None and target.kind == "value":
                sink.error(
                    f"{where} takes a pointer to VALUE type {x.name}",
                    loc.file,
                    loc.line,
                    hint="pass it by value or const reference",
                )
                return


def _check_function(
    fn: Function, owner: str, index: TypeIndex, prefix: str, sink: DiagnosticSink
) -> None:
    where = f"{owner}::{fn.name}" if owner else fn.qualname or fn.name
    for p in fn.params:
        check_type(p.type, where, fn.location, index, prefix, sink)
    if fn.kind != "constructor":
        check_type(fn.returns, where, fn.location, index, prefix, sink)


def _check_python(module: Module, index: TypeIndex, sink: DiagnosticSink) -> None:
    """Types that Python cannot pass or get (the other languages are checked by the C ABI)."""
    prefix = module.prefix

    def report(why: str, t: TypeRef, where: str, loc: Location) -> None:
        if why:
            sink.error(
                f"{where} cannot be used from Python: {t.cpp}: {why}",
                loc.file,
                loc.line,
                hint="return the result, pass const references or objects, or "
                f"{prefix}_HIDE the member",
            )

    functions = [("", fn) for fn in module.functions]
    for cls in module.classes:
        if cls.kind != "handle" or not selected(cls.only, "python"):
            continue
        functions += [
            (cls.qualname, fn)
            for fn in cls.all_functions()
            if not fn.override_only
            and (fn.kind == "constructor" or fn.name != "operator<=>")
        ]
        for f in cls.fields:
            if selected(f.only, "python") and not unknown_type(f.type, index):
                report(
                    field_problem(f, index, "python"),
                    f.type,
                    f"{cls.qualname}::{f.name}",
                    f.location,
                )
    for owner, fn in functions:
        if not selected(fn.only, "python"):
            continue
        where = f"{owner}::{fn.name}" if owner else fn.qualname or fn.name
        types = [(p.type, False) for p in fn.params]
        if fn.kind != "constructor":
            types.append((fn.returns, True))
        if any(unknown_type(t, index) for t, _ in types):
            continue  # already reported
        why, bad = next(
            (
                (w, t)
                for t, result in types
                if (w := crossing_problem(t, result, index, "python"))
            ),
            ("", fn.returns),
        )
        report(why, bad, where, fn.location)


def _check_module_names(module: Module, sink: DiagnosticSink) -> None:
    """Namespaces do not exist outside C++, so a name is used once per module."""
    taken: dict[tuple[str, str], list[tuple[str, list[str]]]] = {}

    def take(
        parent: str, name: str, qualname: str, only: list[str], loc: Location
    ) -> None:
        for other, languages in taken.setdefault((parent, name), []):
            if other != qualname and (
                not only or not languages or set(only) & set(languages)
            ):
                sink.error(
                    f"{qualname} and {other} both bind as {name}",
                    loc.file,
                    loc.line,
                    hint=f'rename one with {module.prefix}_NAME("...")',
                )
                return
        taken[parent, name].append((qualname, only))

    classes = {c.qualname for c in module.classes}

    def parent_of(qualname: str) -> str:
        scope = qualname.rpartition("::")[0]
        return scope if scope in classes else ""

    for cls in module.classes:
        if cls.kind != "value":
            take(
                parent_of(cls.qualname),
                naming.pascal(cls.exposed_name),
                cls.qualname,
                cls.only,
                cls.location,
            )
    for enum in module.enums:
        take(
            enum.parent or "",
            naming.pascal(enum.exposed_name),
            enum.qualname,
            enum.only,
            enum.location,
        )
    for fn in module.functions:
        if not fn.name.startswith("operator"):
            take("", fn.exposed_name, fn.qualname, fn.only, fn.location)


def _check_value_class(cls: Class, sink: DiagnosticSink, prefix: str) -> None:
    kinds = plugins.value_kinds()
    kind = kinds.get(cls.value_kind or "")
    if kind is None:
        sink.error(
            f"{cls.qualname} uses unknown value kind '{cls.value_kind}'",
            cls.location.file,
            cls.location.line,
            hint=f"use one of {', '.join(sorted(kinds))}, or install a plugin that "
            "registers it under xsigma_bind.value_kinds",
        )
        return
    missing = kind.missing(cls)
    if missing:
        sink.error(
            f"{cls.qualname} is {prefix}_VALUE({kind.name}) but lacks: "
            + "; ".join(missing),
            cls.location.file,
            cls.location.line,
            hint="add the members, or choose another value kind",
        )
    lost = kind.lossy(cls)
    if lost:
        sink.warning(
            f"{cls.qualname} carries {lost}, which {prefix}_VALUE({kind.name}) drops "
            "when C++ returns it to a script",
            cls.location.file,
            cls.location.line,
            hint="return values without it, or expose the class as a handle",
        )


def _check_registries(
    cls: Class, index: TypeIndex, sink: DiagnosticSink, prefix: str
) -> None:
    for r in registrations(cls):
        fn = r.register
        if r.unregister is None and keeps_script_object(fn, index):
            sink.warning(
                f"{cls.qualname}::{fn.name} can keep objects implemented in a script, but "
                f"there is no un{fn.name} to release them; they stay in memory until the "
                "process ends",
                fn.location.file,
                fn.location.line,
                hint=f"add `static void un{fn.name}({fn.params[0].type.cpp} "
                f"{fn.params[0].name});`, or {prefix}_HIDE the member",
            )


def _check_extensible(
    cls: Class,
    index: TypeIndex,
    sink: DiagnosticSink,
    prefix: str,
    languages: tuple[str, ...],
) -> None:
    loc = cls.location
    inherited = [index.classes[a] for a in cls.ancestors if a in index.classes]
    if not any(c.has_virtual_destructor for c in (cls, *inherited)):
        sink.error(
            f"EXTENSIBLE class {cls.qualname} needs a virtual destructor",
            loc.file,
            loc.line,
            hint=f"add `virtual ~{cls.name}();`",
        )
    if cls.final:
        sink.error(f"EXTENSIBLE class {cls.qualname} is final", loc.file, loc.line)
    if not virtuals(cls, index):
        sink.warning(
            f"EXTENSIBLE class {cls.qualname} has no virtual methods to override",
            loc.file,
            loc.line,
        )
    pure = [m.name for m in cls.methods if m.pure]
    if len(pure) > MAX_PURE_VIRTUALS:
        sink.warning(
            f"EXTENSIBLE class {cls.qualname} has {len(pure)} pure-virtual methods "
            f"({', '.join(pure)}); script subclasses must implement all of them",
            loc.file,
            loc.line,
            hint="add a C++ adapter base that implements most of them in terms of one or two",
        )
    for m, owner in virtuals(cls, index):
        bound = [x for x in languages if selected(cls.only, x) and x != "excel"]
        why = next((w for w in (virtual_problem(m, index, x) for x in bound) if w), "")
        if why and m.pure:
            sink.error(
                f"a script cannot implement {owner}::{m.name}, which EXTENSIBLE class "
                f"{cls.qualname} needs: {why}",
                m.location.file,
                m.location.line,
                hint="change the type, give the method an implementation, or remove "
                f"{prefix}_EXTENSIBLE",
            )
            continue
        if m.noexcept and not why:
            sink.warning(
                f"{owner}::{m.name} is noexcept, but scripts can override it through "
                f"EXTENSIBLE class {cls.qualname}: an error in the script ends the process",
                m.location.file,
                m.location.line,
                hint="remove noexcept, or declare the method final",
            )


def _public_methods(
    name: str, index: TypeIndex, seen: set[str] | None = None
) -> dict[str, tuple[str, Location]]:
    """Script-callable method names of a class and its ancestors -> (declaring class, location)."""
    seen = seen or set()
    cls = index.classes.get(name)
    if cls is None or name in seen:
        return {}
    seen.add(name)
    out: dict[str, tuple[str, Location]] = {}
    for b in cls.effective_bases:
        for k, v in _public_methods(b, index, seen).items():
            out.setdefault(k, v)
    for m in cls.methods:
        if not m.override_only and m.kind in ("method", "static"):
            out[m.exposed_name] = (m.inherited_from or cls.qualname, m.location)
    return out


def _check_name_conflicts(
    cls: Class, index: TypeIndex, sink: DiagnosticSink, prefix: str
) -> None:
    if len(cls.effective_bases) < 2:
        return
    own = {m.exposed_name for m in cls.methods} | set(cls.using_names)
    origin: dict[str, tuple[str, Location]] = {}
    for base in cls.effective_bases:
        for name, (decl, loc) in _public_methods(base, index).items():
            if name in own:
                continue
            if name in origin and origin[name][0] != decl:
                first = origin[name]
                sink.error(
                    f"{cls.qualname} inherits '{name}' from both {first[0]} and {decl}",
                    cls.location.file,
                    cls.location.line,
                    hint=f"add `using {first[0].split('::')[-1]}::{name};` to {cls.name}, "
                    f"rename one with {prefix}_NAME(...), or {prefix}_HIDE it",
                    related=(
                        f"{first[1]}: first declared here",
                        f"{loc}: also declared here",
                    ),
                )
            origin.setdefault(name, (decl, loc))


def _subobject_count(derived: str, target: str, index: TypeIndex) -> int:
    """How many ``target`` subobjects a ``derived`` object holds (C++ [class.mi])."""

    def bases(name: str) -> list[tuple[str, bool]]:
        cls = index.classes.get(name)
        return [(b.name, b.virtual) for b in cls.bases] if cls else []

    def nonvirtual_count(name: str) -> int:
        return (1 if name == target else 0) + sum(
            nonvirtual_count(b) for b, virtual in bases(name) if not virtual
        )

    def virtual_bases(name: str, acc: set[str]) -> set[str]:
        for b, virtual in bases(name):
            if virtual:
                acc.add(b)
            virtual_bases(b, acc)
        return acc

    direct = sum(nonvirtual_count(b) for b, virtual in bases(derived) if not virtual)
    return direct + sum(nonvirtual_count(v) for v in virtual_bases(derived, set()))


def _check_diamonds(
    cls: Class, index: TypeIndex, sink: DiagnosticSink, prefix: str
) -> None:
    for anc in cls.ancestors:
        n = _subobject_count(cls.qualname, anc, index)
        if n > 1:
            sink.error(
                f"{cls.qualname} contains {n} {anc} subobjects (non-virtual diamond); the "
                f"conversion to {anc.split('::')[-1]} is ambiguous",
                cls.location.file,
                cls.location.line,
                hint=f"inherit {anc.split('::')[-1]} virtually, or make one path a "
                f"non-exposed or non-public base",
            )


def validate(
    module: Module, index: TypeIndex, languages: tuple[str, ...] = ("python",)
) -> list[Diagnostic]:
    sink = DiagnosticSink()
    prefix = module.prefix
    _check_module_names(module, sink)
    for cls in module.classes:
        if cls.buffer is not None and (
            cls.kind != "handle" or cls.buffer not in ("row_major", "column_major")
        ):
            sink.error(
                f"{cls.qualname} cannot export a dense matrix buffer "
                f"with kind '{cls.kind}' and layout '{cls.buffer}'",
                cls.location.file,
                cls.location.line,
                hint=f"use {prefix}_BUFFER(row_major) or {prefix}_BUFFER(column_major) "
                "on a handle class with stable storage",
            )
        if cls.kind == "value":
            _check_value_class(cls, sink, prefix)
        if cls.kind != "handle":
            continue
        for fn in cls.all_functions():
            if (
                not fn.override_only
            ):  # the others are checked where a script overrides them
                _check_function(fn, cls.qualname, index, prefix, sink)
        for f in cls.fields:
            check_type(
                f.type, f"{cls.qualname}::{f.name}", f.location, index, prefix, sink
            )
        if cls.extensible:
            _check_extensible(cls, index, sink, prefix, languages)
        _check_registries(cls, index, sink, prefix)
        _check_name_conflicts(cls, index, sink, prefix)
        _check_diamonds(cls, index, sink, prefix)
    for fn in module.functions:
        _check_function(fn, "", index, prefix, sink)
    if "python" in languages:
        _check_python(module, index, sink)
    if "excel" in languages:
        plan_excel(module, index, sink)
    for validator in plugins.validators():
        sink.extend(validator(module, index))
    return sink.items
