# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""C ABI backend: golden files, names, and what it refuses."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import GOLDEN, needs_libclang

from xsigma_bind.backends import GenerateOptions, OutputSpec
from xsigma_bind.backends.capi import CApiBackend
from xsigma_bind.backends.capi.plan import make_plan
from xsigma_bind.diagnostics import BindError
from xsigma_bind.model.api import Class, Function, Module, Param, TypeIndex, TypeRef

pytestmark = needs_libclang


def test_generated_files_match_golden(demo) -> None:  # type: ignore[no-untyped-def]
    module, index, _ = demo
    files = [
        f
        for f in CApiBackend().generate(module, index, GenerateOptions())
        if "xsigma_capi" not in f.path
    ]  # the runtime is copied as it is
    update = bool(os.environ.get("XSIGMA_BIND_UPDATE_GOLDEN"))
    for f in files:
        path = GOLDEN / "capi" / f.path
        if update:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f.content, encoding="utf-8")
        assert path.read_text(encoding="utf-8") == f.content, (
            f"{f.path} differs from golden"
        )


def test_outputs_are_known_before_parsing(demo) -> None:  # type: ignore[no-untyped-def]
    module, index, _ = demo
    spec = OutputSpec(
        module=module.name, package=module.package, headers=(), extension_files=()
    )
    files = CApiBackend().generate(module, index, GenerateOptions())
    assert sorted(CApiBackend().outputs(spec)) == sorted(f.path for f in files)


def test_header_is_plain_c(demo, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    cc = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
    if cc is None:
        pytest.skip("no C compiler")
    module, index, _ = demo
    for f in CApiBackend().generate(module, index, GenerateOptions()):
        if f.path.startswith("include/"):
            (tmp_path / Path(f.path).name).write_text(f.content, encoding="utf-8")
    (tmp_path / "use.c").write_text('#include "demo_capi.h"\n', encoding="utf-8")
    proc = subprocess.run(
        [
            cc,
            "-std=c99",
            "-Wall",
            "-Wextra",
            "-pedantic",
            "-Werror",
            "-fsyntax-only",
            "use.c",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


INT = TypeRef("builtin", "int")
HANDLE = Class(
    qualname="m::thing", name="thing", exposed_name="thing", header="m/thing.h"
)


def _problem(params: list[TypeRef], returns: TypeRef) -> str:
    fn = Function(
        "f", "m::f", "f", params=[Param("a", t) for t in params], returns=returns
    )
    module = Module(
        name="M", namespace="m", prefix="M", classes=[HANDLE], functions=[fn]
    )
    try:
        make_plan(module, TypeIndex(module))
    except BindError as exc:
        return str(exc)
    return ""


@pytest.mark.parametrize(
    ("params", "returns", "expected"),
    [
        ([TypeRef("builtin", "int &", ref="lvalue")], INT, "non-const reference"),
        (
            [TypeRef("record", "m::thing &&", ref="rvalue", name="m::thing")],
            INT,
            "moved from",
        ),
        (
            [],
            TypeRef("function", "std::function<int ()>", args=[INT]),
            "returning a function",
        ),
        (
            [
                TypeRef(
                    "vector",
                    "std::vector<std::string_view>",
                    args=[TypeRef("string_view", "std::string_view")],
                )
            ],
            INT,
            "string_view inside",
        ),
        ([INT], INT, ""),
    ],
)
def test_types_that_cannot_cross(
    params: list[TypeRef], returns: TypeRef, expected: str
) -> None:
    message = _problem(params, returns)
    assert expected in message
    assert not expected or 'M_ONLY("python")' in message


def _text_class(extensible: bool) -> Class:
    """An abstract class made only by ``from_string(text, int = 0)``."""
    me = TypeRef("record", "m::thing", name="m::thing")
    factory = Function(
        "from_string",
        "from_string",
        "static",
        [
            Param("text", TypeRef("string_view", "std::string_view")),
            Param("n", INT, default="0"),
        ],
        TypeRef("shared_ptr", "std::shared_ptr<const m::thing>", args=[me]),
    )
    return Class(
        qualname="m::thing",
        name="thing",
        exposed_name="thing",
        header="m/thing.h",
        abstract=True,
        extensible=extensible,
        methods=[factory],
    )


def test_a_class_made_from_text_has_a_constructor_that_reads_it() -> None:
    """Java and C# get ``new Thing(text)``, as Python gets ``Thing(text)``."""
    module = Module(name="M", namespace="m", prefix="M", classes=[_text_class(False)])
    made = {
        f.name: f
        for f in make_plan(module, TypeIndex(module)).functions
        if f.kind == "constructor"
    }
    assert sorted(made) == ["m_thing_new__string", "m_thing_new__string_int"]
    assert all(
        f.source is not None and f.source.name == "from_string" for f in made.values()
    )
    source = next(
        f.content
        for f in CApiBackend().generate(module, TypeIndex(module), GenerateOptions())
        if f.path.endswith(".cpp")
    )
    assert (
        "wrap(std::const_pointer_cast<m::thing>(m::thing::from_string(v0)))" in source
    )


def test_a_class_that_scripts_extend_keeps_its_own_constructors() -> None:
    module = Module(name="M", namespace="m", prefix="M", classes=[_text_class(True)])
    plan = make_plan(module, TypeIndex(module))
    assert not [f for f in plan.functions if f.kind == "constructor"]
