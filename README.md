# XBind

[![CI](https://github.com/KhwarizmiAnalytix/XBind/actions/workflows/ci.yml/badge.svg)](https://github.com/KhwarizmiAnalytix/XBind/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)
[![Platforms: Linux, macOS, Windows](https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20Windows-lightgrey.svg)](https://github.com/KhwarizmiAnalytix/XBind/actions/workflows/ci.yml)
[![License: noncommercial or commercial](https://img.shields.io/badge/license-noncommercial%20%2F%20commercial-blue.svg)](LICENSE)

Generate **Python, C, Java, C# and Excel bindings** from a C++ library.
Choose what to expose in `xbind.toml` without editing the headers, or use
[C++ annotations](docs/annotations.md).

[Quick start](#quick-start) · [Integrate your library](#integrate-your-library) ·
[Language guide](docs/languages.md) · [Release checks](#release-checks) · [API reference](#api-reference) ·
[Documentation](#documentation)

## How XBind works

**At build time**, XBind reads your C++ headers with libclang using the
target's compiler settings. Annotations, `xbind.toml`, or both select the
declarations to expose. XBind validates them and writes `api.json`, the model
each generator reads.

![XBind generates five kinds of bindings from one API model. Python calls C++ through pybind11 and Excel through a native XLL. Java, C and C# call C++ through the generated C ABI shared library.](docs/images/architecture.svg)

**At runtime**, Python and Excel call C++ through their own native wrappers.
Java and C# call the same C interface available to C applications. CMake
automatically builds the C ABI library when you select Java or C#.

[Trace a class and a function through XBind](docs/binding-walkthrough.md)
to see where `Circle.area()` and `total_area()` appear in the model, generated
source files and compiled packages.

<details>
<summary>See the C++ code and the result in all five languages</summary>

Each call below runs the same C++ function. An input of 4 produces 9.

![The Arithmetic example selects sample::interpolate in xbind.toml. XBind generates wrappers from the API model. The Python wheel, C library, Java JAR, .NET assembly and Excel add-in all compute 2 × 4 + 1 and give 9.](docs/images/how-xbind-works.svg)

The diagram simplifies the [C++ example](Testing/Python/fixtures/standalone/arithmetic.cpp)
by substituting the [build settings](Testing/Python/fixtures/standalone/CMakeLists.txt)
for `FACTOR` and `OFFSET`. The C function writes the result to `double y` and
returns a status code.

</details>

## Quick start

You'll need Python 3.10+ with development headers and a C++20 compiler.
Run these commands in a virtual environment from the XBind checkout.
The `build` extra installs CMake, Ninja, pybind11 and scikit-build-core.

```bash
python -m pip install ".[build]"
xbind info
```

Try the [Arithmetic example](Testing/Python/fixtures/standalone). It exposes
`sample::interpolate`, a C++ function that computes `2 * x + 1`. Copy the
example into the ignored `build/` directory to keep the original files unchanged.

```bash
cmake -E copy_directory Testing/Python/fixtures/standalone build/arithmetic
cd build/arithmetic
xbind init .
python -m pip install --no-build-isolation ./bindings
python -c "import arithmetic; print(arithmetic.interpolate(4.0))"
```

The last command prints **`9.0`**. If Clang reports errors in standard C++
headers, check the [libclang setup](docs/integration.md#configure-libclang).

## Integrate your library

Place `xbind.toml` beside your project's top-level `CMakeLists.txt`.
Here's the [configuration](Testing/Python/fixtures/standalone/xbind.toml) used above.

```toml
[library]
target = "Arithmetic"
include = ["public"]
headers = ["public/math.hpp"]

[bindings]
languages = ["python"]

[expose]
functions = ["sample::interpolate"]
```

1. Set `target` to your CMake target. Use paths relative to your project root.
2. List the `functions`, `classes` or `enums` to expose. For an overloaded function,
   include the signature, such as `sample::interpolate(double)`.
3. Run the following from your project root. Repeat after changing the configuration.

```bash
xbind init .
python -m pip install --no-build-isolation ./bindings
```

`xbind init` generates the packaging project in `bindings/`. Edit `xbind.toml`
to change it. By default, the Python package name comes from the lowercased
target name. Set `package` under `[python]` to choose another import name.

### Use an existing CMake build

To use the same TOML file without running `xbind init`, add these lines
after defining the target in your own `CMakeLists.txt`.

```cmake
find_package(XBind 0.1 REQUIRED)
xbind_add_bindings(Arithmetic CONFIG "${CMAKE_CURRENT_SOURCE_DIR}/xbind.toml")
```

Configure and build the Python module from your project root. Replace
`Arithmetic` with your target name in both the CMake file and the build command.

```bash
cmake -S . -B build/direct -DXBind_DIR="$(xbind cmake-dir)"
cmake --build build/direct --target Arithmetic_python
```

## Build packages

For the `xbind init` workflow, set `languages` under `[bindings]` and rerun
`xbind init .` after editing the list. For example, use `languages = ["python", "capi"]`
to build a Python wheel and a C library.

| Name | Output | Build requirements |
| --- | --- | --- |
| `python` | Python wheel | Python development headers and the `build` extra |
| `capi` | C headers and shared library | C++20 toolchain |
| `java` | JAR with native library | JDK 22+ or JDK 21 with preview enabled |
| `csharp` | .NET assembly and native library | .NET 8+ and Roslyn `csc` |
| `excel` | Native Excel add-in (`.xll`) | Windows, targeting the same architecture as Excel |

Build a Python wheel in `dist/` from the library root.

```bash
python -m pip wheel --no-build-isolation --no-deps ./bindings -w dist
```

To install the C library and headers in `dist/`, select `capi` at configure time.
For Java, C# or Excel, replace `capi` in all three commands with the matching
name from the table.

```bash
cmake -S bindings -B build -DCMAKE_BUILD_TYPE=Release -DBINDINGS_LANGUAGES=capi
cmake --build build --config Release --target Arithmetic_capi
cmake --install build --config Release --component capi --prefix dist
```

## Release checks

Save `build/xbind/api.json` with each release. In CI, compare the next build
against that saved file and list the languages you publish. A breaking change
exits with status 1 and identifies the affected declarations.

```bash
xbind check --model build/xbind/api.json --baseline released/api.json --languages capi
```

Rebuild dependent bindings with matching headers, compilers and flags.
Runtime checks can miss private layout changes in separately compiled libraries.
Test the packaged artifacts in a consumer project before publishing.

## API reference

`xbind docs` reads the build's `api.json` and writes one Markdown page per
language. Open `index.md` to look up a type or free function by its qualified
C++ name. Follow the links to see signatures, parameter descriptions and
examples. To document only the bindings you ship, select them with `--languages`.

```bash
xbind docs --model build/xbind/api.json --out build/docs
xbind docs --model build/xbind/api.json --languages python,java --out build/docs-python-java
```

## Documentation

- [Binding walkthrough](docs/binding-walkthrough.md) follows a C++ declaration through all five generators.
- [Shared binding pipeline](docs/binding-pipeline-overview.md) covers parsing, `api.json`, dependencies and incremental generation.
- [Python binding pipeline](docs/python-binding-pipeline.md) covers pybind11, native modules, packaging and `.pyi` stubs.
- [C binding pipeline](docs/c-binding-pipeline.md) covers the C ABI and native shared library.
- [Java binding pipeline](docs/java-binding-pipeline.md) covers generated classes and native C ABI calls.
- [C# binding pipeline](docs/csharp-binding-pipeline.md) covers generated assemblies and function pointers.
- [Excel binding pipeline](docs/excel-binding-pipeline.md) covers native XLL functions and handles.
- [Documentation generation](docs/documentation-generation-potential.md) covers the Markdown reference, language-specific comments and Python type stubs.
- [Integration guide](docs/integration.md) covers overloads, dependencies, packaging and upgrades.
- [Language guide](docs/languages.md) maps C++ types, exceptions and object lifetimes.
- [Annotation reference](docs/annotations.md) covers macros, matrix buffers and Excel object names.
- [Debugging guide](docs/debugging.md) shows how to step from Python into C++.
- [Development guide](docs/development.md) lists test commands, project layout and feature status.

[Report an issue](https://github.com/KhwarizmiAnalytix/XBind/issues) · [Migration plan](docs/xbind-plan.md)

## License

<!-- license:begin (managed by lint-tool license) -->
Dual licensed:

- **Free for noncommercial use**, including research, study and academic work, under [PolyForm-Noncommercial-1.0.0](LICENSE).
- **Commercial use requires a commercial licence** from XSigma: <licensing@xsigma.co.uk>.

Third-party material keeps its own licence.
<!-- license:end -->
