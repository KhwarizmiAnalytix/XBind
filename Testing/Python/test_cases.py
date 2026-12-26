# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""How the front-end reads C++ that is easy to get wrong (the findings of
docs/design-review-2026-12-12.md). Testing/Python/e2e/check_cases*.py call the same headers."""

from __future__ import annotations

from conftest import FIXTURES, needs_libclang

from xbind.backends import GenerateOptions
from xbind.backends.python import PythonBackend
from xbind.diagnostics import Severity
from xbind.frontend.parser import ParseOptions, parse
from xbind.model.api import Class, Function, TypeIndex
from xbind.model.resolve import resolve
from xbind.model.validate import validate

pytestmark = needs_libclang
_parsed: list[TypeIndex] = []


def cases() -> TypeIndex:
    if not _parsed:
        result = parse(
            ParseOptions(
                module="Cases",
                prefix="CASES",
                namespace="cases",
                package="xsb_cases",
                include_dirs=[FIXTURES / "cases" / "include"],
            )
        )
        index = resolve(result.module, result.support)
        diags = [
            *result.diagnostics.items,
            *validate(result.module, index, ("python", "capi", "java", "excel")),
        ]
        assert [d.format() for d in diags if d.severity is Severity.ERROR] == []
        _parsed.append(index)
    return _parsed[0]


def cls(name: str) -> Class:
    return cases().classes[f"cases::{name}"]


def named(owner: Class, name: str) -> list[Function]:
    return [m for m in owner.methods if m.name == name]


def test_using_declarations() -> None:
    (source,) = named(cls("both"), "source")
    assert source.introduced
    assert sorted(len(m.params) for m in named(cls("text_scale"), "times")) == [1, 1, 2]
    facade = cls("facade")
    assert {m.name for m in facade.methods} == {"level", "raise", "limit"}
    assert [f.name for f in facade.fields] == ["tag"]
    assert sorted(len(c.params) for c in cls("renamed").constructors) == [1, 2]


def test_special_members_and_fields() -> None:
    odd = cls("odd_fields")
    assert not odd.default_constructible and not odd.assignable
    assert {f.name: f.readonly for f in odd.fields} == {
        "low_bits": False,
        "shared": False,
        "fixed": True,
        "text": False,
    }
    assert not cls("engine").copyable and not cls("car").copyable
    assert cls("leaf").has_virtual_destructor
    (run,) = named(cls("step"), "do_run")  # protected, and only scripts need it
    assert run.pure and run.override_only


def test_types_do_not_depend_on_the_platform() -> None:
    """Windows has another size_t and uint64_t than macOS and Linux (C3)."""
    (hashed,) = named(cls("curve"), "hash")
    assert hashed.returns.cpp == "std::uint64_t"
    (size,) = named(cls("samples"), "size")
    assert size.returns.cpp == "std::size_t"


def test_class_templates() -> None:
    matrix = cls("matrix_d")
    assert matrix.buffer == "row_major"
    assert cls("columns_view").buffer == "column_major"
    assert cls("bit_matrix").buffer is None
    assert (matrix.alias_of or "").startswith("cases::matrix<double")
    assert {"rows", "at", "set", "size", "fill", "layout", "operator+"} <= {
        m.name for m in matrix.methods
    }
    assert all(p.type.cpp == "std::size_t" for p in matrix.constructors[0].params[:2])
    (at,) = named(matrix, "at")
    assert (
        at.returns.cpp == "double"
        and named(cls("matrix_8"), "at")[0].returns.cpp == "float"
    )
    order = next(
        e for e in cases().module.enums if e.qualname == "cases::matrix_d::order"
    )
    assert {v.name: v.value for v in order.values} == {"ROWS": 1, "COLUMNS": 2}
    assert [m.name for m in cls("bit_matrix").methods] == ["describe"]


def test_library_exceptions() -> None:
    error = cls("bad_quote_error")
    assert error.kind == "exception" and error.exception_base == "std::exception"
    assert error.ancestors == ["cases::library_error"]


def test_variants() -> None:
    days = next(f for f in cases().module.functions if f.name == "days")
    when = days.params[0].type
    assert (when.category, when.cpp) == (
        "variant",
        "const std::variant<cases::event_date, cases::period>&",
    )
    assert [a.name for a in when.args] == ["cases::event_date", "cases::period"]
    index = cases()
    files = {
        f.path: f.content
        for f in PythonBackend().generate(index.module, index, GenerateOptions())
    }
    stub = files["python/xsb_cases/__init__.pyi"]
    assert "def days(when: datetime.date | float | str) -> float: ..." in stub
    assert "def last(amount: float | Ladder) -> float: ..." in stub
    assert "def read_all(texts: Sequence[str]) -> list[float | str]: ..." in stub


def test_skipped_members_say_why() -> None:
    skipped = {s.name: s.reason for s in cases().module.skipped}
    assert "requires" in skipped["cases::matrix_d::trace"]


def test_plain_structs_take_their_fields_as_keywords() -> None:
    index = cases()
    files = {
        f.path: f.content
        for f in PythonBackend().generate(index.module, index, GenerateOptions())
    }
    init = files["python/xsb_cases/__init__.py"]
    # Bag(items=[1], scale=2.0): a plain struct, as Excel's .MAKE.
    assert '_keyword_init(Bag, ["items", "scale"])' in init
    # Box's constructor already names its parameters; Catalog has no writable field.
    assert "_keyword_init(Box," not in init
    assert "_keyword_init(Catalog," not in init
