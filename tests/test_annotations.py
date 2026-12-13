# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

from __future__ import annotations

from xsigma_bind import annotations as annot


def test_flags_and_values() -> None:
    a = annot.parse(
        [
            "xsigma:expose",
            "xsigma:value=ymd",
            "xsigma:excel=DT.X",
            "xsigma:only=python,csharp",
            "other:ignored",
        ]
    )
    assert a.expose and a.value == "ymd" and a.excel == "DT.X"
    assert a.only == ["python", "csharp"]
    assert not a.problems


def test_unknown_tag_is_reported() -> None:
    a = annot.parse(["xsigma:exposee"])
    assert a.problems and "unknown annotation" in a.problems[0]


def test_bad_values_are_reported() -> None:
    assert annot.parse(["xsigma:only=python,cobol"]).problems
    assert annot.parse(["xsigma:name="]).problems
    assert annot.parse(["xsigma:hide=1"]).problems
    assert annot.parse(["xsigma:expose", "xsigma:hide"]).problems
