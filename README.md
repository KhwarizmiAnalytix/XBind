# XBind

[![CI](https://github.com/KhwarizmiAnalytix/XBind/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/KhwarizmiAnalytix/XBind/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)
[![Platforms: Linux, macOS, Windows](https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20Windows-lightgrey.svg)](https://github.com/KhwarizmiAnalytix/XBind/actions/workflows/ci.yml)
[![License: noncommercial or commercial](https://img.shields.io/badge/license-noncommercial%20%2F%20commercial-blue.svg)](LICENSE)

[Quick start](#install) · [Documentation](docs) · [Issues](https://github.com/KhwarizmiAnalytix/XBind/issues)

XBind generates Python wheels, a C ABI, C# assemblies, Java JARs and native Excel
add-ins from C++ headers. Select declarations with your project's existing annotation
macros, an external TOML file, or both. libclang resolves them into a single
`api.json` model for all five backends. The Excel add-in runs without Python.

[Migration plan](docs/xbind-plan.md) | [Annotation reference](docs/annotations.md) | [Language guide](docs/languages.md)

## Status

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
| Excel backend: `.xll` add-in | Tested in mock Excel and installed 64-bit Excel on Windows (290 DateTime checks across four workbooks) |
| C# backend (`DllImport`-free function pointers over the C ABI): .NET 8 or later, no .NET Framework | Done; run so far on the .NET 10 runtime, Windows |
| Wheel and Java packaging | Generated cibuildwheel settings and Maven POM, `merge-jars` for matching builds. Windows smoke tests passed. Cross-platform release testing remains open |
| Bazel rule, `.pyi` stubs | Not started |
| [Dense matrix buffers](docs/annotations.md#dense-matrices-in-python) | Zero-copy C++ to Python views via `memoryview` and NumPy |
| The function registry, one test specification shared by all languages | Not started |

## Install

```bash
python -m pip install ".[build]"  # from this checkout, or install a local XBind wheel with the build extra
xbind info        # shows the libclang in use, the plugins and the CMake directory
```

**libclang.** A libclang older than the system C++ standard library cannot parse it
(the pinned `libclang==18.1.1` wheel fails on current Xcode libc++). XBind
therefore uses, in order: `--libclang` / `XSIGMA_BIND_LIBCLANG`, the newest system LLVM
it finds (`llvm-config`, Homebrew, the Xcode toolchain, `/usr/lib/llvm-*`,
`C:\Program Files\LLVM`), then the wheel. Override the Clang resource directory with
`XSIGMA_BIND_RESOURCE_DIR` if needed. On macOS: `brew install llvm`.

## Select an API

### External TOML

Put `xbind.toml` at the root of a CMake project. For example, given the target
`Numerical` and the unmodified declarations in `public/interpolation.hpp` below,

```cpp
namespace numerical {
class interpolator {
public:
    interpolator() = default;
    double evaluate(double x) const { return 2 * x + 1; }
};
inline double interpolate(double x) { return interpolator{}.evaluate(x); }
inline int interpolate(int x) { return x; }
}
```

select the class and just the double overload with this file.

```toml
[library]
target = "Numerical"
namespace = "numerical"
include = ["public"]
headers = ["public/interpolation.hpp"]

[bindings]
languages = ["python", "capi", "java", "csharp", "excel"]

[expose]
classes = ["interpolator"]
functions = ["numerical::interpolate(double)"]
```

`library.target` names the actual CMake target. `library.name` is an alias.
Paths are relative to the project root, including when the config is in `bindings/`.
Use `library.headers` to limit parsing to specific entry headers. With `[expose]` and
no header list, all headers under `library.include` are parsed. Specify classes, enums
and free functions by qualified name or relative to `library.namespace`. Use the
signature shown by the diagnostic for an ambiguous overload. Selected classes follow
the same public-member and type rules as annotated classes. Identical selections
merge. An explicit C++ `HIDE` conflicts with selecting the same declaration in TOML.

Build the Python package from the project root with a C++20 toolchain.

```bash
xbind init .
python -m pip install --no-build-isolation ./bindings
python -c "import numerical; assert numerical.interpolate(4.0) == 9.0"
```

For an existing build, call XBind after defining the target. Set
`-DXBind_DIR="$(xbind cmake-dir)"` when configuring CMake.

```cmake
find_package(XBind 0.1 REQUIRED)
xbind_add_bindings(Numerical CONFIG "${CMAKE_CURRENT_SOURCE_DIR}/xbind.toml")
```

See the [standalone example](Testing/Python/fixtures/standalone) for a complete project.

### C++ annotations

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
     find_package(XBind 0.1 REQUIRED)  # -DXBind_DIR=$(xbind cmake-dir)
     xbind_add_bindings(DateTime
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

## Migrate from XSigmaBind

Install the XBind distribution in a fresh environment. Run `xbind init <repo>` to
refresh generated packaging files. Keep your existing `bindings/xsigma-bind.toml`
and explicit `[python].package` unchanged. New projects default to the lowercased
target name, with punctuation converted to underscores. Keep a single config file.

The `xsigma-bind` command, `xsigma_bind` import, `find_package(XsigmaBind)`,
`xsigma_add_bindings()`, existing plugin groups and annotation strings remain
available. The native symbol prefixes and generated-file notices stay compatible.
**Regenerate and rebuild dependent bindings together.** C ABI version 3 and the
Python import checks use new build identities for class layouts, compiler settings
and imported models. These checks detect many mismatches, including reordered
public fields in standard-layout classes. They cannot verify every private layout
change in a separately compiled binary without matching headers and flags.

## Package a library

`xbind init <repo>` writes `<repo>/bindings/`: `xbind.toml`, which describes the
library and which you edit, and the `CMakeLists.txt` and `pyproject.toml` generated from it.
A pre-existing root config is also supported. Run init again after editing the config.
The legacy top-level `languages` key also works. Set languages in only one place.

```toml
[bindings]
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

Run `xbind init <repo>` again to refresh older packaging projects. The generated
`bindings/pyproject.toml` includes cibuildwheel settings for standard CPython builds
and tests that the installed module imports. Run from the library checkout so the
parent sources are available to CMake. Each isolated build needs access to
`xbind` and its dependencies through the configured package index or wheelhouse.

```bash
python -m cibuildwheel bindings --print-build-identifiers
python -m cibuildwheel bindings --output-dir dist
```

For Java, build once per platform with the same sources, version and JDK. Keep
the installed JARs in separate folders. Combine the unsigned archives before signing.

```bash
xbind merge-jars linux/datetime.jar macos/datetime.jar windows/datetime.jar --out dist/datetime.jar
```

The command checks that classes and manifests match byte for byte and rejects
overlapping platforms. It preserves the runtime's `native/<os>-<arch>/` layout.
The generated `bindings/pom.xml` is installed by the Java component. The group
is the parent package and the artifact name is the Python distribution name
(for example, `khwarizmi:khwarizmi-datetime`). Dependencies follow the same rule.

### Add a project notice

Put the project's plain UTF-8 notice in `bindings/license-header.txt` before configuring
the generated packaging project. With a custom CMake project, pass
`LICENSE_HEADER <file>` to `xbind_add_bindings()`. The CLI equivalent is
`xbind generate ... --license-header <file>`. Omit comment markers.
The generator adds them and keeps its generated-file notice. Runtime files and
handwritten extensions keep their existing headers. No license is inferred.

[docs/languages.md](docs/languages.md) describes what the C++ API looks like in each language.

## Command line

```bash
xbind parse    --module DateTime --prefix DATETIME --namespace datetime \
                     --package khwarizmi.datetime --include-dir include --out api.json
xbind parse    ... --out api.json --check   # CI: fail if the committed api.json is stale
xbind check    --model api.json             # schema + binding rules
xbind generate --model api.json --lang python --out build/bindings
xbind outputs  --lang python --module DateTime --include-dir include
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
| New backend, value kind, validator | a pip package with an entry point in `xbind.backends`, `.value_kinds` or `.validators` |

Plugins registered under `xsigma_bind.*` are also discovered. If a name exists in both groups, `xbind.*` wins.

## Development

The default `python Scripts/lint.py` runs Ruff and strict mypy. The legacy
lintrunner adapters are optional and only used with `--shared-policy`.

```bash
python -m pip install -e ".[dev]"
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
  cli.py                 xbind parse | generate | check | outputs | init | macros | …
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
  project/               xbind init
  cmake/                 XBindConfig.cmake, xbind_add_bindings(),
                         xbind_add_python_interpreter()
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

## License

<!-- license:begin (managed by lint-tool license) -->
Dual licensed:

- **Free for noncommercial use**, including research, study and academic work, under [PolyForm-Noncommercial-1.0.0](LICENSE).
- **Commercial use requires a commercial licence** from XSigma: <licensing@xsigma.co.uk>.

Third-party material keeps its own licence.
<!-- license:end -->
