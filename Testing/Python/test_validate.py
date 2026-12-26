# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Expected failures: each rule of plan sections 2.5, 4.1 and 4.2."""

from __future__ import annotations

from conftest import needs_libclang, parse_invalid

from xbind.diagnostics import Diagnostic, Severity

pytestmark = needs_libclang


def _errors(diags: list[Diagnostic]) -> list[str]:
    return [d.format() for d in diags if d.severity is Severity.ERROR]


def test_missing_expose_names_the_fix() -> None:
    errors = _errors(parse_invalid("missing_expose"))
    assert len(errors) == 1
    assert (
        "inv::day_count_fraction::fraction uses day_count_context, which is not exposed"
        in errors[0]
    )
    assert (
        "mark inv::day_count_context DEMO_EXPOSE or DEMO_HIDE the member" in errors[0]
    )
    assert "inv/api.h:" in errors[0]


def test_auto_return() -> None:
    errors = _errors(parse_invalid("auto_return"))
    assert any("`auto` return type" in e for e in errors)


def test_name_conflict_and_using_resolution() -> None:
    errors = _errors(parse_invalid("name_conflict"))
    assert len(errors) == 1
    assert "inv::both inherits 'size' from both inv::left and inv::right" in errors[0]


def test_non_virtual_diamond_only() -> None:
    errors = _errors(parse_invalid("diamond"))
    assert len(errors) == 1
    assert "inv::bad_diamond contains 2 inv::root subobjects" in errors[0]


def test_value_kind_requirements() -> None:
    errors = _errors(parse_invalid("bad_value"))
    assert any(
        "partial_date is DEMO_VALUE(ymd) but lacks: int day() const" in e
        for e in errors
    )
    assert any("unknown value kind 'money'" in e for e in errors)


def test_invalid_matrix_layout() -> None:
    (message,) = _errors(parse_invalid("bad_buffer"))
    assert "inv/api.h:4:" in message and "diagonal" in message
    assert "DEMO_BUFFER(row_major) or DEMO_BUFFER(column_major)" in message


def test_unknown_annotation() -> None:
    errors = _errors(parse_invalid("unknown_tag"))
    assert any("unknown annotation 'xsigma:exposee'" in e for e in errors)


def test_extensible_needs_virtual_destructor() -> None:
    errors = _errors(parse_invalid("extensible_no_vdtor"))
    assert any("needs a virtual destructor" in e for e in errors)


def test_noexcept_virtual_methods_scripts_can_override() -> None:
    diags = parse_invalid("extensible_noexcept")
    assert not _errors(diags)
    warnings = [d.format() for d in diags if d.severity is Severity.WARNING]
    assert len(warnings) == 2
    assert "inv/api.h:6: warning: inv::base::ready is noexcept" in warnings[1]
    assert "inv/api.h:13: warning: inv::rule::check is noexcept" in warnings[0]
    assert "remove noexcept, or declare the method final" in warnings[0]


def test_excel_handle_placeholder() -> None:
    errors = _errors(parse_invalid("excel_handle", ("excel",)))
    assert len(errors) == 1
    assert "api.h:4" in errors[0] and "{to_strinf}" in errors[0]
    assert "public const method" in errors[0]


def test_excel_overloads_need_names() -> None:
    assert not _errors(parse_invalid("excel_overload"))
    errors = _errors(parse_invalid("excel_overload", ("python", "excel")))
    assert len(errors) == 2 and all("Excel has no overloading" in e for e in errors)


def test_registry_without_unregister() -> None:
    diags = parse_invalid("registry_no_unregister")
    assert not _errors(diags)
    found = [d.format() for d in diags if d.severity is Severity.WARNING]
    assert len(found) == 2
    assert (
        "inv/api.h:14: warning: inv::registry::register_callback can keep objects"
        in found[0]
    )
    assert (
        "inv/api.h:13: warning: inv::registry::register_source can keep objects"
        in found[1]
    )
    assert "add `static void unregister_source(const std::string& name);`" in found[1]


def test_output_parameters() -> None:
    errors = _errors(parse_invalid("output_parameter"))
    assert len(errors) == 3
    for line, name in ((9, "inv::solve"), (10, "inv::sort"), (13, "inv::reader::next")):
        error = next(e for e in errors if f"inv/api.h:{line}: error: {name} " in e)
        assert (
            "cannot be used from Python" in error
            and "the caller would not see" in error
        )
        assert "return the result" in error


def test_alternatives_that_look_alike() -> None:
    errors = _errors(parse_invalid("variant_alternatives"))
    assert len(errors) == 2
    for line, name, alike in (
        (9, "inv::set", "double and float"),
        (10, "inv::add", "std::string and std::string_view"),
    ):
        error = next(e for e in errors if f"inv/api.h:{line}: error: {name} " in e)
        assert f"a script cannot tell the alternatives {alike} apart" in error


def test_one_name_for_two_declarations() -> None:
    errors = _errors(parse_invalid("duplicate_names"))
    assert [e.splitlines()[0] for e in errors] == [
        "inv/api.h:4: error: rates::curve and credit::curve both bind as Curve",
        "inv/api.h:5: error: rates::price and credit::price both bind as price",
        "inv/api.h:6: error: rates::price and credit::price both bind as price",
    ]
    assert all('rename one with DEMO_NAME("...")' in e for e in errors)


def test_pure_virtual_methods_that_a_script_cannot_implement() -> None:
    errors = _errors(parse_invalid("unimplementable_virtual"))
    for line, name, why in (
        (9, "name", "gone when C++ reads it"),
        (10, "fill", "changes made through a non-const reference"),
    ):
        error = next(e for e in errors if f"implement inv::model::{name}," in e)
        assert f"inv/api.h:{line}: error:" in error and why in error
        assert "give the method an implementation, or remove DEMO_EXTENSIBLE" in error
    assert not any("trace" in e or "value" in e.split("which")[0] for e in errors)


def test_private_destructor() -> None:
    errors = _errors(parse_invalid("private_destructor"))
    assert len(errors) == 1
    assert "inv/api.h:4: error: inv::pooled has no public destructor" in errors[0]
    assert "make the destructor public" in errors[0]


def test_ymd_warns_about_a_time_of_day() -> None:
    diags = parse_invalid("value_time_of_day")
    assert not _errors(diags)
    assert any(
        "inv::timestamp carries a time of day, which DEMO_VALUE(ymd) drops"
        in d.format()
        for d in diags
        if d.severity is Severity.WARNING
    )
