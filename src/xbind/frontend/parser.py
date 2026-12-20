# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Walk the libclang AST of a library's public headers and build the API model.

Only declarations located under one of the module's include directories are read,
and only those the annotations select:

* a class / struct / enum / free function / alias with ``EXPOSE``;
* on an exposed class, every public constructor, method, operator, field and nested
  enum (``HIDE`` opts a member out);
* for ``EXTENSIBLE`` classes, every virtual method regardless of access (the
  forwarding class must override all of them) and protected constructors.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import clang.cindex as ci  # type: ignore[import-untyped]

from xbind import WRAP_DEFINE, __version__
from xbind import annotations as annot
from xbind.diagnostics import BindError, DiagnosticSink
from xbind.frontend import flags as flagmod
from xbind.frontend import libclang
from xbind.frontend.headers import annotated_headers, digest, discover_headers
from xbind.frontend.probes import CLASS_KINDS, Members, Probes, place, targets_of
from xbind.frontend.types import TypeMapper, qualname
from xbind.model import api
from xbind.model.docs import parse_comment
from xbind.model.lowering import EXCEPTIONS, signature

C = ci.CursorKind
TK = ci.TokenKind
ESK = ci.ExceptionSpecificationKind

_ACCESS = {
    ci.AccessSpecifier.PUBLIC: "public",
    ci.AccessSpecifier.PROTECTED: "protected",
    ci.AccessSpecifier.PRIVATE: "private",
}
_NOEXCEPT = (ESK.BASIC_NOEXCEPT, ESK.COMPUTED_NOEXCEPT, ESK.DYNAMIC_NONE)
_PARSE_OPTIONS = (
    ci.TranslationUnit.PARSE_SKIP_FUNCTION_BODIES
    | ci.TranslationUnit.PARSE_PRECOMPILED_PREAMBLE
)
_UNARY_OK = {"-", "+", "~", "!"}


@dataclass
class ParseOptions:
    module: str
    prefix: str
    include_dirs: list[Path]
    #: Headers to parse, all of them; empty: the annotated ones under ``include_dirs``.
    headers: list[Path] = field(default_factory=list)
    namespace: str = ""
    package: str = ""
    excel_prefix: str = ""
    version: str = ""
    std: str = "c++20"
    flags: list[str] = field(default_factory=list)
    libclang: str | None = None
    expose: dict[str, list[str]] = field(default_factory=dict)
    annotations: dict[str, list[str]] = field(default_factory=dict)
    config: Path | None = None
    collect_dependencies: bool = False


@dataclass
class ParseResult:
    module: api.Module
    #: Unexposed project classes that exposed classes derive from; their public members (and
    #: virtual methods) are copied into the derived classes during resolution.
    support: dict[str, api.Class]
    diagnostics: DiagnosticSink
    layouts: dict[str, list[tuple[str, str, int, int]]] = field(default_factory=dict)
    # Machine-local build inputs stay out of the portable API model.
    dependencies: set[Path] = field(default_factory=set)


def _is_virtual_base(cursor: Any) -> bool:
    if hasattr(cursor, "is_virtual_base"):  # libclang >= 19 bindings
        return bool(cursor.is_virtual_base())
    return bool(ci.conf.lib.clang_isVirtualBase(cursor))


def _annotations(cursor: Any) -> annot.Annotations:
    return annot.parse(
        [c.spelling for c in cursor.get_children() if c.kind == C.ANNOTATE_ATTR]
    )


def _join_tokens(tokens: list[str]) -> str:
    out = ""
    for tok in tokens:
        if (
            out
            and (out[-1].isalnum() or out[-1] in "_\"'")
            and (tok[0].isalnum() or tok[0] in "_\"'")
        ):
            out += " "
        out += tok
    return out


def _is_constrained(cursor: Any) -> bool:
    for tok in cursor.get_tokens():
        if tok.spelling == "requires":
            return True
        if tok.spelling in ("{", ";"):
            break
    return False


def _in_template(cursor: Any) -> bool:
    """Whether a declaration is inside a class template, so its name alone cannot reach it."""
    parent = cursor.semantic_parent
    while parent is not None and parent.kind != C.TRANSLATION_UNIT:
        if parent.kind in (C.CLASS_TEMPLATE, C.CLASS_TEMPLATE_PARTIAL_SPECIALIZATION):
            return True
        parent = parent.semantic_parent
    return False


def _runs_code(cursor: Any, annotations: Callable[[Any], annot.Annotations]) -> bool:
    """Whether a default argument does more than name constants and build simple values."""
    for c in cursor.walk_preorder():
        if c.kind in (C.CXX_NEW_EXPR, C.LAMBDA_EXPR):
            return True
        ref = c.referenced if c.kind in (C.CALL_EXPR, C.DECL_REF_EXPR) else None
        if ref is None:
            continue
        scope = qualname(ref.semantic_parent) if ref.semantic_parent is not None else ""
        if c.kind == C.DECL_REF_EXPR:
            if ref.kind == C.VAR_DECL and not ref.type.is_const_qualified():
                return True
        elif ref.kind == C.CONSTRUCTOR:
            if (
                not scope.startswith("std::")
                and not annotations(ref.semantic_parent).value
            ):
                return True
        elif (
            ref.kind in (C.FUNCTION_DECL, C.CXX_METHOD)
            and scope != "std::numeric_limits"
        ):
            return True
    return False


def _holds_unique(decl: Any, seen: set[str]) -> bool:
    """Whether a class has a container of ``std::unique_ptr`` somewhere: the compiler claims
    that such a class can be copied, then rejects the copy."""
    key = decl.get_usr()
    if key in seen or not decl.get_definition():
        return False
    seen.add(key)
    for c in decl.get_definition().get_children():
        if c.kind not in (C.FIELD_DECL, C.CXX_BASE_SPECIFIER):
            continue
        t = c.type.get_canonical()
        inner = t.get_declaration()
        if qualname(inner).startswith("std::"):
            if "unique_ptr<" in t.spelling:
                return True
        elif t.kind == ci.TypeKind.RECORD and _holds_unique(inner, seen):
            return True
    return False


def _exception_base(decl: Any) -> str:
    """The nearest standard exception class that the bindings tell apart from the others."""
    todo = [decl]
    while todo:
        cur = todo.pop(0)
        name = qualname(cur)
        if name in EXCEPTIONS:
            return name
        todo += [
            c.type.get_canonical().get_declaration()
            for c in cur.get_children()
            if c.kind == C.CXX_BASE_SPECIFIER
        ]
    return "std::exception"


def _drop_hidden(cls: api.Class) -> None:
    """A member declared in the class replaces the one a using declaration would bring in."""
    for functions in (cls.methods, cls.constructors):
        own = {signature(f) for f in functions if not f.introduced}
        functions[:] = [
            f for f in functions if not f.introduced or signature(f) not in own
        ]


class _Parser:
    def __init__(self, opts: ParseOptions, sink: DiagnosticSink) -> None:
        self.opts = opts
        self.selected: set[str] = set()
        self.metadata: dict[str, list[str]] = {}
        self.layouts: dict[str, list[tuple[str, str, int, int]]] = {}
        self.sink = sink
        self.roots = [r.resolve() for r in opts.include_dirs]
        self.file_cache: dict[str, str | None] = {}
        self.mapper = TypeMapper()
        self.tu: Any = None
        self.probes = Probes(lambda c: self.rel(c) is not None)
        #: Classes that others derive from, by the name the model gives them.
        self.base_cursors: dict[str, Any] = {}
        self.seen_usr: set[str] = set()
        self.module = api.Module(
            name=opts.module,
            prefix=opts.prefix,
            namespace=opts.namespace,
            package=opts.package,
            excel_prefix=opts.excel_prefix,
            version=opts.version,
            generator=f"XBind {__version__}",
        )

    # ------------------------------------------------------------------ helpers
    def rel(self, cursor: Any) -> str | None:
        f = cursor.location.file
        if f is None:
            return None
        name = f.name
        if name not in self.file_cache:
            real = Path(name).resolve()
            hit: str | None = None
            for root in self.roots:
                try:
                    hit = real.relative_to(root).as_posix()
                    break
                except ValueError:
                    continue
            self.file_cache[name] = hit
        return self.file_cache[name]

    def loc(self, cursor: Any) -> api.Location:
        return api.Location(self.rel(cursor) or "", cursor.location.line)

    def report(self, ann: annot.Annotations, cursor: Any) -> None:
        for problem in ann.problems:
            loc = self.loc(cursor)
            self.sink.error(problem, loc.file, loc.line)

    def skip(self, name: str, reason: str, cursor: Any) -> None:
        self.module.skipped.append(api.Skipped(name, reason, self.loc(cursor)))

    def doc(self, cursor: Any) -> api.Doc:
        return parse_comment(cursor.raw_comment, cursor.brief_comment)

    # ------------------------------------------------------------------ parse
    def build_args(self) -> list[str]:
        info = libclang.configure(self.opts.libclang)
        args = [
            "-x",
            "c++",
            f"-std={self.opts.std}",
            f"-D{WRAP_DEFINE}",
            "-Wno-unknown-attributes",
            "-Wno-pragma-once-outside-header",
            "-ferror-limit=0",
        ]
        args += list(self.opts.flags)
        args += [f"-I{r}" for r in self.roots]
        args += flagmod.platform_defaults(args)
        if info.resource_dir and not any(a.startswith("-resource-dir") for a in args):
            args += ["-resource-dir", info.resource_dir]
        return args

    def find_headers(self) -> list[Path]:
        """The headers to parse. Every public header is recorded, parsed or not: backends write
        one source per header, and build systems need that list before anything is parsed."""
        headers = self.opts.headers or discover_headers(self.roots)
        if not headers:
            self.sink.error(
                "no headers to parse", hint="pass --headers or --include-dir"
            )
            raise BindError(self.sink.errors)
        self.module.headers = sorted({self.rel_path(h) for h in headers})
        self.module.headers_digest = digest(self.roots, self.module.headers)
        if not self.opts.headers and not self.opts.expose:
            headers = annotated_headers(headers, self.opts.prefix)
            if not headers:
                self.sink.error(
                    f"no header under {', '.join(str(r) for r in self.roots)} uses "
                    f"{self.opts.prefix}_EXPOSE",
                    hint="annotate the API (docs/annotations.md), or check --include-dir",
                )
                raise BindError(self.sink.errors)
        return headers

    def translation_unit(self) -> Any:
        """Parse the headers followed by the probes known so far."""
        main = "xbind_all.cpp"
        source = "".join(f'#include "{h.as_posix()}"\n' for h in self.headers)
        files = [(main, source + self.probes.text), *self.without_final()]
        if self.tu is None:
            args = self.build_args()
            self.tu = ci.Index.create().parse(
                main, args=args, unsaved_files=files, options=_PARSE_OPTIONS
            )
        else:
            # Reparse accepts CXReparseFlags, not CXTranslationUnit_Flags.
            self.tu.reparse(files)
        # A probe may name something private or missing; what it was for is then reported as
        # skipped, so only errors in the headers count.
        errors = [
            d
            for d in self.tu.diagnostics
            if d.severity >= ci.Diagnostic.Error
            and not (
                d.location.file
                and d.location.file.name == main
                and d.location.line > len(self.headers)
            )
        ]
        if errors:
            for d in errors[:25]:
                f = d.location.file.name if d.location.file else ""
                self.sink.error(d.spelling, f, d.location.line)
            info = libclang.configure(self.opts.libclang)
            self.sink.error(
                f"the headers do not parse with {info.version} ({info.source}); "
                f"{len(errors)} error(s)",
                hint=f"check the include paths/defines, or point {libclang.ENV_LIBCLANG} at a "
                "libclang that matches the system C++ standard library",
                related=(f"arguments: {' '.join(self.build_args())}",),
            )
            raise BindError(self.sink.errors)
        return self.tu

    def without_final(self) -> list[tuple[str, str]]:
        """Copies of the headers whose class templates are ``final``, with that word blanked."""
        texts: dict[str, bytearray] = {}
        for name, offset in self.probes.finals.values():
            text = texts.setdefault(name, bytearray(Path(name).read_bytes()))
            text[offset : offset + len("final")] = b" " * len("final")
        return [
            (name, text.decode("utf-8", "replace"))
            for name, text in sorted(texts.items())
        ]

    def rel_path(self, header: Path) -> str:
        real = header.resolve()
        for root in self.roots:
            try:
                return real.relative_to(root).as_posix()
            except ValueError:
                continue
        return real.name

    def run(self) -> ParseResult:
        self.headers = self.find_headers()
        tu = self.translation_unit()
        if self.opts.expose or self.opts.annotations:
            from xbind.frontend.selection import select

            self.selected, self.metadata = select(
                tu.cursor,
                self.rel,
                self.opts.expose,
                self.opts.namespace,
                self.opts.config or Path("xbind.toml"),
                self.sink,
                self.opts.annotations,
            )
        while self.probes.plan(tu.cursor, self.exposed_classes(tu.cursor)):
            tu = self.translation_unit()
        self.mapper = TypeMapper(self.alias_map(tu.cursor))
        self.visit_scope(tu.cursor)
        support = self.support_classes()
        result = ParseResult(self.module, support, self.sink, self.layouts)
        if self.opts.collect_dependencies:
            result.dependencies = {Path(edge.include.name) for edge in tu.get_includes()}
        return result

    def selection(self, cursor: Any) -> annot.Annotations:
        ann = _annotations(cursor)
        if not self.selected and not self.metadata:
            return ann
        usr = cursor.get_usr()
        for tag in self.metadata.get(usr, []):
            key = tag.partition("=")[0].strip()
            value = getattr(annot.parse([annot.PREFIX + tag]), key)
            current = getattr(ann, key)
            if current and current != value:
                ann.problems.append(
                    f"conflicting {key} for {cursor.spelling} in {self.opts.config}, keep a single value"
                )
            else:
                setattr(ann, key, value)
        if ann.hide and (usr in self.selected or ann.expose) and usr in self.metadata:
            ann.problems.append(
                f"{cursor.spelling} is both exposed and hidden, remove the conflicting rule in {self.opts.config}"
            )
        elif usr in self.selected:
            if ann.hide:
                ann.problems.append(
                    f"{cursor.spelling} is selected in {self.opts.config} but hidden in C++, remove the HIDE annotation or the TOML selection"
                )
            else:
                ann.expose = True
        return ann

    def exposed_classes(self, scope: Any) -> Iterator[tuple[str, Any]]:
        """Spelling and declaration of every class the module exposes."""
        for c in scope.get_children():
            if c.kind in (C.NAMESPACE, C.LINKAGE_SPEC):
                if c.kind == C.LINKAGE_SPEC or (
                    self.rel(c) is not None and c.spelling != "std"
                ):
                    yield from self.exposed_classes(c)
            elif self.rel(c) is None:
                continue
            elif (
                c.kind in CLASS_KINDS and c.is_definition() and self.selection(c).expose
            ):
                yield "::" + qualname(c), c
                yield from self.exposed_classes(c)
            elif (
                c.kind in (C.TYPE_ALIAS_DECL, C.TYPEDEF_DECL)
                and self.selection(c).expose
            ):
                decl = c.underlying_typedef_type.get_canonical().get_declaration()
                if ci.conf.lib.clang_getSpecializedCursorTemplate(decl) is not None:
                    yield "::" + qualname(c), decl

    # ------------------------------------------------------------------ aliases
    def alias_map(self, scope: Any) -> dict[str, str]:
        out: dict[str, str] = {}
        for c in scope.get_children():
            if c.kind in (C.NAMESPACE, C.LINKAGE_SPEC):
                if c.kind == C.NAMESPACE and self.rel(c) is None:
                    continue
                out.update(self.alias_map(c))
            elif (
                c.kind in (C.TYPE_ALIAS_DECL, C.TYPEDEF_DECL)
                and self.rel(c) is not None
                and self.selection(c).expose
            ):
                out[c.underlying_typedef_type.get_canonical().spelling] = qualname(c)
        return out

    # ------------------------------------------------------------------ walking
    def visit_scope(self, scope: Any) -> None:
        for c in scope.get_children():
            kind = c.kind
            if kind in (C.NAMESPACE, C.LINKAGE_SPEC):
                if kind == C.NAMESPACE and (self.rel(c) is None or c.spelling == "std"):
                    continue
                self.visit_scope(c)
                continue
            if self.rel(c) is None:
                continue
            if kind in CLASS_KINDS:
                if not c.is_definition():
                    ann = self.selection(c)
                    if ann.expose:
                        self.report(ann, c)
                    continue
                ann = self.selection(c)
                self.report(ann, c)
                if ann.expose:
                    self.add_class(c, ann)
            elif kind == C.ENUM_DECL and c.is_definition():
                ann = self.selection(c)
                self.report(ann, c)
                if ann.expose:
                    self.module.enums.append(self.build_enum(c, ann, None))
            elif kind == C.FUNCTION_DECL:
                ann = self.selection(c)
                self.report(ann, c)
                if ann.expose and c.get_usr() not in self.seen_usr:
                    self.seen_usr.add(c.get_usr())
                    fn = self.build_function(c, ann, "function", None)
                    if fn is not None:
                        self.module.functions.append(fn)
            elif kind in (C.TYPE_ALIAS_DECL, C.TYPEDEF_DECL):
                ann = self.selection(c)
                self.report(ann, c)
                if ann.expose:
                    self.add_alias(c, ann)
            elif kind in (C.CLASS_TEMPLATE, C.FUNCTION_TEMPLATE):
                ann = self.selection(c)
                if ann.expose:
                    loc = self.loc(c)
                    self.sink.error(
                        f"template '{qualname(c)}' cannot be exposed directly",
                        loc.file,
                        loc.line,
                        hint="expose an explicit instantiation through an annotated alias: "
                        f"`using {c.spelling}_d {self.opts.prefix}_EXPOSE = "
                        f"{c.spelling}<double>;`",
                    )

    def add_alias(self, cursor: Any, ann: annot.Annotations) -> None:
        decl = cursor.underlying_typedef_type.get_canonical().get_declaration()
        if ci.conf.lib.clang_getSpecializedCursorTemplate(decl) is None:
            loc = self.loc(cursor)
            self.sink.error(
                f"exposed alias '{qualname(cursor)}' must name a class template "
                "specialization",
                loc.file,
                loc.line,
            )
            return
        self.module.classes.append(self.build_class(decl, ann, alias=cursor))

    def add_class(self, cursor: Any, ann: annot.Annotations) -> None:
        self.module.classes.append(self.build_class(cursor, ann))

    # ------------------------------------------------------------------ classes
    def build_class(
        self, decl: Any, ann: annot.Annotations, alias: Any = None, exposed: bool = True
    ) -> api.Class:
        outer = self.mapper.introduced
        members = self.probes.members(decl)
        self.mapper.introduced = {
            c.spelling: d.underlying_typedef_type
            for c in members.written.get_children()
            if c.kind == C.USING_DECLARATION
            for d in (
                members.introduced.get(c.spelling, [])
                if members.template
                else targets_of(c)
            )
            if d.kind in (C.TYPEDEF_DECL, C.TYPE_ALIAS_DECL)
        }
        try:
            return self.read_class(decl, members, ann, alias, exposed)
        finally:
            self.mapper.introduced = outer

    def read_class(
        self,
        decl: Any,
        members: Members,
        ann: annot.Annotations,
        alias: Any,
        exposed: bool,
    ) -> api.Class:
        where = alias if alias is not None else decl
        q = qualname(alias) if alias is not None else self.mapper.name(decl)
        written = members.written
        traits = members.traits
        cls = api.Class(
            qualname=q,
            name=where.spelling,
            exposed_name=ann.name or where.spelling,
            header=self.rel(where) or "",
            extensible=ann.extensible,
            buffer=ann.buffer,
            excel_handle=ann.excel_handle,
            abstract=bool(decl.is_abstract_record()),
            only=ann.only,
            alias_of=alias.underlying_typedef_type.get_canonical().spelling
            if alias is not None
            else None,
            doc=self.doc(where),
            location=self.loc(where),
        )
        if ann.value:
            cls.kind, cls.value_kind = "value", ann.value
        # Capture private and hidden members too. Dependent template fields
        # cannot be queried for offsets until the specialization is complete.
        layout = self.layouts[q] = []
        cls.final = members.final
        declared_ctor = False
        bases = 0
        for c in written.get_children():
            k = c.kind
            access = _ACCESS.get(c.access_specifier, "public")
            if k == C.FIELD_DECL:
                offset = -1 if members.template else c.get_field_offsetof()
                width = (
                    c.get_bitfield_width()
                    if not members.template and c.is_bitfield()
                    else -1
                )
                layout.append((c.spelling, c.type.spelling, offset, width))
            elif k == C.CXX_BASE_SPECIFIER:
                layout.append(
                    ("base:" + access, c.type.spelling, int(_is_virtual_base(c)), -1)
                )
            if k == C.CXX_FINAL_ATTR:
                cls.final = True
            elif k == C.CXX_BASE_SPECIFIER:
                self.add_base(cls, c, members.bases.get(bases), access)
                bases += 1
            elif k == C.CONSTRUCTOR:
                declared_ctor = True
                # Without parameters there is nothing to fill in.
                real = c if not list(c.get_arguments()) else members.real(c)
                if access == "public" or (access == "protected" and cls.extensible):
                    if real is None:
                        self.skip(f"{q}::{cls.name}", self.why_missing(c), c)
                    else:
                        self.add_constructor(cls, real, c, access)
            elif k == C.DESTRUCTOR:
                if c.is_virtual_method():
                    cls.has_virtual_destructor = True
                    cls.polymorphic = True
            elif k == C.CXX_METHOD:
                if c.is_virtual_method():
                    cls.polymorphic = True
                # Virtual methods are kept whatever their access: a class that derives from
                # this one and can be extended by scripts must forward them.
                if c.is_deleted_method() or (
                    access != "public" and not c.is_virtual_method()
                ):
                    continue
                m_ann = self.selection(c)
                self.report(m_ann, c)
                real = members.real(c)
                if real is None or (members.template and _is_constrained(c)):
                    if not m_ann.hide:
                        self.skip(f"{q}::{c.spelling}", self.why_missing(c), c)
                    continue
                fn = self.build_function(real, m_ann, "method", cls, access, written=c)
                if fn is not None:
                    cls.methods.append(fn)
            elif k == C.FUNCTION_TEMPLATE and access == "public":
                if not self.selection(c).hide:
                    self.skip(f"{q}::{c.spelling}", "member template", c)
            elif k == C.CONVERSION_FUNCTION and access == "public":
                if not self.selection(c).hide:
                    self.skip(f"{q}::{c.spelling}", "conversion operator", c)
            elif k in (C.FIELD_DECL, C.VAR_DECL) and access == "public":
                real = members.real(c)
                if real is None:
                    self.skip(f"{q}::{c.spelling}", self.why_missing(c), c)
                else:
                    self.add_field(cls, real, c)
            elif (
                k == C.ENUM_DECL
                and access == "public"
                and c.is_definition()
                and exposed
            ):
                e_ann = self.selection(c)
                self.report(e_ann, c)
                if not e_ann.hide and c.spelling:
                    enum = self.build_enum(c, e_ann, q)
                    for v in enum.values:
                        v.value = members.enums.get(c.spelling, {}).get(v.name, v.value)
                    self.module.enums.append(enum)
                    cls.enums.append(enum.qualname)
            elif k in CLASS_KINDS and access == "public" and c.is_definition():
                n_ann = self.selection(c)
                self.report(n_ann, c)
                if n_ann.expose and members.template:
                    self.skip(f"{q}::{c.spelling}", "class nested in a template", c)
                elif n_ann.expose and exposed:
                    self.add_class(c, n_ann)
            elif k == C.USING_DECLARATION:
                cls.using_names.append(c.spelling)
                if access == "public":
                    self.add_introduced(
                        cls,
                        c,
                        members.introduced.get(c.spelling, [])
                        if members.template
                        else targets_of(c),
                    )
            elif k == C.FRIEND_DECL and exposed and not members.template:
                for fc in c.get_children():
                    if fc.kind == C.FUNCTION_DECL:
                        f_ann = self.selection(fc)
                        self.report(f_ann, fc)
                        if f_ann.expose and fc.get_usr() not in self.seen_usr:
                            self.seen_usr.add(fc.get_usr())
                            fn = self.build_function(fc, f_ann, "function", None)
                            if fn is not None:
                                self.module.functions.append(fn)
        if members.template:
            for c in members.constructors:
                if place(c) not in members.instances:
                    self.add_constructor(
                        cls,
                        c,
                        c,
                        _ACCESS.get(c.access_specifier, "public"),
                        introduced=True,
                    )
        _drop_hidden(cls)
        if not declared_ctor:
            possible = (
                members.derived_constructible
                if cls.abstract
                else traits.get("default_constructible")
            )
            if exposed and possible is False:
                self.skip(
                    f"{q}::{cls.name}", "implicitly deleted default constructor", where
                )
            elif not cls.abstract or cls.extensible:
                cls.constructors.insert(
                    0,
                    api.Function(
                        name=cls.name,
                        exposed_name="__init__",
                        kind="constructor",
                        location=cls.location,
                    ),
                )
        cls.default_constructible = traits.get("default_constructible", False)
        copyable = members.derived_copyable if cls.abstract else traits.get("copyable")
        cls.copyable = copyable is not False and not _holds_unique(decl, set())
        cls.assignable = traits.get("assignable", True) and cls.copyable
        cls.polymorphic = cls.polymorphic or traits.get("polymorphic", False)
        cls.has_virtual_destructor = cls.has_virtual_destructor or traits.get(
            "virtual_destructor", False
        )
        if exposed and members.exception:
            cls.kind = "exception"
            cls.exception_base = _exception_base(decl)
        if exposed and not traits.get("destructible", True):
            self.sink.error(
                f"{q} has no public destructor, so a script cannot own one",
                cls.location.file,
                cls.location.line,
                hint="make the destructor public, or remove EXPOSE",
            )
        if ann.threadsafe:  # THREADSAFE on a class applies to all its members
            for fn in cls.all_functions():
                fn.threadsafe = True
        return cls

    def why_missing(self, cursor: Any) -> str:
        return (
            "member of a template with a requires clause"
            if _is_constrained(cursor)
            else "member of a template that the compiler could not instantiate"
        )

    def add_base(self, cls: api.Class, spec: Any, resolved: Any, access: str) -> None:
        virtual = _is_virtual_base(spec)
        cls.polymorphic = cls.polymorphic or virtual
        t = resolved if resolved is not None else spec.type
        decl = t.get_canonical().get_declaration()
        if t.get_canonical().kind != ci.TypeKind.RECORD:
            self.skip(
                cls.qualname,
                f"members of the base class {spec.type.spelling}, which the "
                "compiler could not resolve",
                spec,
            )
            name = spec.type.spelling
        else:
            name = self.mapper.name(decl) or t.spelling
            definition = decl.get_definition()
            if definition is not None and self.rel(definition) is not None:
                self.base_cursors[name] = definition
        cls.bases.append(api.Base(name=name, access=access, virtual=virtual))

    def add_constructor(
        self,
        cls: api.Class,
        cursor: Any,
        written: Any,
        access: str,
        introduced: bool = False,
    ) -> None:
        if (
            cursor.is_copy_constructor()
            or cursor.is_move_constructor()
            or cursor.is_deleted_method()
        ):
            return
        if introduced and (
            cursor.is_default_constructor()
            or access == "private"
            or (access == "protected" and not cls.extensible)
        ):
            return
        ann = self.selection(written)
        self.report(ann, written)
        fn = self.build_function(
            cursor, ann, "constructor", cls, access, written=written
        )
        if fn is not None:
            if introduced:
                fn.introduced = True
                fn.inherited_from = self.mapper.name(cursor.semantic_parent)
            cls.constructors.append(fn)

    def add_field(
        self, cls: api.Class, cursor: Any, written: Any, introduced: bool = False
    ) -> None:
        ann = self.selection(written)
        self.report(ann, written)
        if ann.hide or not cursor.spelling:
            return
        t = self.mapper.make(cursor.type)
        cls.fields.append(
            api.Field(
                name=cursor.spelling,
                exposed_name=ann.name or cursor.spelling,
                type=t,
                readonly=t.const or cursor.type.is_const_qualified(),
                static=cursor.kind == C.VAR_DECL,
                no_pointer=cursor.kind == C.FIELD_DECL
                and (
                    introduced or cursor.is_bitfield() or t.ref in ("lvalue", "rvalue")
                ),
                only=ann.only,
                doc=self.doc(written),
                location=self.loc(written),
            )
        )

    def add_introduced(self, cls: api.Class, using: Any, targets: list[Any]) -> None:
        """Members of a base that ``using Base::name`` makes members of ``cls``."""
        display = f"{cls.qualname}::{using.spelling}"
        for d in targets:
            if d.kind == C.CONSTRUCTOR:
                self.add_constructor(
                    cls,
                    d,
                    d,
                    _ACCESS.get(d.access_specifier, "public"),
                    introduced=True,
                )
            elif d.kind == C.CXX_METHOD:
                if d.is_deleted_method():
                    continue
                ann = self.selection(d)
                ann.threadsafe = (
                    ann.threadsafe or self.selection(d.semantic_parent).threadsafe
                )
                fn = self.build_function(d, ann, "method", cls, "public")
                if fn is not None:
                    fn.introduced = True
                    fn.inherited_from = self.mapper.name(d.semantic_parent)
                    cls.methods.append(fn)
            elif d.kind in (C.FIELD_DECL, C.VAR_DECL):
                self.add_field(cls, d, d, introduced=True)
            elif d.kind == C.FUNCTION_TEMPLATE:
                self.skip(display, "member template", using)
            elif d.kind == C.ENUM_DECL:
                self.skip(display, "type brought in by a using declaration", using)

    def build_enum(
        self, cursor: Any, ann: annot.Annotations, parent: str | None
    ) -> api.Enum:
        values = [
            api.EnumValue(
                c.spelling,
                int(c.enum_value),
                parse_comment(c.raw_comment, c.brief_comment).brief,
            )
            for c in cursor.get_children()
            if c.kind == C.ENUM_CONSTANT_DECL
        ]
        return api.Enum(
            qualname=f"{parent}::{cursor.spelling}" if parent else qualname(cursor),
            name=cursor.spelling,
            exposed_name=ann.name or "",
            header=self.rel(cursor) or "",
            underlying=self.mapper.make(cursor.enum_type).cpp,
            scoped=bool(cursor.is_scoped_enum()),
            values=values,
            parent=parent,
            only=ann.only,
            doc=self.doc(cursor),
            location=self.loc(cursor),
        )

    # ------------------------------------------------------------------ functions
    def build_function(
        self,
        cursor: Any,
        ann: annot.Annotations,
        kind: str,
        cls: api.Class | None,
        access: str = "public",
        written: Any = None,
    ) -> api.Function | None:
        """``cursor`` gives the types; ``written`` is the declaration in the header, which
        differs for a member of a template."""
        written = written if written is not None else cursor
        name = cursor.spelling
        owner = cls.qualname if cls else qualname(cursor.semantic_parent)
        display = f"{owner}::{name}" if owner else name
        virtual = bool(kind == "method" and cursor.is_virtual_method())
        if ann.hide and not virtual:
            return None
        if name == "operator=":
            return None  # bindings share objects; they never assign them
        if cursor.type.is_function_variadic():
            self.skip(display, "variadic function", cursor)
            return None
        if kind == "method":
            rq = cursor.type.get_ref_qualifier()
            if rq == ci.RefQualifierKind.RVALUE:
                self.skip(display, "rvalue-ref-qualified method", cursor)
                return None
            if cursor.is_static_method():
                kind = "static"
            elif name.startswith("operator"):
                kind = "operator"
        params = [
            self.build_param(a, w, i)
            for i, (a, w) in enumerate(
                zip(cursor.get_arguments(), written.get_arguments())
            )
        ]
        returns = (
            api.TypeRef("void", "void")
            if kind == "constructor"
            else self.mapper.make(cursor.result_type)
        )
        if kind == "constructor" and cls is not None:
            name = cls.name  # an alias, or the class that inherits the constructor
        fn = api.Function(
            name=name,
            exposed_name=ann.name or ("__init__" if kind == "constructor" else name),
            kind=kind,
            params=params,
            returns=returns,
            access=access,
            const=bool(kind in ("method", "operator") and cursor.is_const_method()),
            ref_qualifier="&"
            if cursor.type.get_ref_qualifier() == ci.RefQualifierKind.LVALUE
            else "",
            # For a constructor the answer would depend on what clang has evaluated so far.
            noexcept=kind != "constructor"
            and cursor.exception_specification_kind in _NOEXCEPT,
            virtual=virtual,
            pure=bool(virtual and cursor.is_pure_virtual_method()),
            final=any(c.kind == C.CXX_FINAL_ATTR for c in written.get_children()),
            override_only=bool(ann.hide or access != "public"),
            property=ann.property,
            threadsafe=ann.threadsafe,
            excel=ann.excel,
            only=ann.only,
            doc=self.doc(written),
            location=self.loc(written),
        )
        if kind == "function":
            scope = qualname(cursor.semantic_parent)
            fn.qualname = f"{scope}::{name}" if scope else name
        if kind == "constructor" and access == "protected":
            fn.override_only = (
                False  # callable by script subclasses through the trampoline
            )
        if (
            kind == "operator"
            and len(params) == 0
            and name[len("operator") :] not in _UNARY_OK
        ):
            self.skip(display, "unsupported unary operator", cursor)
            return None
        return fn

    def build_param(self, cursor: Any, written: Any, index: int) -> api.Param:
        t = self.mapper.make(cursor.type)
        ann = self.selection(written)
        self.report(ann, written)
        p = api.Param(
            name=written.spelling or f"arg{index}",
            type=t,
            nullable=ann.nullable,
            kept=ann.kept,
        )
        # From the name on: an annotation macro before the type would upset the token range.
        extent = ci.SourceRange.from_locations(written.location, written.extent.end)
        tokens = list(self.tu.get_tokens(extent=extent))
        depth = 0
        eq = -1
        for i, tok in enumerate(tokens):
            s = tok.spelling
            if s in "([{":
                depth += 1
            elif s in ")]}":
                depth -= 1
            elif s == "=" and depth <= 0:
                eq = i
                break
        if eq < 0:
            return p
        expr_tokens = tokens[eq + 1 :]
        p.default_spelling = _join_tokens([t.spelling for t in expr_tokens])
        p.default_call = _runs_code(written, self.selection)
        if p.default_spelling in ("nullptr", "NULL", "0", "{}") or re.fullmatch(
            r"std::shared_ptr<.*>(\(\)|\{\}|\(nullptr\)|\{nullptr\})",
            p.default_spelling,
        ):
            p.nullable = p.nullable or t.category == "shared_ptr" or t.ref == "pointer"
        rebuilt = self.qualify_expression(expr_tokens, written)
        if rebuilt is None:
            p.default_opaque = True
            return p
        if rebuilt.startswith("{"):
            rebuilt = t.base_cpp + rebuilt
        p.default = rebuilt
        return p

    def qualify_expression(self, tokens: list[Any], param: Any) -> str | None:
        """Rewrite a default argument with fully qualified names, or None if it uses
        something that cannot be named from generated code (macros, private members)."""
        named = {
            c.location.offset: c.referenced
            for c in param.walk_preorder()
            if c.kind in (C.NAMESPACE_REF, C.TYPE_REF, C.TEMPLATE_REF, C.DECL_REF_EXPR)
        }
        out: list[str] = []
        prev = ""
        for tok in tokens:
            s = tok.spelling
            if tok.kind == TK.IDENTIFIER and prev not in ("::", ".", "->"):
                ref = named.get(tok.location.offset)
                if ref is None:
                    cur = ci.Cursor.from_location(self.tu, tok.location)
                    ref = cur.referenced if cur is not None else None
                if ref is None or ref.kind == C.MACRO_DEFINITION:
                    return None
                if ref.kind in (
                    C.PARM_DECL,
                    C.TEMPLATE_TYPE_PARAMETER,
                    C.TEMPLATE_NON_TYPE_PARAMETER,
                ) or _in_template(ref):
                    return None
                if ref.access_specifier in (
                    ci.AccessSpecifier.PRIVATE,
                    ci.AccessSpecifier.PROTECTED,
                ):
                    return None
                parent = ref.semantic_parent
                scope = qualname(parent) if parent is not None else ""
                if ref.kind == C.NAMESPACE or not scope:
                    out.append(qualname(ref) or s)
                else:
                    out.append(f"{scope}::{s}")
            else:
                out.append(s)
            prev = s
        return _join_tokens(out)

    # ------------------------------------------------------------------ support
    def support_classes(self) -> dict[str, api.Class]:
        """Unexposed local classes that exposed classes derive from."""
        exposed = {c.qualname for c in self.module.classes}
        out: dict[str, api.Class] = {}
        todo = [b.name for c in self.module.classes for b in c.bases]
        while todo:
            name = todo.pop()
            if name in exposed or name in out or name not in self.base_cursors:
                continue
            cls = self.build_class(
                self.base_cursors[name], annot.Annotations(), exposed=False
            )
            out[name] = cls
            todo += [b.name for b in cls.bases]
        return out


def parse(opts: ParseOptions) -> ParseResult:
    sink = DiagnosticSink()
    parser = _Parser(opts, sink)
    try:
        return parser.run()
    finally:
        # Probes holds a callback into the parser. Break that cycle so Clang
        # cursors and their translation unit are released before the next parse.
        del parser.probes
