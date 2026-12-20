# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

from __future__ import annotations

import json
from pathlib import Path

from xbind.frontend.flags import _filter, from_compile_commands


def test_target_operands_and_layout_flags(tmp_path: Path) -> None:
    flags = [
        "-target",
        "aarch64-linux-gnu",
        "-mabi=lp64",
        "-march=armv8-a",
        "-fpack-struct=1",
        "-fshort-enums",
        "-stdlib=libc++",
    ]
    assert _filter([*flags, "-o", "discard.o", "-Wall", "source.cc"], tmp_path) == flags
    assert _filter(["--target=aarch64-linux-gnu", "--sysroot=SDK"], tmp_path) == [
        "-target",
        "aarch64-linux-gnu",
        "--sysroot",
        str(tmp_path / "SDK"),
    ]


def test_compile_db(tmp_path: Path) -> None:
    db = tmp_path / "compile_commands.json"
    db.write_text(
        json.dumps(
            [
                {
                    "directory": str(tmp_path),
                    "file": "lib.cpp",
                    "arguments": [
                        "cl",
                        "/I",
                        "inc",
                        "/DALT=1",
                        "/UOLD",
                        "/Zp8",
                        "/FIsettings.h",
                        "/std:c++20",
                        "/Fofoo.obj",
                        "lib.cpp",
                    ],
                }
            ]
        ),
        "utf-8",
    )
    assert from_compile_commands(db) == [
        "-I" + str(tmp_path / "inc"),
        "-DALT=1",
        "-UOLD",
        "-fpack-struct=8",
        "-include",
        str(tmp_path / "settings.h"),
        "-std=c++20",
    ]


def test_cmake_shell_and_split_flags(tmp_path: Path) -> None:
    from xbind.frontend.flags import cmake_options

    options = tmp_path / "options.rsp"
    options.write_text(
        "SHELL:-target aarch64-linux-gnu\n-isystem\nSDK Headers\n-DTEST=1\n", "utf-8"
    )
    assert cmake_options(options) == [
        "-target",
        "aarch64-linux-gnu",
        "-isystem",
        str(Path.cwd() / "SDK Headers"),
        "-DTEST=1",
    ]


def test_abi_identity_includes_relevant_settings_and_transitive_models(
    tmp_path: Path,
) -> None:
    from xbind.diagnostics import DiagnosticSink
    from xbind.frontend.abi import record
    from xbind.frontend.parser import ParseOptions, ParseResult
    from xbind.model.api import Module

    (tmp_path / "curve.hpp").write_text(
        "#ifdef ALT_LAYOUT\nstruct curve { double rate_[WIDTH]; };\n#endif\n", "utf-8"
    )
    dependency = Module(name="Base", prefix="BASE", abi_digest="a" * 64)

    def identity(*flags: str, offset: int = 0) -> str:
        module = Module(name="Library", prefix="LIBRARY", headers=["curve.hpp"])
        opts = ParseOptions(module.name, module.prefix, [tmp_path], flags=list(flags))
        result = ParseResult(
            module, {}, DiagnosticSink(), {"curve": [("rate_", "double", offset, -1)]}
        )
        record(result, opts, [dependency])
        assert "ALT_LAYOUT" in module.abi_macros
        return module.abi_digest

    initial = identity("-DWIDTH=2")
    assert identity("-DWIDTH=2", "-DUNUSED=1") == initial
    assert identity("-DWIDTH=3") != initial
    assert identity("-DWIDTH=2", "-target", "aarch64-linux-gnu") != initial
    assert identity("-DWIDTH=2", offset=64) != initial
    dependency.abi_digest = "b" * 64
    assert identity("-DWIDTH=2") != initial


def test_include_guards_are_not_abi_settings(tmp_path: Path) -> None:
    from xbind.diagnostics import DiagnosticSink
    from xbind.frontend.abi import include_guard, record
    from xbind.frontend.parser import ParseOptions, ParseResult
    from xbind.model.api import Module

    # A guard is defined only where its header was included: an importing module that includes
    # more of a library's headers than the library's own module must still match it.
    (tmp_path / "rate.h").write_text(
        "// SPDX\n/* note */\n#ifndef LIB_RATE_H\n#define LIB_RATE_H\n"
        "#ifdef ALT_LAYOUT\nstruct rate { double r_; };\n#endif\n#endif\n",
        "utf-8",
    )
    module = Module(name="Library", prefix="LIBRARY", headers=["rate.h"])
    opts = ParseOptions(module.name, module.prefix, [tmp_path])
    record(ParseResult(module, {}, DiagnosticSink(), {}), opts, [])
    assert "LIB_RATE_H" not in module.abi_macros
    assert "ALT_LAYOUT" in module.abi_macros
    # A default with a value can change a layout, so it stays a setting.
    assert include_guard("#ifndef WIDTH\n#define WIDTH 16\n#endif\n") is None
    assert include_guard("#pragma once\n#ifndef X_H\n#define X_H\n") is None
    assert include_guard("#ifndef X_H // guard\n#define X_H\n#endif\n") == "X_H"
