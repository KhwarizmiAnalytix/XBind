# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""``__init__.pyi``: the Python package's types, as type checkers read them.

test_e2e.py checks the stub of the built demo package with mypy's stubtest.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import DEMO_EXTENSIONS, GOLDEN

from xbind.backends import GenerateOptions
from xbind.backends.python import PythonBackend
from xbind.model import io
from xbind.model.api import (
    Class,
    Field,
    Function,
    Module,
    Param,
    TypeIndex,
    TypeRef,
)

STUB = GOLDEN / "python" / "python" / "xsb_demo" / "__init__.pyi"

#: A script that uses the demo package as its users would.
CLIENT = """\
import datetime

import xsb_demo
from xsb_demo import Circle, Color, Point, Shape


class Square(Shape):
    def __init__(self, side: float) -> None:
        super().__init__(Color.RED)
        self.side = side

    def area(self) -> float:
        return self.side**2


c = Circle(2.0, Color.BLUE)
area: float = Circle("2.5").area() + Square(2.0).area() + c.diameter()
p = Point(1.0, 2.0) + Point()
p.x = 3.0
x, y = p.as_tuple()
same: bool = c == Circle()
s = Shape("circle")
s.color = Color.GREEN
day: datetime.date | None = xsb_demo.next_weekday(datetime.date(2026, 1, 15), lag=2)
serial = xsb_demo.next_weekday(46037)
total: float = xsb_demo.total_area((c, s))
twice: float = xsb_demo.apply_twice(lambda v: v * 2, 1.5)
"""


def _stub(module: Module, extensions: Path | None = None) -> str:
    files = PythonBackend().generate(
        module, TypeIndex(module), GenerateOptions(extensions_dir=extensions)
    )
    return next(f.content for f in files if f.path.endswith("__init__.pyi"))


def _mypy(tmp_path: Path, stub: str, client: str) -> tuple[str, int]:
    api = pytest.importorskip("mypy.api", reason="mypy is a dev dependency")
    package = tmp_path / "xsb_demo"
    package.mkdir()
    (package / "__init__.pyi").write_text(stub, encoding="utf-8")
    (package / "py.typed").write_text("", encoding="utf-8")
    (tmp_path / "client.py").write_text(client, encoding="utf-8")
    out, err, status = api.run(
        [
            "--strict",
            "--no-incremental",
            "--explicit-package-bases",
            str(package / "__init__.pyi"),
            str(tmp_path / "client.py"),
        ]
    )
    return out + err, status


def test_demo_stub_is_golden_and_has_the_extension_members() -> None:
    stub = _stub(io.load(GOLDEN / "demo.api.json"), DEMO_EXTENSIONS)
    assert stub == STUB.read_text(encoding="utf-8")
    # bindings/extensions/python/<class>.pyi declares what the extensions add.
    assert "    def diameter(self) -> float: ..." in stub
    assert "    def as_tuple(self) -> tuple[float, float]: ..." in stub


def test_stub_type_checks_with_a_client(tmp_path: Path) -> None:
    out, status = _mypy(tmp_path, STUB.read_text(encoding="utf-8"), CLIENT)
    assert status == 0, out


def test_stub_rejects_wrong_calls(tmp_path: Path) -> None:
    client = "import xsb_demo\n\nxsb_demo.Point(1.0, 2.0).norm('far')\n"
    out, status = _mypy(tmp_path, STUB.read_text(encoding="utf-8"), client)
    assert status == 1 and "norm" in out, out


DATE = TypeRef("record", "lib::date", name="lib::date")


def _module() -> Module:
    date = Class(
        "lib::date",
        "date",
        "date",
        "lib/date.h",
        kind="value",
        value_kind="ymd",
        default_constructible=True,
        constructors=[
            Function(
                "date",
                "date",
                "constructor",
                [Param(n, TypeRef("builtin", "int")) for n in ("y", "m", "d")],
            )
        ],
        methods=[
            Function(n, n, "method", returns=TypeRef("builtin", "int"), const=True)
            for n in ("year", "month", "day")
        ],
    )
    trade = Class(
        "lib::trade",
        "trade",
        "trade",
        "lib/trade.h",
        default_constructible=True,
        constructors=[Function("trade", "trade", "constructor")],
        fields=[
            Field("start_", "start_", DATE),
            Field("notional_", "notional_", TypeRef("builtin", "double")),
            Field("count", "count", TypeRef("builtin", "int"), static=True),
        ],
    )
    error = Class(
        "lib::bad_trade",
        "bad_trade",
        "bad_trade",
        "lib/trade.h",
        kind="exception",
        exception_base="std::invalid_argument",
    )
    return Module(
        "Lib",
        "LIB",
        namespace="lib",
        package="lib",
        headers=["lib/date.h", "lib/trade.h"],
        classes=[date, trade, error],
    )


def test_attributes_accept_what_the_converters_accept() -> None:
    stub = _stub(_module())
    # A date field returns datetime.date but also takes an Excel serial.
    assert (
        "    @property\n"
        "    def start(self) -> datetime.date: ...\n"
        "    @start.setter\n"
        "    def start(self, value: datetime.date | float) -> None: ..."
    ) in stub
    assert "    notional: float\n" in stub
    assert "    count: ClassVar[int]\n" in stub
    # A plain struct takes its writable fields as keywords.
    assert (
        "    def __init__(self, *, start: datetime.date | float = ..., "
        "notional: float = ...) -> None: ..."
    ) in stub
    assert "class BadTrade(ValueError):" in stub
    assert "from typing import ClassVar\n" in stub and "overload" not in stub


def test_license_header_is_a_python_comment() -> None:
    files = PythonBackend().generate(
        _module(), TypeIndex(_module()), GenerateOptions(license_header="Line one")
    )
    stub = next(f.content for f in files if f.path.endswith("__init__.pyi"))
    assert stub.startswith("# Line one\n\n# Generated by XBind")
    assert any(f.path == "python/lib/py.typed" for f in files)


def _times(params: list[Param], returns: TypeRef, **extra: object) -> Function:
    return Function(
        "times",
        "times",
        "method",
        params,
        returns,
        const=True,
        **extra,  # type: ignore[arg-type]
    )


def test_overrides_keep_the_order_of_the_base_overloads(tmp_path: Path) -> None:
    real = TypeRef("builtin", "double")
    text = TypeRef("string", "std::string")
    x, y, s = Param("x", real), Param("y", real), Param("s", text)
    base = Class(
        "lib::scale",
        "scale",
        "scale",
        "lib/scale.h",
        default_constructible=True,
        constructors=[Function("scale", "scale", "constructor")],
        methods=[_times([x], real), _times([x, y], real)],
    )
    derived = Class(
        "lib::text_scale",
        "text_scale",
        "text_scale",
        "lib/scale.h",
        default_constructible=True,
        bases=[],
        effective_bases=["lib::scale"],
        ancestors=["lib::scale"],
        constructors=[Function("text_scale", "text_scale", "constructor")],
        # As the parser lists them for `using scale::times;` and two own overloads.
        methods=[
            _times([x, y], real, introduced=True, inherited_from="lib::scale"),
            _times([s], text),
            _times([x], real),
            Function("raise", "raise", "method", [x], const=True),
        ],
    )
    module = Module(
        "Lib",
        "LIB",
        namespace="lib",
        package="xsb_demo",
        headers=["lib/scale.h"],
        classes=[base, derived],
    )
    stub = _stub(module)
    body = stub.split("class TextScale(Scale):", 1)[1]
    order = [line.split("(", 1)[1] for line in body.splitlines() if "def times" in line]
    assert order == [
        "self, x: float) -> float: ...",
        "self, x: float, y: float) -> float: ...",
        "self, s: str) -> str: ...",
    ]
    # Bound under a keyword: reachable with getattr only, so not declared.
    assert '    # raise: a Python keyword; call it with getattr(x, "raise")' in body
    client = "import xsb_demo\n\nn: str = xsb_demo.TextScale().times('ab')\n"
    out, status = _mypy(tmp_path, stub, client)
    assert status == 0, out


def test_one_signature_for_overloads_python_cannot_tell_apart(tmp_path: Path) -> None:
    text = TypeRef("string", "std::string")
    me = TypeRef("record", "lib::tenor", name="lib::tenor")
    tenor = Class(
        "lib::tenor",
        "tenor",
        "tenor",
        "lib/tenor.h",
        # A constructor from text and a from_string: both make Tenor("3M").
        constructors=[Function("tenor", "tenor", "constructor", [Param("text", text)])],
        methods=[
            Function("from_string", "from_string", "static", [Param("text", text)], me)
        ],
    )
    module = Module(
        "Lib",
        "LIB",
        namespace="lib",
        package="xsb_demo",
        headers=["lib/tenor.h"],
        classes=[tenor],
    )
    stub = _stub(module)
    assert stub.count("def __init__(self, text: str) -> None: ...") == 1
    assert "@overload" not in stub
    out, status = _mypy(tmp_path, stub, "import xsb_demo\n\nxsb_demo.Tenor('3M')\n")
    assert status == 0, out
