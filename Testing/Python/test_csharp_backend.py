# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""C# backend: golden files, and the rules C# adds (names, overloads, inheritance)."""

from __future__ import annotations

import os

import pytest
from conftest import DEMO_EXTENSIONS, GOLDEN, needs_libclang

from xsigma_bind.backends import GenerateOptions, OutputSpec
from xsigma_bind.backends.csharp import CSharpBackend
from xsigma_bind.diagnostics import BindError
from xsigma_bind.model.api import (
    Class,
    Enum,
    EnumValue,
    Function,
    Module,
    Param,
    TypeIndex,
    TypeRef,
)

INT = TypeRef("builtin", "int")
TEXT = TypeRef("string", "std::string")


@needs_libclang
def test_generated_files_match_golden(demo) -> None:  # type: ignore[no-untyped-def]
    module, index, _ = demo
    files = [
        f
        for f in CSharpBackend().generate(
            module, index, GenerateOptions(extensions_dir=DEMO_EXTENSIONS)
        )
        if f.path.startswith("src/XsbDemo/")
    ]  # the runtime is copied as it is
    golden = GOLDEN / "csharp"
    update = bool(os.environ.get("XSIGMA_BIND_UPDATE_GOLDEN"))
    for f in files:
        path = golden / f.path
        if update:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f.content, encoding="utf-8")
        assert path.read_text(encoding="utf-8") == f.content, (
            f"{f.path} differs from golden"
        )
    assert {p.relative_to(golden).as_posix() for p in golden.rglob("*.cs")} == {
        f.path for f in files
    }


def generate(
    *classes: Class, functions: tuple[Function, ...] = (), enums: tuple[Enum, ...] = ()
) -> dict[str, str]:
    module = Module(
        name="M",
        namespace="m",
        prefix="M",
        package="pkg.m",
        classes=list(classes),
        functions=list(functions),
        enums=list(enums),
    )
    files = CSharpBackend().generate(module, TypeIndex(module), GenerateOptions())
    return {f.path.rsplit("/", 1)[-1]: f.content for f in files}


def thing(name: str, *methods: Function, base: str = "") -> Class:
    cls = Class(f"m::{name}", name, name, "m.h", methods=list(methods))
    if base:
        cls.effective_bases = cls.ancestors = [f"m::{base}"]
    return cls


def method(
    name: str,
    *params: TypeRef,
    returns: TypeRef = INT,
    kind: str = "method",
    virtual: bool = False,
) -> Function:
    fn = Function(
        name, name, kind, [Param(f"p{i}", t) for i, t in enumerate(params)], returns
    )
    fn.virtual = virtual
    return fn


def test_the_runtime_is_copied_unless_a_module_imports_another() -> None:
    files = generate(thing("a"))
    assert {"Library.cs", "Call.cs", "Codec.cs", "NativeObject.cs"} <= set(files)
    assert "sources.txt" in files and "stamp.txt" in files


def test_only_the_stamp_is_known_before_parsing() -> None:
    spec = OutputSpec(module="M", package="pkg.m", headers=())
    assert CSharpBackend().outputs(spec) == ["sources.txt", "stamp.txt"]
    before = generate(thing("a"))
    assert before["stamp.txt"] != generate(thing("a", method("f")))["stamp.txt"]
    assert "src/Pkg/M/A.cs" in before["sources.txt"].split()


def test_names_c_sharp_reserves() -> None:
    text = generate(
        thing(
            "a",
            method("dispose"),
            method("get_type"),
            method("get_hash_code"),
            method("native_is_script"),
            method("a"),
            method("to_string"),
            method("notify", INT),
        )
    )["A.cs"]
    for name in (
        "int Dispose_()",
        "int GetType_()",
        "int GetHashCode_()",
        "int NativeIsScript_()",
        "int A_()",
        "int ToString_()",
        "int Notify(int p0)",
    ):
        assert f"public {name}" in text


def test_to_string_returning_text_overrides_object() -> None:
    text = generate(thing("a", method("to_string", returns=TEXT)))["A.cs"]
    assert "public override string ToString()" in text


def test_overloads_c_sharp_cannot_tell_apart() -> None:
    size = TypeRef("builtin", "unsigned long")
    with pytest.warns(
        UserWarning, match="C# cannot tell this overload of F from another"
    ):
        text = generate(
            thing("a", method("f", TypeRef("builtin", "long")), method("f", size))
        )["A.cs"]
    assert text.count("public int F(") == 1


def test_a_virtual_method_is_overridden_in_a_derived_class() -> None:
    base = thing("a", method("f", virtual=True))
    base.extensible = True
    derived = thing("b", method("f", virtual=True), base="a")
    derived.extensible = True
    files = generate(base, derived)
    assert "public virtual int F()" in files["A.cs"]
    assert "public override int F()" in files["B.cs"]


def test_a_method_that_is_not_virtual_is_hidden() -> None:
    files = generate(thing("a", method("f")), thing("b", method("f"), base="a"))
    assert "public int F()" in files["A.cs"]
    assert "public new int F()" in files["B.cs"]


def test_static_methods_are_hidden_with_new() -> None:
    files = generate(
        thing("a", method("make", kind="static")),
        thing("b", method("make", returns=TEXT, kind="static"), base="a"),
    )
    assert "public static new string Make()" in files["B.cs"]


def test_optional_of_optional_has_no_c_sharp_type() -> None:
    nested = TypeRef(
        "optional",
        "std::optional<std::optional<int>>",
        args=[TypeRef("optional", "std::optional<int>", args=[INT])],
    )
    with pytest.raises(BindError, match="an optional of an optional"):
        generate(thing("a", method("f", nested)))


def test_optionals_are_nullable() -> None:
    optional = TypeRef("optional", "std::optional<int>", args=[INT])
    text = generate(thing("a", method("f", optional, returns=optional)))["A.cs"]
    assert "public int? F(int? p0)" in text
    assert (
        "OptionalStruct(global::Xsigma.Bind.Codecs.Int)"
        in generate(thing("a", method("f", optional)))["MLibrary.cs"]
    )


def test_collections_become_arrays_lists_and_dictionaries() -> None:
    doubles = TypeRef(
        "vector", "std::vector<double>", args=[TypeRef("builtin", "double")]
    )
    texts = TypeRef("vector", "std::vector<std::string>", args=[TEXT])
    table = TypeRef("map", "std::map<std::string, int>", args=[TEXT, INT])
    pair = TypeRef("pair", "std::pair<int, std::string>", args=[INT, TEXT])
    text = generate(thing("a", method("f", doubles, texts, table, pair, returns=pair)))[
        "A.cs"
    ]
    assert (
        "public (int, string) F(double[] p0, global::System.Collections.Generic.List<string> p1, "
        "global::System.Collections.Generic.Dictionary<string, int> p2, (int, string) p3)"
    ) in text


def test_class_names_may_repeat_a_system_name() -> None:
    # Everything from System is written with global::, so these cannot clash.
    text = generate(thing("object"))["Object.cs"]
    assert (
        "public unsafe partial class Object : global::Xsigma.Bind.NativeObject" in text
    )


def test_nested_classes_are_flattened() -> None:
    inner = Class("m::outer::inner", "inner", "inner", "m.h")
    assert (
        "public unsafe partial class OuterInner "
        in generate(thing("outer"), inner)["OuterInner.cs"]
    )


def test_enumerators_are_pascal_case() -> None:
    enum = Enum(
        "m::color",
        "color",
        "color",
        "m.h",
        values=[
            EnumValue("RED", 0),
            EnumValue("DARK_BLUE", 1),
            EnumValue("class", 2),
        ],
    )
    text = generate(enums=(enum,))["Color.cs"]
    assert "public enum Color : int" in text
    assert "    Red = 0," in text and "    DarkBlue = 1," in text
    assert "    Class = 2" in text


def test_repeated_enumerators_keep_their_names() -> None:
    enum = Enum(
        "m::color",
        "color",
        "color",
        "m.h",
        values=[EnumValue("A_B", 0), EnumValue("A__B", 1)],
    )
    text = generate(enums=(enum,))["Color.cs"]
    assert "    A_B = 0," in text and "    A__B = 1" in text
