# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""The Python package as a script sees it, for ``xbind docs``.

It follows the choices of the generator in ``__init__.py`` (names, properties, operators,
constructors from text) by calling the same helpers, so that the reference names what the
package defines.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable
from dataclasses import replace

from xbind import plugins
from xbind.backends.python import (
    _BINARY,
    _CASTERS,
    _UNARY,
    _for_python,
    _Generator,
    _is_getter,
    _pyarg,
    package_name,
)
from xbind.model import naming
from xbind.model.api import Class, Doc, Function, TypeRef
from xbind.model.lowering import exception_mapping, ordered_classes
from xbind.model.value_kinds import FLOATING, has_invalid
from xbind.reference import (
    Entry,
    Member,
    Reference,
    RefParam,
    cpp_name,
    exception_table,
)


def python_exception(cls: Class) -> str:
    """The Python exception that a C++ exception class derives from (``ValueError``)."""
    return exception_mapping(cls).python.removeprefix("PyExc_")


#: How a script writes a call of each special method.
_USES = {
    "__eq__": "a == b",
    "__ne__": "a != b",
    "__lt__": "a < b",
    "__le__": "a <= b",
    "__gt__": "a > b",
    "__ge__": "a >= b",
    "__add__": "a + b",
    "__sub__": "a - b",
    "__mul__": "a * b",
    "__truediv__": "a / b",
    "__mod__": "a % b",
    "__iadd__": "a += b",
    "__isub__": "a -= b",
    "__imul__": "a *= b",
    "__itruediv__": "a /= b",
    "__getitem__": "a[i]",
    "__neg__": "-a",
    "__pos__": "+a",
    "__invert__": "~a",
    "__call__": "a(...)",
}


def union(hints: Iterable[str]) -> str:
    """``A | B`` of type hints, which may be unions themselves; None comes last."""

    def members(hint: ast.expr) -> list[str]:
        if isinstance(hint, ast.BinOp):
            return members(hint.left) + members(hint.right)
        return [ast.unparse(hint)]

    names = dict.fromkeys(
        name for hint in hints for name in members(ast.parse(hint, mode="eval").body)
    )
    return " | ".join(sorted(names, key=lambda name: name == "None"))


class _Reference:
    def __init__(self, gen: _Generator) -> None:
        self.gen = gen
        self.module = gen.module
        self.index = gen.index

    # ------------------------------------------------------------- types
    def path(self, qualname: str) -> str:
        """Python name of a class or enum: nested ones through their class, imported ones
        through their package."""
        parent = qualname.rsplit("::", 1)[0] if "::" in qualname else ""
        name = self.gen.py_names[qualname]
        if parent in self.index.classes:
            return f"{self.path(parent)}.{name}"
        owner = self.index.owner[qualname]
        return name if owner is self.module else f"{package_name(owner)}.{name}"

    def type(self, t: TypeRef) -> str:
        c = t.category
        if c == "void":
            return "None"
        if c == "builtin":
            cpp = t.base_cpp
            return "bool" if cpp == "bool" else "float" if cpp in FLOATING else "int"
        if c in ("string", "string_view"):
            return "str"
        if c == "enum":
            return self.path(t.name)
        if c == "record":
            cls = self.index.classes.get(t.name)
            if cls is not None and cls.kind == "value":
                kind = plugins.value_kinds().get(cls.value_kind or "")
                caster = _CASTERS.get(kind.wire) if kind else None
                native = caster.type_hint if caster else "object"
                return f"{native} | None" if has_invalid(cls) else native
            return self.path(t.name) if t.name in self.index.classes else "object"
        if c == "shared_ptr":
            return self.type(t.args[0])
        if c == "optional":
            inner = self.type(t.args[0])
            return inner if inner.endswith("| None") else f"{inner} | None"
        if c in ("vector", "span"):
            return f"list[{self.type(t.args[0])}]"
        if c == "map":
            return f"dict[{self.type(t.args[0])}, {self.type(t.args[1])}]"
        if c == "tuple":
            return f"tuple[{', '.join(self.type(a) for a in t.args)}]"
        if c == "variant":
            return union(self.type(a) for a in t.args)
        if c == "function":
            ret, *args = t.args
            return (
                f"Callable[[{', '.join(self.type(a) for a in args)}], {self.type(ret)}]"
            )
        return "object"

    # ------------------------------------------------------------- members
    def params(
        self, fn: Function, skip_self: bool = False
    ) -> tuple[str, list[RefParam]]:
        text, refs = [], []
        for p in fn.params:
            name = _pyarg(p.name)
            kind = self.type(p.type)
            if p.nullable and not kind.endswith("| None"):
                kind += " | None"
            optional = p.default is not None or p.default_opaque
            text.append(f"{name}: {kind}" + (" = ..." if optional else ""))
            refs.append(
                RefParam(
                    name,
                    kind,
                    fn.doc.params.get(p.name, ""),
                    p.default_spelling or (p.default or ""),
                )
            )
        if not skip_self:
            text.insert(0, "self")
        return ", ".join(text), refs

    def function(
        self, kind: str, name: str, fn: Function, static: bool = False
    ) -> Member:
        args, refs = self.params(fn, skip_self=static or kind == "function")
        returns = self.type(fn.returns)
        head = "@staticmethod\n" if static else ""
        return Member(
            kind,
            name,
            f"{head}def {name}({args}) -> {returns}",
            fn.doc,
            refs,
            "" if returns == "None" else returns,
            cpp_name(fn),
        )

    def constructors(self, cls: Class) -> list[Member]:
        py = self.path(cls.qualname)
        out = []
        if not cls.abstract or cls.extensible:
            for ctor in cls.constructors:
                if not _for_python(ctor.only):
                    continue
                args, refs = self.params(ctor, skip_self=True)
                notes = (
                    ["Only for a subclass written in Python."]
                    if ctor.access == "protected" or cls.abstract
                    else []
                )
                out.append(
                    Member(
                        "constructor",
                        py,
                        f"{py}({args})",
                        ctor.doc,
                        refs,
                        "",
                        ctor.name,
                        notes,
                    )
                )
        for m in self.gen.text_factories(cls):
            args, refs = self.params(m, skip_self=True)
            readonly = m.returns.category == "shared_ptr" and m.returns.args[0].const
            notes = [f"Calls `{self.gen.py_names[cls.qualname]}.{m.exposed_name}`."]
            if readonly:
                notes.append("The object is read-only: changing it raises `TypeError`.")
            out.append(
                Member(
                    "constructor",
                    py,
                    f"{py}({args})",
                    Doc(brief=m.doc.brief, text=m.doc.text, params=m.doc.params),
                    refs,
                    "",
                    m.name,
                    notes,
                )
            )
        return out

    def members(self, cls: Class) -> list[Member]:
        out = self.constructors(cls)
        methods = [
            m for m in cls.methods if not m.override_only and _for_python(m.only)
        ]
        setters = {
            m.name: m
            for m in methods
            if m.name.startswith("set_") and len(m.params) == 1
        }
        used: set[str] = set()
        for m in methods:
            if m.kind == "operator" or not _is_getter(m):
                continue
            setter = setters.get("set_" + m.name)
            if setter is not None:
                used.add(setter.name)
            kind = self.type(m.returns)
            out.append(
                Member(
                    "property",
                    m.exposed_name,
                    f"{m.exposed_name}: {kind}",
                    m.doc,
                    returns=kind,
                    cpp=m.name,
                    notes=[] if setter else ["Read-only."],
                )
            )
        for m in methods:
            if m.kind == "operator":
                sym = naming.operator_symbol(m.name) or ""
                dunder = (
                    "__call__"
                    if sym == "()"
                    else _UNARY.get(sym)
                    if not m.params
                    else _BINARY.get(sym)
                )
                if dunder is None or sym == "<=>":
                    continue
                member = self.function("operator", dunder, m)
                member.notes.append(f"Used as `{_USES.get(dunder, dunder)}`.")
                out.append(member)
                continue
            if _is_getter(m) or m.name in used:
                continue
            member = self.function(
                "static" if m.kind == "static" else "method",
                m.exposed_name,
                m,
                static=m.kind == "static",
            )
            if m.name == "to_string" and m.kind == "method" and not m.params:
                member.notes.append("`str(x)` and `repr(x)` call it.")
            if m.name == "hash" and m.kind == "method" and not m.params:
                member.notes.append("`hash(x)` calls it.")
            out.append(member)
        for f in cls.fields:
            if not _for_python(f.only):
                continue
            name = naming.strip_member_suffix(f.exposed_name)
            kind = self.type(f.type)
            notes = ["Read-only."] if f.readonly else []
            if f.static:
                notes.append("Belongs to the class.")
            if f.type.category == "vector" and not f.readonly:
                notes.append("Changing the list changes the C++ object.")
            out.append(
                Member(
                    "field",
                    name,
                    f"{name}: {kind}",
                    f.doc,
                    returns=kind,
                    cpp=f.name,
                    notes=notes,
                )
            )
        for fn in self.module.functions:
            if fn.name.startswith("operator") and fn.params and _for_python(fn.only):
                owner = self.gen.handle_class(fn.params[0].type)
                if owner is None or owner.qualname != cls.qualname:
                    continue
                sym = naming.operator_symbol(fn.name) or ""
                dunder = _UNARY.get(sym) if len(fn.params) == 1 else _BINARY.get(sym)
                if dunder is not None:
                    # The first operand is already the bound method's self.
                    method = replace(fn, params=fn.params[1:])
                    member = self.function("operator", dunder, method)
                    member.notes.append(f"Used as `{_USES.get(dunder, dunder)}`.")
                    out.append(member)
        return out

    def class_entry(self, cls: Class) -> Entry:
        py = self.path(cls.qualname)
        bases = [self.path(b) for b in cls.effective_bases if b in self.index.classes]
        notes = []
        if cls.extensible:
            notes.append(
                "Subclass it: C++ calls the methods that the Python subclass overrides."
            )
        if cls.abstract and cls.extensible:
            notes.append("Abstract: only a subclass can be instantiated.")
        keywords = {k["cls"] for k in self.gen.keyword_classes()}
        if (
            self.gen.py_names[cls.qualname] in keywords
            and self.path(cls.qualname) == py
        ):
            notes.append(
                "Takes its writable fields as keywords: `Name(field=value, ...)`."
            )
        return Entry(
            "class",
            py,
            cls.qualname,
            f"class {py}({', '.join(bases)})" if bases else f"class {py}",
            cls.doc,
            self.members(cls),
            notes,
            cls.location,
        )

    def run(self) -> Reference:
        entries = [self.class_entry(c) for c in ordered_classes(self.module, "python")]
        for cls in self.module.classes:
            if cls.kind != "exception" or not _for_python(cls.only):
                continue
            base = next(
                (a for a in cls.ancestors if self.index.classes[a].kind == "exception"),
                "",
            )
            parent = self.path(base) if base else python_exception(cls)
            name = self.path(cls.qualname)
            entries.append(
                Entry(
                    "exception",
                    name,
                    cls.qualname,
                    f"class {name}({parent})",
                    cls.doc,
                    location=cls.location,
                )
            )
        for enum in self.module.enums:
            if not _for_python(enum.only):
                continue
            name = self.path(enum.qualname)
            entries.append(
                Entry(
                    "enum",
                    name,
                    enum.qualname,
                    f"class {name}(enum.Enum)",
                    enum.doc,
                    [
                        Member(
                            "value",
                            v.name,
                            f"{name}.{v.name}  # {v.value}",
                            Doc(brief=v.doc),
                        )
                        for v in enum.values
                    ],
                    location=enum.location,
                )
            )
        free = [
            self.function("function", fn.exposed_name, fn)
            for fn in self.module.functions
            if _for_python(fn.only) and not fn.name.startswith("operator")
        ]
        package = package_name(self.module)
        if free:
            entries.append(Entry("functions", package, "", members=free))
        sample = next(
            (
                e
                for e in entries
                if e.kind == "class"
                and any(
                    m.kind == "constructor" and not m.params and not m.notes
                    for m in e.members
                )
            ),
            None,
        )
        example = [f"import {package}", ""]
        if sample is not None:
            example.append(f"value = {package}.{sample.name}()")
            prop = next(
                (
                    m
                    for m in sample.members
                    if m.kind in ("property", "method") and not m.params
                ),
                None,
            )
            if prop is not None:
                call = "" if prop.kind == "property" else "()"
                example.append(f"print(value.{prop.name}{call})")
        return Reference(
            "python",
            "Python",
            "python",
            usage=[
                f"`import {package}`. The package checks, when it is imported, that the "
                "packages it uses were built from the same headers and by the same compiler; "
                "if not, it raises `ImportError` and says which.",
                "Objects are shared with C++ and freed when neither side uses them. Changing "
                "an object that C++ returned as `const` raises `TypeError`. A parameter "
                "shown as `= ...` may be left out; C++ then uses its default.",
                "Where a date is expected, a `datetime.date`, an Excel date serial or, when "
                "the C++ type parses text, a string is accepted; dates come back as "
                "`datetime.date`.",
                exception_table("Python", lambda m: m.python.removeprefix("PyExc_")),
            ],
            example="\n".join(example),
            entries=entries,
        )


def reference(gen: _Generator) -> Reference:
    return _Reference(gen).run()
