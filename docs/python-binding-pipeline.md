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
  --model <build>/xbind/api.json \
  --lang python \
  --out <build>/xbind/py
```

A build contains:

```text
<build>/xbind/py/
├── cpp/
│   ├── xbind_runtime.h
│   ├── xbind_casters.h
│   ├── module.cpp
│   └── <header-id>.cpp
└── python/
    └── example/
        └── library/
            ├── __init__.py
            └── _examplelibrary*.so or _examplelibrary*.pyd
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
    └── _examplelibrary.so
```

After compilation, CMake copies the generated package files next to the native
extension. A build-tree import can use:

```bash
PYTHONPATH=<build>/xbind/python python
```

## Python call flow

```python
import example.library as examplelibrary

value = examplelibrary.example_type().calculate(2.0)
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

The wheel contains `__init__.py`, the native extension and the linked C++
implementation. Separate dependency packages provide imported types.

## `.pyi` stubs

XBind does not currently generate `.pyi` stub files.

The generated package contains runtime classes and docstrings, but no
`__init__.pyi`. IDE and static-type support requires a future stub generator
or a separately maintained stub package.
