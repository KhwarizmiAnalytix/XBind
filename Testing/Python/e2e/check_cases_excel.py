# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""The cases of check_cases.py that can be written as Excel formulas, in a mock Excel.

python check_cases_excel.py <cases.xll>
"""

from __future__ import annotations

import sys
from typing import Any

from mock_excel import CellError, Excel

xl = Excel(sys.argv[1])
made = 0


def call(name: str, *args: Any) -> Any:
    """The formula, in a cell of its own."""
    global made
    made += 1
    return xl.call(f"CASES.{name}", *args, cell=(made, 0))


def fails(message: str, name: str, *args: Any) -> None:
    assert call(name, *args) == CellError("#VALUE!")
    error = call("LASTERROR")
    assert message in error, error


def check_selection() -> None:
    assert call("INTERPOLATOR.EVALUATE", call("INTERPOLATOR.NEW"), 4.0) == 9.0
    assert call("INTERPOLATE", 4.0) == 9.0
    assert call("ANNOTATED_INTERPOLATE", 4.0) == 9.0


def check_date_inputs() -> None:
    assert call("EVENT_DAY", 12.75) == 12.75
    assert call("EVENT_DAY", "01Jan1900") == 1
    fails("expected January 1900", "EVENT_DAY", 32.0)
    fails("invalid event date", "EVENT_DAY", "bad")


def check_variants() -> None:
    assert call("DAYS", 12.75) == 12.75
    assert call("DAYS", "5Y") == 500 and call("DAYS", "01Jan1900") == 1
    fails("when: invalid event date; invalid period bad", "DAYS", "bad")
    fails("when: a value is missing", "DAYS", None)
    assert call("DAYS", CellError("#N/A")) == CellError("#N/A")
    ladder = call("LADDER.MAKE", "first", 1, "later", [[2.0], [3.0]])
    assert call("LAST", 7) == 7 and call("LAST", ladder) == 3
    fails("expected a number; there is no object called", "LAST", "bad")
    assert call("RATE_OF", 0.25) == 0.25
    assert call("RATE_OF", call("CURVE.NEW", 0.5)) == 0.5
    assert call("READ_ALL", [["1.5", "a"]]) == [[1.5], ["a"]]
    assert call("TWICE", 2) == 4 and call("TWICE", [[1, 2.5]]) == [[2], [5]]


def check_objects() -> None:  # M1, W7, S2
    fails("c: a value is missing", "PRICE", None)
    assert call("PRICE_OR_ZERO", None) == 0
    for rate in ("0.25", call("FROZEN_RATE.NEW", "0.25")):
        assert call("FROZEN_RATE.RATE", rate) == 0.25
        fails("read-only", "FROZEN_RATE.EDIT", rate)
        fails("read-only", "EDIT_RATE", rate)
    official = call("OFFICIAL")
    assert call("CURVE.RATE", official) == 0.05 and call("CURVE.SPREAD", official) == 0
    assert call("CURVE.RATE", call("DESK.OWN", call("OFFICIAL_DESK"))) == 0.05
    fails("read-only", "HOLDER.NEW", official)
    fails("read-only", "DESK.EDIT", call("OFFICIAL_DESK"))
    xl.call("CASES.CURVE.NEW", 0.25, cell=(0, 1))
    holder = call("HOLDER.NEW", xl.call("CASES.CURVE.NEW", 0.25, cell=(0, 1)))
    for _ in range(300):  # more than the objects kept after they are replaced
        xl.call("CASES.CURVE.NEW", 9.0, cell=(0, 1))
    assert call("HOLDER.RATE", holder) == 0.25


def check_members() -> None:  # W1 to W4, W6, B1, B2, B4, W9
    assert call("BOTH.SOURCE", call("BOTH.NEW")) == "second"
    assert call("FACADE.LEVEL", call("FACADE.NEW")) == 1 and call("FACADE.LIMIT") == 10
    assert call("USES") == 1 and call("USES") == 1
    odd = call("ODD_FIELDS.NEW", 3)
    assert call("ODD_FIELDS.LOW_BITS", odd) == 3 and call("ODD_FIELDS.FIXED", odd) == 5
    assert call("ENGINE.POWER", call("CAR.MOTOR", call("CAR.NEW"))) == 100
    assert call("SUM", [[1, 2.5]]) == 3.5 and call("CONSTANTS") == [[1.0], [2.5]]
    assert call("RATES_PRICE", 1) == 2
    matrix = call("MATRIX_D.NEW", 2, 3, 1.5)
    assert call("MATRIX_D.AT", call("MATRIX_D.ADD", matrix, matrix), 1, 2) == 3
    assert call("MATRIX_D.LAYOUT", matrix) == "ROWS" and call("MATRIX_D.BLOCK") == 4
    assert call("SAMPLES.SIZE", call("SAMPLES.NEW", 3)) == 3


if __name__ == "__main__":
    for check in (check_date_inputs, check_variants, check_objects, check_members):
        check()
        print(f"ok {check.__name__}")
