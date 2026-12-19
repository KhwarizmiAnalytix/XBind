# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Plays the part of Excel for a generated add-in, so it can be tested without Excel.

It answers the add-in's calls (add-in name, registration, calling cell, sheet name, free) and
calls the registered functions with real XLOPER12 values.
"""

from __future__ import annotations

import contextlib
import ctypes as ct
import shutil
import tempfile
from collections.abc import Iterator
from typing import Any

NUMBER, TEXT, BOOLEAN, ERROR, ARRAY = 0x1, 0x2, 0x4, 0x10, 0x40
MISSING, EMPTY, HERE, INTEGER = 0x80, 0x100, 0x400, 0x800
FREE_BY_ADDIN = 0x4000
ERRORS = {7: "#DIV/0!", 15: "#VALUE!", 29: "#NAME?", 36: "#NUM!", 42: "#N/A"}


class Missing:
    """An argument left out of the formula."""


class CellError(str):
    """An error value, in or out."""


class XlOper(ct.Structure):
    pass


class _Array(ct.Structure):
    _fields_ = [
        ("cells", ct.POINTER(XlOper)),
        ("rows", ct.c_int32),
        ("columns", ct.c_int32),
    ]


class _Here(ct.Structure):
    _fields_ = [("count", ct.c_uint16), ("area", ct.c_int32 * 4)]


class _Flow(ct.Structure):
    _fields_ = [
        ("a", ct.c_uint64),
        ("b", ct.c_int32),
        ("c", ct.c_int32),
        ("d", ct.c_uint8),
    ]


class _Value(ct.Union):
    _fields_ = [
        ("number", ct.c_double),
        ("text", ct.POINTER(ct.c_uint16)),
        ("boolean", ct.c_int32),
        ("error", ct.c_int32),
        ("integer", ct.c_int32),
        ("array", _Array),
        ("here", _Here),
        ("flow", _Flow),
    ]


XlOper._fields_ = [("value", _Value), ("type", ct.c_uint32)]
assert ct.sizeof(XlOper) == 32
# Excel uses __stdcall, which only 32-bit x86 tells apart from the C convention.
LIBRARY = getattr(ct, "WinDLL", ct.CDLL)
CALLBACK = getattr(ct, "WINFUNCTYPE", ct.CFUNCTYPE)(
    ct.c_int, ct.c_int, ct.c_int, ct.POINTER(ct.POINTER(XlOper)), ct.POINTER(XlOper)
)


@contextlib.contextmanager
def new_session(path: str) -> Iterator[Excel]:
    """The add-in loaded afresh, as when Excel is started again."""
    with tempfile.TemporaryDirectory(
        ignore_cleanup_errors=True
    ) as folder:  # in use on Windows
        yield Excel(shutil.copy(path, folder))


class Excel:
    def __init__(self, path: str) -> None:
        self.lib = LIBRARY(path)
        self.keep: list[Any] = []
        self.functions: dict[str, dict[str, Any]] = {}
        self.cell: tuple[int, int] | None = (0, 0)
        self.sheet = "[Book1]Sheet1"
        self.unfreed = 0
        self.callback = CALLBACK(self._callback)
        self.lib.SetExcel12EntryPt(self.callback)
        self.lib.xlAutoFree12.argtypes = [ct.POINTER(XlOper)]
        assert self.lib.xlAutoOpen() == 1

    # ------------------------------------------------------------- values
    def text(self, s: str) -> Any:
        units = s.encode("utf-16-le")
        buffer = (ct.c_uint16 * (len(units) // 2 + 1))(
            len(units) // 2,
            *(
                int.from_bytes(units[i : i + 2], "little")
                for i in range(0, len(units), 2)
            ),
        )
        self.keep.append(buffer)
        return ct.cast(buffer, ct.POINTER(ct.c_uint16))

    def to_cell(self, v: Any) -> XlOper:
        c = XlOper()
        if v is Missing:
            c.type = MISSING
        elif v is None:
            c.type = EMPTY
        elif isinstance(v, CellError):
            c.type, c.value.error = ERROR, next(k for k, x in ERRORS.items() if x == v)
        elif isinstance(v, bool):
            c.type, c.value.boolean = BOOLEAN, int(v)
        elif isinstance(v, (int, float)):
            c.type, c.value.number = NUMBER, float(v)
        elif isinstance(v, str):
            c.type, c.value.text = TEXT, self.text(v)
        else:  # a list of rows
            cells = (XlOper * (len(v) * len(v[0])))(
                *(self.to_cell(x) for row in v for x in row)
            )
            self.keep.append(cells)
            c.type = ARRAY
            c.value.array = _Array(cells, len(v), len(v[0]))
        return c

    def from_cell(self, c: XlOper) -> Any:
        kind = c.type & 0xFFF
        if kind == NUMBER:
            return c.value.number
        if kind == TEXT:
            n = c.value.text[0]
            return bytes(
                memoryview((ct.c_uint16 * n)(*c.value.text[1 : n + 1]))
            ).decode("utf-16-le")
        if kind == BOOLEAN:
            return bool(c.value.boolean)
        if kind == ERROR:
            return CellError(ERRORS[c.value.error])
        assert kind == ARRAY, hex(c.type)
        a = c.value.array
        return [
            [self.from_cell(a.cells[r * a.columns + k]) for k in range(a.columns)]
            for r in range(a.rows)
        ]

    # ------------------------------------------------------------- called by the add-in
    def _callback(self, function: int, count: int, args: Any, result: Any) -> int:
        if function == 0x4000:  # xlFree
            self.unfreed -= count
        elif function == 0x4009:  # xlGetName
            result[0] = self.to_cell("demo.xll")
            self.unfreed += 1
        elif function == 89:  # xlfCaller
            if self.cell is None:
                result[0] = self.to_cell(CellError("#VALUE!"))
            else:
                result[0].type = HERE
                result[0].value.here.count = 1
                row, column = self.cell
                result[0].value.here.area[:] = [row, row, column, column]
            self.unfreed += 1
        elif function == 0x4005:  # xlSheetNm
            result[0] = self.to_cell(self.sheet)
            self.unfreed += 1
        elif function == 149:  # xlfRegister
            # add-in, symbol, types, name, argument names, "1" (function), category, shortcut,
            # help topic, help, then the help of each argument
            v = [self.from_cell(args[i][0]) for i in range(count)]
            names = v[4].split(",") if v[4] else []
            assert v[0] == "demo.xll" and v[5] == "1", v
            assert len(v) == 10 + len(names), v
            assert v[2].rstrip("$!") == "Q" * (len(names) + 1), v
            assert all(len(x) <= 255 for x in v), v
            assert v[3] not in self.functions, v[3]
            proc = getattr(self.lib, v[1])
            proc.restype = ct.POINTER(XlOper)
            proc.argtypes = [ct.POINTER(XlOper)] * len(names)
            self.functions[v[3]] = {
                "proc": proc,
                "arguments": names,
                "types": v[2],
                "category": v[6],
                "help": v[9],
                "argument_help": v[10:],
            }
            result[0] = self.to_cell(1.0)
        else:
            return 32  # xlretFailed
        return 0

    # ------------------------------------------------------------- formulas
    def call(self, name: str, *args: Any, cell: tuple[int, int] | None = (0, 0)) -> Any:
        """The value of the formula ``=name(args)`` in ``cell`` (None: called from VBA)."""
        f = self.functions[name]
        self.cell = cell
        assert len(args) <= len(f["arguments"]), f"{name} takes {f['arguments']}"
        full = [*args, *[Missing] * (len(f["arguments"]) - len(args))]
        cells = [self.to_cell(a) for a in full]
        result = f["proc"](*(ct.byref(c) for c in cells))
        value = self.from_cell(result[0])
        assert result[0].type & FREE_BY_ADDIN, "the add-in must ask to free its result"
        self.lib.xlAutoFree12(result)
        assert self.unfreed == 0, "the add-in did not free a value it got from Excel"
        self.keep.clear()
        return value
