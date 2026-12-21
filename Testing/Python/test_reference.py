# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""``xbind docs``: the API reference that each backend gives for the people who call it."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from conftest import GOLDEN

from xbind import plugins
from xbind.backends import GenerateOptions
from xbind.backends.python import PythonBackend
from xbind.cli import main
from xbind.model import io
from xbind.model.api import Class, Doc, Function, Module, Param, TypeIndex, TypeRef
from xbind.reference import Entry, Member, Reference, RefParam, page, render

MODEL = GOLDEN / "demo.api.json"
LANGUAGES = ("python", "java", "csharp", "capi", "excel")


def _references(module: Module) -> list[Reference]:
    index = TypeIndex(module)
    return [
        plugins.backends()[name]().reference(module, index, GenerateOptions())  # type: ignore[attr-defined]
        for name in LANGUAGES
    ]


def test_pages_match_golden() -> None:
    module = io.load(MODEL)
    files = render(module, _references(module))
    golden = GOLDEN / "docs"
    update = bool(os.environ.get("XBIND_UPDATE_GOLDEN"))
    for f in files:
        path = golden / f.path
        if update:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f.content, encoding="utf-8")
        assert path.read_text(encoding="utf-8") == f.content, (
            f"{f.path} differs from golden"
        )
    assert {p.name for p in golden.glob("*.md")} == {f.path for f in files}


def test_names_are_those_of_the_bindings() -> None:
    module = io.load(MODEL)
    by_language = {r.language: r for r in _references(module)}

    def names(language: str, cpp: str) -> set[str]:
        entry = next(e for e in by_language[language].entries if e.cpp == cpp)
        return {m.name for m in entry.members}

    assert {"area", "radius", "__eq__"} <= names("python", "demo::circle")
    assert {"area", "radius", "equalTo"} <= names("java", "demo::circle")
    assert {"Area", "Radius", "EqualTo"} <= names("csharp", "demo::circle")
    assert "demo_circle_area__void" in names("capi", "demo::circle")
    assert "DEMO.CIRCLE.AREA" in names("excel", "demo::circle")
    # Excel cannot hold a function: the page says what is missing, and why.
    assert any("apply_twice" in x for x in by_language["excel"].omitted)


def test_index_keeps_renamed_functions_in_their_own_namespaces() -> None:
    number = TypeRef("builtin", "double")
    module = Module(
        "Cases",
        "CASES",
        namespace="cases",
        functions=[
            Function("price", exposed, "function", returns=number, qualname=qualified)
            for exposed, qualified in [
                ("price", "cases::price"),
                ("rates_price", "rates::price"),
            ]
        ],
    )
    index = render(module, _references(module))[0].content
    for cpp, name in (("cases::price", "price"), ("rates::price", "rates_price")):
        row = next(
            line for line in index.splitlines() if line.startswith(f"| `{cpp}` |")
        )
        assert row.count("](") == len(LANGUAGES)
        assert f"[`{name}`](python.md" in row


def test_python_free_operators_bind_the_first_operand_once() -> None:
    point = TypeRef("record", "lib::point", name="lib::point")
    module = Module(
        "Lib",
        "LIB",
        namespace="lib",
        classes=[Class("lib::point", "point", "point", "point.h")],
        functions=[
            Function(
                "operator-",
                "subtract",
                "function",
                params=[Param(name, point) for name in names],
                returns=point,
                qualname="lib::operator-",
                doc=Doc(params={"rhs": "Point to subtract."}),
            )
            for names in (("lhs",), ("lhs", "rhs"))
        ],
    )
    ref = PythonBackend().reference(module, TypeIndex(module), GenerateOptions())
    [entry] = ref.entries
    unary, binary = entry.members
    assert unary.signature == "def __neg__(self) -> Point"
    assert unary.params == []
    assert binary.signature == "def __sub__(self, rhs: Point) -> Point"
    assert binary.params == [RefParam("rhs", "Point", "Point to subtract.")]


def test_public_exception_names_and_mappings() -> None:
    error = Class("lib::error", "error", "error", "error.h", kind="exception")
    module = Module("Lib", "LIB", namespace="lib", classes=[error])
    pages = {r.language: page(module, r) for r in _references(module)}
    assert "class Error(RuntimeError)" in pages["python"]
    assert "PyExc_" not in pages["python"]
    for language, overflow, memory in [
        ("python", "OverflowError", "MemoryError"),
        ("java", "ArithmeticException", "OutOfMemoryError"),
        ("csharp", "OverflowException", "OutOfMemoryException"),
    ]:
        assert f"| `std::overflow_error` | `{overflow}` |" in pages[language]
        assert f"| `std::bad_alloc` | `{memory}` |" in pages[language]


def test_examples_never_use_undeclared_constructor_arguments() -> None:
    def handle(name: str, params: list[Param]) -> Class:
        return Class(
            f"lib::{name}",
            name,
            name,
            "lib.h",
            constructors=[Function(name, name, "constructor", params=params)],
            methods=[
                Function(
                    "size",
                    "size",
                    "method",
                    returns=TypeRef("builtin", "int"),
                    const=True,
                )
            ],
        )

    required = handle("account", [Param("label", TypeRef("string", "std::string"))])
    module = Module("Lib", "LIB", namespace="lib", classes=[required])
    examples = {r.language: r.example for r in _references(module)}
    assert "Account.class.getName()" in examples["java"]
    assert "typeof(Account)" in examples["csharp"]
    assert "NEW(" not in examples["excel"]

    module.classes.append(handle("book", []))
    examples = {r.language: r.example for r in _references(module)}
    assert "new Book()" in examples["java"]
    assert "new Book()" in examples["csharp"]
    assert "A1: =LIB.BOOK.NEW()" in examples["excel"]


def test_docs_command_writes_the_pages(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "docs"
    args = [
        "docs",
        "--model",
        str(MODEL),
        "--languages",
        "python,capi",
        "--out",
        str(out),
    ]
    assert main([*args, "-v"]) == 0
    assert sorted(p.name for p in out.iterdir()) == ["capi.md", "index.md", "python.md"]
    index = (out / "index.md").read_text(encoding="utf-8")
    assert "[Python](python.md)" in index and "java.md" not in index
    assert "| `demo::circle` | [`Circle`](python.md#demo-circle) |" in index
    c = (out / "capi.md").read_text(encoding="utf-8")
    assert "int32_t demo_circle_new__void(xsigma_object** result);" in c
    assert str(out / "index.md") in capsys.readouterr().out


def test_docs_command_rejects_unknown_languages(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="unknown language"):
        main(
            [
                "docs",
                "--model",
                str(MODEL),
                "--languages",
                "cobol",
                "--out",
                str(tmp_path),
            ]
        )


def test_comment_text_stays_markdown() -> None:
    ref = Reference(
        "x",
        "X",
        "x",
        entries=[
            Entry(
                "class",
                "Box",
                "lib::box",
                doc=Doc(brief="Holds <T>; see `std::vector<T>`."),
                members=[
                    Member(
                        "method",
                        "or_else",
                        "or_else(a)",
                        params=[RefParam("a", "int|None", "Either `a|b` or <c>.")],
                    )
                ],
            )
        ],
    )
    text = page(Module("Lib", "LIB"), ref)
    # Outside code, < starts HTML; inside code it is shown as written.
    assert "Holds &lt;T&gt;; see `std::vector<T>`." in text
    # | ends a table cell even inside code.
    assert "| `a` | `int\\|None` | Either `a\\|b` or &lt;c&gt;. |" in text


def test_python_types_and_defaults() -> None:
    double = TypeRef("builtin", "double")
    text = TypeRef("string", "std::string")
    table = TypeRef(
        "map",
        "std::map<std::string, std::vector<double>>",
        args=[text, TypeRef("vector", "std::vector<double>", args=[double])],
    )
    fn = Function(
        "lookup",
        "lookup",
        "function",
        params=[
            Param("table", TypeRef("optional", "std::optional<...>", args=[table])),
            Param(
                "pick",
                TypeRef(
                    "function", "std::function<double(double)>", args=[double, double]
                ),
            ),
            Param("scale", double, default="1.0", default_spelling="1.0"),
            Param("tag", text, default_opaque=True, default_spelling="make_tag()"),
        ],
        returns=TypeRef(
            "tuple",
            "std::tuple<double, bool>",
            args=[double, TypeRef("builtin", "bool")],
        ),
        qualname="lib::lookup",
    )
    module = Module("Lib", "LIB", namespace="lib", functions=[fn])
    ref = PythonBackend().reference(module, TypeIndex(module), GenerateOptions())
    [entry] = ref.entries
    [member] = entry.members
    assert member.signature == (
        "def lookup(table: dict[str, list[float]] | None, "
        "pick: Callable[[float], float], scale: float = ..., tag: str = ...) "
        "-> tuple[float, bool]"
    )
    assert [p.default for p in member.params] == ["", "", "1.0", "make_tag()"]
