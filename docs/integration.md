# XBind integration guide

Start with the [working example](../README.md#quick-start). This guide covers
[API selection](#select-an-api), [packaging](#package-a-library),
[compatibility checks](#check-api-compatibility) and [extensions](#extending).

## Configure libclang

Run `xbind info` to see which library and resource directory XBind selected.
If Clang reports errors inside standard headers, check that libclang supports
your system's C++ standard library. On macOS, try `brew install llvm`.

XBind first checks `--libclang` or `XBIND_LIBCLANG`, then looks for a system
LLVM installation with `llvm-config`, Homebrew, Xcode, `/usr/lib/llvm-*` or
`C:\Program Files\LLVM`. It falls back to the bundled libclang wheel.
Use `XBIND_RESOURCE_DIR` to override Clang's resource directory.

## Select an API

### External TOML

Suppose the CMake target `Numerical` exposes the following declarations
in `public/interpolation.hpp`.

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

Place this `xbind.toml` in the project root to select the class and only the `double` overload.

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

For a complete CMake project, see the [Arithmetic example](../Testing/Python/fixtures/standalone).

### Customize Excel object names

Choose the text Excel displays for each handle class in `xbind.toml`. For a
`calendar` whose `to_string() const` returns `"LDN"`, this template produces
`Calendar[LDN].12:35:24-7` at 12:35:24 when the add-in assigns index 7.

```toml
[annotations]
calendar = ["excel_handle=Calendar[{to_string}].{time}"]
```

Remove `.{time}` for `Calendar[LDN]-7`. XBind always appends the index.
Rebuild the add-in after editing the template. See
[Excel object names](annotations.md#excel-object-names) for more layouts and method requirements.

### C++ annotations

1. Add the [macro block](annotations.md#macro-block) to the library's export header.
2. Annotate the declarations you want to expose.

   ```cpp
   class EXAMPLECORE_EXPOSE EXAMPLECORE_VALUE(ymd) date { ... };          // -> datetime.date
   class EXAMPLECORE_EXPOSE EXAMPLECORE_EXTENSIBLE calendar { ... };       // subclassable from Python
   class EXAMPLECORE_EXPOSE day_count_fraction final { ... };          // every public member bound
   ```

3. Enable optional bindings in `CMakeLists.txt`.

   ```cmake
   option(EXAMPLECORE_ENABLE_BINDINGS "Generate language bindings" OFF)
   if(EXAMPLECORE_ENABLE_BINDINGS)
     find_package(XBind 0.1 REQUIRED)  # -DXBind_DIR=$(xbind cmake-dir)
     xbind_add_bindings(ExampleCore
       PREFIX    EXAMPLECORE
       NAMESPACE examplecore
       PACKAGE   example.core
       LANGUAGES python)
   endif()
   message("  Bindings            : ${EXAMPLECORE_ENABLE_BINDINGS}")
   ```

   The build writes `api.json` and the generated sources to `<build>/xbind/` and
   builds `<build>/xbind/python/example/core/`. A header change regenerates
   them, and a member that uses a type the bindings can't represent fails the build
   with a suggested annotation.

   ```
   day_count_fraction/day_count_fraction.h:45: error: examplecore::day_count_fraction::fraction uses day_count_context, which is not exposed
     fix: mark examplecore::day_count_context EXAMPLECORE_EXPOSE or EXAMPLECORE_HIDE the member
   ```

## Upgrade to XBind

Install `xbind` in a fresh environment. Use `bindings/xbind.toml` or a single
`xbind.toml` at the project root. Retain the explicit Python package name if
consumers already import it. Run `xbind init <repo>` to refresh generated files.
Review existing packaging files before using `--force` to replace them.

Use `python -m xbind` or the `xbind` command, `find_package(XBind)` and the
`xbind_add_*` CMake functions. Generated Java code uses `io.xbind` and C# uses
`XBind`. Build settings use the `XBIND_` prefix. The C++ annotation strings
and native C ABI symbol prefixes are unchanged.

**Regenerate and rebuild dependent bindings together.** C ABI version 3 and the
Python import checks use new build identities for class layouts, compiler settings
and imported models. These checks detect many mismatches, including reordered
public fields in standard-layout classes. They cannot verify every private layout
change in a separately compiled binary without matching headers and flags.

## Package a library

Keep one `xbind.toml` in the project root or in `bindings/`. Run `xbind init .`
from the project root to refresh the generated CMake project, Python packaging
files and Java POM for the selected languages. Older configurations can use the
top-level `languages` key. Define the language list in only one place.

```toml
[bindings]
languages = ["python", "capi", "java", "csharp", "excel"]
```

For example, build a Python wheel and a Java archive for the `ExampleCore` target.

```bash
xbind init .
python -m pip wheel --no-build-isolation --no-deps ./bindings -w dist
cmake -S bindings -B build -DCMAKE_BUILD_TYPE=Release -DBINDINGS_LANGUAGES=java
cmake --build build --config Release --target ExampleCore_java
cmake --install build --config Release --component java --prefix dist
```

### Share types across libraries

List each library whose types you reuse under `[dependencies]` with its exact
package version. The wheel build looks for the installed Python package.
If you supply files directly, pass the matching CMake options.

| Dependency | CMake option |
| --- | --- |
| API model | `-DBINDINGS_IMPORTS=<examplecore.api.json>` |
| Java archive | `-DBINDINGS_IMPORT_JARS=<examplecore.jar>` |
| C# assembly | `-DBINDINGS_IMPORT_ASSEMBLIES=<ExampleCore.dll>` |

Installing the `java` or `csharp` component includes its API model.
Build both libraries with matching headers, compilers and flags. Python,
Java and C# check for mismatches when loading packages.

XBind passes private compile definitions to the bindings. On Windows, set
the export macro through the CMake target's `DEFINE_SYMBOL` property.

```cmake
set_target_properties(ExampleCore PROPERTIES DEFINE_SYMBOL EXAMPLECORE_BUILDING_DLL)
```

Setting the export macro with `target_compile_definitions(... PRIVATE ...)`
can cause the bindings to export the library's symbols and lead to incompatible
build identities in downstream packages.

By default, packages link their own copies of the C++ library. Each copy
has independent global state. To share registries, set `shared = true` under
`[library]` in the library and its consumers. When repairing a downstream
Linux wheel, exclude the shared library with `auditwheel repair --exclude 'lib<name>.so*'`.

To step from Python into C++, follow the [debugging guide](debugging.md).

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
xbind merge-jars linux/examplecore.jar macos/examplecore.jar windows/examplecore.jar --out dist/examplecore.jar
```

The command checks that classes and manifests match byte for byte and rejects
overlapping platforms. It preserves the runtime's `native/<os>-<arch>/` layout.
The generated `bindings/pom.xml` is installed by the Java component. The group
is the parent package and the artifact name is the Python distribution name
(for example, `example:example-core`). Dependencies follow the same rule.

### Add a project notice

Put the project's plain UTF-8 notice in `bindings/license-header.txt` before configuring
the generated packaging project. With a custom CMake project, pass
`LICENSE_HEADER <file>` to `xbind_add_bindings()`. The CLI equivalent is
`xbind generate ... --license-header <file>`. Omit comment markers.
The generator adds them and keeps its generated-file notice. Runtime files and
handwritten extensions keep their existing headers. No license is inferred.

[docs/languages.md](languages.md) describes what the C++ API looks like in each language.

## Command line

For the Arithmetic example, CMake passes the target's compile settings to XBind.
To run the parser directly, supply the same definitions from the project root.

```bash
xbind parse --config xbind.toml -DFACTOR=2 -DOFFSET=1 --out api.json
xbind check --model api.json
xbind generate --model api.json --lang python --out build/bindings
```

For a project with annotated headers, specify the module and macro prefix directly.

```bash
xbind parse    --module ExampleCore --prefix EXAMPLECORE --namespace examplecore \
                     --package example.core --include-dir include --out api.json
xbind check    --model api.json             # schema + binding rules
xbind check    --model api.json --baseline released/api.json --languages python,java
xbind generate --model api.json --lang python --out build/bindings
xbind outputs  --lang python --module ExampleCore --include-dir include
```

Add `--check` to the parse command in CI to fail if the committed model is stale.
Compiler flags come from `--flags-file` (what CMake writes from the target's include
directories and definitions), `--compile-commands`, or `-I` / `-D`.

CMake tracks headers included indirectly, even outside the selected public set.
For other build tools, add `--depfile api.json.d` to the parse command to write
a Make-style dependency file alongside the model.

### Check API compatibility

Keep a copy of the released `api.json` for each library. Pass it as `--baseline` when
checking a new model from that library. The command exits with status 1 for a breaking
change and prints the affected declarations. Use `--languages` to select the published
bindings. The default is Python.

The comparison checks declared overloads, parameter names where callers can use them,
defaults, nullability, return types, fields, enum values, base classes and required
overrides. For C ABI, Java and C# it also compares generated C symbols, including
overloads for default arguments and names derived from the module namespace.
It accepts ordinary additions and ignores documentation, line numbers and
build fingerprints. It compares declarations conservatively, so replacing an overload
with a longer signature can be flagged even if the new parameter has a default.
Keep the runtime ABI checks and consumer tests for binary layout, overload resolution,
handwritten extensions and observable behaviour.

## Extending

| Extension | Where |
|---|---|
| Methods added to a generated Python class | `bindings/extensions/python/<class>.py` defining `extend(cls)` |
| Their types, for type checkers | `bindings/extensions/python/<class>.pyi`: declarations put into the class in `__init__.pyi` |
| Methods added to a generated Java class | `bindings/extensions/java/<Class>Extension.java`, an interface with default methods that the class then implements |
| C++ code added to a generated Python class | `bindings/extensions/python/<class>.cpp` defining `void xsigma_extend_<class>(pybind11::module_&, pybind11::handle)` |
| Template overrides (discouraged, warns) | `bindings/templates/python/<template>.j2` |
| Methods added to a generated C# class | `bindings/extensions/csharp/<Class>.cs`, a `partial class` in the namespace of the generated one |
| New backend, value kind, validator | a pip package with an entry point in `xbind.backends`, `.value_kinds` or `.validators` |
