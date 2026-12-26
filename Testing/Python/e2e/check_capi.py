# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Calls the built demo C ABI library through ctypes, as a foreign runtime would.

    python check_capi.py <demo_capi library> <second_capi library>

Covers strings, dates, packed buffers, errors in both directions, object lifetime, and
callbacks that C++ keeps and calls from its own threads.
"""

from __future__ import annotations

import ctypes as ct
import struct
import sys
from typing import Any

Invoke = ct.CFUNCTYPE(
    ct.c_int32,
    ct.c_void_p,
    ct.c_int32,
    ct.POINTER(ct.c_uint8),
    ct.c_int64,
    ct.POINTER(ct.c_void_p),
    ct.POINTER(ct.c_int64),
)
Count = ct.CFUNCTYPE(None, ct.c_void_p)
OK, INVALID, OUT_OF_RANGE, ERROR, CALLBACK = range(5)


class Callback(ct.Structure):
    _fields_ = [
        ("user", ct.c_void_p),
        ("invoke", Invoke),
        ("retain", Count),
        ("release", Count),
    ]


lib = ct.CDLL(sys.argv[1])
second = ct.CDLL(sys.argv[2])
for library, prefix in ((lib, "demo"), (second, "second")):
    for name, restype, argtypes in (
        ("last_error", ct.c_char_p, []),
        ("build_id", ct.c_char_p, [ct.c_char_p]),
        ("type_name", ct.c_char_p, [ct.c_void_p]),
        ("script_user", ct.c_void_p, [ct.c_void_p]),
        ("alloc", ct.c_void_p, [ct.c_int64]),
        ("free", None, [ct.c_void_p]),
        ("release", None, [ct.c_void_p]),
    ):
        function = getattr(library, f"{prefix}_{name}")
        function.restype, function.argtypes = restype, argtypes


class Failed(Exception):
    def __init__(self, status: int, module: str) -> None:
        super().__init__(find(module, "last_error")().decode())
        self.status = status


def find(module: str, name: str) -> Any:
    return getattr(lib if module == "demo" else second, f"{module}_{name}")


def call(name: str, *args: Any, out: Any = None, module: str = "demo") -> Any:
    """Integers are passed as int64, so int32 and int64 parameters both work."""
    raw = [
        ct.c_double(a)
        if isinstance(a, float)
        else ct.c_int64(a)
        if isinstance(a, int)
        else a
        for a in args
    ]
    result = out() if out else None
    status = find(module, name)(*raw, *([ct.byref(result)] if out else []))
    if status:
        raise Failed(status, module)
    return result.value if out else None


def obj(name: str, *args: Any, module: str = "demo") -> ct.c_void_p:
    return ct.c_void_p(call(name, *args, out=ct.c_void_p, module=module))


def text(name: str, *args: Any, module: str = "demo") -> str | None:
    p = call(name, *args, out=ct.c_void_p, module=module)
    if p is None:
        return None
    value = ct.string_at(p).decode()
    lib.demo_free(p)
    return value


def packed(name: str, *args: Any) -> bytes:
    data, size = ct.c_void_p(), ct.c_int64()
    status = find("demo", name)(*args, ct.byref(data), ct.byref(size))
    if status:
        raise Failed(status, "demo")
    value = ct.string_at(data, size.value)
    lib.demo_free(data)
    return value


def fails(status: int, message: str, f: Any, *args: Any) -> None:
    try:
        f(*args)
    except Failed as exc:
        assert (exc.status, message in str(exc)) == (status, True), (
            exc.status,
            str(exc),
        )
    else:
        raise AssertionError(f"expected status {status}")


class Script:
    """A callback whose methods are Python functions from packed to packed bytes."""

    def __init__(self, *methods: Any) -> None:
        self.methods = methods
        self.kept = 0
        self.c = Callback(
            id(self), Invoke(self.invoke), Count(self.retain), Count(self.release)
        )

    def retain(self, _: int) -> None:
        self.kept += 1

    def release(self, _: int) -> None:
        self.kept -= 1

    def invoke(
        self, _: int, method: int, args: Any, size: int, result: Any, result_size: Any
    ) -> int:
        try:
            status, data = (
                OK,
                self.methods[method](ct.string_at(args, size) if size else b""),
            )
        except Exception as exc:  # noqa: BLE001 - every error must reach C++
            status, data = ERROR, str(exc).encode()
        p = lib.demo_alloc(len(data))
        ct.memmove(p, data, len(data))
        result[0], result_size[0] = p, len(data)
        return status


def square(side: float) -> Script:
    name = b"square"
    return Script(
        lambda _: struct.pack("d", side * side),
        lambda _: struct.pack("q", len(name)) + name,
    )


def check_values() -> None:
    assert lib.demo_capi_version() == 4
    assert len(lib.demo_build_id(b"Demo").split(b":")[0]) == 64
    assert lib.demo_build_id(b"Other") is None
    assert packed("next_weekday__date", 20261127) == struct.pack("=bbq", 1, 1, 20261130)
    lag = struct.pack("=bq", 1, 2)
    assert packed(
        "next_weekday__date_optional_int", 20261127, lag, ct.c_int64(len(lag))
    ) == struct.pack("=bbq", 1, 1, 20261202)
    assert packed("next_weekday__date", 0)[0] == 0
    assert text("double_tenor__tenor", b"3M") == "6M"
    fails(INVALID, "bad tenor unit", text, "double_tenor__tenor", b"3Q")
    fails(INVALID, "string argument is NULL", text, "double_tenor__tenor", None)
    short = lag[:4]
    fails(
        INVALID,
        "truncated",
        packed,
        "next_weekday__date_optional_int",
        20261127,
        short,
        ct.c_int64(len(short)),
    )


def check_objects() -> None:
    c = obj("circle_new__double", 2.0)
    assert lib.demo_type_name(c) == b"demo::circle"
    assert call("circle_radius__void", c, out=ct.c_double) == 2.0
    area = call("shape_area__void", c, out=ct.c_double)  # as its base class
    assert call("shape_scaled_area__double", c, 2.0, out=ct.c_double) == 2 * area
    assert call("shape_color__void", c, out=ct.c_int32) == 2
    fails(
        INVALID, "expected demo::point, got demo::circle", call, "point_norm__void", c
    )
    fails(INVALID, "object argument is NULL", call, "circle_radius__void", None)
    call("shape_set_color__color_enum", c, 0)
    lib.demo_release(c)
    for symbol in ("circle_new__string", "circle_from_string__string"):
        frozen = obj(symbol, b"2.5")
        assert call("circle_radius__void", frozen, out=ct.c_double) == 2.5
        fails(INVALID, "read-only", call, "shape_set_color__color_enum", frozen, 0)
        lib.demo_release(frozen)
    p, q = (
        obj("point_new__double_double", 3.0, 4.0),
        obj("point_new__double_double", 1.0, 1.0),
    )
    total = obj("point_op_add__point", p, q)
    assert call("point_get_x", total, out=ct.c_double) == 4.0
    call("point_set_x", p, 10.0)
    assert call("point_get_x", p, out=ct.c_double) == 10.0
    for x in (p, q, total):
        lib.demo_release(x)
    fails(
        OUT_OF_RANGE, "missing", obj, "shape_registry_from_string__string", b"missing"
    )
    fails(INVALID, "out of range", obj, "vector_d_new__size_t", -1)
    cal = obj("exchange_calendar_new__void")  # two exposed bases at different addresses
    assert call("holiday_source_is_holiday__date", cal, 20261225, out=ct.c_int32) == 1
    assert call("weekend_rule_is_weekend__date", cal, 20261212, out=ct.c_int32) == 1
    assert text("exchange_calendar_label__void", cal) == "exchange"
    lib.demo_release(cal)


def check_callbacks() -> None:
    triple = Script(lambda a: struct.pack("d", 3 * struct.unpack("d", a)[0]))
    assert (
        call(
            "apply_twice__function_double_double_double",
            ct.byref(triple.c),
            1.0,
            out=ct.c_double,
        )
        == 9.0
    )
    assert triple.kept == 0
    first = Script(lambda a: bytes([struct.unpack("=bq", a)[1] % 100 == 1]))
    source = obj("holiday_source_script__void", ct.byref(first.c), 1)
    assert (
        call("check_holiday__holiday_source_date", source, 20260101, out=ct.c_int32)
        == 1
    )
    assert (
        call("check_holiday__holiday_source_date", source, 20260102, out=ct.c_int32)
        == 0
    )
    lib.demo_release(source)

    s = square(2.0)
    shape = obj("shape_script__color_enum", ct.byref(s.c), 0b011, 1)
    assert lib.demo_script_user(shape) == id(s)
    assert text("shape_name__void", shape) == "square"
    assert text("shape_name_base__void", shape) == "shape"
    assert call("shape_sides__void", shape, out=ct.c_int64) == 0  # not overridden
    assert s.kept == 0  # the caller owns it, C++ does not
    call("shape_registry_register_shape__string_shared_ptr_shape", b"SQ", shape)
    lib.demo_release(shape)
    assert s.kept == 1  # only C++ has it now
    back = obj("shape_registry_from_string__string", b"SQ")
    assert lib.demo_script_user(back) == id(s)
    shapes = struct.pack("=qQQ", 2, back.value, back.value)
    assert (
        call(
            "total_area__vector_shared_ptr_shape", shapes, len(shapes), out=ct.c_double
        )
        == 8.0
    )
    lib.demo_release(back)
    assert packed("shape_registry_names__void") == struct.pack("=qq2s", 1, 2, b"SQ")
    assert call("shape_registry_total_area_parallel__int", 4, out=ct.c_double) == 4.0
    call("shape_registry_unregister_shape__string", b"SQ")
    assert s.kept == 0

    def broken(_: bytes) -> bytes:
        raise KeyError("from the script")

    for script, mask, message in (
        (Script(broken), 1, "from the script"),
        (Script(lambda _: b"123"), 1, "truncated"),
        (square(1.0), 0, "demo::shape::area is not implemented"),
    ):
        shape = obj("shape_script__void", ct.byref(script.c), mask)
        fails(CALLBACK, message, call, "shape_scaled_area__void", shape)
        lib.demo_release(shape)


def check_two_libraries() -> None:
    """Objects of one library used, kept and returned by another."""
    assert second.second_build_id(b"Demo") == lib.demo_build_id(b"Demo")
    h = obj("holder_new__void", module="second")
    circle = obj("circle_new__double", 2.0)
    call("holder_keep__shared_ptr_shape", h, circle, module="second")
    area = call("shape_area__void", circle, out=ct.c_double)
    lib.demo_release(circle)
    assert call("holder_area__void", h, out=ct.c_double, module="second") == area
    back = obj("holder_kept__void", h, module="second")
    assert second.second_type_name(back) == b"demo::circle"
    assert call("circle_radius__void", back, out=ct.c_double) == 2.0
    second.second_release(back)

    s = square(3.0)  # the script class was made by the demo's library
    shape = obj("shape_script__void", ct.byref(s.c), 0b011)
    call("holder_keep__shared_ptr_shape", h, shape, module="second")
    lib.demo_release(shape)
    assert s.kept == 1
    assert call("holder_area__void", h, out=ct.c_double, module="second") == 9.0
    back = obj("holder_kept__void", h, module="second")
    assert second.second_script_user(back) == id(s)
    lib.demo_release(back)
    second.second_release(h)
    assert s.kept == 0

    copy = ct.c_void_p()
    unit = obj("unit_square_new__void", module="second")
    assert lib.demo_clone(unit, ct.byref(copy)) == OK
    second.second_release(unit)
    unit = copy

    def make(_: bytes) -> bytes:  # a new handle: C++ releases the one it is given
        made = ct.c_void_p()
        assert lib.demo_clone(unit, ct.byref(made)) == OK
        return struct.pack("=bQ", 1, made.value or 0)

    def describe(args: bytes) -> bytes:  # owns the handle in args
        lent = ct.c_void_p(struct.unpack("=Q", args)[0])
        name = (text("shape_name__void", lent) or "").encode() + b"!"
        lib.demo_release(lent)
        return struct.pack("=q", len(name)) + name

    f = Script(make, describe)
    factory = obj("factory_script__void", ct.byref(f.c), 0b11, module="second")
    sizes = struct.pack("=qd", 1, 2.0)
    assert (
        text("factory_run__vector_double", factory, sizes, len(sizes), module="second")
        == "unit square!"
    )
    second.second_release(factory)
    assert call("shape_scaled_area__double", unit, 5.0, out=ct.c_double) == 5.0
    assert text("shape_name__void", unit) == "unit square"
    second.second_release(unit)


def check_shutdown() -> None:
    s = square(2.0)
    shape = obj("shape_script__void", ct.byref(s.c), 1)
    call("shape_registry_register_shape__string_shared_ptr_shape", b"LEFT", shape)
    lib.demo_release(shape)
    lib.demo_shutdown()
    fails(CALLBACK, "shut down", call, "shape_registry_total_area__void")


if __name__ == "__main__":
    for check in (
        check_values,
        check_objects,
        check_callbacks,
        check_two_libraries,
        check_shutdown,
    ):
        check()
        print(f"ok {check.__name__}")
