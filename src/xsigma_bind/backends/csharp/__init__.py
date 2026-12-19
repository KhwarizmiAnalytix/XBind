# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""C# backend (plan section 9.8, phase 7): classes over the C ABI, through function
pointers (``delegate* unmanaged``) and ``NativeLibrary``. It needs .NET 8 or later.

A C++ class becomes a C# class that extends the class of its first exposed base. C# has no
multiple inheritance, so every other base is reached with ``AsBase()`` and its methods are
copied. An EXTENSIBLE class can be extended in C#; C++ then calls the overrides. Every class
is ``partial``, so ``bindings/extensions/csharp/<Class>.cs`` can add members to it.

Output layout (relative to the output directory)::

    sources.txt             the files below, as a compiler argument file
    stamp.txt               fingerprint of their content, for build systems
    src/<Namespace>/*.cs    one file per class or enum, <Module>Library and <Module>
    src/Xsigma.Bind/        the runtime; left out when the module imports another one,
                            whose assembly already has it
"""

from __future__ import annotations

import hashlib
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar

from xsigma_bind import __version__
from xsigma_bind.backends import GeneratedFile, GenerateOptions, OutputSpec
from xsigma_bind.backends.capi.plan import CFunction, CParam, Plan, make_plan
from xsigma_bind.diagnostics import BindError, DiagnosticSink
from xsigma_bind.model import naming
from xsigma_bind.model.api import (
    Class,
    Doc,
    Enum,
    Function,
    Location,
    Module,
    TypeIndex,
    TypeRef,
)
from xsigma_bind.model.docs import docstring
from xsigma_bind.model.lowering import exception_mapping, selected
from xsigma_bind.model.value_kinds import has_invalid
from xsigma_bind.plugins import value_kinds

RUNTIME = Path(__file__).parent / "runtime"
RT = "global::Xsigma.Bind"
SYS = "global::System"
LIST = f"{SYS}.Collections.Generic.List"
DICT = f"{SYS}.Collections.Generic.Dictionary"
DATE = f"{SYS}.DateOnly"

_KEYWORDS = {
    "abstract",
    "as",
    "base",
    "bool",
    "break",
    "byte",
    "case",
    "catch",
    "char",
    "checked",
    "class",
    "const",
    "continue",
    "decimal",
    "default",
    "delegate",
    "do",
    "double",
    "else",
    "enum",
    "event",
    "explicit",
    "extern",
    "false",
    "finally",
    "fixed",
    "float",
    "for",
    "foreach",
    "goto",
    "if",
    "implicit",
    "in",
    "int",
    "interface",
    "internal",
    "is",
    "lock",
    "long",
    "namespace",
    "new",
    "null",
    "object",
    "operator",
    "out",
    "override",
    "params",
    "private",
    "protected",
    "public",
    "readonly",
    "ref",
    "return",
    "sbyte",
    "sealed",
    "short",
    "sizeof",
    "stackalloc",
    "static",
    "string",
    "struct",
    "switch",
    "this",
    "throw",
    "true",
    "try",
    "typeof",
    "uint",
    "ulong",
    "unchecked",
    "unsafe",
    "ushort",
    "using",
    "virtual",
    "void",
    "volatile",
    "while",
    "_",
}
#: Methods without parameters that every object already has.
_OBJECT_METHODS = {"GetType", "MemberwiseClone", "Finalize", "GetHashCode", "Dispose"}
#: Members of ``NativeObject`` that no method may hide, whatever its parameters.
_NATIVE_MEMBERS = {"NativeHandle", "NativeIsScript", "NativeAttach", "IsScript"}
#: Names that generated code uses for its locals.
_LOCALS = {"xcall", "xin", "xout", "xf"}
#: C++ integers that fit in a C# int; the others become long.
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
#: Letters of the C function pointer types (``Library.Function``), by C parameter kind.
_LETTER = {
    "packed": "PL",
    "callback": "P",
    "object": "P",
    "string": "P",
    "int": "L",
    "double": "D",
}
_NATIVE_TYPE = {"P": "nint", "I": "int", "L": "long", "D": "double"}
_STD_CODECS = {
    DATE: "Date",
    "string": "String",
    "double": "Double",
    "int": "Int",
    "long": "Long",
    "bool": "Bool",
    "double[]": "Doubles",
    "int[]": "Ints",
    "long[]": "Longs",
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
    #: A C++ virtual method that C# code may override.
    virtual: bool = False
    #: "override" or "new" when the base class has the method; set by ``resolve``.
    keyword: str = ""
    doc: Doc = field(default_factory=Doc)
    location: Location = field(default_factory=Location)


class _CSharp:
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
                if c.kind == "exception" and selected(c.only, "csharp")
            ),
            key=lambda c: c.qualname,
        )
        self.codecs: dict[str, tuple[str, str]] = {}
        self.members: dict[str, dict[tuple[str, ...], _Method]] = {}
        self.library = self.library_class(module)
        self.reserved = _KEYWORDS | _LOCALS

    # ------------------------------------------------------------- names
    @staticmethod
    def namespace(module: Module) -> str:
        package = module.package or naming.identifier(module.name).lower()
        return ".".join(naming.pascal(naming.identifier(s)) for s in package.split("."))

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
        return (
            simple
            if owner is self.module
            else f"global::{self.namespace(owner)}.{simple}"
        )

    def library_of(self, module: Module) -> str:
        if module is self.module:
            return self.library
        return f"global::{self.namespace(module)}.{self.library_class(module)}"

    def method_name(self, exposed: str, params: int, returns: TypeRef) -> str:
        name = naming.pascal(exposed)
        clash = name in _NATIVE_MEMBERS or (
            params == 0
            and (
                name in _OBJECT_METHODS
                or (
                    name == "ToString"
                    and returns.category not in ("string", "string_view")
                )
            )
        )
        return name + "_" if name in _KEYWORDS or clash else name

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

    def is_struct(self, t: TypeRef) -> bool:
        """Whether the C# type is a value type (so ``T?`` is ``Nullable<T>``)."""
        value = self.value(t)
        if value is not None:
            return value[0] in ("date", "double")
        return t.category in ("builtin", "enum", "tuple", "pair")

    def ctype(self, t: TypeRef, packed: bool = False, annotate: bool = True) -> str:
        """The C# type; ``packed`` is inside containers and callbacks, where a VALUE
        type with an invalid state can be null; ``annotate`` adds ``?`` to references."""
        value = self.value(t)
        if value is not None:
            wire, invalid = value
            if wire == "date":
                return DATE + ("?" if invalid else "")
            if wire == "string":
                return "string" + ("?" if invalid and annotate else "")
            return "double?" if invalid and packed else "double"
        if self.record(t):
            ref = "?" if t.category == "shared_ptr" and annotate else ""
            return self.name(self.record(t)) + ref
        if t.category == "enum":
            return self.name(t.name)
        if t.category in ("string", "string_view"):
            return "string"
        if t.category == "void":
            return "void"
        if t.category == "builtin":
            cpp = t.base_cpp
            return (
                "bool"
                if cpp == "bool"
                else "double"
                if cpp in ("float", "double", "long double")
                else "int"
                if cpp in _SMALL
                else "long"
            )
        if t.category == "optional":
            inner = t.args[0]
            text = self.ctype(inner, True, annotate).rstrip("?")
            return text + ("?" if self.is_struct(inner) or annotate else "")
        if t.category in ("vector", "span"):
            item = self.ctype(t.args[0], True, annotate)
            return (
                item + "[]" if item in ("int", "long", "double") else f"{LIST}<{item}>"
            )
        args = [self.ctype(a, True, annotate) for a in t.args]
        if t.category == "function":
            returns, params = args[0], args[1:]
            if returns == "void":
                return f"{SYS}.Action" + (f"<{', '.join(params)}>" if params else "")
            return f"{SYS}.Func<{', '.join([*params, returns])}>"
        if len(args) == 2 and t.category in ("map", "unordered_map"):
            return f"{DICT}<{', '.join(args)}>"
        return f"({', '.join(args)})"

    def codec(self, t: TypeRef) -> str:
        """Expression of type ``Codec<ctype(t, packed)>``; shared ones live in the library class."""
        clr = self.ctype(t, True, False)
        expr = ""
        value = self.value(t)
        if value is not None and value[1]:
            plain = {"date": "Date", "string": "String", "double": "Double"}[value[0]]
            make = "OptionalClass" if value[0] == "string" else "OptionalStruct"
            expr = f"{RT}.Codecs.{make}({RT}.Codecs.{plain})"
        elif t.category == "optional":
            # An optional VALUE with an invalid state is one nullable type, packed as two flags.
            inner = t.args[0]
            kind = "Struct" if self.is_struct(inner) else "Class"
            both = (self.value(inner) or ("", False))[1]
            make = f"Present{kind}" if both else f"Optional{kind}"
            expr = f"{RT}.Codecs.{make}({self.codec(inner)})"
        elif clr in _STD_CODECS:
            return f"{RT}.Codecs.{_STD_CODECS[clr]}"
        elif self.record(t):
            expr = f'{RT}.Codecs.Object<{clr}>("{self.record(t)}")'
        elif t.category == "enum":
            expr = f"{RT}.Codecs.Enumeration<{clr}>()"
        else:
            containers = {
                "vector": "ListOf",
                "span": "ListOf",
                "map": "MapOf",
                "unordered_map": "MapOf",
            }
            expr = (
                f"{RT}.Codecs.{containers.get(t.category, 'TupleOf')}"
                f"({', '.join(self.codec(a) for a in t.args)})"
            )
        if expr not in self.codecs:
            self.codecs[expr] = (f"Codec{len(self.codecs)}", self.ctype(t, True))
        return f"{self.library}.{self.codecs[expr][0]}"

    def check_types(self, owner: str, types: list[TypeRef], loc: Location) -> bool:
        for t in types:
            for x in t.walk():
                limit = {"tuple": 7, "pair": 7, "function": 17}.get(x.category, 99)
                if x.category == "optional" and x.args[0].category == "optional":
                    self.sink.error(
                        f"{owner}: C# has no type for {x.cpp}: an optional of an optional",
                        loc.file,
                        loc.line,
                        hint=f"hide it from C# with {self.module.prefix}_ONLY(...)",
                    )
                    return False
                if len(x.args) > limit or (
                    x.category in ("tuple", "pair") and len(x.args) < 2
                ):
                    self.sink.error(
                        f"{owner}: C# has no type for {x.cpp} with "
                        f"{len(x.args)} template arguments",
                        loc.file,
                        loc.line,
                        hint=f"hide it from C# with {self.module.prefix}_ONLY(...)",
                    )
                    return False
        return True

    # ------------------------------------------------------------- members
    def signature(self, m: _Method) -> tuple[str, ...]:
        return (m.name, *(self.ctype(p.type, True, False) for p in m.params))

    def methods_of(self, qualname: str) -> list[_Method]:
        """The C# methods for the C functions of one class."""
        simple = self.simple(qualname)
        fns = self.by_class.get(qualname, [])
        bases = {(id(f.source), len(f.params)): f for f in fns if f.kind == "base"}
        out = []
        for f in fns:
            if f.kind not in ("method", "static", "operator", "get", "set"):
                continue
            decl = f.source or f.member
            assert decl is not None
            if not selected(decl.only, "csharp"):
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
            name = self.method_name(name, len(f.params), f.returns)
            m = _Method(
                name + "_" if name == simple else name,
                f.params,
                f.returns,
                f,
                bases.get((id(f.source), len(f.params))),
                doc=decl.doc,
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
                name = self.method_name(v.exposed_name, len(params), v.returns)
                out.append(
                    _Method(
                        name + "_" if name == simple else name,
                        params,
                        v.returns,
                        None,
                        abstract=v.pure,
                        protected=True,
                        doc=v.doc,
                        location=v.location,
                    )
                )
        return out

    def csharp_base(self, cls: Class) -> str:
        return cls.effective_bases[0] if cls.effective_bases else ""

    def virtual_signatures(self, qualname: str) -> set[tuple[str, ...]]:
        """The methods of an EXTENSIBLE class that C++ calls through its vtable."""
        cls = self.index.classes[qualname]
        if not cls.extensible:
            return set()
        simple = self.simple(qualname)
        out = set()
        for v, _ in self.overridable.get(qualname, []):
            name = self.method_name(v.exposed_name, len(v.params), v.returns)
            out.add(
                (
                    name + "_" if name == simple else name,
                    *(self.ctype(p.type, True, False) for p in v.params),
                )
            )
        return out

    def resolve(
        self, qualname: str
    ) -> tuple[list[_Method], dict[tuple[str, ...], _Method]]:
        """(methods the C# class declares, every method it has)."""
        cls = self.index.classes[qualname]
        base = self.csharp_base(cls)
        chain: set[str] = set()
        inherited: dict[tuple[str, ...], _Method] = {}
        if base:
            if base not in self.members:
                self.resolve(base)
            inherited = dict(self.members[base])
            chain = {base, *self.index.classes[base].ancestors}
        virtuals = self.virtual_signatures(qualname)
        own: dict[tuple[str, ...], _Method] = {}

        def declare(sig: tuple[str, ...], m: _Method) -> None:
            before = inherited.get(sig)
            m.keyword = ""
            m.virtual = not m.static and (sig in virtuals or m.abstract)
            if m.name == "ToString" and not m.params and not m.static:
                m.keyword = "override"
            elif before is not None:
                reuses = (
                    not m.static
                    and not before.static
                    and (before.virtual or before.abstract)
                    and self.covariant(m.returns, before.returns)
                )
                m.keyword = "override" if reuses else "new"
                m.virtual = m.virtual or reuses
            own[sig] = m

        for m in self.methods_of(qualname):
            sig = self.signature(m)
            if sig in own:
                warnings.warn(
                    f"{m.location.file}:{m.location.line}: {qualname}: C# cannot tell "
                    f"this overload of {m.name} from another one; it is left out",
                    stacklevel=1,
                )
                continue
            declare(sig, m)
        # The other bases: C# can only extend one class.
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
                    declare(
                        sig, _Method(**{**m.__dict__, "abstract": False, "base": None})
                    )
        # Nothing stays abstract in a class that C++ implements.
        if not cls.extensible:
            for sig, m in inherited.items():
                if m.abstract and sig not in own:
                    declare(
                        sig, _Method(**{**m.__dict__, "abstract": False, "base": None})
                    )
        every = {**inherited, **own}
        self.members[qualname] = every
        return list(own.values()), every

    def covariant(self, new: TypeRef, old: TypeRef) -> bool:
        a, b = self.ctype(new, True, False), self.ctype(old, True, False)
        x, y = self.record(new), self.record(old)
        if a == b:
            return True
        while x and x in self.index.classes:
            if x == y:
                return True
            x = self.csharp_base(self.index.classes[x])
        return False

    # ------------------------------------------------------------- code
    @staticmethod
    def xmldoc(doc: Doc, pad: str, names: dict[str, str] | None = None) -> list[str]:
        def safe(text: str) -> str:
            return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

        body = safe(docstring(Doc(brief=doc.brief, text=doc.text))).splitlines()
        out = []
        if body:
            out += [
                f"{pad}/// <summary>",
                *(f"{pad}/// {x}".rstrip() for x in body),
                f"{pad}/// </summary>",
            ]
        for k, v in doc.params.items():
            if names and k in names:
                out.append(f'{pad}/// <param name="{names[k]}">{safe(v)}</param>')
        if doc.returns and names is not None:
            out.append(f"{pad}/// <returns>{safe(doc.returns)}</returns>")
        return out

    def pointer_type(self, fn: CFunction) -> str:
        letters = "PL" if fn.kind == "script" else ""
        if fn.kind in ("method", "base", "operator", "get", "set") and not (
            fn.member is not None and fn.member.static
        ):
            letters += "P"
        letters += "".join(_LETTER.get(p.form, "I") for p in fn.params)
        letters += {"void": "", "packed": "PP"}.get(fn.result, "P")
        types = [_NATIVE_TYPE[c] for c in letters]
        return f"delegate* unmanaged[Cdecl]<{', '.join([*types, 'int'])}>"

    def constant(self, fn: CFunction, out: dict[str, str]) -> str:
        """The function pointer of a C function, as a constant of the class being written."""
        if fn.name not in out:
            prefix = next(p.prefix for p in self.plans.values() if fn in p.functions)
            owner = next(p.module for p in self.plans.values() if fn in p.functions)
            pointer = self.pointer_type(fn)
            out[fn.name] = (
                f"    private static readonly {pointer} xf{len(out)} =\n"
                f"            ({pointer}){self.library_of(owner)}.Lib.Function("
                f'"{fn.name[len(prefix) :]}");'
            )
        return f"xf{list(out).index(fn.name)}"

    def read(self, reader: str, t: TypeRef) -> str:
        """Expression for an argument that C++ passes to C# code."""
        cls = self.index.classes.get(t.name) if t.category == "record" else None
        lent = (
            cls is not None
            and cls.kind == "handle"
            and (cls.polymorphic or not cls.copyable)
        )
        return (
            f"{reader}.Lent({self.codec(t)})"
            if lent
            else f"{self.codec(t)}.Read({reader})"
        )

    def argument(self, p: CParam, name: str, setup: list[str]) -> list[str]:
        t = p.type
        if p.form == "packed":
            return [f"xcall.Pack({self.codec(t)}, {name})", "xcall.Size()"]
        if p.form == "callback":
            args = ", ".join(self.read("xin", a) for a in t.args[1:])
            call = f"{name}({args})"
            body = (
                call
                if t.args[0].category == "void"
                else f"{self.codec(t.args[0])}.Write(xout, {call})"
            )
            setup.append(
                f"var {name}Call = xcall.Function({name}, (xin, xout) => {body});"
            )
            return [f"{name}Call"]
        return [
            {
                "int": f"(long){name}",
                "bool": f"({name} ? 1 : 0)",
                "enum": f"(int){name}",
                "date": f"{RT}.Call.DateIn({name})",
                "double": name,
            }.get(p.form, f"xcall.In({name})")
        ]

    def result(self, fn: CFunction) -> str:
        t = fn.returns
        csharp = self.ctype(t, False, False)
        if fn.result == "object":
            bang = "" if t.category == "shared_ptr" else "!"
            return f'xcall.GetObject<{csharp}>("{self.record(t)}"){bang}'
        if fn.result == "packed":
            return f"xcall.Unpack({self.codec(t)})"
        if fn.result == "enum":
            return f"{RT}.Call.EnumOut<{csharp}>(xcall.GetInt())"
        if fn.result == "int":
            return "(int)xcall.GetLong()" if csharp == "int" else "xcall.GetLong()"
        value = self.value(t)
        nullable = value is not None and value[1]
        return {
            "bool": "xcall.GetBool()",
            "double": "xcall.GetDouble()",
            "date": "xcall.GetDateOrNull()" if nullable else "xcall.GetDate()",
            "string": "xcall.GetStringOrNull()" if nullable else "xcall.GetString()",
        }[fn.result]

    def call(
        self, fn: CFunction, handle: str, names: list[str], lead: list[str]
    ) -> list[str]:
        """Statements that call ``fn`` with the C# variables ``names``."""
        setup: list[str] = []
        args = list(lead)
        for p, n in zip(fn.params, names, strict=True):
            args += self.argument(p, n, setup)
        if fn.result != "void":
            args.append("xcall.Out()")
        if fn.result == "packed":
            args.append("xcall.OutSize()")
        return [*setup, f"xcall.Check({handle}({', '.join(args)}));"]

    def declaration(self, m: _Method, names: list[str]) -> str:
        params = ", ".join(
            f"{self.ctype(p.type)} {n}" for p, n in zip(m.params, names, strict=True)
        )
        return f"{self.ctype(m.returns)} {m.name}({params})"

    def modifiers(self, m: _Method, abstract: bool) -> str:
        words = ["protected" if m.protected else "public"]
        if m.static:
            words.append("static")
            if m.keyword == "new":
                words.append("new")
        elif abstract:
            words.append("abstract")
            if m.keyword == "override":
                words.append("override")
        elif m.keyword == "override":
            words.append("override")
        elif m.keyword == "new":
            words += ["new", "virtual"] if m.virtual else ["new"]
        elif m.virtual:
            words.append("virtual")
        return " ".join(words)

    def method(self, m: _Method, handles: dict[str, str], abstract: bool) -> list[str]:
        names = [self.param_name(p, i) for i, p in enumerate(m.params)]
        out = self.xmldoc(
            m.doc, "    ", {p.name: n for p, n in zip(m.params, names, strict=True)}
        )
        head = f"    {self.modifiers(m, abstract)} {self.declaration(m, names)}"
        if abstract:
            return [*out, head + ";"]
        out.append(head)
        if m.fn is None:
            return [
                *out,
                "    {",
                (
                    f'        throw new {SYS}.NotSupportedException("{m.name} is a '
                    'protected C++ method");'
                ),
                "    }",
            ]
        handle = self.constant(m.fn, handles)
        body = []
        if m.base is not None:  # reached with base: C++ would call the override again
            body.append(
                f"var xf = NativeIsScript ? {self.constant(m.base, handles)} : {handle};"
            )
            handle = "xf"
        lib = self.owner_library(m.fn)
        body += self.call(m.fn, handle, names, [] if m.static else ["xcall.In(this)"])
        if m.fn.result != "void":
            body.append(f"return {self.result(m.fn)};")
        return [
            *out,
            "    {",
            f"        using var xcall = {lib}.Lib.NewCall();",
            *(f"        {x}" for x in body),
            "    }",
        ]

    def owner_library(self, fn: CFunction) -> str:
        owner = next(p.module for p in self.plans.values() if fn in p.functions)
        return self.library_of(owner)

    def constructors(self, cls: Class, handles: dict[str, str]) -> list[str]:
        groups: dict[tuple[str, ...], dict[str, CFunction]] = {}
        for fn in self.by_class.get(cls.qualname, []):
            if (
                fn.kind in ("constructor", "script")
                and fn.source is not None
                and selected(fn.source.only, "csharp")
                and self.check_types(
                    cls.qualname, [p.type for p in fn.params], fn.source.location
                )
            ):
                sig = tuple(self.ctype(p.type, True, False) for p in fn.params)
                groups.setdefault(sig, {}).setdefault(fn.kind, fn)
        out = []
        simple = self.simple(cls.qualname)
        for group in groups.values():
            made, script = group.get("constructor"), group.get("script")
            first = made or script
            assert first is not None and first.source is not None
            names = [self.param_name(p, i) for i, p in enumerate(first.params)]
            params = ", ".join(
                f"{self.ctype(p.type)} {n}"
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
                    ["xcall.Script(xScript, this)", "xScript.Overridden(this)"],
                )
                if script
                else []
            )
            lines = [*new, *scripted]
            if new and scripted:
                lines = [
                    f"if (GetType() == typeof({simple}))",
                    "{",
                    *(f"    {x}" for x in new),
                    "}",
                    "else",
                    "{",
                    *(f"    {x}" for x in scripted),
                    "}",
                ]
            doc = self.xmldoc(
                first.source.doc,
                "    ",
                {p.name: n for p, n in zip(first.params, names, strict=True)},
            )
            out += [
                "",
                *doc,
                f"    {'public' if made else 'protected'} {simple}({params})",
                f"        : base(({RT}.Handle?)null)",
                "    {",
                f"        using var xcall = {self.library}.Lib.NewCall();",
                *(f"        {x}" for x in lines),
                "        xcall.Attach(this);",
                "    }",
            ]
        return out

    def script_support(self, cls: Class) -> list[str]:
        simple = self.simple(cls.qualname)
        methods = self.overridable[cls.qualname]
        table, cases = [], []
        for i, (v, _) in enumerate(methods):
            name = self.method_name(v.exposed_name, len(v.params), v.returns)
            name = name + "_" if name == simple else name
            types = "".join(
                f", typeof({self.ctype(p.type, True, False)})" for p in v.params
            )
            table.append(
                f'        new {RT}.ScriptType<{simple}>.Virtual("{name}"{types})'
            )
            args, reads = [], []
            for j, p in enumerate(v.params):
                reads.append(f"                var a{j} = {self.read('xin', p.type)};")
                args.append(f"a{j}")
            call = f"self.{name}({', '.join(args)})"
            if v.returns.category != "void":
                call = f"{self.codec(v.returns)}.Write(xout, {call})"
            cases += [
                f"            case {i}:",
                "            {",
                *reads,
                f"                {call};",
                "                break;",
                "            }",
            ]
        return [
            "",
            f"    private static readonly {RT}.ScriptType<{simple}> xScript = new(",
            "        xDispatch,",
            f"        new {RT}.ScriptType<{simple}>.Virtual[]",
            "        {",
            ",\n".join(f"    {x}" for x in table),
            "        });",
            "",
            "    /// <summary>Calls from C++.</summary>",
            f"    private static void xDispatch({simple} self, int method, {RT}.Reader xin,",
            f"        {RT}.Writer xout)",
            "    {",
            "        switch (method)",
            "        {",
            *cases,
            "            default:",
            (
                f'                throw new {SYS}.ArgumentException("no method " + method);'
            ),
            "        }",
            "    }",
        ]

    def class_file(self, cls: Class) -> str:
        simple = self.simple(cls.qualname)
        own, every = self.resolve(cls.qualname)
        base = self.csharp_base(cls)
        remaining = [m for m in every.values() if m.abstract]
        abstract = cls.extensible and (cls.abstract or bool(remaining))
        handles: dict[str, str] = {}
        body = self.constructors(cls, handles)
        body += [
            "",
            "    /// <summary>For generated code.</summary>",
            f"    protected internal {simple}({RT}.Handle? handle)",
            "        : base(handle)",
            "    {",
            "    }",
        ]
        for m in sorted(own, key=lambda m: not m.static):
            body += ["", *self.method(m, handles, m.abstract)]
            if (
                m.fn is not None
                and m.fn.kind == "operator"
                and m.name == "EqualTo"
                and self.record(m.params[0].type) == cls.qualname
            ):
                hashed = self.hashed(every)
                body += [
                    "",
                    f"    public override bool Equals(object? other) => other is {simple} o && EqualTo(o);",
                    "",
                    *(
                        []
                        if hashed
                        else [
                            (
                                "    /// <remarks>The same for all, so slow in large maps: give "
                                "the C++ class a hash() that agrees with ==.</remarks>"
                            )
                        ]
                    ),
                    f"    public override int GetHashCode() => {hashed or f'typeof({simple}).GetHashCode()'};",
                ]
        chain = {base, *self.index.classes[base].ancestors} if base else set()
        for other in cls.ancestors:
            if other not in chain and other in self.index.classes:
                name = self.name(other)
                body += [
                    "",
                    f"    /// <summary>This object as its C++ base {other}.</summary>",
                    f"    public {name} As{self.simple(other)}() =>",
                    f'        {self.library}.Lib.View<{name}>(this, "{other}");',
                ]
        if cls.extensible:
            body += self.script_support(cls)
        if abstract:
            body += [
                "",
                "    /// <summary>An object implemented in C++.</summary>",
                f"    internal sealed class xNative : {simple}",
                "    {",
                f"        internal xNative({RT}.Handle handle)",
                "            : base(handle)",
                "        {",
                "        }",
            ]
            for m in remaining:
                plain = _Method(
                    **{
                        **m.__dict__,
                        "abstract": False,
                        "base": None,
                        "doc": Doc(),
                        "keyword": "override",
                    }
                )
                body += [
                    "",
                    *(
                        f"    {x}" if x else x
                        for x in self.method(plain, handles, False)
                    ),
                ]
            body.append("    }")
        doc = self.xmldoc(cls.doc, "")
        if not cls.extensible:
            note = "C++ does not call methods overridden in C#: the class is not EXTENSIBLE."
            doc = (
                [*doc[:-1], "/// <para>" + note + "</para>", "/// </summary>"]
                if doc
                else [f"/// <summary>{note}</summary>"]
            )
        extends = self.name(base) if base else f"{RT}.NativeObject"
        head = f"public {'abstract ' if abstract else ''}unsafe partial class {simple} : {extends}"
        return "\n".join([*doc, head, "{", *handles.values(), *body, "}"]) + "\n"

    @staticmethod
    def hashed(methods: dict[tuple[str, ...], _Method]) -> str:
        """The hash code from the C++ ``hash()``, or "" if the class has none."""
        m = methods.get(("Hash",))
        if m is None or m.static or m.fn is None or m.fn.result != "int":
            return ""
        return "Hash().GetHashCode()"

    def exception_file(self, cls: Class) -> str:
        simple = self.simple(cls.qualname)
        base = next(
            (
                self.name(a)
                for a in cls.ancestors
                if a in self.index.classes
                and self.index.classes[a].kind == "exception"
                and selected(self.index.classes[a].only, "csharp")
            ),
            "",
        )
        if not base:
            standard = exception_mapping(cls).csharp
            base = f"{RT if standard == 'NativeException' else SYS}.{standard}"
        return (
            "\n".join(
                [
                    *self.xmldoc(cls.doc, ""),
                    f"public class {simple} : {base}",
                    "{",
                    f"    public {simple}(string message)",
                    "        : base(message)",
                    "    {",
                    "    }",
                    "}",
                ]
            )
            + "\n"
        )

    @staticmethod
    def enumerators(enum: Enum) -> list[str]:
        """Pascal-case names: ``FOLLOWING_DAY`` -> ``FollowingDay``; as written if that repeats."""

        def pretty(name: str) -> str:
            if name == name.upper():
                name = "".join(p.capitalize() for p in name.split("_") if p) or name
            else:
                name = naming.pascal(name)
            return "_" + name if name[:1].isdigit() else name

        names = [pretty(v.name) for v in enum.values]
        if len(set(names)) != len(names):
            names = [v.name for v in enum.values]
        return [n + "_" if n in _KEYWORDS else n for n in names]

    def enum_file(self, enum: Enum) -> str:
        simple = self.simple(enum.qualname)
        values = []
        for i, (v, name) in enumerate(
            zip(enum.values, self.enumerators(enum), strict=True)
        ):
            end = "" if i == len(enum.values) - 1 else ","
            values += [
                *self.xmldoc(Doc(brief=v.doc), "    "),
                f"    {name} = {v.value}{end}",
            ]
        return (
            "\n".join(
                [
                    *self.xmldoc(enum.doc, ""),
                    f"public enum {simple} : int",
                    "{",
                    *values,
                    "}",
                ]
            )
            + "\n"
        )

    def functions_file(self, name: str) -> str:
        handles: dict[str, str] = {}
        seen: set[tuple[str, ...]] = set()
        body: list[str] = []
        for fn in self.plans[self.module.name].functions:
            src = fn.source
            if (
                fn.kind != "function"
                or src is None
                or not selected(src.only, "csharp")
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
            m = _Method(
                self.method_name(label, len(fn.params), fn.returns),
                fn.params,
                fn.returns,
                fn,
                static=True,
                doc=src.doc,
                location=src.location,
            )
            if m.name == name:
                m.name += "_"
            sig = self.signature(m)
            if sig in seen:
                warnings.warn(
                    f"{src.location.file}:{src.location.line}: C# cannot tell this "
                    f"overload of {src.qualname} from another one; it is left out",
                    stacklevel=1,
                )
                continue
            seen.add(sig)
            body += ["", *self.method(m, handles, False)]
        if not seen:
            return ""
        return (
            "\n".join(
                [
                    f"/// <summary>Free functions of {self.module.namespace or self.module.name}.</summary>",
                    f"public static unsafe partial class {name}",
                    "{",
                    *handles.values(),
                    *body,
                    "}",
                ]
            )
            + "\n"
        )

    def library_file(self) -> str:
        plan = self.plans[self.module.name]
        imports = ", ".join(
            f'["{m.name}"] = {self.library_of(m)}.Lib' for m in self.index.imported
        )
        out = [
            f"/// <summary>The native library of {self.module.name}. For generated code.</summary>",
            f"public static unsafe class {self.library}",
            "{",
            (
                f"    public static readonly {RT}.Library Lib = {RT}.Library.Load("
                f'typeof({self.library}), "{plan.prefix}", "{self.module.name}",'
                f"\n        new {SYS}.Collections.Generic.Dictionary<string, {RT}.Library> "
                f"{{ {imports} }});"
            ),
            "",
        ]
        out += [
            f"    public static readonly {RT}.Codec<{clr}> {name} =\n            {expr};".replace(
                f"{self.library}.Codec", "Codec"
            )
            for expr, (name, clr) in self.codecs.items()
        ]
        out += ["", f"    static {self.library}()", "    {"]
        for cls in plan.classes:
            if not selected(cls.only, "csharp"):
                continue
            simple = self.simple(cls.qualname)
            abstract = cls.extensible and (
                cls.abstract
                or any(m.abstract for m in self.members[cls.qualname].values())
            )
            make = f"{simple}.xNative" if abstract else simple
            out.append(
                f'        Lib.Register("{cls.qualname}", typeof({simple}), '
                f"h => new {make}(h));"
            )
        out += [
            f'        Lib.RegisterError("{c.qualname}", m => new {self.simple(c.qualname)}(m));'
            for c in self.exceptions
        ]
        return "\n".join([*out, "    }", "}"]) + "\n"

    def run(self) -> list[GeneratedFile]:
        namespace = self.namespace(self.module)
        files: dict[str, str] = {}

        def add(name: str, text: str, location: Location) -> None:
            if name in files:
                self.sink.error(
                    f"two C# classes would be called {name}",
                    location.file,
                    location.line,
                    hint=f'rename it with {self.module.prefix}_NAME("...")',
                )
            files[name] = text

        for cls in self.plans[self.module.name].classes:
            if selected(cls.only, "csharp"):
                add(self.simple(cls.qualname), self.class_file(cls), cls.location)
        for cls in self.exceptions:
            add(self.simple(cls.qualname), self.exception_file(cls), cls.location)
        for enum in self.module.enums:
            if selected(enum.only, "csharp"):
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
            f"// Generated by XsigmaBind {__version__} from {self.module.name}'s api.json. "
            f"Do not edit.\n#nullable enable annotations\n#nullable disable warnings\n\nnamespace {namespace};\n\n"
        )
        folder = "src/" + namespace.replace(".", "/")
        out = [
            self.options.source(f"{folder}/{n}.cs", banner + text)
            for n, text in files.items()
        ]
        if not self.index.imported:
            out += [
                GeneratedFile(
                    f"src/Xsigma.Bind/{p.name}", p.read_text(encoding="utf-8")
                )
                for p in sorted(RUNTIME.glob("*.cs"))
            ]
        return out


class CSharpBackend:
    name: ClassVar[str] = "csharp"
    schema_versions: ClassVar[tuple[int, ...]] = (1,)
    implemented: ClassVar[bool] = True

    def outputs(self, spec: OutputSpec) -> list[str]:
        # The classes are only known after parsing; build systems depend on these two.
        return ["sources.txt", "stamp.txt"]

    def generate(
        self, module: Module, index: TypeIndex, options: GenerateOptions
    ) -> list[GeneratedFile]:
        files = _CSharp(module, index, options).run()
        sources = "".join(f"{f.path}\n" for f in files)
        digest = hashlib.sha256(
            "".join(f.path + f.content for f in files).encode()
        ).hexdigest()
        return [
            *files,
            GeneratedFile("sources.txt", sources),
            GeneratedFile("stamp.txt", digest + "\n"),
        ]
