# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Turn a freshly parsed module into a resolved one.

* Enum names: ``X_enum`` -> ``X``, or ``X_type`` when that collides with a class.
* Overload suffixes for the C ABI (``fraction__date_date``).
* Inheritance (plan section 4.1): effective exposed bases, members copied from
  unexposed public bases, the transitive ancestor list (the cast table row), and
  whether each class takes part in an exposed class hierarchy.
"""

from __future__ import annotations

import copy

from xsigma_bind.model import naming
from xsigma_bind.model.api import Class, Function, Module, TypeIndex, TypeRef
from xsigma_bind.model.io import canonical_order
from xsigma_bind.model.lowering import fixed_field, signature


def _type_token(t: TypeRef) -> str:
    if t.category in ("record", "enum"):
        return t.name.split("::")[-1]
    if t.category in ("string", "string_view"):
        return "string"
    if t.category == "builtin":
        return t.base_cpp.replace("std::", "").replace(" ", "_")
    if t.args:
        return t.category + "_" + "_".join(_type_token(a) for a in t.args)
    return t.category


def overload_suffix(fn: Function) -> str:
    return "_".join(_type_token(p.type) for p in fn.params) or "void"


def _assign_suffixes(functions: list[Function]) -> None:
    groups: dict[str, list[Function]] = {}
    for fn in functions:
        if fn.override_only:
            continue
        groups.setdefault(fn.exposed_name, []).append(fn)
    for group in groups.values():
        used: dict[str, int] = {}
        for fn in group:
            suffix = overload_suffix(fn) + (
                "_const"
                if fn.const
                and any(
                    g is not fn and overload_suffix(g) == overload_suffix(fn)
                    for g in group
                )
                else ""
            )
            n = used.get(suffix, 0)
            used[suffix] = n + 1
            fn.overload_suffix = suffix if n == 0 else f"{suffix}_{n}"


def _name_enums(module: Module) -> None:
    taken = {naming.pascal(c.exposed_name) for c in module.classes}
    for enum in module.enums:
        if enum.exposed_name:
            continue
        base = naming.enum_base_name(enum.name)
        enum.exposed_name = base + "_type" if naming.pascal(base) in taken else base


def _copy_inherited(
    cls: Class, support: dict[str, Class], index: TypeIndex, done: set[str]
) -> None:
    """Find the effective exposed bases of ``cls``, and copy the members of its unexposed bases
    into it, as C++ name lookup would find them: a name declared in the class hides the same
    name in every base. A virtual method that is hidden, or whose base is not public, is only
    kept for the classes that forward virtual calls to scripts."""
    if cls.qualname in done:
        return
    done.add(cls.qualname)
    hidden_names = (
        {m.name for m in cls.methods}
        | set(cls.using_names)
        | {f.name for f in cls.fields}
    )
    found: set[str] = set()
    for base in cls.bases:
        public = base.access == "public"
        source = index.classes.get(base.name)
        if source is not None:
            base.exposed = True
            if public:
                cls.effective_bases.append(base.name)
                continue
        else:
            source = support.get(base.name)
            if source is None:
                continue
            _copy_inherited(source, support, index, done)
            if public:
                cls.effective_bases += [
                    b for b in source.effective_bases if b not in cls.effective_bases
                ]
        own = {signature(m) for m in cls.methods}
        for m in source.methods:
            visible = public and not m.override_only and m.name not in hidden_names
            if signature(m) in own or not (visible or m.virtual):
                continue
            cm = copy.deepcopy(m)
            cm.inherited_from = cm.inherited_from or source.qualname
            cm.override_only = not visible
            cls.methods.append(cm)
            found.add(m.name)
        for f in source.fields:
            if (
                public
                and f.name not in hidden_names
                and all(f.name != g.name for g in cls.fields)
            ):
                cls.fields.append(copy.deepcopy(f))
                found.add(f.name)
        cls.polymorphic = cls.polymorphic or source.polymorphic
        hidden_names |= found


def resolve(
    module: Module,
    support: dict[str, Class] | None = None,
    imported: list[Module] | None = None,
) -> TypeIndex:
    support = support or {}
    canonical_order(module)
    _name_enums(module)
    index = TypeIndex(module, imported or [])

    done: set[str] = set()
    for cls in module.classes:
        _copy_inherited(cls, support, index, done)

    def ancestors(name: str, stack: tuple[str, ...] = ()) -> list[str]:
        cls = index.classes.get(name)
        if cls is None or name in stack:
            return []
        out: list[str] = []
        for b in cls.effective_bases:
            for a in [b, *ancestors(b, (*stack, name))]:
                if a not in out:
                    out.append(a)
        return out

    derived_of: set[str] = set()
    for cls in module.classes:
        cls.ancestors = ancestors(cls.qualname)
        derived_of.update(cls.ancestors)
        for a in cls.ancestors:
            base = index.classes.get(a)
            if base is not None and base.polymorphic:
                cls.polymorphic = True
    for cls in module.classes:
        cls.in_hierarchy = bool(cls.ancestors) or cls.qualname in derived_of

        for f in cls.fields:
            f.readonly = f.readonly or fixed_field(f.type, index)

    for cls in module.classes:
        _assign_suffixes(cls.constructors)
        _assign_suffixes(cls.methods)
    _assign_suffixes(module.functions)
    return index
