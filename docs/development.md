# Developing XBind

## Run the checks

The default `python Scripts/lint.py` runs Ruff and strict mypy. The legacy
lintrunner adapters are optional and only used with `--shared-policy`.

```bash
python -m pip install -e ".[build,dev]"
python -m pytest                          # unit, golden-file and end-to-end tests
python -m mypy --config-file mypy-strict.ini src Testing/Python --exclude '^Testing/Python/(fixtures|golden|e2e)/'
ruff check src Testing/Python
```

After an intentional change to generated output, refresh the golden files and review the diff.

```bash
XBIND_UPDATE_GOLDEN=1 python -m pytest Testing/Python/test_frontend.py Testing/Python/test_*_backend.py Testing/Python/test_reference.py
```

To check the [reference pages](../Testing/Python/golden/docs/index.md) and
Python stubs without updating any files, run the focused tests with
`XBIND_UPDATE_GOLDEN` unset.

```bash
python -m pytest Testing/Python/test_reference.py Testing/Python/test_stubs.py
```

The end-to-end test (`Testing/Python/test_e2e.py`) builds `Testing/Python/fixtures/demo` with CMake and
Ninja, then imports the generated module in a fresh interpreter. It checks value types,
script subclasses used by C++ after the script drops its reference, C++ worker threads
calling Python overrides, exceptions in both directions, and a clean shutdown while
Python objects are still registered. The same library, and a second one that uses its
classes, are checked from C (through ctypes), Java, and a mock Excel (`Testing/Python/e2e/mock_excel.py`).
The interpreter for debugging is run by itself and under gdb or lldb.
The test skips when CMake, Ninja or pybind11 are missing, its Java part without a JDK
(`JAVA_HOME`), and its debugger part without gdb or lldb. CI sets `XBIND_NO_SKIP=1`,
which turns those skips into failures.

## Layout

```
src/xbind/
  cli.py                 xbind parse | generate | check | docs | outputs | init | macros | …
  reference.py           xbind docs: Markdown from each backend's reference()
  annotations.py         the xsigma:* vocabulary
  frontend/              libclang discovery, compile flags, AST walk, type mapping
  model/                 api.json dataclasses + JSON Schema, naming, resolution, validation,
                         value kinds, Doxygen parsing; lowering.py and excel.py: which
                         functions a language gets
  backends/python/       pybind11 generator and Jinja2 templates, stubs.py (__init__.pyi),
                         runtime/ (C++ support code and the interpreter)
  backends/capi/         C ABI: plan.py (the functions), generator, runtime/ (C and C++)
  backends/java/         Java classes over the C ABI, runtime/ (package io.xbind)
  backends/csharp/       C# classes over the C ABI, runtime/ (namespace XBind)
  backends/excel/        add-in generator, runtime/ (C++)
  project/               xbind init
  cmake/                 XBindConfig.cmake, xbind_add_bindings(),
                         xbind_add_python_interpreter()
Testing/Python/
  fixtures/demo/         small library covering every feature (+ extensions)
  fixtures/cases/        C++ that is easy to bind wrongly; checked in every language
  fixtures/invalid/      one header per expected failure
  golden/                expected api.json, generated sources and docs/ (xbind docs)
  e2e/                   CMake project + checks run against the built module
docs/annotations.md      reference for library authors
docs/languages.md        the bindings as seen from each language
docs/debugging.md        stepping from a Python script into the C++
docs/decisions/          status of the plan's open decisions
```

## Status

The [technical review](technical-review.md) records historical scores, test results and follow-up fixes.

| Part | State |
|---|---|
| Annotation vocabulary (`xsigma:*`), front-end, `api.json` schema v1 | Done |
| Validation: unbound types, types that cannot cross a language boundary, `auto` returns, value-kind members, names used twice, multiple-inheritance name conflicts, non-virtual diamonds, `EXTENSIBLE` rules, Excel overload names | Done |
| Python backend (pybind11 3.x): value types, handles, enums, overloads, defaults, operators, properties, fields, callbacks, `std::optional`/`vector`/`map`, multiple inheritance, script subclasses (trampolines with `smart_holder`), registry clean-up at exit, `THREADSAFE` GIL release, template aliases, `bindings/extensions/python/` | Done |
| One shared C++ library for several packages (`shared = true`) | Tested on macOS and Windows |
| CMake `xbind_add_bindings()`, and `xbind init`, which writes a library's packaging project | Done |
| TOML selection and mixed annotation/TOML input | Tested across all five backends |
| Interpreter for debugging scripts into C++ (`xbind_add_python_interpreter()`, like `vtkpython`) | Tested on macOS and Windows. Debugger attachment tests skip Windows |
| C ABI backend: objects shared between libraries, callbacks, script subclasses, errors | Done |
| Java backend (`java.lang.foreign`): JDK 22 or later, or JDK 21 with `--enable-preview` | Tested on macOS and Windows |
| Excel backend: `.xll` add-in | Tested in mock Excel and installed 64-bit Excel on Windows (290 ExampleCore checks across four workbooks) |
| C# backend (`DllImport`-free function pointers over the C ABI): .NET 8 or later, no .NET Framework | Done; run so far on the .NET 10 runtime, Windows |
| Wheel and Java packaging | Generated cibuildwheel settings and Maven POM, `merge-jars` for matching builds. Windows smoke tests passed. Cross-platform release testing remains open |
| API reference (`xbind docs`): Markdown, one page per language and an index of names | Done |
| Python `.pyi` stubs and `py.typed`, checked with mypy's stubtest | Done |
| Bazel rule | Not started |
| [Dense matrix buffers](annotations.md#dense-matrices-in-python) | Zero-copy C++ to Python views via `memoryview` and NumPy |
| The function registry, one test specification shared by all languages | Not started |
