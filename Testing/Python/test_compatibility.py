# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest

from xbind.cli import main
from xbind.model import io
from xbind.model.api import (
    Class,
    Enum,
    EnumValue,
    Field,
    Function,
    Location,
    Module,
    Param,
    TypeRef,
)
from xbind.model.compatibility import breaking_changes


def _model() -> Module:
    real = TypeRef("builtin", "double")
    price = Function(
        "price",
        "price",
        "method",
        [Param("rate", real, default="1.0")],
        real,
        location=Location("api.h", 4),
    )
    return Module(
        "Rates",
        "RATES",
        classes=[
            Class(
                "rates::curve",
                "curve",
                "curve",
                "api.h",
                methods=[price],
                fields=[Field("value_", "value_", real)],
            )
        ],
        enums=[
            Enum("rates::side", "side", "side", "api.h", values=[EnumValue("BUY", 0)])
        ],
    )


def test_compatible_additions_and_metadata(tmp_path: Path) -> None:
    old = _model()
    new = deepcopy(old)
    new.version = "2"
    new.abi_digest = "a" * 64
    method = new.classes[0].methods[0]
    method.doc.brief = "New docs"
    method.location.line += 7
    new.classes[0].methods.insert(
        0, Function("price", "price", "method", [Param("n", TypeRef("builtin", "int"))])
    )
    new.enums[0].values.append(EnumValue("SELL", 1))
    base, model = tmp_path / "old.json", tmp_path / "new.json"
    io.save(old, base)
    io.save(new, model)
    assert main(["check", "--baseline", str(base), "--model", str(model)]) == 0


def test_cli_reports_removed_overload_and_invalid_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base, model = tmp_path / "old.json", tmp_path / "new.json"
    old = _model()
    io.save(old, base)
    old.classes[0].methods[0].params[0].type = TypeRef("builtin", "int")
    io.save(old, model)
    args = ["check", "--baseline", str(base), "--model", str(model)]
    assert main(args) == 1
    assert (
        "api.h:4: error: python API break: rates::curve::price(double)"
        in capsys.readouterr().err
    )
    assert main([*args, "--languages", " , "]) == 1
    assert "at least one language" in capsys.readouterr().err
    base.write_text("{}", encoding="utf-8")
    assert main(args) == 1
    assert "old.json: schema" in capsys.readouterr().err


def test_changed_contracts() -> None:
    old = _model()
    old.classes[0].extensible = True
    new = deepcopy(old)
    cls = new.classes[0]
    fn = cls.methods[0]
    fn.params[0].name = "r"
    fn.params[0].default = None
    fn.returns = TypeRef("builtin", "int")
    cls.methods.append(Function("risk", "risk", "method", virtual=True, pure=True))
    cls.fields[0].readonly = True
    new.enums[0].values[0].value = 1
    messages = [d.message for d in breaking_changes(old, new, ("python",))]
    for reason in (
        "renamed",
        "default",
        "return changed",
        "new override",
        "read-only",
        "renumbered",
    ):
        assert any(reason in message for message in messages)


def test_language_specific_removals() -> None:
    old = _model()
    new = deepcopy(old)
    new.classes[0].only = ["java"]
    new.functions.append(Function("extra", "extra", "function"))
    assert not breaking_changes(old, new, ("java",))
    (change,) = breaking_changes(old, new, ("python", "java"))
    assert "python API break: rates::curve removed" in change.message
    new.name = "Other"
    assert breaking_changes(old, new, ("java",))


@pytest.mark.parametrize("language", ["capi", "java", "csharp"])
def test_namespace_change_removes_generated_symbols(language: str) -> None:
    old = _model()
    old.namespace = "rates"
    new = deepcopy(old)
    new.namespace = ""
    changes = breaking_changes(old, new, (language,))
    assert any(
        "C ABI symbol rates_curve_price__double removed" in d.message for d in changes
    )
    assert any("rates_curve_price__void removed" in d.message for d in changes)
    assert any("rates_curve_get_value removed" in d.message for d in changes)
    assert not breaking_changes(old, new, ("python", "excel"))


def test_native_exports_follow_the_plan() -> None:
    old = _model()
    old.classes[0].only = ["java"]
    new = deepcopy(old)
    new.classes[0].only = ["python"]
    assert any(
        "C ABI symbol" in d.message for d in breaking_changes(old, new, ("capi",))
    )
    assert not breaking_changes(old, new, ("csharp",))
    new = deepcopy(old)
    new.namespace = "unrelated"
    new.classes[0].methods[0].params[0].name = "new_name"
    assert not breaking_changes(old, new, ("capi",))


def test_imported_type_in_symbol_plan() -> None:
    old = _model()
    rate = TypeRef("record", "common::rate", name="common::rate")
    old.classes[0].methods[0].returns = rate
    common = Module(
        "Common", "COMMON", classes=[Class("common::rate", "rate", "rate", "rate.h")]
    )
    assert not breaking_changes(old, deepcopy(old), ("capi",), [common])
    assert "unresolved" in breaking_changes(old, deepcopy(old), ("capi",))[0].message


def test_same_symbol_with_changed_result() -> None:
    old = _model()
    new = deepcopy(old)
    new.classes[0].methods[0].returns = TypeRef("builtin", "int")
    assert any(
        "C ABI symbol rates_rates__curve_price__double changed signature" in d.message
        for d in breaking_changes(old, new, ("capi",))
    )
