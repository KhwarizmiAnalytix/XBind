# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Packages of a shared C++ library use one copy of it, wherever they were built."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import ROOT
from test_e2e import _java, java_home, run_cmake

pytestmark = pytest.mark.e2e

CHECK = """
import xsb_second as s  # first: it has to find the library that xsb.demo ships
import xsb.demo as d
d.ShapeRegistry.register_shape("SHARED", d.Circle(2.0))
assert s.sees_shape("SHARED") and not s.sees_shape("OTHER")
h = s.Holder()
h.keep(d.Circle(2.0))
assert type(h.kept()) is d.Circle
print("ok")
"""


@pytest.fixture(scope="session")
def installed(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Both packages, built one after the other in directories that no longer exist."""
    root = tmp_path_factory.mktemp("shared")
    source, site = ROOT / "Testing" / "Python" / "e2e" / "shared", root / "site"
    languages = "python;capi" + (";java" if java_home() else "")
    for part in ("demo", "second"):
        build = root / part
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("PYTHONPATH", str(site))  # the installed xsb.demo, for IMPORTS
            run_cmake(
                source,
                build,
                "Ninja",
                ("",),
                f"-DPART={part}",
                f"-DLANGUAGES={languages}",
                f"-DDEMO_JAR={(root / 'prefix' / 'java' / 'demo.jar').as_posix()}"
                if java_home()
                else "-DDEMO_JAR=",
            )
        for component, prefix in (
            ("python", site),
            ("capi", root / "prefix"),
            ("java", root / "prefix"),
        ):
            subprocess.run(
                [
                    shutil.which("cmake") or "cmake",
                    "--install",
                    str(build),
                    "--prefix",
                    str(prefix),
                    "--component",
                    component,
                ],
                check=True,
                capture_output=True,
            )
        shutil.rmtree(build)
    return root


def _shared(folder: Path) -> list[str]:
    return sorted(
        {
            p.name.split(".")[0].removeprefix("lib")
            for p in folder.iterdir()
            if p.suffix in (".dylib", ".dll", ".pyd") or ".so" in p.suffixes
        }
    )


def test_only_one_package_ships_the_library(installed: Path) -> None:
    site = installed / "site"
    assert _shared(site / "xsb" / "demo") == ["_demo", "demo", "demobase"]
    assert _shared(site / "xsb_second") == ["_second"]
    model = json.loads((site / "xsb_second" / "api.json").read_text(encoding="utf-8"))
    assert model["libraries"] == {"demo": "xsb.demo", "demobase": "xsb.demo"}


def test_python_packages_share_the_library(installed: Path) -> None:
    env = {**os.environ, "PYTHONPATH": str(installed / "site")}
    proc = subprocess.run(
        [sys.executable, "-c", CHECK],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0 and proc.stdout.strip() == "ok", (
        proc.stdout + proc.stderr
    )


def test_c_libraries_share_the_library(installed: Path) -> None:
    folder = installed / "prefix" / ("bin" if os.name == "nt" else "lib")
    assert _shared(folder) == ["demo", "demo_capi", "demobase", "second_capi"]
    path = next(p for p in folder.iterdir() if "second_capi" in p.name)
    code = f"import ctypes; ctypes.CDLL({str(path)!r}).second_capi_version()"
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_jars_share_the_library(installed: Path, tmp_path: Path) -> None:
    jars = installed / "prefix" / "java"
    _java("CheckShared", [jars / "second.jar", jars / "demo.jar"], tmp_path)
