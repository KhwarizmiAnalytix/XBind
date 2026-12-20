# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Excel backend: golden file, and which functions a module gets."""

from __future__ import annotations

import os

import pytest
from conftest import GOLDEN, needs_libclang

from xbind.backends import GenerateOptions, OutputSpec
from xbind.backends.excel import ExcelBackend
from xbind.diagnostics import DiagnosticSink
from xbind.model.api import (
    Class,
    Field,
    Function,
    Module,
    Param,
    TypeIndex,
    TypeRef,
)
from xbind.model.excel import (
    ExcelFunction,
    handle_parts,
    plan_excel,
    rank,
    text_factory,
)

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
    if os.environ.get("XBIND_UPDATE_GOLDEN"):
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


def test_custom_handle_layout() -> None:
    cls = Class(
        "m::calendar",
        "calendar",
        "calendar",
        "m.h",
        methods=[method("to_string", returns=TypeRef("string", "std::string"))],
        excel_handle="{{LDN}}/{to_string} / {time}",
    )
    parts = handle_parts(cls)
    assert (
        "".join(text + (name or "") for text, name in parts) == "{LDN}/to_string / time"
    )
    cls.excel_handle = "{to_string}"
    assert handle_parts(cls) == [("", "to_string")]
    cls.methods[0].const = False
    with pytest.raises(ValueError, match="to_string"):
        handle_parts(cls)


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


def test_using_a_base_method_with_a_fixed_name_adds_no_second_function() -> None:
    """``using Base::f`` in a derived class repeats ``f``; its Excel name is the base's."""
    fixed = method("roll", INT, excel="M.ROLL_BY_LABEL")
    base = Class("m::base", "base", "base", "m.h", methods=[fixed], default_constructible=True)
    repeated = method("roll", INT, excel="M.ROLL_BY_LABEL")
    repeated.introduced = True
    repeated.inherited_from = "m::base"
    own = method("roll", DOUBLE, INT, excel="M.DERIVED.ROLL")
    derived = Class(
        "m::derived",
        "derived",
        "derived",
        "m.h",
        methods=[own, repeated],
        default_constructible=True,
    )
    module = Module(name="M", namespace="m", prefix="M", classes=[base, derived])
    sink = DiagnosticSink()
    functions, _ = plan_excel(module, TypeIndex(module), sink)
    assert not sink.errors
    assert sorted(f.name for f in functions if f.kind == "method") == [
        "M.DERIVED.ROLL",
        "M.ROLL_BY_LABEL",
    ]


def test_rank() -> None:
    vector = TypeRef("vector", "std::vector<int>", args=[INT])
    pair = TypeRef("tuple", "std::pair<int, int>", args=[INT, INT])
    assert [rank(t) for t in (INT, pair, vector)] == [0, 1, 1]
    table = TypeRef("vector", "", args=[pair])
    assert rank(table) == 2 and rank(TypeRef("vector", "", args=[table])) == 9


TEXT = TypeRef("string_view", "std::string_view")
THING = TypeRef("record", "m::thing", name="m::thing")
SHARED_THING = TypeRef(
    "shared_ptr", "std::shared_ptr<const m::thing>", args=[THING], const=False
)


def from_string(
    *params: TypeRef,
    returns: TypeRef = THING,
    kind: str = "static",
    access: str = "public",
    only: tuple[str, ...] = (),
    defaults: int = 0,
) -> Function:
    """A ``from_string`` taking ``params``; the last ``defaults`` of them have a default."""
    first_default = len(params) - defaults
    return Function(
        "from_string",
        "from_string",
        kind,
        [
            Param(f"p{i}", t, default="{}" if i >= first_default else None)
            for i, t in enumerate(params)
        ],
        returns,
        access=access,
        only=list(only),
    )


def thing_with(*methods: Function) -> Class:
    return Class("m::thing", "thing", "thing", "m.h", methods=list(methods))


def test_a_class_made_from_text_can_be_given_as_text() -> None:
    by_value = from_string(TEXT)
    assert text_factory(thing_with(by_value)) is by_value
    shared = from_string(TEXT, returns=SHARED_THING)
    assert text_factory(thing_with(shared)) is shared
    # C++ fills in what the text does not give
    more = from_string(TEXT, INT, defaults=1)
    assert text_factory(thing_with(more)) is more
    named = from_string(TypeRef("string", "const std::string&", const=True, ref="lvalue"))
    assert text_factory(thing_with(named)) is named


def test_what_is_not_made_from_text_is_not_given_as_text() -> None:
    for fn in (
        from_string(TEXT, INT),  # needs a second argument
        from_string(INT),  # not text
        from_string(TEXT, returns=INT),  # makes something else
        from_string(TEXT, returns=TypeRef("record", "m::other", name="m::other")),
        from_string(
            TEXT,
            returns=TypeRef(
                "shared_ptr",
                "std::shared_ptr<m::other>",
                args=[TypeRef("record", "m::other", name="m::other")],
            ),
        ),
        from_string(TEXT, kind="method"),  # not static
        from_string(TEXT, access="protected"),
        from_string(TEXT, only=("python",)),  # not for Excel
        from_string(),
    ):
        assert text_factory(thing_with(fn)) is None, fn
    assert text_factory(thing_with(from_string(TEXT, only=("excel", "python")))) is not None
    assert text_factory(thing_with()) is None
    python_only = thing_with(from_string(TEXT))
    python_only.only = ["python"]
    assert text_factory(python_only) is None


def plan_class(cls: Class) -> dict[str, ExcelFunction]:
    module = Module(name="M", namespace="m", prefix="M", classes=[cls])
    sink = DiagnosticSink()
    functions, _ = plan_excel(module, TypeIndex(module), sink)
    assert not sink.errors
    return {f.name: f for f in functions}


def source_of(cls: Class) -> str:
    module = Module(name="M", namespace="m", prefix="M", classes=[cls])
    files = ExcelBackend().generate(module, TypeIndex(module), GenerateOptions())
    return files[0].content


def test_new_makes_a_class_without_constructor_from_its_text() -> None:
    """``.NEW`` calls ``from_string`` when the class has no public constructor, abstract or not,
    as ``BusinessDayConvention("FOLLOWING,GBLO")`` does in Python."""
    factory = from_string(TEXT, INT, returns=SHARED_THING, defaults=1)
    cls = thing_with(factory, method("roll", INT))
    cls.abstract = True
    new = plan_class(cls)["M.THING.NEW"]
    assert new.kind == "new"
    assert new.overloads == {1: factory, 2: factory}
    source = source_of(cls)
    assert "auto made = m::thing::from_string(" in source
    assert (
        "static auto make(const std::string& text) { return m::thing::from_string(text);"
        in source
    )
    assert "const_pointer_cast" not in source

    cls = thing_with(from_string(TEXT), method("roll", INT))
    made = "auto made = std::make_shared<m::thing>(m::thing::from_string("
    assert made in source_of(cls)


def test_new_keeps_a_public_constructor() -> None:
    ctor = Function("thing", "thing", "constructor", [Param("x", INT)])
    cls = thing_with(from_string(TEXT), method("roll", INT))
    cls.constructors = [ctor]
    assert plan_class(cls)["M.THING.NEW"].overloads == {1: ctor}
    # Only Python has the constructor: Excel makes the object from its text.
    ctor.only = ["python"]
    assert plan_class(cls)["M.THING.NEW"].overloads[1].name == "from_string"
