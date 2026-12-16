# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Java backend: golden files, and the rules Java adds (names, overloads, inheritance)."""

from __future__ import annotations

import os

import pytest
from conftest import DEMO_EXTENSIONS, GOLDEN, needs_libclang

from xsigma_bind.backends import GenerateOptions, OutputSpec
from xsigma_bind.backends.java import JavaBackend
from xsigma_bind.diagnostics import BindError
from xsigma_bind.model.api import Class, Function, Module, Param, TypeIndex, TypeRef

INT = TypeRef("builtin", "int")


@needs_libclang
def test_generated_files_match_golden(demo) -> None:  # type: ignore[no-untyped-def]
    module, index, _ = demo
    files = [
        f
        for f in JavaBackend().generate(
            module, index, GenerateOptions(extensions_dir=DEMO_EXTENSIONS)
        )
        if f.path.startswith("src/xsb_demo/")
    ]  # the runtime is copied as it is
    golden = GOLDEN / "java"
    update = bool(os.environ.get("XSIGMA_BIND_UPDATE_GOLDEN"))
    for f in files:
        path = golden / f.path
        if update:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f.content, encoding="utf-8")
        assert path.read_text(encoding="utf-8") == f.content, (
            f"{f.path} differs from golden"
        )
    assert {p.relative_to(golden).as_posix() for p in golden.rglob("*.java")} == {
        f.path for f in files
    }


def generate(*classes: Class, functions: tuple[Function, ...] = ()) -> dict[str, str]:
    module = Module(
        name="M",
        namespace="m",
        prefix="M",
        package="pkg.m",
        classes=list(classes),
        functions=list(functions),
    )
    files = JavaBackend().generate(module, TypeIndex(module), GenerateOptions())
    return {f.path.rsplit("/", 1)[-1]: f.content for f in files}


def thing(name: str, *methods: Function, base: str = "") -> Class:
    cls = Class(f"m::{name}", name, name, "m.h", methods=list(methods))
    if base:
        cls.effective_bases = cls.ancestors = [f"m::{base}"]
    return cls


def method(
    name: str, *params: TypeRef, returns: TypeRef = INT, kind: str = "method"
) -> Function:
    return Function(
        name, name, kind, [Param(f"p{i}", t) for i, t in enumerate(params)], returns
    )


def test_only_the_stamp_is_known_before_parsing() -> None:
    spec = OutputSpec(module="M", package="pkg.m", headers=())
    assert JavaBackend().outputs(spec) == ["sources.txt", "stamp.txt"]
    before = generate(thing("a"))
    assert before["stamp.txt"] != generate(thing("a", method("f")))["stamp.txt"]
    assert "src/pkg/m/A.java" in before["sources.txt"].split()


def test_names_java_reserves() -> None:
    text = generate(
        thing(
            "a",
            method("close"),
            method("get_class"),
            method("default"),
            method("notify", INT),
        )
    )["A.java"]
    for name in (
        "int close_()",
        "int getClass_()",
        "int default_()",
        "int notify(int p0)",
    ):
        assert f"public {name} {{" in text


def test_overloads_java_cannot_tell_apart() -> None:
    size = TypeRef("builtin", "unsigned long")
    with pytest.warns(
        UserWarning, match="Java cannot tell this overload of f from another"
    ):
        text = generate(
            thing("a", method("f", TypeRef("builtin", "long")), method("f", size))
        )["A.java"]
    assert text.count("public int f(") == 1


def test_static_method_cannot_hide_one_with_another_type() -> None:
    text = TypeRef("string", "std::string")
    with pytest.raises(BindError, match="M_NAME"):
        generate(
            thing("a", method("make", kind="static")),
            thing("b", method("make", returns=text, kind="static"), base="a"),
        )


def test_class_names_java_lang_uses() -> None:
    with pytest.raises(BindError, match="cannot be called Object"):
        generate(thing("object"))


def test_nested_classes_are_flattened() -> None:
    inner = Class("m::outer::inner", "inner", "inner", "m.h")
    assert (
        "public class OuterInner " in generate(thing("outer"), inner)["OuterInner.java"]
    )
