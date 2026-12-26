# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Java backend (plan section 9.9, phase 8): classes over the C ABI, through
``java.lang.foreign`` (final in JDK 22; a preview feature of JDK 21).

A C++ class becomes a Java class that extends the class of its first exposed base. Java has
no multiple inheritance, so every other base is reached with ``as<Base>()`` and its methods
are copied. An EXTENSIBLE class can be extended in Java; C++ then calls the overrides.

Output layout (relative to the output directory)::

    sources.txt             the files below, as a javac argument file
    stamp.txt               fingerprint of their content, for build systems
    src/<package>/*.java    one file per class or enum, <Module>Library and <Module>
    src/io/xbind/     the runtime; left out when the module imports another one,
                            whose jar already has it
"""

from __future__ import annotations

import hashlib
import warnings
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import ClassVar

from xbind import __version__
from xbind.backends import GeneratedFile, GenerateOptions, OutputSpec
from xbind.backends.capi.plan import CFunction, CParam, Plan, make_plan
from xbind.diagnostics import BindError, DiagnosticSink
from xbind.model import naming
from xbind.model.api import (
    Class,
    Doc,
    Enum,
    Function,
    Location,
    Module,
    TypeIndex,
    TypeRef,
)
from xbind.model.docs import docstring, state_alternatives
from xbind.model.lowering import exception_mapping, selected
from xbind.model.value_kinds import has_invalid
from xbind.plugins import value_kinds
from xbind.reference import (
    Entry,
    Member,
    Reference,
    RefParam,
    cpp_name,
    exception_table,
)

RUNTIME = Path(__file__).parent / "runtime"
RT = "io.xbind"

_KEYWORDS = {
    "abstract",
    "assert",
    "boolean",
    "break",
    "byte",
    "case",
    "catch",
    "char",
    "class",
    "const",
    "continue",
    "default",
    "do",
    "double",
    "else",
    "enum",
    "extends",
    "final",
    "finally",
    "float",
    "for",
    "goto",
    "if",
    "implements",
    "import",
    "instanceof",
    "int",
    "interface",
    "long",
    "native",
    "new",
    "package",
    "private",
    "protected",
    "public",
    "return",
    "short",
    "static",
    "strictfp",
    "super",
    "switch",
    "synchronized",
    "this",
    "throw",
    "throws",
    "transient",
    "try",
    "void",
    "volatile",
    "while",
    "true",
    "false",
    "null",
    "_",
}
#: Methods without parameters that every object already has.
_OBJECT_METHODS = {
    "getClass",
    "notify",
    "notifyAll",
    "wait",
    "finalize",
    "hashCode",
    "close",
    "nativeHandle",
    "nativeIsScript",
}
#: Names generated code relies on, so no class may hide them.
_USED_CLASSES = {
    "String",
    "Object",
    "Class",
    "Throwable",
    "Override",
    "Boolean",
    "Integer",
    "Long",
    "Double",
    "IllegalArgumentException",
}
#: C++ integers that fit in a Java int; the others become long.
_SMALL = {
    "int",
    "short",
    "unsigned short",
    "signed char",
    "unsigned char",
    "char",
    "std::int32_t",
    "std::int16_t",
    "std::uint16_t",
    "std::int8_t",
    "std::uint8_t",
    "int32_t",
    "int16_t",
    "uint16_t",
    "int8_t",
    "uint8_t",
}
_BOXED = {"int": "Integer", "long": "Long", "double": "Double", "boolean": "Boolean"}
_LETTER = {
    "packed": "PL",
    "callback": "P",
    "object": "P",
    "string": "P",
    "int": "L",
    "double": "D",
}


@dataclass
class _Method:
    name: str
    params: list[CParam]
    returns: TypeRef
    fn: CFunction | None
    base: CFunction | None = None
    static: bool = False
    abstract: bool = False
    protected: bool = False
    doc: Doc = field(default_factory=Doc)
    location: Location = field(default_factory=Location)


class _Java:
    def __init__(
        self, module: Module, index: TypeIndex, options: GenerateOptions
    ) -> None:
        self.module = module
        self.index = index
        self.options = options
        self.sink = DiagnosticSink()
        self.plans: dict[str, Plan] = {
            m.name: make_plan(m, index) for m in [*index.imported, module]
        }
        self.by_class: dict[str, list[CFunction]] = {}
        self.overridable: dict[str, list[tuple[Function, str]]] = {}
        for plan in self.plans.values():
            self.overridable.update(plan.overridable)
            for fn in plan.functions:
                if fn.cls is not None:
                    self.by_class.setdefault(fn.cls.qualname, []).append(fn)
        self.exceptions = sorted(
            (
                c
                for c in module.classes
                if c.kind == "exception" and selected(c.only, "java")
            ),
            key=lambda c: c.qualname,
        )
        self.codecs: dict[str, tuple[str, str]] = {}
        self.members: dict[str, dict[tuple[str, ...], _Method]] = {}
        self.library = self.library_class(module)
        roots = {self.package(m).split(".")[0] for m in [*index.imported, module]}
        self.reserved = _KEYWORDS | roots | {"io", "java", "xcall", "xerror"}
        ext = options.extensions_dir / "java" if options.extensions_dir else None
        self.extensions = {p.stem for p in ext.glob("*.java")} if ext else set()

    # ------------------------------------------------------------- names
    @staticmethod
    def package(module: Module) -> str:
        return module.package or naming.identifier(module.name).lower()

    @staticmethod
    def library_class(module: Module) -> str:
        return naming.pascal(naming.identifier(module.name)) + "Library"

    def simple(self, qualname: str) -> str:
        """Nested types are flattened: ``outer::inner`` -> ``OuterInner``."""
        decl = self.index.classes.get(qualname) or self.index.enums[qualname]
        parent = qualname.rsplit("::", 1)[0] if "::" in qualname else ""
        prefix = self.simple(parent) if parent in self.index.classes else ""
        return prefix + naming.pascal(decl.exposed_name)

    def name(self, qualname: str) -> str:
        owner = self.index.owner[qualname]
        simple = self.simple(qualname)
        return simple if owner is self.module else f"{self.package(owner)}.{simple}"

    def method_name(self, exposed: str, params: int, returns: TypeRef) -> str:
        name = naming.camel(exposed)
        clash = params == 0 and (
            name in _OBJECT_METHODS
            or (
                name == "toString" and returns.category not in ("string", "string_view")
            )
            or (name == "clone" and self.jtype(returns) in (*_BOXED, "void"))
        )
        return (
            name + "_"
            if name in _KEYWORDS or clash or (name == "wait" and params)
            else name
        )

    def param_name(self, p: CParam, i: int) -> str:
        name = naming.camel(
            naming.strip_member_suffix(naming.identifier(p.name or f"arg{i}"))
        )
        return name + "_" if name in self.reserved else name

    # ------------------------------------------------------------- types
    def value(self, t: TypeRef) -> tuple[str, bool] | None:
        """(wire type, has an invalid state) of a VALUE class."""
        cls = self.index.classes.get(t.name) if t.category == "record" else None
        if cls is None or cls.kind != "value":
            return None
        return value_kinds()[cls.value_kind or ""].wire, has_invalid(cls)

    def record(self, t: TypeRef) -> str:
        """Qualified name of the handle class ``t`` refers to, or ""."""
        if t.category == "shared_ptr":
            return t.args[0].name
        return t.name if t.category == "record" and self.value(t) is None else ""

    def jtype(self, t: TypeRef, boxed: bool = False) -> str:
        value = self.value(t)
        if value is not None:
            return {
                "date": "java.time.LocalDate",
                "string": "String",
                "double": "Double" if boxed else "double",
            }[value[0]]
        if self.record(t):
            return self.name(self.record(t))
        if t.category == "enum":
            return self.name(t.name)
        if t.category in ("string", "string_view"):
            return "String"
        if t.category == "void":
            return "void"
        if t.category == "builtin":
            cpp = t.base_cpp
            out = (
                "boolean"
                if cpp == "bool"
                else "double"
                if cpp in ("float", "double", "long double")
                else "int"
                if cpp in _SMALL
                else "long"
            )
            return _BOXED[out] if boxed else out
        if t.category == "optional":
            return self.jtype(t.args[0], True)
        if t.category in ("vector", "span"):
            item = self.jtype(t.args[0])
            return (
                f"{item}[]"
                if item in ("int", "long", "double")
                else f"java.util.List<{self.jtype(t.args[0], True)}>"
            )
        args = [self.jtype(a, True) for a in t.args]
        if t.category == "function":
            returns, params = args[0], args[1:]
            kind = "A" if returns == "void" else "F"
            names = params if returns == "void" else [*params, returns]
            return f"{RT}.Functions.{kind}{len(params)}" + (
                f"<{', '.join(names)}>" if names else ""
            )
        if t.category == "variant":
            return "Object"
        if len(args) == 2 and t.category in ("map", "unordered_map"):
            return f"java.util.Map<{', '.join(args)}>"
        return f"{RT}.Tuple{len(args)}<{', '.join(args)}>"

    def codec(self, t: TypeRef) -> str:
        """Expression of type ``Codec<boxed jtype(t)>``; shared ones live in the library class."""
        java, expr = self.jtype(t, True), ""
        value = self.value(t)
        std = {
            "java.time.LocalDate": "DATE",
            "String": "STRING",
            "Double": "DOUBLE",
            "Integer": "INT",
            "Long": "LONG",
            "Boolean": "BOOL",
            "double[]": "DOUBLES",
            "int[]": "INTS",
            "long[]": "LONGS",
        }
        if value is not None and value[1]:
            expr = f"{RT}.Codec.optional({RT}.Codec.{std[java]})"
        elif t.category == "optional":
            expr = f"{RT}.Codec.optional({self.codec(t.args[0])})"
        elif java in std:
            return f"{RT}.Codec.{std[java]}"
        elif self.record(t):
            expr = f'{RT}.Codec.object({java}.class, "{self.record(t)}")'
        elif t.category == "enum":
            expr = f"{RT}.Codec.enumeration(v -> v.value(), v -> {java}.fromValue(v))"
        elif t.category == "variant":
            each = (
                f"{RT}.Codec.alternative({self.raw_class(a, True)}, {self.codec(a)})"
                for a in t.args
            )
            expr = f"{RT}.Codec.variant({', '.join(each)})"
        else:
            make = {
                "vector": "list",
                "span": "list",
                "map": "map",
                "unordered_map": "map",
            }
            expr = (
                f"{RT}.Codec.{make.get(t.category, 'tuple')}"
                f"({', '.join(self.codec(a) for a in t.args)})"
            )
        if expr not in self.codecs:
            self.codecs[expr] = (f"CODEC_{len(self.codecs)}", java)
        return f"{self.library}.{self.codecs[expr][0]}"

    def check_types(self, owner: str, types: list[TypeRef], loc: Location) -> bool:
        for t in types:
            for x in t.walk():
                limit = {"tuple": 4, "pair": 4, "function": 5}.get(x.category, 99)
                if len(x.args) > limit or (
                    x.category in ("tuple", "pair") and len(x.args) < 2
                ):
                    self.sink.error(
                        f"{owner}: Java has no type for {x.cpp} with "
                        f"{len(x.args)} template arguments",
                        loc.file,
                        loc.line,
                        hint=f"hide it from Java with {self.module.prefix}_ONLY(...)",
                    )
                    return False
        return True

    def documented(self, doc: Doc, params: list[CParam], returns: TypeRef) -> Doc:
        return state_alternatives(
            doc,
            [(p.name, p.type) for p in params],
            returns,
            lambda a: self.jtype(a, True),
        )

    def constructor_doc(self, fn: CFunction) -> Doc:
        assert fn.source is not None
        doc = replace(fn.source.doc, returns="")  # from_string: a constructor has none
        return self.documented(doc, fn.params, TypeRef("void", "void"))

    # ------------------------------------------------------------- members
    def signature(self, m: _Method) -> tuple[str, ...]:
        return (m.name, *(self.jtype(p.type).split("<")[0] for p in m.params))

    def methods_of(self, qualname: str) -> list[_Method]:
        """The Java methods for the C functions of one class."""
        fns = self.by_class.get(qualname, [])
        bases = {(id(f.source), len(f.params)): f for f in fns if f.kind == "base"}
        out = []
        for f in fns:
            if f.kind not in ("method", "static", "operator", "get", "set"):
                continue
            decl = f.source or f.member
            assert decl is not None
            if not selected(decl.only, "java"):
                continue
            if not self.check_types(
                f"{qualname}::{decl.name}",
                [f.returns, *(p.type for p in f.params)],
                decl.location,
            ):
                continue
            if f.member is not None:
                name = naming.strip_member_suffix(f.member.exposed_name)
                name = f"set_{name}" if f.kind == "set" else name
            elif f.kind == "operator":
                name = naming.operator_name(decl.name, len(f.params) + 1)
            else:
                name = decl.exposed_name
            m = _Method(
                self.method_name(name, len(f.params), f.returns),
                f.params,
                f.returns,
                f,
                bases.get((id(f.source), len(f.params))),
                doc=self.documented(decl.doc, f.params, f.returns),
                location=decl.location,
            )
            src = f.source
            m.static = f.kind == "static" or (f.member is not None and f.member.static)
            m.abstract = (
                src is not None
                and src.pure
                and len(f.params) == len(src.params)
                and f.cls is not None
                and f.cls.extensible
            )
            out.append(m)
        for v, owner in self.overridable.get(qualname, []):
            # A base that scripts cannot extend does not declare it.
            if v.override_only and (owner == qualname or owner not in self.overridable):
                params = [CParam(p.name, p.type, "") for p in v.params]
                out.append(
                    _Method(
                        self.method_name(v.exposed_name, len(params), v.returns),
                        params,
                        v.returns,
                        None,
                        abstract=v.pure,
                        protected=True,
                        doc=self.documented(v.doc, params, v.returns),
                        location=v.location,
                    )
                )
        return out

    def java_base(self, cls: Class) -> str:
        return cls.effective_bases[0] if cls.effective_bases else ""

    def resolve(
        self, qualname: str
    ) -> tuple[list[_Method], dict[tuple[str, ...], _Method]]:
        """(methods the Java class declares, every method it has)."""
        cls = self.index.classes[qualname]
        base = self.java_base(cls)
        chain: set[str] = set()
        inherited: dict[tuple[str, ...], _Method] = {}
        if base:
            if base not in self.members:
                self.resolve(base)
            inherited = dict(self.members[base])
            chain = {base, *self.index.classes[base].ancestors}
        own: dict[tuple[str, ...], _Method] = {}
        for m in self.methods_of(qualname):
            sig = self.signature(m)
            if sig in own:
                warnings.warn(
                    f"{m.location.file}:{m.location.line}: {qualname}: Java cannot tell "
                    f"this overload of {m.name} from another one; it is left out",
                    stacklevel=1,
                )
                continue
            before = inherited.get(sig)
            if before is not None and (
                before.static != m.static
                or not self.covariant(m.returns, before.returns)
            ):
                self.sink.error(
                    f"{qualname}::{m.name} cannot hide the method of the same name in "
                    "its base: Java needs the same kind of method and return type",
                    m.location.file,
                    m.location.line,
                    hint=f'rename one with {self.module.prefix}_NAME("...")',
                )
            own[sig] = m
        # The other bases: Java can only extend one class.
        for other in cls.ancestors:
            if other in chain or other not in self.index.classes:
                continue
            for m in self.methods_of(other):
                sig = self.signature(m)
                local = self.index.is_local(other) or m.fn is None
                if (
                    not m.static
                    and m.fn is not None
                    and local
                    and sig not in own
                    and sig not in inherited
                ):
                    own[sig] = replace(m, abstract=False, base=None)
        # Nothing stays abstract in a class that C++ implements.
        if not cls.extensible:
            for sig, m in inherited.items():
                if m.abstract and sig not in own:
                    own[sig] = replace(m, abstract=False, base=None)
        every = {**inherited, **own}
        self.members[qualname] = every
        return list(own.values()), every

    def covariant(self, new: TypeRef, old: TypeRef) -> bool:
        a, b = self.jtype(new), self.jtype(old)
        x, y = self.record(new), self.record(old)
        if a == b:
            return True
        while x and x in self.index.classes:
            if x == y:
                return True
            x = self.java_base(self.index.classes[x])
        return False

    # ------------------------------------------------------------- code
    @staticmethod
    def javadoc(doc: Doc, pad: str, names: dict[str, str] | None = None) -> list[str]:
        def safe(text: str) -> str:
            return (
                text.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
                .replace("@", "&#64;")
                .replace("*/", "*&#47;")
                .replace("\\", "&#92;")
            )

        body = safe(docstring(Doc(brief=doc.brief, text=doc.text))).splitlines()
        tags = [
            f"@param {(names or {})[k]} {safe(v)}"
            for k, v in doc.params.items()
            if k in (names or {})
        ]
        if doc.returns and names is not None:
            tags.append(f"@return {safe(doc.returns)}")
        lines = [*body, *([""] if body and tags else []), *tags]
        if not lines:
            return []
        return [f"{pad}/**", *(f"{pad} * {x}".rstrip() for x in lines), f"{pad} */"]

    def constant(self, fn: CFunction, out: dict[str, str]) -> str:
        """The MethodHandle of a C function, as a constant of the class being written."""
        if fn.name not in out:
            letters = "PL" if fn.kind == "script" else ""
            if fn.kind in ("method", "base", "operator", "get", "set") and not (
                fn.member is not None and fn.member.static
            ):
                letters += "P"
            letters += "".join(_LETTER.get(p.form, "I") for p in fn.params)
            letters += {"void": "", "packed": "PP"}.get(fn.result, "P")
            prefix = next(p.prefix for p in self.plans.values() if fn in p.functions)
            owner = next(p.module for p in self.plans.values() if fn in p.functions)
            lib = (
                self.library
                if owner is self.module
                else f"{self.package(owner)}.{self.library_class(owner)}"
            )
            out[fn.name] = (
                f"    private static final java.lang.invoke.MethodHandle "
                f"F{len(out)} =\n            {lib}.LIB.function("
                f'"{fn.name[len(prefix) :]}", "{letters}");'
            )
        return f"F{list(out).index(fn.name)}"

    def read(self, reader: str, t: TypeRef) -> str:
        """Expression for an argument that C++ passes to Java code."""
        cls = self.index.classes.get(t.name) if t.category == "record" else None
        lent = (
            cls is not None
            and cls.kind == "handle"
            and (cls.polymorphic or not cls.copyable)
        )
        return (
            f"{reader}.lent({self.codec(t)})"
            if lent
            else f"{self.codec(t)}.read({reader})"
        )

    def argument(self, p: CParam, name: str, setup: list[str]) -> list[str]:
        t = p.type
        if p.form == "packed":
            return [f"xcall.pack({self.codec(t)}, {name})", "xcall.size()"]
        if p.form == "callback":
            args = ", ".join(self.read("xin", a) for a in t.args[1:])
            call = f"{name}.apply({args})"
            body = (
                f"{call}"
                if t.args[0].category == "void"
                else f"{self.codec(t.args[0])}.write(xout, {call})"
            )
            # A statement of its own: javac 21 crashes on a lambda inside invokeExact(...).
            setup.append(
                f"var {name}Call = xcall.function({name}, (xin, xout) -> {body});"
            )
            return [f"{name}Call"]
        return [
            {
                "int": f"(long) {name}",
                "bool": f"({name} ? 1 : 0)",
                "enum": f"{name}.value()",
                "date": f"{RT}.Call.date({name})",
                "double": name,
            }.get(p.form, f"xcall.in({name})")
        ]

    def result(self, fn: CFunction) -> str:
        t = fn.returns
        java = self.jtype(t)
        if fn.result == "object":
            return f'xcall.getObject({java}.class, "{self.record(t)}")'
        if fn.result == "packed":
            return f"xcall.unpack({self.codec(t)})"
        if fn.result == "enum":
            return f"{java}.fromValue(xcall.getInt())"
        if fn.result == "int":
            return "(int) xcall.getLong()" if java == "int" else "xcall.getLong()"
        return {
            "bool": "xcall.getBool()",
            "double": "xcall.getDouble()",
            "date": "xcall.getDate()",
            "string": "xcall.getString()",
        }[fn.result]

    def call(
        self, fn: CFunction, handle: str, names: list[str], lead: list[str]
    ) -> list[str]:
        """Statements that call ``fn`` with the Java variables ``names``."""
        setup: list[str] = []
        args = list(lead)
        for p, n in zip(fn.params, names, strict=True):
            args += self.argument(p, n, setup)
        if fn.result != "void":
            args.append("xcall.out()")
        if fn.result == "packed":
            args.append("xcall.outSize()")
        return [*setup, f"xcall.check((int) {handle}.invokeExact({', '.join(args)}));"]

    def declaration(self, m: _Method) -> str:
        names = [self.param_name(p, i) for i, p in enumerate(m.params)]
        params = ", ".join(
            f"{self.jtype(p.type)} {n}" for p, n in zip(m.params, names, strict=True)
        )
        return f"{self.jtype(m.returns)} {m.name}({params})"

    def method(self, m: _Method, handles: dict[str, str], abstract: bool) -> list[str]:
        names = [self.param_name(p, i) for i, p in enumerate(m.params)]
        out = self.javadoc(
            m.doc, "    ", {p.name: n for p, n in zip(m.params, names, strict=True)}
        )
        access = "protected" if m.protected else "public"
        if abstract:
            return [*out, f"    {access} abstract {self.declaration(m)};"]
        static = " static" if m.static else ""
        out.append(f"    {access}{static} {self.declaration(m)} {{")
        if m.fn is None:
            return [
                *out,
                (
                    "        throw new UnsupportedOperationException("
                    f'"{m.name} is a protected C++ method");'
                ),
                "    }",
            ]
        handle = self.constant(m.fn, handles)
        if m.base is not None:  # reached with super: C++ would call the override again
            handle = f"nativeIsScript() ? {self.constant(m.base, handles)} : {handle}"
            out.append(f"        java.lang.invoke.MethodHandle f = {handle};")
            handle = "f"
        lib = (
            self.library
            if m.fn in self.plans[self.module.name].functions
            else self.owner_library(m.fn)
        )
        out += [
            f"        try ({RT}.Call xcall = {lib}.LIB.call()) {{",
            *(
                f"            {x}"
                for x in self.call(
                    m.fn, handle, names, [] if m.static else ["xcall.in(this)"]
                )
            ),
        ]
        if m.fn.result != "void":
            out.append(f"            return {self.result(m.fn)};")
        return [
            *out,
            "        } catch (Throwable xerror) {",
            f"            throw {RT}.Call.failure(xerror);",
            "        }",
            "    }",
        ]

    def owner_library(self, fn: CFunction) -> str:
        owner = next(p.module for p in self.plans.values() if fn in p.functions)
        return f"{self.package(owner)}.{self.library_class(owner)}"

    def constructor_groups(
        self, cls: Class
    ) -> list[tuple[CFunction | None, CFunction | None]]:
        """(C++ constructor, constructor for a script's subclass) of each Java constructor."""
        groups: dict[tuple[str, ...], dict[str, CFunction]] = {}
        for fn in self.by_class.get(cls.qualname, []):
            if (
                fn.kind in ("constructor", "script")
                and fn.source is not None
                and selected(fn.source.only, "java")
                and self.check_types(
                    cls.qualname, [p.type for p in fn.params], fn.source.location
                )
            ):
                sig = tuple(self.jtype(p.type).split("<")[0] for p in fn.params)
                groups.setdefault(sig, {}).setdefault(fn.kind, fn)
        return [(g.get("constructor"), g.get("script")) for g in groups.values()]

    def constructors(self, cls: Class, handles: dict[str, str]) -> list[str]:
        out = []
        simple = self.simple(cls.qualname)
        for made, script in self.constructor_groups(cls):
            first = made or script
            assert first is not None and first.source is not None
            names = [self.param_name(p, i) for i, p in enumerate(first.params)]
            params = ", ".join(
                f"{self.jtype(p.type)} {n}"
                for p, n in zip(first.params, names, strict=True)
            )
            new = (
                self.call(made, self.constant(made, handles), names, []) if made else []
            )
            scripted = (
                self.call(
                    script,
                    self.constant(script, handles),
                    names,
                    ["xcall.script(SCRIPT, this)", "SCRIPT.overridden(this)"],
                )
                if script
                else []
            )
            lines = [*new, *scripted]
            if new and scripted:
                lines = [
                    f"if (getClass() == {simple}.class) {{",
                    *(f"    {x}" for x in new),
                    "} else {",
                    *(f"    {x}" for x in scripted),
                    "}",
                ]
            doc = self.javadoc(
                self.constructor_doc(first),
                "    ",
                {p.name: n for p, n in zip(first.params, names, strict=True)},
            )
            out += [
                "",
                *doc,
                f"    {'public' if made else 'protected'} {simple}({params}) {{",
                f"        super(({RT}.Handle) null);",
                f"        try ({RT}.Call xcall = {self.library}.LIB.call()) {{",
                *(f"            {x}" for x in lines),
                "            xcall.attach(this);",
                "        } catch (Throwable xerror) {",
                f"            throw {RT}.Call.failure(xerror);",
                "        }",
                "    }",
            ]
        return out

    def raw_class(self, t: TypeRef, boxed: bool = False) -> str:
        return self.jtype(t, boxed).split("<")[0] + ".class"

    def script_support(self, cls: Class) -> list[str]:
        simple = self.simple(cls.qualname)
        methods = self.overridable[cls.qualname]
        table, cases = [], []
        for i, (v, _) in enumerate(methods):
            name = self.method_name(v.exposed_name, len(v.params), v.returns)
            classes = "".join(f", {self.raw_class(p.type)}" for p in v.params)
            table.append(
                f'                    new {RT}.ScriptType.Virtual("{name}"{classes})'
            )
            args, reads = [], []
            for j, p in enumerate(v.params):
                reads.append(f"                var a{j} = {self.read('in', p.type)};")
                args.append(f"a{j}")
            call = f"self.{name}({', '.join(args)})"
            if v.returns.category != "void":
                call = f"{self.codec(v.returns)}.write(out, {call})"
            cases += [
                f"            case {i} -> {{",
                *reads,
                f"                {call};",
                "            }",
            ]
        return [
            "",
            f"    private static final {RT}.ScriptType<{simple}> SCRIPT =",
            (
                f"            new {RT}.ScriptType<>({simple}.class, {simple}::dispatch,"
                " java.util.List.of("
            ),
            ",\n".join(table) + "));",
            "",
            "    /** Calls from C++. */",
            f"    private static void dispatch({simple} self, int method, {RT}.Reader in,",
            f"            {RT}.Writer out) {{",
            "        switch (method) {",
            *cases,
            (
                "            default -> throw new IllegalArgumentException("
                '"no method " + method);'
            ),
            "        }",
            "    }",
        ]

    def class_file(self, cls: Class) -> str:
        simple = self.simple(cls.qualname)
        own, every = self.resolve(cls.qualname)
        base = self.java_base(cls)
        remaining = [m for m in every.values() if m.abstract]
        abstract = cls.extensible and (cls.abstract or bool(remaining))
        handles: dict[str, str] = {}
        body = self.constructors(cls, handles)
        body += [
            "",
            "    /** For generated code. */",
            f"    protected {simple}({RT}.Handle handle) {{",
            "        super(handle);",
            "    }",
        ]
        for m in sorted(own, key=lambda m: not m.static):
            body += ["", *self.method(m, handles, m.abstract)]
            if (
                m.fn is not None
                and m.fn.kind == "operator"
                and m.name == "equalTo"
                and self.record(m.params[0].type) == cls.qualname
            ):
                hashed = self.hashed(every)
                body += [
                    "",
                    "    @Override",
                    "    public boolean equals(Object other) {",
                    f"        return other instanceof {simple} o && equalTo(o);",
                    "    }",
                    "",
                    *(
                        []
                        if hashed
                        else [
                            (
                                "    /** The same for all, so slow in large maps: give "
                                "the C++ class a hash() that agrees with ==. */"
                            )
                        ]
                    ),
                    "    @Override",
                    "    public int hashCode() {",
                    f"        return {hashed or f'{simple}.class.hashCode()'};",
                    "    }",
                ]
        chain = {base, *self.index.classes[base].ancestors} if base else set()
        for other in cls.ancestors:
            if other not in chain and other in self.index.classes:
                name = self.name(other)
                body += [
                    "",
                    f"    /** This object as its C++ base {other}. */",
                    f"    public {name} as{self.simple(other)}() {{",
                    (
                        f"        return {self.library}.LIB.view(this, {name}.class, "
                        f'"{other}");'
                    ),
                    "    }",
                ]
        if cls.extensible:
            body += self.script_support(cls)
        if abstract:
            body += [
                "",
                "    /** An object implemented in C++. */",
                f"    static final class Native extends {simple} {{",
                f"        Native({RT}.Handle handle) {{",
                "            super(handle);",
                "        }",
            ]
            for m in remaining:
                plain = replace(m, abstract=False, base=None, doc=Doc())
                body += [
                    "",
                    *(
                        f"    {x}" if x else x
                        for x in ["    @Override", *self.method(plain, handles, False)]
                    ),
                ]
            body.append("    }")
        doc = self.javadoc(cls.doc, "")
        if not cls.extensible:
            note = "C++ does not call methods overridden in Java: the class is not EXTENSIBLE."
            doc = (
                [*doc[:-1], " *", f" * <p>{note}", " */"] if doc else [f"/** {note} */"]
            )
        extends = self.name(base) if base else f"{RT}.NativeObject"
        extra = (
            f" implements {simple}Extension"
            if f"{simple}Extension" in self.extensions
            else ""
        )
        head = f"public {'abstract ' if abstract else ''}class {simple} extends {extends}{extra} {{"
        return "\n".join([*doc, head, *handles.values(), *body, "}"]) + "\n"

    @staticmethod
    def hashed(methods: dict[tuple[str, ...], _Method]) -> str:
        """The hash code from the C++ ``hash()``, or "" if the class has none."""
        m = methods.get(("hash",))
        if m is None or m.static or m.fn is None or m.fn.result != "int":
            return ""
        return "Long.hashCode(hash())"

    def exception_base(self, cls: Class) -> str:
        base = next(
            (
                self.name(a)
                for a in cls.ancestors
                if a in self.index.classes
                and self.index.classes[a].kind == "exception"
                and selected(self.index.classes[a].only, "java")
            ),
            "",
        )
        if not base:
            standard = exception_mapping(cls).java
            base = f"{RT if standard == 'NativeException' else 'java.lang'}.{standard}"
        return base

    def exception_file(self, cls: Class) -> str:
        simple = self.simple(cls.qualname)
        base = self.exception_base(cls)
        return (
            "\n".join(
                [
                    *self.javadoc(cls.doc, ""),
                    f"public class {simple} extends {base} {{",
                    "    private static final long serialVersionUID = 1L;",
                    "",
                    f"    public {simple}(String message) {{",
                    "        super(message);",
                    "    }",
                    "}",
                ]
            )
            + "\n"
        )

    def enum_file(self, enum: Enum) -> str:
        simple = self.simple(enum.qualname)
        values = []
        for i, v in enumerate(enum.values):
            name = v.name + "_" if v.name in _KEYWORDS else v.name
            end = ";" if i == len(enum.values) - 1 else ","
            values += [
                *self.javadoc(Doc(brief=v.doc), "    "),
                f"    {name}({v.value}){end}",
            ]
        return (
            "\n".join(
                [
                    *self.javadoc(enum.doc, ""),
                    f"public enum {simple} {{",
                    *(values or ["    ;"]),
                    "",
                    "    private final int value;",
                    "",
                    f"    {simple}(int value) {{",
                    "        this.value = value;",
                    "    }",
                    "",
                    "    /** The C++ value. */",
                    "    public int value() {",
                    "        return value;",
                    "    }",
                    "",
                    f"    public static {simple} fromValue(long value) {{",
                    f"        for ({simple} e : values()) {{",
                    "            if (e.value == value) {",
                    "                return e;",
                    "            }",
                    "        }",
                    (
                        "        throw new IllegalArgumentException("
                        f'"{enum.qualname} has no value " + value);'
                    ),
                    "    }",
                    "}",
                ]
            )
            + "\n"
        )

    def free_methods(self) -> list[_Method]:
        """The static methods of the free functions' class."""
        seen: set[tuple[str, ...]] = set()
        out: list[_Method] = []
        for fn in self.plans[self.module.name].functions:
            src = fn.source
            if (
                fn.kind != "function"
                or src is None
                or not selected(src.only, "java")
                or not self.check_types(
                    src.qualname,
                    [fn.returns, *(p.type for p in fn.params)],
                    src.location,
                )
            ):
                continue
            operator = naming.operator_symbol(src.name)
            label = (
                naming.operator_name(src.name, len(fn.params))
                if operator
                else src.exposed_name
            )
            java = naming.camel(label)
            m = _Method(
                java + "_" if java in _KEYWORDS else java,
                fn.params,
                fn.returns,
                fn,
                static=True,
                doc=self.documented(src.doc, fn.params, fn.returns),
                location=src.location,
            )
            sig = self.signature(m)
            if sig in seen:
                warnings.warn(
                    f"{src.location.file}:{src.location.line}: Java cannot tell this "
                    f"overload of {src.qualname} from another one; it is left out",
                    stacklevel=1,
                )
                continue
            seen.add(sig)
            out.append(m)
        return out

    def functions_file(self, name: str) -> str:
        handles: dict[str, str] = {}
        body: list[str] = []
        methods = self.free_methods()
        for m in methods:
            body += ["", *self.method(m, handles, False)]
        if not methods:
            return ""
        return (
            "\n".join(
                [
                    f"/** Free functions of {self.module.namespace or self.module.name}. */",
                    f"public final class {name} {{",
                    *handles.values(),
                    "",
                    f"    private {name}() {{}}",
                    *body,
                    "}",
                ]
            )
            + "\n"
        )

    def library_file(self) -> str:
        plan = self.plans[self.module.name]
        imports = ", ".join(
            f'"{m.name}", {self.package(m)}.{self.library_class(m)}.LIB'
            for m in self.index.imported
        )
        out = [
            f"/** The native library of {self.module.name}. For generated code. */",
            f"public final class {self.library} {{",
            (
                f"    public static final {RT}.Library LIB = {RT}.Library.load({self.library}.class,"
                f' "{plan.prefix}", "{self.module.name}", java.util.Map.of({imports}));'
            ),
            "",
        ]
        out += [
            f"    public static final {RT}.Codec<{java}> {name} =\n            {expr};".replace(
                f"{self.library}.CODEC", "CODEC"
            )
            for expr, (name, java) in self.codecs.items()
        ]
        out += ["", "    static {"]
        for cls in plan.classes:
            if not selected(cls.only, "java"):
                continue
            simple = self.simple(cls.qualname)
            abstract = cls.extensible and (
                cls.abstract
                or any(m.abstract for m in self.members[cls.qualname].values())
            )
            make = f"{simple}.Native" if abstract else simple
            out.append(
                f'        LIB.register("{cls.qualname}", {simple}.class, '
                f"h -> new {make}(h));"
            )
        out += [
            f'        LIB.registerError("{c.qualname}", {self.simple(c.qualname)}::new);'
            for c in self.exceptions
        ]
        return (
            "\n".join([*out, "    }", "", f"    private {self.library}() {{}}", "}"])
            + "\n"
        )

    def run(self) -> list[GeneratedFile]:
        package = self.package(self.module)
        files: dict[str, str] = {}

        def add(name: str, text: str, location: Location) -> None:
            if name in files or name in _USED_CLASSES:
                self.sink.error(
                    f"two Java classes would be called {name}"
                    if name in files
                    else f"a Java class cannot be called {name}: it would hide java.lang's",
                    location.file,
                    location.line,
                    hint=f'rename it with {self.module.prefix}_NAME("...")',
                )
            files[name] = text

        for cls in self.plans[self.module.name].classes:
            if selected(cls.only, "java"):
                add(self.simple(cls.qualname), self.class_file(cls), cls.location)
        for cls in self.exceptions:
            add(self.simple(cls.qualname), self.exception_file(cls), cls.location)
        for enum in self.module.enums:
            if selected(enum.only, "java"):
                add(self.simple(enum.qualname), self.enum_file(enum), enum.location)
        name = naming.pascal(naming.identifier(self.module.name))
        if name in files:
            name += "Functions"
        functions = self.functions_file(name)
        if functions:
            add(name, functions, Location())
        add(self.library, self.library_file(), Location())
        if self.sink.errors:
            raise BindError(self.sink.errors)
        banner = (
            f"// Generated by XBind {__version__} from {self.module.name}'s api.json. "
            f"Do not edit.\npackage {package};\n\n"
        )
        folder = "src/" + package.replace(".", "/")
        out = [
            self.options.source(f"{folder}/{n}.java", banner + text)
            for n, text in files.items()
        ]
        if not self.index.imported:
            out += [
                GeneratedFile(
                    f"src/io/xbind/{p.name}", p.read_text(encoding="utf-8")
                )
                for p in sorted(RUNTIME.glob("*.java"))
            ]
        return out


    # ------------------------------------------------------------- reference
    def ref_member(self, kind: str, m: _Method, head: str) -> Member:
        names = [self.param_name(p, i) for i, p in enumerate(m.params)]
        params = [
            RefParam(n, self.jtype(p.type), m.doc.params.get(p.name, ""))
            for p, n in zip(m.params, names, strict=True)
        ]
        returns = self.jtype(m.returns)
        cpp = cpp_name(m.fn.source) if m.fn and m.fn.source else ""
        if m.fn and m.fn.member:
            cpp = m.fn.member.name
        return Member(
            kind,
            m.name,
            f"{head} {self.declaration(m)};",
            m.doc,
            params,
            "" if returns == "void" else returns,
            cpp,
        )

    def reference(self) -> Reference:
        entries: list[Entry] = []
        taken: set[str] = set()
        sample: str | None = None
        for cls in self.plans[self.module.name].classes:
            if not selected(cls.only, "java"):
                continue
            simple = self.simple(cls.qualname)
            taken.add(simple)
            own, every = self.resolve(cls.qualname)
            base = self.java_base(cls)
            abstract = cls.extensible and (
                cls.abstract or any(m.abstract for m in every.values())
            )
            members: list[Member] = []
            for made, script in self.constructor_groups(cls):
                first = made or script
                assert first is not None and first.source is not None
                names = [self.param_name(p, i) for i, p in enumerate(first.params)]
                doc = self.constructor_doc(first)
                params = ", ".join(
                    f"{self.jtype(p.type)} {n}"
                    for p, n in zip(first.params, names, strict=True)
                )
                access = "public" if made else "protected"
                if made and not abstract and not names and sample is None:
                    sample = simple
                members.append(
                    Member(
                        "constructor",
                        simple,
                        f"{access} {simple}({params});",
                        doc,
                        [
                            RefParam(n, self.jtype(p.type), doc.params.get(p.name, ""))
                            for p, n in zip(first.params, names, strict=True)
                        ],
                        cpp=first.source.name,
                        notes=[] if made else ["For a subclass written in Java."],
                    )
                )
            for m in sorted(own, key=lambda m: not m.static):
                access = "protected" if m.protected else "public"
                words = [access, *(["static"] if m.static else [])]
                words += ["abstract"] if m.abstract else []
                kind = (
                    "override"
                    if m.protected or m.abstract
                    else "static"
                    if m.static
                    else "operator"
                    if m.fn is not None and m.fn.kind == "operator"
                    else "method"
                )
                member = self.ref_member(kind, m, " ".join(words))
                if (
                    m.fn is not None
                    and m.fn.kind == "operator"
                    and m.name == "equalTo"
                    and self.record(m.params[0].type) == cls.qualname
                ):
                    member.notes.append(
                        "`equals` calls it, and `hashCode` the C++ `hash()`."
                        if self.hashed(every)
                        else "`equals` calls it. Without a C++ `hash()`, every object "
                        "has the same `hashCode`, so large hash maps are slow."
                    )
                members.append(member)
            chain = {base, *self.index.classes[base].ancestors} if base else set()
            for other in cls.ancestors:
                if other not in chain and other in self.index.classes:
                    name = self.name(other)
                    members.append(
                        Member(
                            "view",
                            f"as{self.simple(other)}",
                            f"public {name} as{self.simple(other)}();",
                            Doc(brief=f"This object as its C++ base `{other}`."),
                            returns=name,
                        )
                    )
            extends = self.name(base) if base else f"{RT}.NativeObject"
            notes = [
                "Extend it: C++ calls the methods that the Java subclass overrides."
                if cls.extensible
                else "C++ does not call methods overridden in Java: the class is not "
                "EXTENSIBLE."
            ]
            entries.append(
                Entry(
                    "class",
                    simple,
                    cls.qualname,
                    f"public {'abstract ' if abstract else ''}class {simple} extends {extends}",
                    cls.doc,
                    members,
                    notes,
                    cls.location,
                )
            )
        for cls in self.exceptions:
            simple = self.simple(cls.qualname)
            taken.add(simple)
            entries.append(
                Entry(
                    "exception",
                    simple,
                    cls.qualname,
                    f"public class {simple} extends {self.exception_base(cls)}",
                    cls.doc,
                    location=cls.location,
                )
            )
        for enum in self.module.enums:
            if not selected(enum.only, "java"):
                continue
            simple = self.simple(enum.qualname)
            taken.add(simple)
            values = []
            for v in enum.values:
                name = v.name + "_" if v.name in _KEYWORDS else v.name
                values.append(
                    Member("value", name, f"{simple}.{name}  // {v.value}", Doc(brief=v.doc))
                )
            entries.append(
                Entry(
                    "enum",
                    simple,
                    enum.qualname,
                    f"public enum {simple}",
                    enum.doc,
                    values,
                    [
                        "`value()` gives the C++ value, `fromValue(long)` the constant.",
                    ],
                    enum.location,
                )
            )
        holder = naming.pascal(naming.identifier(self.module.name))
        if holder in taken:
            holder += "Functions"
        free = [
            replace(
                self.ref_member("function", m, "public static"),
                name=f"{holder}.{m.name}",
            )
            for m in self.free_methods()
        ]
        if free:
            entries.append(Entry("functions", holder, "", members=free))
        if self.sink.errors:
            raise BindError(self.sink.errors)
        package = self.package(self.module)
        example = [f"import {package}.*;", "", "public final class Main {"]
        example += ["    public static void main(String[] args) {"]
        if sample is not None:
            example += [
                f"        try ({sample} object = new {sample}()) {{",
                "            // ... use the object ...",
                "        }",
            ]
        elif entries:
            example.append(
                f"        System.out.println({entries[0].name}.class.getName());"
            )
        example += ["    }", "}"]
        return Reference(
            "java",
            "Java",
            "java",
            usage=[
                f"The classes are in the package `{package}`. Put the jar on the class "
                "path: it holds the native library of the platform it was built on. Java 22 "
                "or later is needed (Java 21 with `--enable-preview`); pass "
                "`--enable-native-access=ALL-UNNAMED` to avoid a warning.",
                "Every object holds a C++ object. `close()`, or a `try` with resources, "
                "releases it at once; otherwise the garbage collector does. Changing an "
                "object that C++ returned as `const` throws `IllegalArgumentException`.",
                exception_table(
                    "Java",
                    lambda m: f"{RT}.{m.java}"
                    if m.java == "NativeException"
                    else m.java,
                ),
            ],
            example="\n".join(example),
            entries=entries,
        )


class JavaBackend:
    name: ClassVar[str] = "java"
    schema_versions: ClassVar[tuple[int, ...]] = (1,)
    implemented: ClassVar[bool] = True

    def outputs(self, spec: OutputSpec) -> list[str]:
        # The classes are only known after parsing; build systems depend on these two.
        return ["sources.txt", "stamp.txt"]

    def generate(
        self, module: Module, index: TypeIndex, options: GenerateOptions
    ) -> list[GeneratedFile]:
        files = _Java(module, index, options).run()
        sources = "".join(f"{f.path}\n" for f in files)
        digest = hashlib.sha256(
            "".join(f.path + f.content for f in files).encode()
        ).hexdigest()
        return [
            *files,
            GeneratedFile("sources.txt", sources),
            GeneratedFile("stamp.txt", digest + "\n"),
        ]

    def reference(
        self, module: Module, index: TypeIndex, options: GenerateOptions
    ) -> Reference:
        return _Java(module, index, options).reference()
