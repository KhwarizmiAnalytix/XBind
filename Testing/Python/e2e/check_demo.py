# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Runs against the built xsb_demo package (PYTHONPATH=<build>/xbind/python).

Covers plan section 8 items 3-5 for Python: value kinds, handles, enums, overloads,
defaults, operators, callbacks, multiple inheritance, script subclasses used by C++,
lifetime while only C++ holds the object, exceptions in both directions, C++ worker
threads calling script overrides, and custom binding code.
"""

from __future__ import annotations

import datetime as dt
import enum
import gc
import inspect
import sys

import xsb_demo as d


class Square(d.Shape):
    def __init__(self, side: float) -> None:
        super().__init__(d.Color.GREEN)
        self.side = side

    def area(self) -> float:
        return self.side * self.side

    def name(self) -> str:
        return "square"


def check_values_and_enums() -> None:
    assert isinstance(d.Color.BLUE, enum.Enum)
    assert d.next_weekday(dt.date(2026, 11, 27)) == dt.date(2026, 11, 30)
    assert d.next_weekday(dt.date(2026, 11, 27), lag=2) == dt.date(2026, 12, 2)
    assert d.next_weekday(None) is None  # invalid() <-> None
    try:
        d.next_weekday(dt.datetime(2026, 11, 27, 15, 30))  # would lose 15:30
    except TypeError:
        pass
    else:
        raise AssertionError("expected TypeError")
    check_excel_dates()
    assert d.double_tenor("3M") == "6M"
    try:
        d.double_tenor("3Q")
    except ValueError as exc:  # std::invalid_argument
        assert "bad tenor unit" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def check_excel_dates() -> None:
    """A number is a date as Excel counts them; the same cases as in check_excel.py."""
    for number in (46353, 46353.0):  # 2026-11-27, a Friday
        assert d.next_weekday(number) == dt.date(2026, 11, 30)
    assert d.next_weekday(1) == dt.date(1900, 1, 2)
    assert d.next_weekday(59) == dt.date(1900, 3, 1)  # skips Excel's 1900-02-29
    for bad in (0, 60, -1, 46353.5, 2958466, 20261127, float("nan"), float("inf")):
        try:
            d.next_weekday(bad)
        except ValueError as exc:
            assert "is not an Excel date" in str(exc), exc
        else:
            raise AssertionError(f"{bad} was accepted")
    try:
        d.next_weekday(True)
    except TypeError:
        pass
    else:
        raise AssertionError("expected TypeError")
    signature = d.next_weekday.__doc__.splitlines()[0]
    assert "datetime.date | float | None" in signature, signature
    assert "float" not in signature.split("->")[1], signature


def check_handles() -> None:
    text = d.Circle("2.5")
    assert (
        type(text) is d.Circle and text.radius() == 2.5 and text.color is d.Color.BLUE
    )
    assert d.Circle("2.5", d.Color.RED).color is d.Color.RED
    assert d.Circle.from_string("2.5") == text
    # The factory allocates a genuinely const circle. Its inherited setter must refuse writes.
    for frozen in (text, d.Circle(text="2.5"), d.Circle.from_string("2.5")):
        try:
            frozen.color = d.Color.RED
        except TypeError as exc:
            assert "read-only" in str(exc)
        else:
            raise AssertionError("const circle became writable")
    mutable = d.Circle(2.5)
    mutable.color = d.Color.RED
    assert mutable.color is d.Color.RED
    try:
        d.Circle("wide")
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError")
    c = d.Circle(2.0)
    assert c.color is d.Color.BLUE and c.radius() == 2.0
    assert abs(c.scaled_area() - 2 * c.area()) < 1e-12
    assert d.Circle(1.0) == d.Circle(1.0) and (d.Circle(1.0) == d.Circle(2.0)) is False
    assert d.apply_twice(lambda x: x * 3, 1.0) == 9.0
    p = d.Point(3, 4)
    assert p.norm() == 5.0 and p.norm(1.0) == 7.0
    assert (p + d.Point(1, 1)).x == 4.0 and (-p).y == -4.0
    assert str(p).startswith("(3.0") and repr(p).startswith("<Point ")
    p.x = 10
    assert p.x == 10.0
    v = d.VectorD(3, 2.5)
    assert v.size() == 3 and v.sum() == 7.5 and d.VectorD(2).sum() == 0.0
    try:
        d.ShapeRegistry.from_string("missing")
    except IndexError:  # std::out_of_range
        pass
    else:
        raise AssertionError("expected IndexError")


def check_inheritance() -> None:
    cal = d.ExchangeCalendar()
    assert isinstance(cal, d.HolidaySource) and isinstance(cal, d.WeekendRule)
    assert cal.label() == "exchange"  # copied from the unexposed base
    assert d.check_holiday(cal, dt.date(2026, 12, 25))

    class FirstOfMonth(d.HolidaySource):
        def is_holiday(self, x: dt.date) -> bool:
            return x.day == 1

    assert d.check_holiday(FirstOfMonth(), dt.date(2026, 1, 1))


def check_script_subclass() -> None:
    sq = Square(3.0)
    assert sq.scaled_area(2.0) == 18.0  # C++ calls the Python override
    d.ShapeRegistry.register_shape("SQ", Square(2.0))  # only C++ keeps it alive
    gc.collect()
    got = d.ShapeRegistry.from_string("SQ")
    assert type(got) is Square and got.name() == "square"
    assert d.ShapeRegistry.total_area() == 4.0
    for i in range(16):
        d.ShapeRegistry.register_shape(f"T{i}", Square(1.0))
    assert d.ShapeRegistry.total_area_parallel(4) == 20.0  # worker threads -> Python
    for i in range(16):
        d.ShapeRegistry.unregister_shape(f"T{i}")

    class Broken(d.Shape):
        def area(self) -> float:
            raise KeyError("from python")

    try:
        Broken().scaled_area()
    except KeyError as exc:
        assert "from python" in str(exc)
    else:
        raise AssertionError("expected KeyError")


def check_package_behaviour() -> None:
    # A registration is forgotten when it is unregistered (it used to be kept for ever) ...
    before = len(d._REGISTERED)
    for _ in range(5):
        d.ShapeRegistry.register_shape("GROW", Square(1.0))
        d.ShapeRegistry.unregister_shape("GROW")
    assert len(d._REGISTERED) == before
    # ... and a name registered twice is one entry.
    d.ShapeRegistry.register_shape("TWICE", Square(1.0))
    d.ShapeRegistry.register_shape("TWICE", Square(2.0))
    assert len(d._REGISTERED) == before + 1
    d.ShapeRegistry.unregister_shape("TWICE")
    assert len(d._REGISTERED) == before

    # An abstract class cannot be instantiated; a subclass can.
    for abstract in (d.Shape, d.WeekendRule, d.HolidaySource):
        try:
            abstract()
        except TypeError as exc:
            assert "abstract" in str(exc), exc
        else:
            raise AssertionError(f"{abstract.__name__} was instantiated")
    assert isinstance(Square(1.0), d.Shape)

    # Shape(key) is what from_string returns: a shape that a script wrote is that object
    # itself, not a second one that the abstract class guard refused. Any other argument is
    # still the abstract class's own constructor.
    mine = Square(2.0)
    d.ShapeRegistry.register_shape("MINE", mine)
    d.ShapeRegistry.register_shape("CIRCLE", d.Circle(1.0))
    try:
        assert d.Shape("MINE") is mine and d.Shape(key="MINE") is mine
        assert d.Shape("MINE").scaled_area(1.0) == 4.0
        assert type(d.Shape("CIRCLE")) is d.Circle
    finally:
        d.ShapeRegistry.unregister_shape("MINE")
        d.ShapeRegistry.unregister_shape("CIRCLE")
    for args in [(d.Color.RED,), ()]:
        try:
            d.Shape(*args)
        except TypeError as exc:
            assert "abstract" in str(exc), exc
        else:
            raise AssertionError(f"Shape{args} was instantiated")
    try:
        d.Shape("missing")
    except IndexError:  # std::out_of_range
        pass
    else:
        raise AssertionError("expected IndexError")
    # Subclasses keep the usual metaclass, so their signature is their own.
    assert type(Square) is type(d.WeekendRule)
    assert list(inspect.signature(Square).parameters) == ["side"]

    # A date after 9999-12-31 is an OverflowError, not a TypeError about the return type.
    try:
        d.next_weekday(dt.date(9999, 12, 31))  # a Friday: the next weekday is in 10000
    except OverflowError as exc:
        assert "10000-01-03" in str(exc), exc
    else:
        raise AssertionError("expected OverflowError")

    # Pickled by its constructor arguments.
    import copy
    import pickle

    point = d.Point(1.5, 2.5)
    for again in (pickle.loads(pickle.dumps(point)), copy.deepcopy(point)):
        assert again is not point and again.as_tuple() == (1.5, 2.5)


def check_extensions() -> None:
    assert d.Point(1, 2).as_tuple() == (1.0, 2.0)  # bindings/extensions/python/point.py
    assert d.Circle(1.5).diameter() == 3.0  # bindings/extensions/python/circle.cpp


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode == "shutdown":
        # Leave a script implementation registered; the generated atexit hook must
        # unregister it before the interpreter goes away.
        d.ShapeRegistry.register_shape("LEFT", Square(1.0))
        return 0
    for check in (
        check_values_and_enums,
        check_handles,
        check_inheritance,
        check_script_subclass,
        check_package_behaviour,
        check_extensions,
    ):
        check()
        print(f"ok {check.__name__}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
