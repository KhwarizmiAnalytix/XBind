# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""The C ABI generated from Testing/Python/fixtures/cases, called through ctypes: the cases of
check_cases.py that concern the library below the languages.

    python check_cases_capi.py <cases_capi library>
"""

from __future__ import annotations

import ctypes as ct
import struct
import sys
from typing import Any

OK, INVALID, OUT_OF_RANGE, ERROR, _, OVERFLOW, _ = range(7)
lib = ct.CDLL(sys.argv[1])
for name in ("cases_last_error", "cases_last_error_type", "cases_build_id"):
    getattr(lib, name).restype = ct.c_char_p
lib.cases_release.argtypes = [ct.c_void_p]


def call(name: str, *args: Any, out: Any = None) -> Any:
    raw = [
        ct.c_double(a)
        if isinstance(a, float)
        else ct.c_int64(a)
        if isinstance(a, int)
        else a
        for a in args
    ]
    result = out() if out else None
    status = getattr(lib, f"cases_{name}")(*raw, *([ct.byref(result)] if out else []))
    if status:
        raise RuntimeError(status, lib.cases_last_error().decode())
    return result.value if out else None


def obj(name: str, *args: Any) -> ct.c_void_p:
    return ct.c_void_p(call(name, *args, out=ct.c_void_p))


def number(name: str, *args: Any) -> float:
    return float(call(name, *args, out=ct.c_double))


def integer(name: str, *args: Any) -> int:
    return int(call(name, *args, out=ct.c_int64))


def fails(status: int, message: str, name: str, *args: Any, out: Any = None) -> None:
    try:
        call(name, *args, out=out)
    except RuntimeError as e:
        assert e.args[0] == status and message in e.args[1], e.args
    else:
        raise AssertionError(f"{name} did not fail")


def check_selection() -> None:
    instance = obj("interpolator_new__void")
    assert number("interpolator_evaluate__double", instance, 4.0) == 9.0
    assert number("interpolate__double", 4.0) == 9.0
    assert number("annotated_interpolate__double", 4.0) == 9.0
    assert not hasattr(lib, "cases_interpolate__int")
    lib.cases_release(instance)


def check_null() -> None:  # M1
    price = "price__shared_ptr_curve"
    fails(INVALID, "object argument is NULL", price, None, out=ct.c_double)
    assert number("price_or_zero__shared_ptr_curve", None) == 0
    curve = obj("curve_new__double", 0.5)
    for packed, ok in (
        (struct.pack("=qQ", 1, curve.value), True),
        (struct.pack("=qQ", 1, 0), False),
    ):
        args = ("total__vector_shared_ptr_curve", packed, len(packed))
        if ok:
            assert number(*args) == 0.5
        else:
            fails(INVALID, "in a container argument is NULL", *args, out=ct.c_double)
    lib.cases_release(curve)


def check_variants() -> None:
    days = "days__variant_event_date_period"
    for packed, value in (
        (struct.pack("=Bq", 0, 19000112), 12),
        (struct.pack("=Bq2s", 1, 2, b"5Y"), 500),
    ):
        assert number(days, packed, len(packed)) == value
    wrong = struct.pack("=Bd", 2, 1.0)
    fails(INVALID, "no such alternative", days, wrong, len(wrong), out=ct.c_double)


def check_const() -> None:  # W7
    official = obj("official__void")
    fails(INVALID, "read-only", "curve_set_rate__double", official, 8.0)
    fails(INVALID, "read-only", "curve_set_spread", official, 8.0)
    fails(INVALID, "read-only", "bump__curve", official)
    fails(INVALID, "read-only", "bump_shared__shared_ptr_curve", official)
    copy = obj("clone", official)
    fails(INVALID, "read-only", "bump__curve", copy)
    assert (
        number("curve_rate__void", copy) == 0.05
        and number("curve_get_spread", copy) == 0
    )
    desk = obj("desk_new__void")
    fails(
        INVALID,
        "read-only",
        "curve_set_rate__double",
        obj("desk_view__void", desk),
        1.0,
    )
    call("curve_set_rate__double", obj("desk_edit__void", desk), 1.0)
    call("curve_set_rate__double", obj("desk_get_own", desk), 1.0)
    fixed = obj("official_desk__void")
    fails(
        INVALID, "read-only", "curve_set_rate__double", obj("desk_get_own", fixed), 1.0
    )


def check_kept() -> None:  # S2
    curve = obj("curve_new__double", 0.25)
    holder = obj("holder_new__curve", curve)
    lib.cases_release(curve)
    assert number("holder_rate__void", holder) == 0.25
    other = obj("curve_new__double", 0.5)
    call("holder_use__curve", holder, other)
    lib.cases_release(other)
    for _ in range(100):  # would reuse the memory of the released curves
        lib.cases_release(obj("curve_new__double", 9.0))
    assert number("holder_rate__void", holder) == 0.5
    lib.cases_release(holder)


def check_members() -> None:  # W1 to W3, W6, B1
    facade = obj("facade_new__void")
    call("facade_raise__int", facade, 2)
    assert (
        integer("facade_level__void", facade) == 3
        and integer("facade_limit__void") == 10
    )
    assert integer("uses__void") == 1 and integer("uses__void") == 1
    odd = obj("odd_fields_new__int", 3)
    call("odd_fields_set_low_bits", odd, 5)
    call("odd_fields_set_shared", odd, 11)
    assert integer("odd_fields_get_low_bits", odd) == 5
    assert integer("odd_fields_get_shared", odd) == 11
    leaf = obj("leaf_new__void")
    assert (
        integer("leaf_deep__int", leaf, 2) == 14
        and integer("leaf_deep__void", leaf) == 7
    )
    motor = obj("car_get_motor", obj("car_new__void"))
    call("engine_set_power", motor, 7)
    assert integer("engine_get_power", motor) == 7


def check_results() -> None:  # S1, S4
    for kind, status in (
        (b"argument", INVALID),
        (b"range", INVALID),
        (b"index", OUT_OF_RANGE),
        (b"overflow", OVERFLOW),
        (b"logic", ERROR),
        (b"library", ERROR),
    ):
        fails(status, kind.decode(), "fail__string", kind)
    assert lib.cases_last_error_type() == b"cases::library_error"
    fails(ERROR, "quote", "fail__string", b"quote")
    assert lib.cases_last_error_type() == b"cases::bad_quote_error"
    fails(INVALID, "argument", "fail__string", b"argument")
    assert lib.cases_last_error_type() is None
    assert integer("curve_hash__void", obj("curve_new__void")) == -256


def check_build_id() -> None:  # D2
    digest, _, rest = lib.cases_build_id(b"Cases").decode().partition(":")
    assert len(digest) == 64 and rest.count(":") == 1
    assert lib.cases_build_id(b"Other") is None


if __name__ == "__main__":
    for name, check in list(globals().items()):
        if name.startswith("check_"):
            check()
    print("ok")
