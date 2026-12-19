# XsigmaBind

[![CI](https://github.com/KhwarizmiAnalytix/XSigmaBind/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/KhwarizmiAnalytix/XSigmaBind/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)
[![Platforms: Linux, macOS, Windows](https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20Windows-lightgrey.svg)](https://github.com/KhwarizmiAnalytix/XSigmaBind/actions/workflows/ci.yml)
[![License: noncommercial or commercial](https://img.shields.io/badge/license-noncommercial%20%2F%20commercial-blue.svg)](LICENSE)

[Quick start](#install) · [Documentation](docs) · [Issues](https://github.com/KhwarizmiAnalytix/XSigmaBind/issues)

Python, C ABI, C#, Java and Excel bindings for the KhwarizmiAnalytix libraries, generated
from annotations in the C++ headers. Nothing is written per class and no generated code
is committed. The design is described in the KhwarizmiAnalytix bindings plan
(`KX_BIND_PLAN.md`, kept outside this repository); this repository is the tool that plan
calls `kx-bind`. Plan sections (§) and phases cited in the code and docs refer to it.

```
annotated headers ──libclang──► api.json ──backends──► python   pybind11 module, wheel
  (DATETIME_EXPOSE, …)          (language-              capi     C ABI library and header
                                 independent            java     jar, over the C ABI
                                 API model)             csharp   .NET assembly, over the C ABI
                                                        excel    native add-in (.xll)
```

## Status

| Part | State |
|---|---|
| Annotation vocabulary (`xsigma:*`), front-end, `api.json` schema v1 | Done |
| Validation: unbound types, types that cannot cross a language boundary, `auto` returns, value-kind members, names used twice, multiple-inheritance name conflicts, non-virtual diamonds, `EXTENSIBLE` rules, Excel overload names | Done |
| Python backend (pybind11 3.x): value types, handles, enums, overloads, defaults, operators, properties, fields, callbacks, `std::optional`/`vector`/`map`, multiple inheritance, script subclasses (trampolines with `smart_holder`), registry clean-up at exit, `THREADSAFE` GIL release, template aliases, `bindings/extensions/python/` | Done |
| One shared C++ library for several packages (`shared = true`) | Tested on macOS and Windows |
| CMake `xsigma_add_bindings()`, and `xsigma-bind init`, which writes a library's packaging project | Done |
| DateTime pilot annotations (plan phase 2) | Done in DateTime: macro block, pilot API annotated, `binding_annotations_check` in CMake and Bazel |
| Interpreter for debugging scripts into C++ (`xsigma_add_python_interpreter()`, like `vtkpython`) | Tested on macOS and Windows. Debugger attachment tests skip Windows |
| C ABI backend: objects shared between libraries, callbacks, script subclasses, errors | Done |
| Java backend (`java.lang.foreign`): JDK 22 or later, or JDK 21 with `--enable-preview` | Tested on macOS and Windows |
| Excel backend: `.xll` add-in | Tested in mock Excel and installed 64-bit Excel on Windows (290 DateTime checks across four workbooks) |
| C# backend (`DllImport`-free function pointers over the C ABI): .NET 8 or later, no .NET Framework | Done; run so far on the .NET 10 runtime, Windows |
| Wheel and Java packaging | Generated cibuildwheel settings and Maven POM, `merge-jars` for matching builds. Windows smoke tests passed. Cross-platform release testing remains open |
| Bazel rule, `.pyi` stubs | Not started |
| [Dense matrix buffers](docs/annotations.md#dense-matrices-in-python) | Zero-copy C++ to Python views via `memoryview` and NumPy |
| The function registry, one test specification shared by all languages | Not started |

## Install

```bash
python -m pip install -e ".[dev]"
xsigma-bind info        # shows the libclang in use, the plugins and the CMake directory
```

**libclang.** A libclang older than the system C++ standard library cannot parse it
(the pinned `libclang==18.1.1` wheel fails on current Xcode libc++). XsigmaBind
therefore uses, in order: `--libclang` / `XSIGMA_BIND_LIBCLANG`, the newest system LLVM
it finds (`llvm-config`, Homebrew, the Xcode toolchain, `/usr/lib/llvm-*`,
`C:\Program Files\LLVM`), then the wheel. Override the Clang resource directory with
`XSIGMA_BIND_RESOURCE_DIR` if needed. On macOS: `brew install llvm`.

## Use from a library

1. Add the macro block to the library's export header ([docs/annotations.md](docs/annotations.md)).
2. Annotate the API:

   ```cpp
   class DATETIME_EXPOSE DATETIME_VALUE(ymd) date { ... };          // -> datetime.date
   class DATETIME_EXPOSE DATETIME_EXTENSIBLE calendar { ... };       // subclassable from Python
   class DATETIME_EXPOSE day_count_fraction final { ... };          // every public member bound
   ```

3. Add to `CMakeLists.txt`:

   ```cmake
   option(DATETIME_ENABLE_BINDINGS "Generate language bindings" OFF)
   if(DATETIME_ENABLE_BINDINGS)
     find_package(XsigmaBind 0.1 REQUIRED)  # -DXsigmaBind_DIR=$(xsigma-bind cmake-dir)
     xsigma_add_bindings(DateTime
       PREFIX    DATETIME
       NAMESPACE datetime
       PACKAGE   khwarizmi.datetime
       LANGUAGES python)
   endif()
   message("  Bindings            : ${DATETIME_ENABLE_BINDINGS}")
   ```

   The build writes `api.json` and the generated sources to `<build>/xsigma_bind/` and
   builds `<build>/xsigma_bind/python/khwarizmi/datetime/`. A header change regenerates
   them, and a member that uses a type the bindings can't represent fails the build
   with the annotation to add:

   ```
   day_count_fraction/day_count_fraction.h:45: error: datetime::day_count_fraction::fraction uses day_count_context, which is not exposed
     fix: mark datetime::day_count_context DATETIME_EXPOSE or DATETIME_HIDE the member
   ```

## Install a library's Python package on this machine

With the repositories side by side, in the Python environment that will use them:

```bash
pip install -e "./XsigmaBind[build]"                          # once
pip install --no-build-isolation ./DateTime/bindings          # import khwarizmi.datetime
pip install --no-build-isolation ./Market/bindings \
    -C cmake.define.MARKET_DATETIME_SOURCE_DIR=$PWD/DateTime \
    -C cmake.define.MARKET_NUMERICALS_SOURCE_DIR=$PWD/Numericals
```

It needs a C++20 compiler and LLVM (see libclang above). Only the build tools come from PyPI.
Run the same command again after changing the C++. Install a library after the ones it uses, and
again when they change. `pip uninstall khwarizmi-datetime` removes it.

To install on another machine with the same system and Python version, build a wheel:
`pip wheel --no-build-isolation --no-deps ./DateTime/bindings -w dist`, then `pip install` that file.

## Package a library

`xsigma-bind init <repo>` writes `<repo>/bindings/`: `xsigma-bind.toml`, which describes the
library and which you edit, and the `CMakeLists.txt` and `pyproject.toml` generated from it.
Run it again after editing the first one.

```toml
languages = ["python", "java", "csharp", "excel"]   # also: "capi"
```

```bash
pip wheel --no-build-isolation --no-deps ./bindings -w dist   # Python

cmake -S bindings -B build -DCMAKE_BUILD_TYPE=Release        # Java, C#, Excel, C
cmake --build build --target DateTime_java                   # or DateTime_csharp, DateTime_excel, DateTime_capi
cmake --install build --component java --prefix dist         # or csharp, excel, capi
```

A library that uses another one's types names it under `[dependencies]`. The wheel build finds
it as an installed Python package. Without one, pass `-DBINDINGS_IMPORTS=<datetime.api.json>`,
for Java `-DBINDINGS_IMPORT_JARS=<datetime.jar>` and for C# `-DBINDINGS_IMPORT_ASSEMBLIES=<DateTime.dll>`;
`--component java` or `--component csharp` installs both files.
Both libraries must be built from the same headers, with the same compiler and options. Python,
Java and C# check this when the package is loaded.

By default each package has its own copy of the C++ library, and of its global state: what one
package registers, the C++ code of another does not see. With `shared = true` under `[library]`,
the package ships the library as a shared one, and the packages that use its types load that copy.
Set it for those packages as well. When repairing a Linux wheel of one of them, leave the library
out: `auditwheel repair --exclude 'lib<name>.so*'`.

To step from a failing Python script into the C++, build `datetimepython` and start it in a
debugger: [docs/debugging.md](docs/debugging.md).

### Build for several platforms

Run `xsigma-bind init <repo>` again to refresh older packaging projects. The generated
`bindings/pyproject.toml` includes cibuildwheel settings for standard CPython builds
and tests that the installed module imports. Run from the library checkout so the
parent sources are available to CMake. Each isolated build needs access to
`xsigma-bind` and its dependencies through the configured package index or wheelhouse.

```bash
python -m cibuildwheel bindings --print-build-identifiers
python -m cibuildwheel bindings --output-dir dist
```

For Java, build once per platform with the same sources, version and JDK. Keep
the installed JARs in separate folders. Combine the unsigned archives before signing.

```bash
xsigma-bind merge-jars linux/datetime.jar macos/datetime.jar windows/datetime.jar --out dist/datetime.jar
```

The command checks that classes and manifests match byte for byte and rejects
overlapping platforms. It preserves the runtime's `native/<os>-<arch>/` layout.
The generated `bindings/pom.xml` is installed by the Java component. The group
is the parent package and the artifact name is the Python distribution name
(for example, `khwarizmi:khwarizmi-datetime`). Dependencies follow the same rule.

### Add a project notice

Put the project's plain UTF-8 notice in `bindings/license-header.txt` before configuring
the generated packaging project. With a custom CMake project, pass
`LICENSE_HEADER <file>` to `xsigma_add_bindings()`. The CLI equivalent is
`xsigma-bind generate ... --license-header <file>`. Omit comment markers.
The generator adds them and keeps its generated-file notice. Runtime files and
handwritten extensions keep their existing headers. No license is inferred.

[docs/languages.md](docs/languages.md) describes what the C++ API looks like in each language.

## Command line

```bash
xsigma-bind parse    --module DateTime --prefix DATETIME --namespace datetime \
                     --package khwarizmi.datetime --include-dir include --out api.json
xsigma-bind parse    ... --out api.json --check   # CI: fail if the committed api.json is stale
xsigma-bind check    --model api.json             # schema + binding rules
xsigma-bind generate --model api.json --lang python --out build/bindings
xsigma-bind outputs  --lang python --module DateTime --include-dir include
```

Flags for the parse come from `--flags-file` (what CMake writes from the target's include
directories and definitions), `--compile-commands`, or `-I` / `-D`.

## Extending

| Extension | Where |
|---|---|
| Methods added to a generated Python class | `bindings/extensions/python/<class>.py` defining `extend(cls)` |
| Methods added to a generated Java class | `bindings/extensions/java/<Class>Extension.java`, an interface with default methods that the class then implements |
| C++ code added to a generated Python class | `bindings/extensions/python/<class>.cpp` defining `void xsigma_extend_<class>(pybind11::module_&, pybind11::handle)` |
| Template overrides (discouraged, warns) | `bindings/templates/python/<template>.j2` |
| Methods added to a generated C# class | `bindings/extensions/csharp/<Class>.cs`, a `partial class` in the namespace of the generated one |
| New backend, value kind, validator | a pip package with an entry point in `xsigma_bind.backends`, `.value_kinds` or `.validators` |

The built-in backends and value kinds are registered through the same entry points.

## Development

```bash
python -m pytest                          # unit, golden-file and end-to-end tests
python -m mypy --config-file mypy-strict.ini src Testing/Python --exclude '^Testing/Python/(fixtures|golden|e2e)/'
ruff check src Testing/Python
XSIGMA_BIND_UPDATE_GOLDEN=1 python -m pytest Testing/Python/test_frontend.py Testing/Python/test_*_backend.py
```

The end-to-end test (`Testing/Python/test_e2e.py`) builds `Testing/Python/fixtures/demo` with CMake and
Ninja, then imports the generated module in a fresh interpreter. It checks value types,
script subclasses used by C++ after the script drops its reference, C++ worker threads
calling Python overrides, exceptions in both directions, and a clean shutdown while
Python objects are still registered. The same library, and a second one that uses its
classes, are checked from C (through ctypes), Java, and a mock Excel (`Testing/Python/e2e/mock_excel.py`).
The interpreter for debugging is run by itself and under gdb or lldb.
The test skips when CMake, Ninja or pybind11 are missing, its Java part without a JDK
(`JAVA_HOME`), and its debugger part without gdb or lldb. CI sets `XSIGMA_BIND_NO_SKIP=1`,
which turns those skips into failures.

## Layout

```
src/xsigma_bind/
  cli.py                 xsigma-bind parse | generate | check | outputs | init | macros | …
  annotations.py         the xsigma:* vocabulary
  frontend/              libclang discovery, compile flags, AST walk, type mapping
  model/                 api.json dataclasses + JSON Schema, naming, resolution, validation,
                         value kinds, Doxygen parsing; lowering.py and excel.py: which
                         functions a language gets
  backends/python/       pybind11 generator and Jinja2 templates, runtime/ (C++ support code
                         and the interpreter)
  backends/capi/         C ABI: plan.py (the functions), generator, runtime/ (C and C++)
  backends/java/         Java classes over the C ABI, runtime/ (package io.xsigma.bind)
  backends/csharp/       C# classes over the C ABI, runtime/ (namespace Xsigma.Bind)
  backends/excel/        add-in generator, runtime/ (C++)
  project/               xsigma-bind init
  cmake/                 XsigmaBindConfig.cmake, xsigma_add_bindings(),
                         xsigma_add_python_interpreter()
Testing/Python/
  fixtures/demo/         small library covering every feature (+ extensions)
  fixtures/cases/        C++ that is easy to bind wrongly; checked in every language
  fixtures/invalid/      one header per expected failure
  golden/                expected api.json and generated sources
  e2e/                   CMake project + checks run against the built module
docs/annotations.md      reference for library authors
docs/languages.md        the bindings as seen from each language
docs/debugging.md        stepping from a Python script into the C++
docs/decisions/          status of the plan's open decisions
```

## Related projects

- [lint-tool](https://github.com/KhwarizmiAnalytix/lint-tool): linting adapters for lintrunner

## License

<!-- license:begin (managed by lint-tool license) -->
Dual licensed:

- **Free for noncommercial use**, including research, study and academic work, under [PolyForm-Noncommercial-1.0.0](LICENSE).
- **Commercial use requires a commercial licence** from XSigma: <licensing@xsigma.co.uk>.

Third-party material keeps its own licence.
<!-- license:end -->
