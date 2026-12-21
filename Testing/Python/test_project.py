# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""``xbind init``: inference, regeneration, and a package built from the result."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

import pytest
from conftest import FIXTURES, needs_libclang
from test_e2e import run_cmake

from xbind import project
from xbind.cli import main
from xbind.diagnostics import BindError
from xbind.frontend.headers import digest

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

LIBRARY = """cmake_minimum_required(VERSION 3.20)
# project(Wrong VERSION 9.9.9)
set(DEMO_VERSION 1.2.3)
if(CMAKE_SOURCE_DIR STREQUAL CMAKE_CURRENT_SOURCE_DIR)
  project(
    Demo
    VERSION ${DEMO_VERSION}
    LANGUAGES CXX)
endif()
add_library(Demo src/demo.cpp)
target_include_directories(Demo PUBLIC include)
target_compile_features(Demo PUBLIC cxx_std_20)
"""


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "Demo"
    shutil.copytree(FIXTURES / "demo" / "include", root / "include")
    shutil.copytree(FIXTURES / "demo" / "src", root / "src")
    (root / "CMakeLists.txt").write_text(LIBRARY, encoding="utf-8")
    (root / "include" / "demo" / "api.h").write_text(
        "#pragma once\n#define DEMO_API\nnamespace demo {}\nnamespace detail {}\n",
        encoding="utf-8",
    )
    return root


def test_infers_the_library(repo: Path) -> None:
    config = project.infer(repo, {})
    assert (
        config.target,
        config.prefix,
        config.namespace,
        config.version,
        config.package,
    ) == ("Demo", "DEMO", "demo", "1.2.3", "demo")


def test_unannotated_library_needs_no_export_macro(repo: Path) -> None:
    (repo / "include" / "demo" / "api.h").unlink()
    assert project.infer(repo, {}).prefix == "DEMO"
    assert project.infer(repo, {"prefix": "CUSTOM"}).prefix == "CUSTOM"


def test_config_is_kept_and_files_follow_it(repo: Path) -> None:
    assert len(project.init(repo, {})) == 3
    assert project.init(repo, {}) == []
    config = repo / "bindings" / project.CONFIG
    text = config.read_text(encoding="utf-8")
    config.write_text(
        text.replace("[cmake]", "[cmake]\nDEMO_XML = false").replace(
            "[dependencies]", '[dependencies]\n"khwarizmi.base" = "2.0"'
        ),
        encoding="utf-8",
    )
    assert {p.name for p in project.init(repo, {})} == {
        "CMakeLists.txt",
        "pyproject.toml",
    }
    cmake = (repo / "bindings" / "CMakeLists.txt").read_text(encoding="utf-8")
    assert (
        'set(DEMO_XML OFF CACHE BOOL "")' in cmake
        and 'set(BINDINGS_IMPORTS "khwarizmi.base" CACHE' in cmake
    )
    pyproject = (repo / "bindings" / "pyproject.toml").read_text(encoding="utf-8")
    assert 'dependencies = ["khwarizmi-base==2.0"]' in pyproject
    assert 'BINDINGS_LANGUAGES = "python"' in pyproject  # a wheel needs no JDK
    wheel = tomllib.loads(pyproject)["tool"]["cibuildwheel"]
    assert wheel["test-command"] == 'python -c "import demo"'
    assert not (config.parent / "pom.xml").exists()


def test_maven_coordinates_and_dependencies(repo: Path) -> None:
    config = project.infer(repo, {})
    config.languages = ["java"]
    config.dependencies = {"other.org.base_lib": "2.4.1"}
    files = project.render(config)
    assert "pyproject.toml" not in files
    pom = ET.fromstring(files["pom.xml"])
    assert pom.findtext("{*}groupId") == "demo"
    assert pom.findtext("{*}artifactId") == "demo"
    assert pom.findtext("{*}version") == "1.2.3"
    dependency = pom.find("{*}dependencies/{*}dependency")
    assert dependency is not None
    assert [e.text for e in dependency] == ["other.org", "other-org-base-lib", "2.4.1"]


def test_other_languages(repo: Path) -> None:
    project.init(repo, {})
    config = repo / "bindings" / project.CONFIG
    text = config.read_text(encoding="utf-8")
    config.write_text(
        text.replace('["python"]', '["python", "java", "excel"]').replace(
            '[excel]\nprefix = ""', '[excel]\nprefix = "DM"'
        ),
        encoding="utf-8",
    )
    project.init(repo, {})
    cmake = (repo / "bindings" / "CMakeLists.txt").read_text(encoding="utf-8")
    assert 'set(BINDINGS_LANGUAGES "python;java;excel" CACHE' in cmake
    assert "EXCEL_PREFIX DM" in cmake and "component java" in cmake
    assert "xbind_add_python_interpreter(demopython Demo)" in cmake
    config.write_text(
        text.replace('["python"]', '["python", "csharp"]'), encoding="utf-8"
    )
    project.init(repo, {})
    cmake = (repo / "bindings" / "CMakeLists.txt").read_text(encoding="utf-8")
    assert 'set(BINDINGS_LANGUAGES "python;csharp" CACHE' in cmake
    assert "component csharp" in cmake and "Demo_csharp" in cmake
    config.write_text(text.replace('["python"]', '["cobol"]'), encoding="utf-8")
    with pytest.raises(BindError, match="cobol"):
        project.load(config)


def test_shared_library(repo: Path) -> None:
    project.init(repo, {})
    config = repo / "bindings" / project.CONFIG
    text = config.read_text(encoding="utf-8")
    assert "shared = false" in text
    assert "set(BUILD_SHARED_LIBS OFF)" in (
        repo / "bindings" / "CMakeLists.txt"
    ).read_text("utf-8")
    shared = text.replace("shared = false", "shared = true")
    config.write_text(shared, encoding="utf-8")
    project.init(repo, {})
    assert "set(BUILD_SHARED_LIBS ON)" in (
        repo / "bindings" / "CMakeLists.txt"
    ).read_text("utf-8")
    config.write_text(
        shared.replace('["python"]', '["python", "excel"]'), encoding="utf-8"
    )
    with pytest.raises(BindError, match="an Excel add-in is a single file"):
        project.load(config)


def test_never_overwrites_hand_written_files(repo: Path) -> None:
    (repo / "bindings").mkdir()
    mine = repo / "bindings" / "CMakeLists.txt"
    mine.write_text("# mine\n", encoding="utf-8")
    with pytest.raises(BindError, match="was not written by xbind"):
        project.init(repo, {})
    assert mine.read_text(encoding="utf-8") == "# mine\n"


def test_config_mistakes_are_reported(repo: Path) -> None:
    project.init(repo, {})
    config = repo / "bindings" / project.CONFIG
    text = config.read_text(encoding="utf-8")
    config.write_text(text.replace("namespace =", "namespce ="), encoding="utf-8")
    with pytest.raises(BindError, match="unknown key 'library.namespce'"):
        project.load(config)
    with pytest.raises(BindError, match="--prefix would be ignored"):
        project.init(repo, {"prefix": "X"})


def test_macro_block_matches_the_reference() -> None:
    reference = (FIXTURES.parents[2] / "docs" / "annotations.md").read_text(
        encoding="utf-8"
    )
    words = [" ".join(line.split()) for line in reference.splitlines()]
    # The reference shows the macros of an example library; use its prefix.
    found = re.search(r"^#define (\w+)_EXPOSE\b", reference, re.MULTILINE)
    assert found, "docs/annotations.md shows no <PREFIX>_EXPOSE macro"
    defines = [
        line
        for line in project.macro_block(found.group(1)).splitlines()
        if line.startswith("#define")
    ]
    assert defines
    for line in defines:
        assert any(w.startswith(line) for w in words), line


@needs_libclang
def test_import_from_other_headers_is_refused(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    user = tmp_path / "user"
    user.mkdir()
    (user / "user.h").write_text(
        '#pragma once\n#include "demo/shape.h"\n'
        "namespace user { class DEMO_EXPOSE job { public: double run(const demo::shape& s); }; }\n",
        encoding="utf-8",
    )
    demo_json, user_json = tmp_path / "demo.json", tmp_path / "user.json"
    assert (
        main(
            [
                "parse",
                "--module",
                "Demo",
                "--prefix",
                "DEMO",
                "--include-dir",
                str(repo / "include"),
                "--out",
                str(demo_json),
            ]
        )
        == 0
    )
    args = [
        "parse",
        "--module",
        "User",
        "--prefix",
        "DEMO",
        "--include-dir",
        str(user),
        "-I",
        str(repo / "include"),
        "--import",
        str(demo_json),
        "--out",
        str(user_json),
    ]
    assert main(args) == 0
    with (repo / "include" / "demo" / "date.h").open("a", encoding="utf-8") as f:
        f.write("// another commit\n")
    assert main(args) == 1
    assert "differ from the ones Demo was built from" in capsys.readouterr().err


def test_digest_ignores_line_endings(tmp_path: Path) -> None:
    for name, newline in (("a", b"\n"), ("b", b"\r\n")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "x.h").write_bytes(b"one" + newline + b"two" + newline)
    assert digest([tmp_path / "a"], ["x.h"]) == digest([tmp_path / "b"], ["x.h"]) != ""
    assert digest([tmp_path / "a"], ["missing.h"]) == ""
    assert digest([tmp_path / "missing", tmp_path / "a"], ["x.h"]) == digest(
        [tmp_path / "a"], ["x.h"]
    )


@pytest.mark.e2e
def test_generated_wheel_imports(repo: Path, tmp_path: Path) -> None:
    project.init(repo, {})
    (repo / "bindings" / "license-header.txt").write_text(
        "Example notice", encoding="utf-8"
    )
    wheel_dir = tmp_path / "wheelhouse"
    wheel_dir.mkdir()
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from scikit_build_core.build import build_wheel; build_wheel(sys.argv[1])",
            str(wheel_dir),
        ],
        cwd=repo / "bindings",
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    (wheel,) = wheel_dir.glob("*.whl")
    site = tmp_path / "unpacked"
    with ZipFile(wheel) as package:
        package.extractall(site)
    assert (site / "demo" / "api.json").is_file()
    assert (
        (site / "demo" / "__init__.py")
        .read_text("utf-8")
        .startswith("# Example notice\n")
    )
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import demo as d; assert d.Circle(2).radius() == 2",
        ],
        cwd=site,
        check=True,
    )


@pytest.mark.e2e
def test_generated_project_builds_and_installs(repo: Path, tmp_path: Path) -> None:
    project.init(repo, {})
    build, prefix = tmp_path / "build", tmp_path / "site"
    run_cmake(repo / "bindings", build, "Ninja")
    cmake = shutil.which("cmake") or "cmake"
    subprocess.run(
        [
            cmake,
            "--install",
            str(build),
            "--prefix",
            str(prefix),
            "--component",
            "python",
        ],
        check=True,
        capture_output=True,
    )
    shutil.rmtree(build)  # the package must not depend on the build tree
    package = prefix / "demo"
    assert (package / "api.json").is_file()
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import demo as d; print(d.Circle(2.0).radius())",
        ],
        env={**os.environ, "PYTHONPATH": str(prefix)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.stdout.strip() == "2.0", proc.stdout + proc.stderr


def test_config_keeps_explicit_package_when_regenerating(repo: Path) -> None:
    folder = repo / "bindings"
    folder.mkdir()
    config = project.infer(repo, {"package": "khwarizmi.demo"})
    old = folder / "xbind.toml"
    old.write_text(project.dumps(config), "utf-8")
    cmake = folder / "CMakeLists.txt"
    cmake.write_text("# Generated by `xbind init`\n", "utf-8")
    project.init(repo, {})
    text = cmake.read_text("utf-8")
    assert "khwarizmi.demo" in text and "xbind.toml" in text
    assert old.read_text("utf-8") == project.dumps(config)
    assert not project.init(repo, {})
