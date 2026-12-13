# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Golden-file tests for the pybind11 backend (plan section 8 item 1)."""

from __future__ import annotations

import os

from conftest import DEMO_EXTENSIONS, GOLDEN, needs_libclang

from xsigma_bind.backends import GenerateOptions, OutputSpec
from xsigma_bind.backends.python import PythonBackend

pytestmark = needs_libclang


def test_generated_files_match_golden(demo) -> None:  # type: ignore[no-untyped-def]
    module, index, _ = demo
    files = PythonBackend().generate(
        module, index, GenerateOptions(extensions_dir=DEMO_EXTENSIONS)
    )
    golden = GOLDEN / "python"
    update = bool(os.environ.get("XSIGMA_BIND_UPDATE_GOLDEN")) or not golden.exists()
    for f in files:
        path = golden / f.path
        if update:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f.content, encoding="utf-8")
        assert path.read_text(encoding="utf-8") == f.content, (
            f"{f.path} differs from golden"
        )
    written = {
        p.relative_to(golden).as_posix() for p in golden.rglob("*") if p.is_file()
    }
    assert written == {f.path for f in files}


def test_outputs_are_known_before_parsing(demo) -> None:  # type: ignore[no-untyped-def]
    """CMake needs the file list at configure time; it must match what generate writes."""
    module, index, _ = demo
    ext = sorted(str(p) for p in (DEMO_EXTENSIONS / "python").iterdir())
    spec = OutputSpec(
        module=module.name,
        package=module.package,
        headers=tuple(module.headers),
        extension_files=tuple(ext),
    )
    files = PythonBackend().generate(
        module, index, GenerateOptions(extensions_dir=DEMO_EXTENSIONS)
    )
    assert sorted(PythonBackend().outputs(spec)) == sorted(f.path for f in files)


def test_header_that_exposes_nothing_is_a_stub(demo) -> None:  # type: ignore[no-untyped-def]
    module, index, _ = demo
    files = {
        f.path: f.content
        for f in PythonBackend().generate(module, index, GenerateOptions())
    }
    assert "#include" not in files["cpp/demo__demo_export_h.cpp"]
    assert "demo_export_h" not in files["cpp/module.cpp"]


def test_trampoline_and_registry(demo) -> None:  # type: ignore[no-untyped-def]
    module, index, _ = demo
    files = {
        f.path: f.content
        for f in PythonBackend().generate(module, index, GenerateOptions())
    }
    shape = files["cpp/demo__shape_h.cpp"]
    assert "public py::trampoline_self_life_support" in shape
    assert 'PYBIND11_OVERRIDE_PURE_NAME(xsb_ret_0, xsb_base, "area", area, );' in shape
    assert "py::init_alias<demo::color_enum>()" in shape
    init = files["python/xsb_demo/__init__.py"]
    assert '_track(ShapeRegistry, "register_shape", "unregister_shape", "key")' in init
