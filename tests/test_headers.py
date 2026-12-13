# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Which headers are parsed: the annotated ones, and only those."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import needs_libclang

from xsigma_bind.diagnostics import BindError
from xsigma_bind.frontend.headers import annotated_headers, discover_headers


def _select(root: Path, **texts: str) -> list[str]:
    for name, text in texts.items():
        (root / f"{name}.h").write_text(text, encoding="utf-8")
    return [h.stem for h in annotated_headers(discover_headers([root]), "LIB")]


def test_only_headers_that_use_expose(tmp_path: Path) -> None:
    assert _select(
        tmp_path,
        macros='#define LIB_EXPOSE __attribute__((annotate("xsigma:expose")))\n',
        used="class LIB_EXPOSE a {};\n",
        other_library="class OTHERLIB_EXPOSE b {};\n",
        avx="#include <immintrin.h>\n__m256d f();\n",
    ) == ["used"]


def test_expose_wrapped_in_another_macro(tmp_path: Path) -> None:
    assert _select(
        tmp_path,
        macros="#define LIB_CLASS \\\n    LIB_VISIBILITY LIB_EXPOSE\n"
        "#  define LIB_TYPE LIB_CLASS\n",
        used="class LIB_TYPE a {};\n",
        raw='class __attribute__((annotate("xsigma:expose"))) b {};\n',
    ) == ["raw", "used"]


@needs_libclang
def test_nothing_annotated_is_an_error(tmp_path: Path) -> None:
    from xsigma_bind.frontend.parser import parse, ParseOptions

    (tmp_path / "plain.h").write_text("class a {};\n", encoding="utf-8")
    with pytest.raises(BindError, match="uses LIB_EXPOSE"):
        parse(ParseOptions(module="Lib", prefix="LIB", include_dirs=[tmp_path]))
