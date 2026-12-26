# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""The language-independent API model written to ``api.json``.

Every backend reads only this model, never the Clang AST, so adding a backend never
touches the parser (PyTorch's torchgen plays the same trick with
``native_functions.yaml``; here the source of truth is the annotated header instead
of a second YAML file, so the two cannot drift apart).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Location:
    #: Path relative to the module's include directory (stable across machines).
    file: str = ""
    line: int = 0

    def __str__(self) -> str:
        return f"{self.file}:{self.line}"


@dataclass
class Doc:
    brief: str = ""
    text: str = ""
    params: dict[str, str] = field(default_factory=dict)
    returns: str = ""


#: TypeRef categories. ``record`` and ``enum`` name a declaration that must be exposed
#: (in this module or an imported one); the others are structural.
TYPE_CATEGORIES = (
    "void",
    "builtin",
    "string",
    "string_view",
    "enum",
    "record",
    "vector",
    "optional",
    "span",
    "map",
    "tuple",
    "variant",
    "function",
    "shared_ptr",
    "unsupported",
)


@dataclass
class TypeRef:
    category: str
    #: Fully qualified, compilable C++ spelling, including const and reference.
    cpp: str
    #: Qualified name of the referenced declaration (``record`` / ``enum``).
    name: str = ""
    #: ``const`` on the referred-to type (``const T&`` -> True).
    const: bool = False
    #: "" (by value), "lvalue", "rvalue" or "pointer".
    ref: str = ""
    #: Template arguments; for ``function`` the first entry is the return type.
    args: list[TypeRef] = field(default_factory=list)
    #: Why the type cannot be bound (``unsupported`` only).
    reason: str = ""

    @property
    def base_cpp(self) -> str:
        """Spelling with const and reference removed (``const T&`` -> ``T``)."""
        text = self.cpp
        if self.ref == "lvalue" and text.endswith("&"):
            text = text[:-1].rstrip()
        elif self.ref == "rvalue" and text.endswith("&&"):
            text = text[:-2].rstrip()
        elif self.ref == "pointer" and text.endswith("*"):
            text = text[:-1].rstrip()
        if self.const and text.startswith("const "):
            text = text[len("const ") :]
        return text

    def walk(self) -> list[TypeRef]:
        """This type and every nested template argument, depth first."""
        out = [self]
        for arg in self.args:
            out.extend(arg.walk())
        return out


@dataclass
class Param:
    name: str
    type: TypeRef
    #: Default argument as a compilable, fully qualified C++ expression, or None.
    default: str | None = None
    #: The default as written in the header (for docs / stubs).
    default_spelling: str | None = None
    #: The header has a default that could not be rewritten into a qualified
    #: expression; backends must let C++ apply it (e.g. one overload per arity).
    default_opaque: bool = False
    #: Evaluating the default runs code or reads a variable (``now()``,
    #: ``make_shared<options>()``), so it must be evaluated again for each call.
    default_call: bool = False
    #: The caller may pass null for the objects in this parameter: the default is null, or the
    #: parameter is annotated ``NULLABLE``.
    nullable: bool = False
    #: ``KEPT``: C++ stores this pointer or reference in the object (constructor, method) or in
    #: the result (static method, free function), so the argument must live as long.
    kept: bool = False


@dataclass
class Function:
    """A constructor, method, static method, operator or free function."""

    name: str
    exposed_name: str
    #: "constructor", "method", "static", "operator" or "function".
    kind: str
    params: list[Param] = field(default_factory=list)
    returns: TypeRef = field(default_factory=lambda: TypeRef("void", "void"))
    access: str = "public"
    const: bool = False
    #: "&" for a ref-qualified method (``T& value() &``); methods with ``&&`` are not bound.
    ref_qualifier: str = ""
    noexcept: bool = False
    virtual: bool = False
    pure: bool = False
    final: bool = False
    #: Only kept for the forwarding class (trampoline); not callable from scripts.
    override_only: bool = False
    property: bool = False
    threadsafe: bool = False
    excel: str | None = None
    only: list[str] = field(default_factory=list)
    #: Base the member was copied from: an unexposed one (plan section 4.1 rule 2), or the one
    #: named by a using declaration.
    inherited_from: str | None = None
    #: Brought in with ``using Base::name``: call it as a member of the class itself, because
    #: the base may be private.
    introduced: bool = False
    #: Parameter types, e.g. "date_date". Part of every C ABI name, overloaded or not, so
    #: adding an overload never renames an existing function.
    overload_suffix: str = ""
    #: For free functions: the fully qualified C++ name.
    qualname: str = ""
    doc: Doc = field(default_factory=Doc)
    location: Location = field(default_factory=Location)


@dataclass
class Field:
    name: str
    exposed_name: str
    type: TypeRef
    readonly: bool = False
    static: bool = False
    #: ``&class::name`` does not work (a reference, a bit-field, or a member of a private base
    #: brought in with ``using``): read and write it through an object.
    no_pointer: bool = False
    only: list[str] = field(default_factory=list)
    doc: Doc = field(default_factory=Doc)
    location: Location = field(default_factory=Location)


@dataclass
class EnumValue:
    name: str
    value: int
    doc: str = ""


@dataclass
class Enum:
    qualname: str
    name: str
    exposed_name: str
    header: str
    underlying: str = "int"
    scoped: bool = True
    values: list[EnumValue] = field(default_factory=list)
    #: Qualified name of the enclosing class for nested enums.
    parent: str | None = None
    only: list[str] = field(default_factory=list)
    doc: Doc = field(default_factory=Doc)
    location: Location = field(default_factory=Location)


@dataclass
class Base:
    name: str
    access: str = "public"
    virtual: bool = False
    #: Filled by resolution: True when the base is exposed (here or imported).
    exposed: bool = False


@dataclass
class Class:
    qualname: str
    name: str
    exposed_name: str
    header: str
    #: "handle" (shared object), "value" (converted to a native type) or "exception".
    kind: str = "handle"
    value_kind: str | None = None
    #: Dense matrix storage exposed via the Python buffer protocol.
    buffer: str | None = None
    excel_handle: str | None = None
    #: When ``kind`` is "exception": the nearest base in ``lowering.EXCEPTIONS``.
    exception_base: str = ""
    bases: list[Base] = field(default_factory=list)
    abstract: bool = False
    extensible: bool = False
    polymorphic: bool = False
    final: bool = False
    copyable: bool = True
    #: One object can be assigned to another (not if it has const or reference members).
    assignable: bool = True
    default_constructible: bool = False
    has_virtual_destructor: bool = False
    #: Template specialization exposed through an annotated alias.
    alias_of: str | None = None
    constructors: list[Function] = field(default_factory=list)
    methods: list[Function] = field(default_factory=list)
    fields: list[Field] = field(default_factory=list)
    #: Qualified names of nested enums.
    enums: list[str] = field(default_factory=list)
    #: Names brought in with ``using Base::name``. The members themselves are in ``methods``
    #: and ``fields``, marked ``introduced``.
    using_names: list[str] = field(default_factory=list)
    # -- filled by resolution ------------------------------------------------
    #: Exposed bases after skipping unexposed ones (direct, in declaration order).
    effective_bases: list[str] = field(default_factory=list)
    #: Every exposed ancestor (the cast table row for this class).
    ancestors: list[str] = field(default_factory=list)
    #: Part of an exposed class hierarchy (has exposed bases or derived classes).
    in_hierarchy: bool = False
    only: list[str] = field(default_factory=list)
    doc: Doc = field(default_factory=Doc)
    location: Location = field(default_factory=Location)

    def all_functions(self) -> list[Function]:
        return [*self.constructors, *self.methods]


@dataclass
class Skipped:
    """A public declaration the generator left out, and why (kept for transparency)."""

    name: str
    reason: str
    location: Location = field(default_factory=Location)


@dataclass
class Module:
    name: str
    prefix: str
    namespace: str = ""
    #: Python import name, e.g. "example.dates".
    package: str = ""
    excel_prefix: str = ""
    version: str = ""
    schema_version: int = 1
    generator: str = ""
    headers: list[str] = field(default_factory=list)
    #: CMake target of each shared library the module needs -> the Python package that ships it
    #: (this module's, or one it imports), so that every module loads the same copy.
    libraries: dict[str, str] = field(default_factory=dict)
    #: Fingerprint of those headers; an importing module must see the same ones.
    headers_digest: str = ""
    #: Parse-time class layouts, compiler settings and imported build identities.
    abi_digest: str = ""
    #: Header conditionals to check again when compiling each native wrapper.
    abi_macros: list[str] = field(default_factory=list)
    #: Names of modules whose api.json was imported (their types resolve as imported).
    imports: list[str] = field(default_factory=list)
    classes: list[Class] = field(default_factory=list)
    enums: list[Enum] = field(default_factory=list)
    functions: list[Function] = field(default_factory=list)
    skipped: list[Skipped] = field(default_factory=list)

    def class_map(self) -> dict[str, Class]:
        return {c.qualname: c for c in self.classes}

    def enum_map(self) -> dict[str, Enum]:
        return {e.qualname: e for e in self.enums}


@dataclass
class TypeIndex:
    """Every type a backend may reference: this module's and imported modules'."""

    module: Module
    imported: list[Module] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.classes: dict[str, Class] = {}
        self.enums: dict[str, Enum] = {}
        self.owner: dict[str, Module] = {}
        for mod in [*self.imported, self.module]:
            for cls in mod.classes:
                self.classes[cls.qualname] = cls
                self.owner[cls.qualname] = mod
            for enum in mod.enums:
                self.enums[enum.qualname] = enum
                self.owner[enum.qualname] = mod

    def is_local(self, qualname: str) -> bool:
        owner = self.owner.get(qualname)
        return owner is self.module
