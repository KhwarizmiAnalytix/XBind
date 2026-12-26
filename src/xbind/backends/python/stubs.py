# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""``__init__.pyi``: the generated package's types, for type checkers and IDEs.

The stub declares what ``__init__.py`` and the extension module define, with the choices
of the generator (names, properties, operators, constructors from text, keyword
constructors). Arguments accept what the converters accept (a date also takes an Excel
serial, a list any sequence); results are the types the converters return.

Methods that ``bindings/extensions/python/<class>.py`` adds at run time are unknown to the
model: declare them in ``bindings/extensions/python/<class>.pyi``, whose lines go into the
class body.
"""

from __future__ import annotations

import keyword
from dataclasses import dataclass, field
from pathlib import Path

from xbind import __version__, plugins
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
from xbind.backends.python.reference import _Reference, python_exception, union
from xbind.model import naming
from xbind.model.api import Class, Doc, Enum, Function, TypeRef
from xbind.model.docs import docstring
from xbind.model.lowering import ordered_classes
from xbind.model.value_kinds import accepts_date_text, has_invalid

#: Comparisons that any object supports: the stub must accept ``object`` like
#: ``object.__eq__``, or type checkers report an incompatible override.
_ANY_OTHER = {"__eq__", "__ne__"}


@dataclass
class _Def:
    """One ``def`` (or attribute) of a scope; defs of the same name are overloads."""

    name: str
    lines: list[str]
    static: bool = False

    def params(self) -> str:
        line = next((x for x in self.lines if x.startswith("def ")), "")
        return line.partition("(")[2].rpartition(")")[0]


@dataclass
class _Scope:
    defs: list[_Def] = field(default_factory=list)

    def add(self, name: str, lines: list[str], static: bool = False) -> None:
        # Two C++ overloads can be one Python signature (a constructor and a from_string
        # constructor from the same text, std::string and std::string_view): type checkers
        # refuse an overload that can never be chosen.
        if any(d.name == name and d.lines == lines for d in self.defs):
            return
        self.defs.append(_Def(name, lines, static))

    def signatures(self) -> dict[str, list[str]]:
        """Parameter lists of each name, in order."""
        out: dict[str, list[str]] = {}
        for d in self.defs:
            out.setdefault(d.name, []).append(d.params())
        return out

    def follow(self, base: dict[str, list[str]]) -> None:
        """Put the overloads of a name in the order of the base class that has it, as type
        checkers require of an override; overloads the base lacks come after."""
        for name, order in base.items():
            group = [d for d in self.defs if d.name == name]
            if len(group) < 2:
                continue

            def rank(d: _Def, order: list[str] = order) -> int:
                sig = d.params()
                return order.index(sig) if sig in order else len(order)

            ordered = iter(sorted(group, key=rank))
            self.defs = [next(ordered) if d.name == name else d for d in self.defs]

    def render(self, pad: str) -> list[str]:
        counts: dict[str, int] = {}
        for d in self.defs:
            counts[d.name] = counts.get(d.name, 0) + 1
        out: list[str] = []
        for name in dict.fromkeys(d.name for d in self.defs):
            group = [d for d in self.defs if d.name == name]
            if keyword.iskeyword(name):
                # Bound under this name, but a stub cannot declare it.
                out.append(
                    f'{pad}# {name}: a Python keyword; call it with getattr(x, "{name}")'
                )
                continue
            for d in group:
                head = []
                if counts[name] > 1 and d.lines[0].startswith(
                    ("def ", "@staticmethod")
                ):
                    head.append("@overload")
                out += [pad + x if x else x for x in [*head, *d.lines]]
        return out


def _docstring(doc: Doc, pad: str) -> list[str]:
    text = docstring(doc).replace("\\", "\\\\").replace('"""', '\\"\\"\\"')
    if not text:
        return []
    lines = text.splitlines()
    if len(lines) == 1:
        return [f'{pad}"""{lines[0]}"""']
    return [
        f'{pad}"""{lines[0]}',
        *(f"{pad}{x}" if x else x for x in lines[1:]),
        f'{pad}"""',
    ]


class _Stub:
    def __init__(
        self, gen: _Generator, extensions: Path | None, public: list[str]
    ) -> None:
        self.gen = gen
        self.ref = _Reference(gen)
        self.module = gen.module
        self.index = gen.index
        self.extensions = extensions
        self.needs: set[str] = set()
        #: The names of ``__init__.py``'s ``__all__``.
        self.public = public
        #: Local classes declared inside the class that encloses them in C++.
        self.nested: dict[str, list[Class]] = {}
        #: Parameter lists of each method of a class, for the overrides in derived ones.
        self.declared: dict[str, dict[str, list[str]]] = {}

    # ------------------------------------------------------------- types
    def result(self, t: TypeRef) -> str:
        text = self.ref.type(t)
        self.note(text)
        return text

    def argument(self, t: TypeRef) -> str:
        """What a parameter of type ``t`` accepts."""
        c = t.category
        if c == "record":
            cls = self.index.classes.get(t.name)
            if cls is not None and cls.kind == "value":
                kind = plugins.value_kinds().get(cls.value_kind or "")
                caster = _CASTERS.get(kind.wire) if kind else None
                if caster is None:
                    return self.result(t)
                text = caster.argument_hint or caster.type_hint
                if accepts_date_text(cls):
                    text += " | str"
                if has_invalid(cls):
                    text += " | None"
                self.note(text)
                return text
        if c == "shared_ptr":
            return self.argument(t.args[0])
        if c == "optional":
            inner = self.argument(t.args[0])
            return inner if inner.endswith("| None") else f"{inner} | None"
        if c in ("vector", "span"):
            self.needs.add("Sequence")
            return f"Sequence[{self.argument(t.args[0])}]"
        if c == "map":
            return f"dict[{self.argument(t.args[0])}, {self.argument(t.args[1])}]"
        if c == "tuple":
            return f"tuple[{', '.join(self.argument(a) for a in t.args)}]"
        if c == "variant":
            return union(self.argument(a) for a in t.args)
        if c == "function":
            ret, *args = t.args
            self.needs.add("Callable")
            # Python receives the arguments from C++ and returns the result to it.
            inner = ", ".join(self.result(a) for a in args)
            return f"Callable[[{inner}], {self.argument(ret)}]"
        return self.result(t)

    def note(self, text: str) -> None:
        for name in ("Callable", "datetime"):
            if f"{name}[" in text or f"{name}." in text:
                self.needs.add(name)
        for mod in self.index.imported:
            if f"{package_name(mod)}." in text:
                self.needs.add("import " + package_name(mod))

    # ------------------------------------------------------------- members
    def params(self, fn: Function, first: int = 0) -> list[str]:
        out = []
        for p in fn.params[first:]:
            kind = self.argument(p.type)
            if p.nullable and not kind.endswith("| None"):
                kind += " | None"
            optional = p.default is not None or p.default_opaque
            out.append(f"{_pyarg(p.name)}: {kind}" + (" = ..." if optional else ""))
        return out

    def method(
        self,
        scope: _Scope,
        name: str,
        fn: Function,
        static: bool = False,
        first: int = 0,
        returns: str = "",
    ) -> None:
        args = self.params(fn, first)
        if name in _ANY_OTHER:
            args = ["other: object"]
        if not static:
            args.insert(0, "self")
        ret = returns or self.result(fn.returns)
        lines = ["@staticmethod"] if static else []
        lines.append(f"def {name}({', '.join(args)}) -> {ret}: ...")
        scope.add(name, lines, static)

    def attribute(self, scope: _Scope, name: str, t: TypeRef, writable: bool) -> None:
        """A field or property: an attribute when it reads and writes one type, else a
        property whose setter accepts more."""
        get, put = self.result(t), self.argument(t)
        if writable and get == put:
            scope.add(name, [f"{name}: {get}"])
            return
        lines = ["@property", f"def {name}(self) -> {get}: ..."]
        if writable:
            lines += [f"@{name}.setter", f"def {name}(self, value: {put}) -> None: ..."]
        scope.add(name, lines)

    def constructors(self, cls: Class, scope: _Scope) -> None:
        keyword = self.keyword_fields(cls)
        if keyword:
            args = ", ".join(f"{n}: {k} = ..." for n, k in keyword)
            scope.add("__init__", [f"def __init__(self, *, {args}) -> None: ..."])
        elif not cls.abstract or cls.extensible:
            for ctor in cls.constructors:
                if _for_python(ctor.only):
                    args = ", ".join(["self", *self.params(ctor)])
                    scope.add("__init__", [f"def __init__({args}) -> None: ..."])
        for m in self.gen.text_factories(cls):
            args = ", ".join(["self", *self.params(m)])
            scope.add("__init__", [f"def __init__({args}) -> None: ..."])

    def keyword_fields(self, cls: Class) -> list[tuple[str, str]]:
        """(name, type) of the keywords of a plain struct (``Bag(items=[1])``)."""
        names = {k["cls"] for k in self.gen.keyword_classes()}
        if self.gen.py_names[cls.qualname] not in names or cls.qualname not in {
            c.qualname for c in self.module.classes
        }:
            return []
        lineage = [
            self.index.classes[a]
            for a in reversed(cls.ancestors)
            if a in self.index.classes
        ]
        return [
            (naming.strip_member_suffix(f.exposed_name), self.argument(f.type))
            for c in [*lineage, cls]
            for f in c.fields
            if _for_python(f.only) and not f.static and not f.readonly
        ]

    def class_body(self, cls: Class) -> list[str]:
        scope = _Scope()
        self.constructors(cls, scope)
        methods = [
            m for m in cls.methods if not m.override_only and _for_python(m.only)
        ]
        names = {m.name for m in methods}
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
                put = self.argument(setter.params[0].type)
                get = self.result(m.returns)
                lines = ["@property", f"def {m.exposed_name}(self) -> {get}: ..."]
                lines += [
                    f"@{m.exposed_name}.setter",
                    f"def {m.exposed_name}(self, value: {put}) -> None: ...",
                ]
                scope.add(m.exposed_name, lines)
            else:
                self.attribute(scope, m.exposed_name, m.returns, writable=False)
        for f in cls.fields:
            if not _for_python(f.only):
                continue
            name = naming.strip_member_suffix(f.exposed_name)
            if f.static:
                self.needs.add("ClassVar")
                scope.add(name, [f"{name}: ClassVar[{self.result(f.type)}]"])
            else:
                self.attribute(scope, name, f.type, writable=not f.readonly)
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
                if dunder is not None and sym != "<=>":
                    self.method(scope, dunder, m)
                continue
            if _is_getter(m) or m.name in used:
                continue
            self.method(scope, m.exposed_name, m, static=m.kind == "static")
            if m.name == "hash" and m.kind == "method" and not m.params:
                scope.add("__hash__", ["def __hash__(self) -> int: ..."])
        if "operator<=>" in names:
            py = self.ref.path(cls.qualname)
            for op, dunder in (
                ("<", "__lt__"),
                ("<=", "__le__"),
                (">", "__gt__"),
                (">=", "__ge__"),
            ):
                if f"operator{op}" not in names:
                    scope.add(dunder, [f"def {dunder}(self, other: {py}) -> bool: ..."])
        for fn in self.module.functions:
            if fn.name.startswith("operator") and fn.params and _for_python(fn.only):
                owner = self.gen.handle_class(fn.params[0].type)
                if owner is None or owner.qualname != cls.qualname:
                    continue
                sym = naming.operator_symbol(fn.name) or ""
                dunder = _UNARY.get(sym) if len(fn.params) == 1 else _BINARY.get(sym)
                if dunder is not None:
                    self.method(scope, dunder, fn, first=1)
        for base in self.lineage(cls):
            scope.follow(self.declared.get(base, {}))
        self.declared[cls.qualname] = scope.signatures()
        out = _docstring(cls.doc, "    ")
        out += scope.render("    ")
        for eq in cls.enums:
            enum = self.index.enums[eq]
            if _for_python(enum.only):
                out += ["", *(f"    {x}" if x else x for x in self.enum(enum))]
        for nested in self.nested.get(cls.qualname, []):
            out += ["", *(f"    {x}" if x else x for x in self.class_lines(nested))]
        ext = self.extension(cls)
        if ext:
            out += ["", *(f"    {x}" if x.strip() else "" for x in ext)]
        return out or ["    ..."]

    def lineage(self, cls: Class) -> list[str]:
        """Exposed ancestors, nearest last (so that the nearest order wins)."""
        out: list[str] = []
        for b in cls.effective_bases:
            if b in self.index.classes:
                out += [*self.lineage(self.index.classes[b]), b]
        return list(dict.fromkeys(out))

    def extension(self, cls: Class) -> list[str]:
        if self.extensions is None:
            return []
        path = self.extensions / "python" / f"{cls.name}.pyi"
        if not path.is_file():
            return []
        return path.read_text(encoding="utf-8").rstrip().splitlines()

    def class_lines(self, cls: Class) -> list[str]:
        name = self.gen.py_names[cls.qualname]
        bases = [
            self.ref.path(b) for b in cls.effective_bases if b in self.index.classes
        ]
        for b in bases:
            self.note(b)
        head = f"class {name}({', '.join(bases)}):" if bases else f"class {name}:"
        return [head, *self.class_body(cls)]

    def enum(self, enum: Enum) -> list[str]:
        self.needs.add("enum")
        out = [f"class {self.gen.py_names[enum.qualname]}(enum.Enum):"]
        out += _docstring(enum.doc, "    ")
        out += [f"    {v.name} = {v.value}" for v in enum.values]
        if not enum.values:
            out.append("    ...")
        return out

    # ------------------------------------------------------------- file
    def run(self) -> str:
        classes = ordered_classes(self.module, "python")
        top: list[Class] = []
        for cls in classes:
            parent = cls.qualname.rsplit("::", 1)[0] if "::" in cls.qualname else ""
            if parent in self.index.classes and self.index.is_local(parent):
                self.nested.setdefault(parent, []).append(cls)
            else:
                top.append(cls)
        body: list[str] = []
        for enum in self.module.enums:
            if enum.parent is None and _for_python(enum.only):
                body += ["", "", *self.enum(enum)]
        for cls in top:
            body += ["", "", *self.class_lines(cls)]
        for cls in self.module.classes:
            if cls.kind != "exception" or not _for_python(cls.only):
                continue
            base = next(
                (a for a in cls.ancestors if self.index.classes[a].kind == "exception"),
                "",
            )
            parent = self.ref.path(base) if base else python_exception(cls)
            self.note(parent)
            doc = _docstring(cls.doc, "    ") or ["    ..."]
            body += [
                "",
                "",
                f"class {self.gen.py_names[cls.qualname]}({parent}):",
                *doc,
            ]
        scope = _Scope()
        for fn in self.module.functions:
            if _for_python(fn.only) and not fn.name.startswith("operator"):
                args = ", ".join(self.params(fn))
                scope.add(
                    fn.exposed_name,
                    [
                        f"def {fn.exposed_name}({args}) -> {self.result(fn.returns)}: ..."
                    ],
                )
        functions = scope.render("")
        if functions:
            body += ["", "", *functions]
        if any(x.strip() == "@overload" for x in body):
            self.needs.add("overload")
        typing = sorted({"ClassVar", "overload"} & self.needs)
        head = [
            f"# Generated by XBind {__version__} from {self.module.name}'s api.json. "
            "Do not edit.",
            "",
            *(["import datetime"] if "datetime" in self.needs else []),
            *(["import enum"] if "enum" in self.needs else []),
            *sorted(x for x in self.needs if x.startswith("import ")),
        ]
        abc = sorted({"Callable", "Sequence"} & self.needs)
        if abc:
            head.append(f"from collections.abc import {', '.join(abc)}")
        if typing:
            head.append(f"from typing import {', '.join(typing)}")
        exports = ["", "__all__ = [", *(f'    "{n}",' for n in self.public), "]"]
        return "\n".join([*head, *exports, *body]) + "\n"


def stub(gen: _Generator, public: list[str]) -> str:
    """The stub of the package whose ``__all__`` is ``public``."""
    return _Stub(gen, gen.options.extensions_dir, public).run()
