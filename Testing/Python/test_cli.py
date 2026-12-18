# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import DEMO_INCLUDE, needs_libclang

from xsigma_bind.cli import main


def test_info_runs(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["info"]) == 0
    out = capsys.readouterr().out
    assert (
        "backends" in out
        and "python" in out
        and "capi" in out
        and "csharp" in out
        and "(planned)" not in out
    )


def test_outputs_lists_one_source_per_header(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        main(
            [
                "outputs",
                "--lang",
                "python",
                "--module",
                "Demo",
                "--package",
                "xsb_demo",
                "--include-dir",
                str(DEMO_INCLUDE),
            ]
        )
        == 0
    )
    lines = capsys.readouterr().out.split()
    assert "cpp/demo__shape_h.cpp" in lines and "python/xsb_demo/__init__.py" in lines


@needs_libclang
def test_parse_check_generate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    api = tmp_path / "api.json"
    args = [
        "parse",
        "--module",
        "Demo",
        "--prefix",
        "DEMO",
        "--package",
        "xsb_demo",
        "--include-dir",
        str(DEMO_INCLUDE),
        "--out",
        str(api),
    ]
    assert main(args) == 0
    assert main([*args, "--check"]) == 0
    api.write_text(
        api.read_text(encoding="utf-8").replace('"Demo"', '"Other"', 1),
        encoding="utf-8",
    )
    assert main([*args, "--check"]) == 1
    assert main(args) == 0
    assert main(["check", "--model", str(api)]) == 0
    assert (
        main(
            [
                "generate",
                "--model",
                str(api),
                "--lang",
                "python",
                "--out",
                str(tmp_path / "out"),
            ]
        )
        == 0
    )
    assert (tmp_path / "out" / "cpp" / "module.cpp").is_file()
    assert (
        main(
            [
                "generate",
                "--model",
                str(api),
                "--lang",
                "csharp",
                "--out",
                str(tmp_path / "cs"),
            ]
        )
        == 0
    )
    assert (tmp_path / "cs" / "sources.txt").is_file()
    assert (tmp_path / "cs" / "src" / "Xsigma.Bind" / "Library.cs").is_file()
