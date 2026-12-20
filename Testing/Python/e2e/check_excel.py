# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Runs formulas of the built demo add-ins in a mock Excel.

python check_excel.py <demo.xll> <second.xll>
"""

from __future__ import annotations

import datetime as dt
import re
import sys
from typing import Any

from mock_excel import CellError, Excel, Missing, new_session

NA, VALUE = CellError("#N/A"), CellError("#VALUE!")
xl = Excel(sys.argv[1])
call = xl.call


def day(y: int, m: int, d: int) -> int:
    return (dt.date(y, m, d) - dt.date(1899, 12, 30)).days  # right from March 1900 on


def fails(message: str, name: str, *args: Any) -> None:
    assert call(name, *args) == VALUE
    error = call("DEMO.LASTERROR")
    assert error.startswith(name + ": ") and message in error, error


def check_registration() -> None:
    f = xl.functions["DEMO.SHAPE.SCALED_AREA"]
    assert f["arguments"] == ["shape", "factor"] and f["category"] == "Demo"
    assert f["help"].startswith("Area multiplied by a factor")
    assert f["argument_help"][1].strip() == "(optional) Scale factor."
    assert xl.functions["DEMO.SHAPE_REGISTRY.TOTAL_AREA_PARALLEL"]["types"].endswith(
        "$"
    )
    assert not f["types"].endswith("$")  # only what is declared THREADSAFE
    assert "DEMO.APPLY_TWICE" not in xl.functions  # takes a function
    assert "DEMO.SHAPE.SET_COLOR" not in xl.functions  # changes an object
    assert "DEMO.SHAPE_REGISTRY.NEW" not in xl.functions  # only static methods


def check_values() -> None:
    assert call("DEMO.NEXT_WEEKDAY", day(2026, 11, 27)) == day(2026, 11, 30)
    assert call("DEMO.NEXT_WEEKDAY", day(2026, 11, 27), 2) == day(2026, 12, 2)
    assert call("DEMO.NEXT_WEEKDAY", None) == NA  # an empty cell is no date
    assert call("DEMO.NEXT_WEEKDAY", 1) == 2  # 1900-01-01, a Monday
    assert call("DEMO.NEXT_WEEKDAY", 59) == 61  # skips Excel's 1900-02-29
    fails("without a time of day", "DEMO.NEXT_WEEKDAY", day(2026, 11, 27) + 0.5)
    fails("expected a date", "DEMO.NEXT_WEEKDAY", 60)
    fails("d: expected a number", "DEMO.NEXT_WEEKDAY", "tomorrow")
    fails("lag: expected a whole number", "DEMO.NEXT_WEEKDAY", day(2026, 11, 27), 1.5)
    assert call("DEMO.DOUBLE_TENOR", "3M") == "6M"
    fails("bad tenor unit", "DEMO.DOUBLE_TENOR", "3Q")
    assert call("DEMO.DOUBLE_TENOR", CellError("#DIV/0!")) == "#DIV/0!"  # passed on


def check_text_for_an_object(circle: str, area: float) -> None:
    """A circle is made from text (``circle::from_string``), so its text can stand for it."""
    assert call("DEMO.CIRCLE.RADIUS", "2.5") == 2.5  # the object that a method is called on
    assert call("DEMO.CIRCLE.AREA", "2") == area  # the same as the circle of radius 2
    assert call("DEMO.CIRCLE.EQUAL_TO", "2.5", "2.5") is True  # an argument
    assert call("DEMO.CIRCLE.EQUAL_TO", circle, "2") is True  # beside an object of a cell
    assert call("DEMO.CIRCLE.EQUAL_TO", "2", circle) is True
    assert call("DEMO.CIRCLE.EQUAL_TO", circle, "3") is False
    assert call("DEMO.CIRCLE.EQUAL_TO", call("DEMO.CIRCLE.NEW", 2.5, cell=(1, 3)), "2.5")
    # text makes the class that has the from_string: shape has none, so it wants an object
    fails('no object called "2.5"', "DEMO.SHAPE.COLOR", "2.5")
    fails("object: not a radius: 2.5x", "DEMO.CIRCLE.RADIUS", "2.5x")
    fails("other: not a radius: 2.5x", "DEMO.CIRCLE.EQUAL_TO", circle, "2.5x")
    assert call("DEMO.CIRCLE.RADIUS", "tall") == VALUE  # the message of std::stod varies
    fails("a value is missing", "DEMO.CIRCLE.RADIUS", "")
    fails("a value is missing", "DEMO.CIRCLE.EQUAL_TO", circle, None)
    # The text of an object stays the name of one, so a wrong name is not read as a radius.
    fails('no object called "circle:99"', "DEMO.CIRCLE.EQUAL_TO", circle, "circle:99")
    # A class that no text makes still wants an object.
    fails('no object called "2"', "DEMO.POINT.NORM", "2")


def check_objects() -> None:
    calendar = call("DEMO.EXCHANGE_CALENDAR.NEW")
    assert re.fullmatch(
        r"Calendar-exchange-(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d-\d+", calendar
    ), calendar
    other = call("DEMO.EXCHANGE_CALENDAR.NEW")
    assert calendar.rsplit("-", 1)[1] != other.rsplit("-", 1)[1]
    assert call("DEMO.EXCHANGE_CALENDAR.LABEL", calendar) == "exchange"
    circle = call("DEMO.CIRCLE.NEW", 2.0, "green", cell=(1, 1))
    assert circle.startswith("circle:")
    assert call("DEMO.CIRCLE.RADIUS", circle) == 2.0
    assert (
        call("DEMO.SHAPE.COLOR", circle) == "GREEN"
    )  # a circle where a shape is expected
    area = call("DEMO.CIRCLE.AREA", circle)
    assert call("DEMO.SHAPE.SCALED_AREA", circle) == 2 * area
    assert call("DEMO.SHAPE.SCALED_AREA", circle, 3) == 3 * area
    unit = call("DEMO.CIRCLE.NEW", cell=(1, 2))  # every default
    assert (
        call("DEMO.CIRCLE.RADIUS", unit) == 1.0
        and call("DEMO.SHAPE.COLOR", unit) == "BLUE"
    )
    fails("radius: a value is missing", "DEMO.CIRCLE.NEW", Missing, "RED")
    fails("c: expected one of RED, GREEN, BLUE", "DEMO.CIRCLE.NEW", 1.0, "PINK")
    fails("expected demo::point, got demo::circle", "DEMO.POINT.NORM", circle)
    fails('no object called "circle:99"', "DEMO.CIRCLE.AREA", "circle:99")
    check_text_for_an_object(circle, area)
    assert abs(call("DEMO.TOTAL_AREA", [[circle, unit, None]]) - 1.25 * area) < 1e-12

    point = call("DEMO.POINT.NEW", 3, 4, cell=(2, 1))
    assert (
        call("DEMO.POINT.NORM", point) == 5.0
        and call("DEMO.POINT.NORMP", point, 1) == 7.0
    )
    fails("y: a value is missing", "DEMO.POINT.NEW", 3)
    assert (
        call("DEMO.POINT.X", call("DEMO.POINT.ADD", point, point, cell=(2, 2))) == 6.0
    )
    made = call("DEMO.POINT.MAKE", "Y", 7, "x", None, cell=(2, 3))  # in any order
    assert (call("DEMO.POINT.X", made), call("DEMO.POINT.Y", made)) == (0.0, 7.0)
    fails(
        'no field "3"; give the name of a field before each value: x, y',
        "DEMO.POINT.MAKE",
        3,
        4,
    )
    fails("x is given twice", "DEMO.POINT.MAKE", "x", 3, "x", 4)
    fails("x: expected a number", "DEMO.POINT.MAKE", "x", "many")
    calendar = call("DEMO.EXCHANGE_CALENDAR.NEW", cell=(2, 4))  # as its second base
    assert call("DEMO.WEEKEND_RULE.IS_WEEKEND", calendar, day(2026, 12, 12)) is True


def check_lifetime() -> None:
    before = len(call("DEMO.HANDLES"))
    first = call("DEMO.CIRCLE.NEW", 1, cell=(9, 9))
    second = call("DEMO.CIRCLE.NEW", 5, cell=(9, 9))  # another formula is there now
    assert first != second and call("DEMO.CIRCLE.RADIUS", second) == 5.0
    assert (
        call("DEMO.CIRCLE.RADIUS", first) == 1.0
    )  # a new row may have moved its cell down
    listed = {row[0]: row[1:] for row in call("DEMO.HANDLES")}
    assert len(listed) == before + 2 and listed[second] == [
        "demo::circle",
        "[Book1]Sheet1!9,9",
    ]
    assert listed[first] == ["demo::circle", "(replaced)"]
    for _ in range(300):  # but objects do not pile up
        call("DEMO.CIRCLE.NEW", 5, cell=(9, 7))
    fails("calculate the cell that makes it again", "DEMO.CIRCLE.RADIUS", first)
    assert len(call("DEMO.HANDLES")) <= before + 2 + 256
    assert call("DEMO.SHAPE_REGISTRY.REGISTER_SHAPE", "É", second) is True
    call("DEMO.CIRCLE.NEW", 1, cell=(9, 9))  # C++ still has the registered one
    back = call("DEMO.SHAPE_REGISTRY.FROM_STRING", "É", cell=(9, 8))
    assert call("DEMO.CIRCLE.RADIUS", back) == 5.0
    assert call("DEMO.SHAPE_REGISTRY.NAMES") == "É"
    assert call("DEMO.CIRCLE.NEW", 1, cell=None).startswith("circle:")  # from VBA


def check_saved_workbook() -> None:
    """The text of an object from another session never names one of this session."""
    old = call("DEMO.CIRCLE.NEW", 6, cell=(5, 5))
    assert re.fullmatch(r"circle:[0-9a-z]{6}-\d+", old), old
    with new_session(sys.argv[1]) as later:
        number = old.partition("-")[2]
        ids = [
            later.call("DEMO.CIRCLE.NEW", 1, cell=(i, 0)) for i in range(int(number))
        ]
        assert ids[-1].endswith(f"-{number}")
        assert later.call("DEMO.CIRCLE.RADIUS", old) == VALUE
        error = later.call("DEMO.LASTERROR")
        assert "in this session of Excel" in error and "Ctrl+Alt+F9" in error, error


def check_tables() -> None:
    second = Excel(sys.argv[2])
    scaled = second.call("SECOND.COLLECTIONS.SCALE", [["a", 1, 2], ["b", 3, None]], 2)
    assert scaled == [["a", 2.0, 4.0], ["b", 6.0, NA]], scaled
    d1, d2 = day(2026, 1, 15), day(2026, 1, 16)
    table = [[d1, 0.5], [d2, 0.25], [None, None]]
    assert second.call("SECOND.COLLECTIONS.REVERSED", table) == [[d2, 0.25], [d1, 0.5]]
    assert second.call("SECOND.COLLECTIONS.TRIPLE", 7) == [[7.0, "x", "GREEN"]]
    assert second.call("SECOND.COLLECTIONS.TRIPLE", None) == [[-1.0, "x", "GREEN"]]


if __name__ == "__main__":
    for check in (
        check_registration,
        check_values,
        check_objects,
        check_lifetime,
        check_saved_workbook,
        check_tables,
    ):
        check()
        print(f"ok {check.__name__}")
