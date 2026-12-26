# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Clang types -> :class:`TypeRef`.

The C++ spelling is rebuilt from the declarations rather than taken from libclang's
``spelling``: the spelling is as written (``const date &`` inside ``namespace
datetime``), and the canonical spelling exposes library internals (``std::__1::``,
default allocators). Rebuilding gives a fully qualified, portable spelling that
compiles in generated code and is identical on libc++, libstdc++ and the MSVC STL.
"""

from __future__ import annotations

from typing import Any

import clang.cindex as ci  # type: ignore[import-untyped]

from xbind.model.api import TypeRef

K = ci.TypeKind
C = ci.CursorKind

_BUILTIN = {
    K.BOOL: "bool",
    K.CHAR_S: "char",
    K.CHAR_U: "char",
    K.SCHAR: "signed char",
    K.UCHAR: "unsigned char",
    K.SHORT: "short",
    K.USHORT: "unsigned short",
    K.INT: "int",
    K.UINT: "unsigned int",
    K.LONG: "long",
    K.ULONG: "unsigned long",
    K.LONGLONG: "long long",
    K.ULONGLONG: "unsigned long long",
    K.FLOAT: "float",
    K.DOUBLE: "double",
    K.LONGDOUBLE: "long double",
    K.WCHAR: "wchar_t",
    K.CHAR16: "char16_t",
    K.CHAR32: "char32_t",
}

#: Typedefs kept by name so the spelling is portable (``unsigned long`` on one ABI is
#: ``unsigned long long`` on another).
_PORTABLE_TYPEDEFS = {
    "size_t",
    "ptrdiff_t",
    "int8_t",
    "int16_t",
    "int32_t",
    "int64_t",
    "uint8_t",
    "uint16_t",
    "uint32_t",
    "uint64_t",
    "intptr_t",
    "uintptr_t",
}

_STD_TEMPLATES = {
    "std::basic_string": "string",
    "std::basic_string_view": "string_view",
    "std::vector": "vector",
    "std::optional": "optional",
    "std::span": "span",
    "std::shared_ptr": "shared_ptr",
    "std::function": "function",
    "std::map": "map",
    "std::unordered_map": "map",
    "std::pair": "tuple",
    "std::tuple": "tuple",
    "std::variant": "variant",
}

#: How many template arguments the spelling keeps (the rest are defaulted ones such
#: as allocators and comparators).
_KEEP_ARGS = {"vector": 1, "optional": 1, "span": 1, "shared_ptr": 1, "map": 2}

_RECORD_KINDS = (
    C.CLASS_DECL,
    C.STRUCT_DECL,
    C.UNION_DECL,
    C.CLASS_TEMPLATE,
    C.CLASS_TEMPLATE_PARTIAL_SPECIALIZATION,
    C.ENUM_DECL,
)


_INDIRECT = (K.LVALUEREFERENCE, K.RVALUEREFERENCE, K.POINTER)


def qualname(cursor: Any) -> str:
    """``a::b::c`` for a declaration, skipping inline namespaces (``std::__1``)."""
    parts: list[str] = []
    cur = cursor
    while cur is not None and cur.kind != C.TRANSLATION_UNIT:
        if cur.kind == C.NAMESPACE:
            name = cur.spelling
            inline = False
            try:
                inline = bool(cur.is_inline_namespace())  # libclang >= 19 bindings
            except AttributeError:
                inline = name.startswith("__")
            if name and not inline:
                parts.append(name)
        elif (
            cur.kind in _RECORD_KINDS
            or cur.kind == C.TYPE_ALIAS_DECL
            or cur.kind == C.TYPEDEF_DECL
        ):
            if cur.spelling:
                parts.append(cur.spelling)
        elif cur.kind == C.LINKAGE_SPEC:
            pass
        cur = cur.semantic_parent
    return "::".join(reversed(parts))


def _portable(t: Any) -> str:
    """``std::size_t`` for a type imported with ``using ::size_t;``.

    Standard libraries declare some typedefs that way (MSVC all of them, libc++ the fixed-width
    ones). libclang then gives neither a typedef nor a declaration, only the spelling.
    """
    if t.kind != K.UNEXPOSED or t.get_canonical().kind not in _BUILTIN:
        return ""
    name = t.spelling.split()[-1].split("::")[-1]
    return f"std::{name}" if name in _PORTABLE_TYPEDEFS else ""


def _as_written(t: Any, i: int, canon: Any) -> Any:
    """Template argument ``i`` with its typedef (``std::vector<std::int64_t>``, not
    ``std::vector<long>``), as long as it is the same type as the canonical argument."""
    if i < t.get_num_template_arguments():
        arg = t.get_template_argument_type(i)
        if arg.kind != K.INVALID and arg.get_canonical() == canon:
            return arg
    return canon


class TypeMapper:
    """Builds :class:`TypeRef` values; ``aliases`` maps canonical template spellings
    to the qualified name of an annotated alias (``matrix<double>`` -> ``la::matrix_d``)."""

    def __init__(self, aliases: dict[str, str] | None = None) -> None:
        self.aliases = aliases or {}
        #: name -> type, for the typedefs that the class being read takes from a base with
        #: ``using typename base<T>::size_type;``. libclang gives those no declaration.
        self.introduced: dict[str, Any] = {}

    def name(self, decl: Any) -> str:
        """Name of a class or enum as generated code can write it: a template specialization
        goes by its alias, and so does whatever is declared inside it."""
        if decl.kind in (C.CLASS_DECL, C.STRUCT_DECL):
            t = decl.type.get_canonical()
            alias = self.aliases.get(t.spelling)
            if alias:
                return alias
            n = t.get_num_template_arguments()
            if n > 0:
                args = [t.get_template_argument_type(i) for i in range(n)]
                if any(
                    a.kind == K.INVALID for a in args
                ):  # a number or another template
                    return str(t.spelling)
                return f"{qualname(decl)}<{', '.join(self.make(a).cpp for a in args)}>"
        parent = decl.semantic_parent
        if (
            decl.spelling
            and parent is not None
            and parent.kind in (C.CLASS_DECL, C.STRUCT_DECL)
        ):
            return f"{self.name(parent)}::{decl.spelling}"
        return qualname(decl)

    def make(self, t: Any) -> TypeRef:
        ref = ""
        # ``using reference = T &;`` is a reference under another name.
        while t.kind not in _INDIRECT and t.get_canonical().kind in _INDIRECT:
            decl = t.get_declaration()
            t = (
                decl.underlying_typedef_type
                if t.kind == K.TYPEDEF
                else t.get_named_type()
                if t.kind == K.ELABORATED
                else t.get_canonical()
            )
        kind = t.kind
        if kind == K.LVALUEREFERENCE:
            ref, t = "lvalue", t.get_pointee()
        elif kind == K.RVALUEREFERENCE:
            ref, t = "rvalue", t.get_pointee()
        elif kind == K.POINTER:
            pointee = t.get_pointee()
            canon = pointee.get_canonical()
            if canon.kind in (K.CHAR_S, K.CHAR_U) and canon.is_const_qualified():
                return TypeRef("string", "const char*", const=True, ref="pointer")
            ref, t = "pointer", pointee
        const = t.is_const_qualified()
        core = self._core(t)
        if core.category == "unsupported":
            return core
        core.const = const
        core.ref = ref
        core.cpp = (
            ("const " if const else "")
            + core.cpp
            + {"": "", "lvalue": "&", "rvalue": "&&", "pointer": "*"}[ref]
        )
        if ref == "pointer" and core.category not in ("record", "void"):
            return TypeRef(
                "unsupported",
                core.cpp,
                reason="raw pointers are only supported to exposed classes",
            )
        return core

    # ------------------------------------------------------------------ internals
    def _core(self, t: Any) -> TypeRef:
        # Strip sugar, but keep portable typedefs (std::size_t, std::int64_t, ...).
        while t.kind in (K.ELABORATED, K.TYPEDEF) or t.kind.spelling == "Elaborated":
            if t.kind == K.TYPEDEF:
                decl = t.get_declaration()
                if (
                    decl.spelling in _PORTABLE_TYPEDEFS
                    and t.get_canonical().kind in _BUILTIN
                ):
                    return TypeRef("builtin", "std::" + decl.spelling)
                canon = t.get_canonical()
                alias = self.aliases.get(
                    canon.spelling.replace("const ", "", 1)
                    if canon.is_const_qualified()
                    else canon.spelling
                )
                if alias:
                    return TypeRef("record", alias, name=alias)
                t = decl.underlying_typedef_type
                continue
            named = t.get_named_type()
            if named.kind == t.kind:
                break
            t = named
        portable = _portable(t)
        if portable:
            return TypeRef("builtin", portable)
        if t.kind == K.UNEXPOSED:
            introduced = self.introduced.get(t.spelling.split("::")[-1])
            if (
                introduced is not None
                and introduced.get_canonical() == t.get_canonical()
            ):
                return self._core(introduced)
        if t.kind == K.AUTO or "auto" in t.spelling.split():
            return TypeRef("unsupported", t.spelling, reason="auto return type")
        canon = t.get_canonical()
        ck = canon.kind
        if ck == K.VOID:
            return TypeRef("void", "void")
        if ck in _BUILTIN:
            return TypeRef("builtin", _BUILTIN[ck])
        if ck == K.NULLPTR:
            return TypeRef("unsupported", "std::nullptr_t", reason="std::nullptr_t")
        if ck == K.ENUM:
            q = self.name(canon.get_declaration())
            return TypeRef("enum", q, name=q)
        if ck == K.RECORD:
            return self._record(canon, t)
        if ck == K.FUNCTIONPROTO:
            written = t if t.kind == K.FUNCTIONPROTO else canon
            ret = self.make(written.get_result())
            args = [self.make(a) for a in written.argument_types()]
            sig = f"{ret.cpp}({', '.join(a.cpp for a in args)})"
            bad = next((x for x in [ret, *args] if x.category == "unsupported"), None)
            if bad:
                return TypeRef("unsupported", sig, reason=bad.reason)
            return TypeRef("function", sig, args=[ret, *args])
        if ck in (K.CONSTANTARRAY, K.INCOMPLETEARRAY, K.VARIABLEARRAY):
            return TypeRef(
                "unsupported",
                t.spelling,
                reason="C arrays are not supported; use std::vector or std::span",
            )
        return TypeRef(
            "unsupported",
            t.spelling,
            reason=f"type kind {ck.spelling} is not supported",
        )

    def _record(self, canon: Any, written: Any) -> TypeRef:
        decl = canon.get_declaration()
        q = qualname(decl)
        spelled = (
            canon.spelling.replace("const ", "", 1)
            if canon.is_const_qualified()
            else canon.spelling
        )
        if spelled in self.aliases:
            alias = self.aliases[spelled]
            return TypeRef("record", alias, name=alias)
        nargs = canon.get_num_template_arguments()
        if nargs <= 0:
            q = self.name(decl)
            return TypeRef("record", q, name=q)
        category = _STD_TEMPLATES.get(q)
        if category is None:
            if q.startswith("std::"):
                return TypeRef(
                    "unsupported", q, reason=f"{q} is not supported by the bindings"
                )
            return TypeRef(
                "unsupported",
                spelled,
                reason="template specialization without an annotated alias "
                "(declare `using name EXPOSE = template<...>;`)",
            )
        args: list[TypeRef] = []
        for i in range(nargs):
            at = canon.get_template_argument_type(i)
            if at.kind == K.INVALID:
                continue  # non-type argument (e.g. std::span extent)
            args.append(self.make(_as_written(written, i, at)))
        if category in ("string", "string_view"):
            char = args[0].cpp if args else "char"
            if char != "char":
                return TypeRef(
                    "unsupported", q, reason=f"{q}<{char}> (only char strings)"
                )
            return TypeRef(
                category, "std::string" if category == "string" else "std::string_view"
            )
        keep = _KEEP_ARGS.get(category)
        if keep is not None:
            args = args[:keep]
        if category == "function":
            if not args or args[0].category != "function":
                return TypeRef(
                    "unsupported", spelled, reason="unrecognised std::function"
                )
            fn = args[0]
            return TypeRef("function", f"std::function<{fn.cpp}>", args=fn.args)
        bad = next(
            (a for a in args for x in a.walk() if x.category == "unsupported"), None
        )
        if bad is not None:
            inner = next(x for x in bad.walk() if x.category == "unsupported")
            return TypeRef("unsupported", spelled, reason=inner.reason)
        if category == "span" and nargs > 1:
            extent = (
                canon.get_template_argument_value(1)
                if hasattr(canon, "get_template_argument_value")
                else -1
            )
            if extent not in (-1, 18446744073709551615):
                return TypeRef("unsupported", spelled, reason="fixed-extent std::span")
        cpp = f"{q}<{', '.join(a.cpp for a in args)}>"
        return TypeRef(category, cpp, args=args)
