# Python binding pipeline

The Python backend uses pybind11 to generate native wrappers over C++.

```text
api.json
  -> Python backend
  -> generated pybind11 C++
  -> compiled native extension
  -> package import
  -> C++ implementation
```

Shared selection and parsing are described in
[the shared binding pipeline](binding-pipeline-overview.md).

## Generated files

Generate the Python backend with:

```bash
python -m xbind generate \
  --model build/xbind/api.json \
  --lang python \
  --out build/xbind/py
```

For the package `example.library`, the generator writes these source files
before compilation.

```text
build/xbind/py/
├── cpp/
│   ├── xbind_runtime.h
│   ├── xbind_casters.h
│   ├── module.cpp
│   └── <header-id>.cpp
└── python/
    └── example/
        └── library/
            ├── __init__.py
            ├── __init__.pyi
            └── py.typed
```

The Python backend implementation is under
[`src/xbind/backends/python`](../src/xbind/backends/python).
It uses Jinja templates from
[`templates`](../src/xbind/backends/python/templates).

## Generated C++ wrappers

The backend emits:

- A pybind11 module entry point
- One C++ source file per public header
- Enum registration
- Class and base-class registration
- Constructors
- Methods and operators
- Properties and fields
- Free functions
- Argument and result casters
- Exception mappings
- Shared-holder and ownership behavior
- Imported-module compatibility checks

The module registers types in dependency order:

1. Top-level enums
2. Imported module types
3. Local class objects
4. Base classes before derived classes
5. Nested enums
6. Constructors, methods and fields
7. Free functions

For example:

```cpp
py::class_<example::example_type, py::smart_holder>
```

binds a C++ class. Constructors use `py::init`; methods use the exact C++
member pointer or a generated forwarding lambda.

## Type conversion

Typical conversions include:

| C++ type | Python representation |
| --- | --- |
| `bool` | `bool` |
| `int`, `long` | `int` |
| `double` | `float` |
| `std::string` | `str` |
| `std::optional<T>` | `T` or `None` |
| `std::variant<A, B>` | `A` or `B` |
| `std::vector<T>` | `list[T]` |
| `std::shared_ptr<T>` | Python object wrapping a C++ shared pointer |

Types imported from another package use that package's registered pybind11
class. XBind does not create a duplicate Python class in the downstream
package.

## Compile the extension

CMake creates the native module with `pybind11_add_module`:

```cmake
pybind11_add_module(ExampleLibrary_python MODULE ...)
```

The target:

- Compiles all generated `.cpp` files
- Links the `ExampleLibrary` C++ target
- Links pybind11
- Builds `_examplelibrary.so` on Unix-like systems
- Builds `_examplelibrary.pyd` on Windows

The C++ library implementation is linked into the extension.

## Generate `__init__.py`

The generated package initializer:

- Imports dependency packages first
- Imports `_examplelibrary`
- Re-exports classes, functions and enums
- Defines `__all__`
- Applies handwritten Python extensions
- Adds runtime cleanup for C++ registries
- Implements supported list, keyword and pickle behavior

The package layout is:

```text
example/
└── library/
    ├── __init__.py
    ├── __init__.pyi
    ├── py.typed
    └── _examplelibrary*.so or _examplelibrary*.pyd
```

After compilation, CMake copies the generated package files next to the native
extension. A build-tree import can use:

```bash
PYTHONPATH=build/xbind/python python
```

## Python call flow

```python
import example.library as examplelibrary

value = examplelibrary.ExampleType().calculate(2.0)
```

The call follows:

```text
Python argument
  -> pybind11 caster
  -> generated C++ wrapper
  -> example::example_type::calculate()
  -> C++ result
  -> pybind11 result caster
  -> Python value
```

## Python extensions

Place handwritten Python additions in:

```text
bindings/extensions/python/
```

An extension should define `extend(cls)`:

```python
def extend(cls):
    cls.python_only_method = ...
```

The generated `__init__.py` applies extensions after import. Regenerating
wrappers preserves them.

C++ code can also be injected into a generated class at:

```text
bindings/extensions/python/<class>.cpp
```

using an `xsigma_extend_<class>` hook.

Neither kind of extension is in the API model, so the generated stub cannot
declare what it adds. Declare those members in
`bindings/extensions/python/<class>.pyi`; its lines go into the class body of
`__init__.pyi`:

```python
def diameter(self) -> float: ...
```

## Package a wheel

The generated `bindings/pyproject.toml` declares:

- Scikit-build-core as the build backend
- The `ExampleLibrary_python` CMake target
- The Python wheel install component
- Exact dependency package versions

Build or install with:

```bash
python -m pip wheel --no-build-isolation --no-deps ./bindings -w dist
python -m pip install --no-build-isolation ./bindings
```

The wheel contains `__init__.py`, `__init__.pyi`, `py.typed`, `api.json`,
the native extension and the linked C++ implementation. Separate dependency
packages provide imported types. Use the packaged model to
[generate the reference](documentation-generation-potential.md#generate-the-api-reference)
for that wheel.

## `.pyi` stubs

The package has an `__init__.pyi` and the PEP 561 marker `py.typed`, so mypy,
pyright and IDEs check and complete calls to the bindings. The stub is
generated from the API model with the same choices as the bindings: names,
properties, operators as special methods, constructors from text, keyword
constructors of plain structs, and nested classes and enums.

- Arguments accept what the converters accept: a date is
  `datetime.date | float` (an Excel serial), plus `str` when the C++ type
  parses text; a `std::vector` is any `Sequence`. Results are the types the
  converters return (`datetime.date`, `list`).
- A writable field or property whose setter accepts more than its getter
  returns is a property with a setter.
- Overloads of an override are in the order of the base class, as type
  checkers require.
- A method named like a Python keyword (`raise`) is bound, but only
  `getattr(obj, "raise")` reaches it, so the stub lists it as a comment.
- Defaults appear as `...`: C++ applies them.

The end-to-end tests check the stubs of the built packages with mypy's
`stubtest`. It reports only what a stub cannot say: pybind11's metaclass, the
marker of native enums, keyword names, and the constructor guards that take
`*args`.
