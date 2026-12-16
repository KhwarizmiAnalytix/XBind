# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Front-end and resolution on the demo fixture (plan section 9.5 item 8)."""

from __future__ import annotations

import json

from conftest import DEMO_INCLUDE, GOLDEN, needs_libclang

from xsigma_bind.diagnostics import Severity
from xsigma_bind.model import io

pytestmark = needs_libclang


def test_parses_without_errors(demo) -> None:  # type: ignore[no-untyped-def]
    _module, _index, diags = demo
    assert [d.format() for d in diags if d.severity is Severity.ERROR] == []


def test_value_kinds_and_handles(demo) -> None:  # type: ignore[no-untyped-def]
    _, index, _ = demo
    assert index.classes["demo::date"].kind == "value"
    assert index.classes["demo::date"].value_kind == "ymd"
    assert index.classes["demo::tenor"].value_kind == "string"
    assert index.classes["demo::circle"].kind == "handle"


def test_hide_and_access(demo) -> None:  # type: ignore[no-untyped-def]
    _, index, _ = demo
    circle = index.classes["demo::circle"]
    assert "internal_only" not in {m.name for m in circle.methods}
    shape = index.classes["demo::shape"]
    assert {c.access for c in shape.constructors} == {
        "protected"
    }  # EXTENSIBLE keeps them
    assert shape.extensible and shape.abstract and shape.has_virtual_destructor


def test_defaults_are_qualified(demo) -> None:  # type: ignore[no-untyped-def]
    _, index, _ = demo
    ctor = index.classes["demo::circle"].constructors[0]
    assert [p.default for p in ctor.params] == ["1.0", "demo::color_enum::BLUE"]
    fn = next(f for f in index.module.functions if f.name == "next_weekday")
    assert fn.params[1].default == "std::nullopt"


def test_types_are_portable(demo) -> None:  # type: ignore[no-untyped-def]
    _, index, _ = demo
    reg = index.classes["demo::shape_registry"]
    m = next(m for m in reg.methods if m.name == "register_shape")
    assert [p.type.cpp for p in m.params] == [
        "const std::string&",
        "std::shared_ptr<const demo::shape>",
    ]
    vec = index.classes["demo::vector_d"]
    size = next(m for m in vec.methods if m.name == "size")
    assert size.returns.cpp == "std::size_t"


def test_multiple_inheritance(demo) -> None:  # type: ignore[no-untyped-def]
    _, index, _ = demo
    cal = index.classes["demo::exchange_calendar"]
    assert cal.effective_bases == ["demo::holiday_source", "demo::weekend_rule"]
    assert cal.in_hierarchy and index.classes["demo::holiday_source"].in_hierarchy
    label = next(m for m in cal.methods if m.name == "label")
    assert label.inherited_from == "demo::named_base"  # copied from the unexposed base


def test_template_alias(demo) -> None:  # type: ignore[no-untyped-def]
    _, index, _ = demo
    vec = index.classes["demo::vector_d"]
    assert vec.alias_of == "demo::small_vector<double>"
    get = next(m for m in vec.methods if m.name == "get")
    assert get.returns.cpp == "double"
    ctor = next(c for c in vec.constructors if c.params)
    assert ctor.params[1].default_opaque  # `T value = T{}` cannot be named outside


def test_overload_suffixes(demo) -> None:  # type: ignore[no-untyped-def]
    _, index, _ = demo
    norms = [m for m in index.classes["demo::point"].methods if m.name == "norm"]
    assert sorted(m.overload_suffix for m in norms) == ["double", "void"]


def test_api_json_matches_golden(demo) -> None:  # type: ignore[no-untyped-def]
    """The committed golden api.json shows API changes as a readable diff."""
    module, _, _ = demo
    text = io.dumps(module)
    golden = GOLDEN / "demo.api.json"
    if not golden.exists() or __import__("os").environ.get("XSIGMA_BIND_UPDATE_GOLDEN"):
        golden.write_text(text, encoding="utf-8")
    assert json.loads(text) == json.loads(golden.read_text(encoding="utf-8"))
    assert str(DEMO_INCLUDE) not in text  # locations are relative
