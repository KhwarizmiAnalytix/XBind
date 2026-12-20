# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import needs_libclang

from xbind import project
from xbind.cli import main

CONFIG = """[library]
target = "Example"
namespace = "demo"
headers = ["public/api.hpp"]
[bindings]
languages = ["python", "java", "csharp", "capi", "excel"]
"""
HEADER = """
#ifdef __XSIGMA_WRAP__
#define EXAMPLE_EXPOSE __attribute__((annotate("xsigma:expose")))
#define EXAMPLE_HIDE __attribute__((annotate("xsigma:hide")))
#else
#define EXAMPLE_EXPOSE
#define EXAMPLE_HIDE
#endif
namespace demo {
class MARK curve { public: double evaluate(double x) const; };
enum class MARK mode : int { SMALL, BIG };
MARK double scale(double x);
int scale(int x);
}
"""
EXPOSE = """[expose]
classes = ["curve"]
enums = ["demo::mode"]
functions = ["demo::scale(double)"]
"""


def setup_project(root: Path) -> tuple[Path, Path]:
    header = root / "public/api.hpp"
    header.parent.mkdir()
    cfg = root / "xbind.toml"
    cfg.write_text(CONFIG + EXPOSE, "utf-8")
    header.write_text(HEADER.replace("MARK", ""), "utf-8")
    return header, cfg


@needs_libclang
def test_toml_macro_and_mixed_parity(tmp_path: Path) -> None:
    h, cfg = setup_project(tmp_path)
    dest = tmp_path / "api.json"
    args = ["parse", "--config", str(cfg), "--out", str(dest)]
    assert main(args) == 0
    data = json.loads(dest.read_text("utf-8"))
    assert [f["qualname"] for f in data["functions"]] == ["demo::scale"]
    assert data["classes"][0]["qualname"] == "demo::curve"
    assert data["enums"][0]["qualname"] == "demo::mode"
    h.write_text(HEADER.replace("MARK", "EXAMPLE_EXPOSE"), "utf-8")
    for selection in (CONFIG + EXPOSE, CONFIG):
        cfg.write_text(selection, "utf-8")
        assert main(args) == 0
        other = json.loads(dest.read_text("utf-8"))
        for key in ("classes", "functions", "enums"):
            assert other[key] == data[key]


@needs_libclang
def test_bad_selection(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cfg = Path(__file__).parent / "fixtures/invalid/toml_selection/xbind.toml"
    dest = tmp_path / "api.json"
    assert main(["parse", "--config", str(cfg), "--out", str(dest)]) == 1
    error = capsys.readouterr().err
    assert (
        "xbind.toml:7: error: ambiguous overload" in error
        and "fix: specify a signature" in error
    )
    assert (
        "xbind.toml:7: error: no matching declaration" in error
        and "fix: check the namespace" in error
    )
    assert (
        "api.hpp:7:" in error
        and "hidden in C++" in error
        and "remove the HIDE" in error
    )
    assert not dest.exists()


def test_init_with_explicit_headers_and_no_export_macro(tmp_path: Path) -> None:
    h, cfg = setup_project(tmp_path)
    before = h.read_bytes()
    assert main(["init", str(tmp_path)]) == 0
    generated = (tmp_path / "bindings" / "CMakeLists.txt").read_text("utf-8")
    assert "find_package(XBind" in generated and "../xbind.toml" in generated
    assert "khwarizmi" not in generated and h.read_bytes() == before
    config = project.load(cfg)
    assert config.package == "example" and config.prefix == "EXAMPLE"
    assert not project.init(tmp_path, {})


@needs_libclang
def test_excel_handle_from_toml(tmp_path: Path) -> None:
    header, cfg = setup_project(tmp_path)
    header.write_text(
        '#include <string>\nnamespace demo { class calendar { public: '
        'std::string to_string() const { return "LDN"; } }; }',
        "utf-8",
    )
    template = "Calendar-{to_string}-{time}"
    cfg.write_text(
        CONFIG + '[expose]\nclasses = ["calendar"]\n[annotations]\n'
        f'calendar = ["excel_handle={template}"]\n',
        "utf-8",
    )
    dest = tmp_path / "api.json"
    assert main(["parse", "--config", str(cfg), "--out", str(dest)]) == 0
    assert json.loads(dest.read_text("utf-8"))["classes"][0]["excel_handle"] == template
