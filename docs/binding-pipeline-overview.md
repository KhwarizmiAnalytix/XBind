# Shared binding pipeline

All XBind language backends start from the same C++ API model.

```text
C++ public headers
  -> libclang parsing
  -> api.json
  -> selected language backend
  -> generated source or native wrappers
  -> compiled language package
```

The C++ implementation remains in the library's source and header files.
The binding layer converts arguments and results across the language boundary;
it does not reimplement library calculations.

## 1. Configure an API

Use `xbind.toml` or C++ annotations to select declarations.

```toml
[library]
target = "ExampleLibrary"
prefix = "EXAMPLELIBRARY"
namespace = "example"
include = ["include"]

[bindings]
languages = ["python", "capi", "java", "csharp", "excel"]

[python]
package = "example.library"

[dependencies]
"example.core" = "1.0.0"
"example.types" = "1.0.0"
```

C++ annotation macros can instead expose declarations:

```cpp
class EXAMPLELIBRARY_EXPOSE example_type
{
public:
    example_type();
    double value() const;
};
```

Under normal compilation, the macro expands to nothing. During XBind parsing,
it becomes a Clang annotation that XBind recognizes.

For an exposed class, XBind reads eligible public constructors, methods,
fields, operators, nested enums and bases. Private fields and declarations
marked hidden stay out of the model.

## 2. Import dependency models

If a library reuses types from another library, list that library under
`[dependencies]` or pass its API model or package to CMake.

XBind does not bind imported types again. Instead, it loads the dependency's
`api.json` and keeps it as the source of truth for those types.

In a CMake build:

```cmake
xbind_add_bindings(
  ExampleLibrary
  PREFIX EXAMPLELIBRARY
  NAMESPACE example
  PACKAGE example.library
  INCLUDE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/include"
  IMPORTS
    /path/to/example-core/api.json
    /path/to/example-types/api.json
  LANGUAGES
    python
    capi
    java
    csharp
    excel
)
```

Imported types must be ABI-compatible with the build that consumes them.

## 3. Parse headers

The CMake custom command first collects the target's:

- Include directories
- Compile definitions
- Compiler options
- C++ standard
- Public headers
- Dependency API models

It then runs libclang approximately as:

```bash
python -m xbind parse \
  --module=ExampleLibrary \
  --prefix=EXAMPLELIBRARY \
  --namespace=example \
  --package=example.library \
  --include-dir=/path/to/include \
  --languages=python,capi,java,csharp,excel \
  --import=/path/to/example-core/api.json \
  --import=/path/to/example-types/api.json \
  --out=/path/to/build/xbind/api.json
```

The parser:

1. Discovers annotated or TOML-selected declarations
2. Walks the libclang AST
3. Resolves C++ parameter and return types
4. Resolves inheritance and nested types
5. Loads imported API models
6. Creates overload names and default-argument variants
7. Validates the model for the selected languages
8. Writes `api.json`

Validation errors do not overwrite the previous model.

Build the model with:

```bash
cmake --build build --target ExampleLibrary_bindings_model
```

Its usual build-tree location is:

```text
<build-directory>/xbind/api.json
```

## 4. Inspect `api.json`

`api.json` is the intermediate model shared by every backend.

It records declarations including:

- C++ qualified names
- Header and source location
- Exposed names
- Constructors and methods
- Parameter names and types
- Default arguments
- Return types
- Fields
- Base classes
- Nullability
- Mutability
- Imported package names
- Build ABI/layout metadata

For a declaration:

```cpp
example::example_type::calculate(double)
```

search for `example::example_type`, then inspect the class's `methods` entry
for `calculate`.

`api.json` is a portable API description, not a generated implementation.

## 5. Generate a language backend

CMake can invoke a backend explicitly:

```bash
python -m xbind generate \
  --model <build>/xbind/api.json \
  --lang python \
  --out <build>/xbind/py
```

Replace `python` with `capi`, `java`, `csharp` or `excel`.

The generator loads `api.json`, loads imported API models and writes language
source into the build tree.

| Language | Generated implementation | Built artifact |
| --- | --- | --- |
| Python | pybind11 C++ sources, `__init__.py`, `__init__.pyi` and `py.typed` | Python package with `_examplelibrary*.so` or `.pyd` |
| C | C declarations and guarded C++ implementation | `examplelibrary_capi` shared library |
| Java | Java classes plus native C ABI calls | JAR plus platform native library |
| C# | C# classes plus C ABI function pointers | Assembly plus platform native library |
| Excel | XLL registration and native wrappers | Windows `.xll` add-in |

Each backend has a dedicated pipeline document:

- [Python](python-binding-pipeline.md)
- [C](c-binding-pipeline.md)
- [Java](java-binding-pipeline.md)
- [C#](csharp-binding-pipeline.md)
- [Excel](excel-binding-pipeline.md)

To generate a [Markdown API reference](documentation-generation-potential.md)
from the same model, run `python -m xbind docs --model build/xbind/api.json --out build/docs`.
This is a separate step from compiling the bindings.

## 6. Incremental rebuild behavior

The model custom command depends on:

- Public headers
- CMake compiler settings
- `xbind.toml`
- XBind generator files
- Imported API models

The language generation custom command additionally depends on:

- `api.json`
- Imported API models
- Handwritten extension files
- Template or license files

Generated files are rewritten only when their content changes. A header or
TOML change reparses and regenerates the model and affected backend sources.
