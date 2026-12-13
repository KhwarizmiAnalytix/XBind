# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Excel backend: golden file, and which functions a module gets."""

from __future__ import annotations

import os

import pytest
from conftest import GOLDEN, needs_libclang

from xsigma_bind.backends import GenerateOptions, OutputSpec
from xsigma_bind.backends.excel import ExcelBackend
from xsigma_bind.diagnostics import DiagnosticSink
from xsigma_bind.model.api import (
    Class,
    Field,
    Function,
    Module,
    Param,
    TypeIndex,
    TypeRef,
)
from xsigma_bind.model.excel import ExcelFunction, plan_excel, rank

INT, DOUBLE = TypeRef("builtin", "int"), TypeRef("builtin", "double")
VOID = TypeRef("void", "void")


@needs_libclang
def test_generated_file_matches_golden(demo) -> None:  # type: ignore[no-untyped-def]
    module, index, _ = demo
    with pytest.warns(
        UserWarning, match="apply_twice has no Excel function.*cannot hold a function"
    ):
        files = ExcelBackend().generate(module, index, GenerateOptions())
    spec = OutputSpec(module=module.name, package=module.package, headers=())
    assert sorted(ExcelBackend().outputs(spec)) == sorted(f.path for f in files)
    path = GOLDEN / "excel" / files[0].path  # the others are copied as they are
    if os.environ.get("XSIGMA_BIND_UPDATE_GOLDEN"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(files[0].content, encoding="utf-8")
    assert path.read_text(encoding="utf-8") == files[0].content


def method(
    name: str,
    *params: TypeRef,
    returns: TypeRef = INT,
    const: bool = True,
    excel: str | None = None,
) -> Function:
    return Function(
        name,
        name,
        "method",
        [Param(f"p{i}", t) for i, t in enumerate(params)],
        returns,
        const=const,
        excel=excel,
    )


def plan(
    *methods: Function, fields: tuple[Field, ...] = ()
) -> tuple[dict[str, ExcelFunction], list[str]]:
    cls = Class(
        "m::thing",
        "thing",
        "thing",
        "m.h",
        methods=list(methods),
        fields=list(fields),
        default_constructible=True,
    )
    module = Module(name="M", namespace="m", prefix="M", classes=[cls])
    sink = DiagnosticSink()
    functions, _ = plan_excel(module, TypeIndex(module), sink)
    return {f.name: f for f in functions}, [d.format() for d in sink.errors]


def test_overloads_that_add_parameters_become_one_function() -> None:
    functions, errors = plan(method("f", INT), method("f", INT, DOUBLE), method("f"))
    assert not errors
    assert {n: len(f.params) for n, f in functions["M.THING.F"].overloads.items()} == {
        0: 0,
        1: 1,
        2: 2,
    }


def test_other_overloads_need_a_name() -> None:
    _, errors = plan(method("f", INT), method("f", DOUBLE, INT))
    assert len(errors) == 2 and all('M_EXCEL("...")' in e for e in errors)
    functions, errors = plan(method("f", INT), method("f", DOUBLE, INT, excel="M.G"))
    assert not errors and {"M.THING.F", "M.G"} <= set(functions)


def test_const_and_non_const_version_are_one_function() -> None:
    functions, errors = plan(method("f", const=False), method("f"))
    assert not errors
    assert functions["M.THING.F"].overloads[0].const


def test_what_only_changes_an_object_is_left_out() -> None:
    functions, _ = plan(
        method("reset", returns=VOID, const=False),
        method("next", const=False),
        fields=(Field("x_", "x_", DOUBLE),),
    )
    assert set(functions) == {"M.THING.NEXT", "M.THING.X", "M.THING.MAKE"}


def test_two_functions_with_one_name() -> None:
    _, errors = plan(method("f", excel="M.THING.G"), method("g"))
    assert len(errors) == 2  # not taken for two versions of one method
    _, errors = plan(method("x"), fields=(Field("x_", "x_", DOUBLE),))
    assert any("two Excel functions would be called M.THING.X" in e for e in errors)


def test_rank() -> None:
    vector = TypeRef("vector", "std::vector<int>", args=[INT])
    pair = TypeRef("tuple", "std::pair<int, int>", args=[INT, INT])
    assert [rank(t) for t in (INT, pair, vector)] == [0, 1, 1]
    table = TypeRef("vector", "", args=[pair])
    assert rank(table) == 2 and rank(TypeRef("vector", "", args=[table])) == 9
