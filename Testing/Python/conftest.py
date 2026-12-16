# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

from __future__ import annotations

import functools
import os
from collections.abc import Generator
from pathlib import Path

import pytest

from xsigma_bind.diagnostics import Diagnostic
from xsigma_bind.model.api import Module, TypeIndex

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "Testing" / "Python" / "fixtures"
DEMO_INCLUDE = FIXTURES / "demo" / "include"
DEMO_EXTENSIONS = FIXTURES / "demo" / "bindings" / "extensions"
GOLDEN = ROOT / "Testing" / "Python" / "golden"


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport() -> Generator[
    None, pytest.TestReport, pytest.TestReport
]:
    """With XSIGMA_BIND_NO_SKIP=1 (CI) a test that lacks a tool fails instead of skipping, so
    that a broken runner cannot pass. Reasons that start with "not on" are by design."""
    report = yield
    if report.skipped and os.environ.get("XSIGMA_BIND_NO_SKIP") == "1":
        reason = (
            report.longrepr[2]
            if isinstance(report.longrepr, tuple)
            else str(report.longrepr)
        )
        if not reason.removeprefix("Skipped: ").startswith("not on"):
            report.outcome = "failed"
            report.longrepr = (
                f"XSIGMA_BIND_NO_SKIP=1, but this test was skipped: {reason}"
            )
    return report


@functools.cache
def libclang_problem() -> str:
    """Empty when libclang can parse C++20 standard headers on this machine."""
    try:
        from xsigma_bind.frontend.parser import ParseOptions, parse

        parse(
            ParseOptions(
                module="Demo",
                prefix="DEMO",
                include_dirs=[DEMO_INCLUDE],
                headers=[DEMO_INCLUDE / "demo" / "demo_export.h"],
            )
        )
    except Exception as exc:  # noqa: BLE001 - any failure means "skip"
        return str(exc).splitlines()[-1] if str(exc) else type(exc).__name__
    return ""


needs_libclang = pytest.mark.skipif(
    bool(libclang_problem()), reason=f"libclang cannot parse here: {libclang_problem()}"
)


def parse_dir(
    include: Path,
    module: str = "Demo",
    languages: tuple[str, ...] = ("python",),
    extra_includes: tuple[Path, ...] = (),
) -> tuple[Module, TypeIndex, list[Diagnostic]]:
    from xsigma_bind.frontend.parser import ParseOptions, parse
    from xsigma_bind.model.resolve import resolve
    from xsigma_bind.model.validate import validate

    result = parse(
        ParseOptions(
            module=module,
            prefix="DEMO",
            namespace="demo",
            package="xsb_demo",
            include_dirs=[include],
            flags=[f"-I{p}" for p in extra_includes],
        )
    )
    index = resolve(result.module, result.support)
    diags = [*result.diagnostics.items, *validate(result.module, index, languages)]
    return result.module, index, diags


def parse_invalid(
    case: str, languages: tuple[str, ...] = ("python",)
) -> list[Diagnostic]:
    return parse_dir(
        FIXTURES / "invalid" / case, "Invalid", languages, (DEMO_INCLUDE,)
    )[2]


@pytest.fixture(scope="session")
def demo() -> tuple[Module, TypeIndex, list[Diagnostic]]:
    if libclang_problem():
        pytest.skip(libclang_problem())
    return parse_dir(DEMO_INCLUDE)
