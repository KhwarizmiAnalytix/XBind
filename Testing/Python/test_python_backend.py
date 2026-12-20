# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Golden-file tests for the pybind11 backend (plan section 8 item 1)."""

from __future__ import annotations

import os

from conftest import DEMO_EXTENSIONS, GOLDEN, needs_libclang

from xbind.backends import GenerateOptions, OutputSpec
from xbind.backends.python import PythonBackend

pytestmark = needs_libclang


def test_generated_files_match_golden(demo) -> None:  # type: ignore[no-untyped-def]
    module, index, _ = demo
    files = PythonBackend().generate(
        module, index, GenerateOptions(extensions_dir=DEMO_EXTENSIONS)
    )
    golden = GOLDEN / "python"
    update = bool(os.environ.get("XBIND_UPDATE_GOLDEN")) or not golden.exists()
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
    assert (
        '_track(ShapeRegistry, "register_shape", "unregister_shape", "key", "key")'
        in init
    )


def test_package_behaviour_helpers(demo) -> None:  # type: ignore[no-untyped-def]
    module, index, _ = demo
    files = {
        f.path: f.content
        for f in PythonBackend().generate(module, index, GenerateOptions())
    }
    init = files["python/xsb_demo/__init__.py"]
    # A registration is forgotten when it is unregistered, not kept for ever.
    assert "_REGISTERED: dict[tuple[_Any, _Any], str] = {}" in init
    assert (
        "_REGISTERED.pop((cls, args[0] if args else kwargs[forget_key]), None)" in init
    )
    # Abstract classes refuse to be instantiated; the generated C++ lets the package ask.
    assert "_refuse_instances(Shape)" in init
    assert '"_xsb_is_trampoline"' in files["cpp/demo__shape_h.cpp"]
    # Shape(key) returns Shape.from_string(key); the other abstract classes have no text.
    assert '_made_from_text(Shape, ["key"])' in init
    assert "_made_from_text(WeekendRule" not in init
    # Only the pickle helpers that a class uses are written.
    assert '_picklable_by_args(Point, ["x", "y"])' in init
    assert "_picklable_by_text" not in init and "_picklable_by_fields" not in init
    # Point's own constructor already names x and y, so it gets no keyword helper.
    assert "_keyword_init" not in init
    # No writable list property here, so no write-through list.
    assert "_LiveList" not in init
    # A date after 9999 is an OverflowError rather than a TypeError about the return type.
    assert "PyExc_OverflowError" in files["cpp/xbind_casters.h"]
