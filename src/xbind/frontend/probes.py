# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Ask the compiler what the AST of the headers does not show.

libclang lists neither the members of an instantiated template (``matrix<double>``) nor
implicit constructors, and it does not say whether a class can be copied. So the headers are
parsed again with a few declarations added after them::

    struct __xsb_p0 : la::matrix_d { __xsb_p0() = default; using la::matrix_d::rows; ... };
    enum class __xsb_t0 : int { copyable = __is_constructible(la::matrix_d, const la::matrix_d &) };

A using declaration refers to the members with the template arguments filled in, and the
compiler deletes the defaulted constructor when the base has none to call. Members of
base templates are read the same way, which can take another round: the arguments of a base
are only known once its derived class has been read.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import clang.cindex as ci  # type: ignore[import-untyped]

C = ci.CursorKind
K = ci.TypeKind

CLASS_KINDS = (C.CLASS_DECL, C.STRUCT_DECL)
_PATTERN_KINDS = (C.CLASS_TEMPLATE, C.CLASS_TEMPLATE_PARTIAL_SPECIALIZATION)
_MEMBER_KINDS = (
    C.CXX_METHOD,
    C.FIELD_DECL,
    C.VAR_DECL,
    C.ENUM_DECL,
    C.USING_DECLARATION,
)

_TRAITS = {
    "default_constructible": "__is_constructible({0})",
    "copyable": "__is_constructible({0}, const {0}&)",
    "assignable": "__is_assignable({0}&, const {0}&)",
    "destructible": "__is_destructible({0})",
    "virtual_destructor": "__has_virtual_destructor({0})",
    "abstract": "__is_abstract({0})",
    "polymorphic": "__is_polymorphic({0})",
}

#: What ``using base::name;`` accepts; a constructor of a base template has no such name.
_NAME = re.compile(r"[A-Za-z_]\w*|operator.*")

Place = tuple[str, int, int]


def place(cursor: Any) -> Place:
    """Where a declaration is written; an instantiated member keeps its template's place."""
    loc = cursor.location
    return (loc.file.name if loc.file else "", loc.line, loc.column)


def class_key(t: Any) -> str:
    """Canonical spelling of a class type, without const."""
    text: str = t.get_canonical().spelling
    return text.removeprefix("const ")


def pattern_of(decl: Any) -> Any:
    """The template a specialization is instantiated from; None for a plain class and for an
    explicit specialization, which has members of its own."""
    pattern = ci.conf.lib.clang_getSpecializedCursorTemplate(decl)
    if pattern is None or pattern.kind not in _PATTERN_KINDS:
        return None
    return pattern if place(pattern) == place(decl) else None


def targets_of(using: Any) -> list[Any]:
    """The declarations a using declaration refers to."""
    ref = using.referenced
    if ref is None:
        return []
    n = ci.conf.lib.clang_getNumOverloadedDecls(ref)
    if n == 0:
        return [ref]
    return [ci.conf.lib.clang_getOverloadedDecl(ref, i) for i in range(n)]


@dataclass
class Members:
    """What the parser needs to read one class."""

    #: Cursor whose children are the members as written: the class, or its template.
    written: Any
    #: The class is an instantiated template, so types come from ``instances``.
    template: bool = False
    instances: dict[Place, Any] = field(default_factory=dict)
    #: Constructors, including inherited ones, but none without parameters.
    constructors: list[Any] = field(default_factory=list)
    #: name -> members that a using declaration of the template brings in
    introduced: dict[str, list[Any]] = field(default_factory=dict)
    #: name -> values of an enum of the template
    enums: dict[str, dict[str, int]] = field(default_factory=dict)
    #: position in the base list -> base type
    bases: dict[int, Any] = field(default_factory=dict)
    traits: dict[str, bool] = field(default_factory=dict)
    final: bool = False
    exception: bool = False
    #: A derived class can be default constructed (None: not known). Unlike the trait of the
    #: same name, this holds for abstract classes and protected constructors.
    derived_constructible: bool | None = None
    derived_copyable: bool | None = None

    def real(self, written: Any) -> Any:
        """The member with its template arguments filled in, or None if there is none."""
        return self.instances.get(place(written)) if self.template else written


class Probes:
    """``is_local`` tells whether a declaration is in the library's own headers."""

    def __init__(self, is_local: Callable[[Any], bool]) -> None:
        self.is_local = is_local
        self.text = ""
        #: place of a class template -> (file, offset) of its ``final``, which has to go
        #: because a probe derives from the class.
        self.finals: dict[Place, tuple[str, int]] = {}
        self._keys: list[str] = []
        self._structs: dict[str, Any] = {}
        self._traits: dict[str, dict[str, bool]] = {}

    def plan(self, scope: Any, exposed: Iterator[tuple[str, Any]]) -> bool:
        """Read the answers found in ``scope``; True when another parse is needed.
        ``exposed`` yields the spelling and the declaration of each exposed class."""
        self._read(scope)
        wanted: dict[str, list[str]] = {}
        for spelling, decl in exposed:
            self._want(spelling, decl, True, wanted)
        self._keys = list(wanted)
        text = "".join(
            line.replace("#", str(i))
            for i, lines in enumerate(wanted.values())
            for line in lines
        )
        changed = text != self.text
        self.text = text
        return changed

    def members(self, decl: Any) -> Members:
        pattern = pattern_of(decl)
        key = class_key(decl.type)
        out = Members(
            pattern if pattern is not None else decl,
            pattern is not None,
            traits=self._traits.get(key, {}),
        )
        out.exception = out.traits.get("exception", False)
        out.final = place(out.written) in self.finals
        struct = self._structs.get(key)
        if struct is None:
            return out
        for c in struct.get_children():
            if c.kind == C.TYPE_ALIAS_DECL:
                out.bases[int(c.spelling.rsplit("_b", 1)[1])] = (
                    c.underlying_typedef_type
                )
            elif c.kind == C.ENUM_DECL:
                out.enums[c.spelling.removeprefix("__xsb_e_")] = {
                    e.spelling: int(e.enum_value) for e in c.get_children()
                }
            elif c.kind == C.CONSTRUCTOR:
                if c.is_copy_constructor():
                    out.derived_copyable = not c.is_deleted_method()
                else:
                    out.derived_constructible = not c.is_deleted_method()
            elif c.kind == C.USING_DECLARATION:
                for d in targets_of(c):
                    own = class_key(d.semantic_parent.type) == key
                    if d.kind == C.CONSTRUCTOR:
                        out.constructors.append(d)
                    if own:
                        out.instances[place(d)] = d
                    elif d.kind != C.CONSTRUCTOR:
                        out.introduced.setdefault(c.spelling, []).append(d)
        return out

    # ------------------------------------------------------------------ internals
    def _read(self, scope: Any) -> None:
        self._structs, self._traits = {}, {}
        for c in scope.get_children():
            if c.spelling.startswith("__xsb_p"):
                self._structs[self._keys[int(c.spelling[7:])]] = c
            elif c.spelling.startswith(("__xsb_t", "__xsb_x")):
                self._traits.setdefault(self._keys[int(c.spelling[7:])], {}).update(
                    {e.spelling: bool(e.enum_value) for e in c.get_children()}
                )

    def _want(
        self, spelling: str, decl: Any, exposed: bool, wanted: dict[str, list[str]]
    ) -> None:
        key = class_key(decl.type)
        if key in wanted:
            return
        pattern = pattern_of(decl)
        written = pattern if pattern is not None else decl
        lines: list[str] = []
        wanted[key] = lines
        names: list[str] = []
        extra: list[str] = []
        final = False
        known = self.members(decl).bases
        position = 0
        for c in written.get_children():
            if c.kind == C.CXX_FINAL_ATTR:
                if pattern is None:
                    final = True
                else:
                    self.finals[place(pattern)] = (
                        c.location.file.name,
                        c.location.offset,
                    )
            elif c.kind == C.CXX_BASE_SPECIFIER:
                t = c.type
                if t.get_canonical().kind != K.RECORD:
                    name = next(
                        (
                            x.spelling
                            for x in c.get_children()
                            if x.kind == C.TEMPLATE_REF
                        ),
                        "",
                    )
                    if name:
                        extra.append(f"using __xsb_b{position} = {name};")
                    t = known.get(position)
                if t is not None:
                    self._want_base(t, wanted)
                position += 1
            elif (
                c.kind in _MEMBER_KINDS
                and pattern is not None
                and c.spelling not in names
                and _NAME.fullmatch(c.spelling)
            ):
                names.append(c.spelling)
                if c.kind == C.ENUM_DECL:
                    constants = ", ".join(
                        f"{e.spelling} = static_cast<long long>({spelling}::{c.spelling}::"
                        f"{e.spelling})"
                        for e in c.get_children()
                        if e.kind == C.ENUM_CONSTANT_DECL
                    )
                    extra.append(
                        f"enum class __xsb_e_{c.spelling} : long long "
                        f"{{ {constants} }};"
                    )
        if (exposed or pattern is not None) and not final:
            # The class's own name refers to its constructors.
            usings = " ".join(
                [f"using {spelling}::{n};" for n in [decl.spelling, *names]] + extra
            )
            lines.append(
                f"struct __xsb_p# : {spelling} {{ __xsb_p#() = default; "
                f"__xsb_p#(const __xsb_p#&) = default; {usings} }};\n"
            )
        if exposed:
            values = ", ".join(
                f"{k} = {v.format(spelling)}" for k, v in _TRAITS.items()
            )
            lines.append(f"enum class __xsb_t# : int {{ {values} }};\n")
            # On its own, because std::exception may not be declared.
            lines.append(
                f"enum class __xsb_x# : int {{ "
                f"exception = __is_base_of(::std::exception, {spelling}) }};\n"
            )

    def _want_base(self, t: Any, wanted: dict[str, list[str]]) -> None:
        decl = t.get_canonical().get_declaration()
        if self.is_local(decl) and decl.kind in CLASS_KINDS:
            self._want(class_key(t), decl.get_definition() or decl, False, wanted)
