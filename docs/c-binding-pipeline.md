# C binding pipeline

The C backend exposes C++ declarations through a stable C ABI. Java and C#
reuse this backend.

```text
api.json
  -> C API plan
  -> generated C header
  -> guarded C++ implementation
  -> examplelibrary_capi shared library
  -> C caller
```

Shared parsing and generation behavior are described in
[the shared binding pipeline](binding-pipeline-overview.md).

## Generate the C API

```bash
python -m xbind generate \
  --model <build>/xbind/api.json \
  --lang capi \
  --out <build>/xbind/c
```

Generated files are normally:

```text
<build>/xbind/c/
├── include/
│   └── examplelibrary_capi.h
└── cpp/
    ├── examplelibrary_capi.cpp
    └── xsigma_capi_runtime.h
```

CMake also creates:

```text
<build>/xbind/capi/
├── libexamplelibrary_capi.so
├── libexamplelibrary_capi.dylib
└── examplelibrary_capi.dll
```

The C implementation is guarded by `extern "C"`.

## C API representation

Objects are not usually returned by C++ reference or pointer directly.
The C ABI uses opaque handles:

```c
examplelibrary_example_type* handle =
    examplelibrary_example_type_new();

double result =
    examplelibrary_example_type_calculate(handle, 2.0);

examplelibrary_release(handle);
```

Exact symbol names include the class or function name and overload suffix.
Search the generated header and implementation by the C++ qualified name or
the exposed C symbol.

Functions return status codes and use output parameters when necessary.
Containers and strings use the C ABI buffer conventions generated alongside
the declarations.

## Generated C header

The header contains:

- Status constants
- Opaque object handles
- Constructor and destructor symbols
- Function and method declarations
- Enum values
- Callback types
- Buffer and allocation types

The C header is public and can be installed independently:

```cmake
cmake --install build --component capi --prefix dist
```

## Generated C++ implementation

The C++ implementation:

1. Retranslates C handles to C++ objects
2. Unpacks C strings and buffers
3. Calls the C++ implementation
4. Writes scalar or buffer results
5. Translates C++ exceptions to C status codes
6. Releases temporary objects when needed

The native C API library links the C++ library as an implementation detail.

## Call flow

```text
C caller
  -> generated C function
  -> handle validation
  -> C++ argument unpacking
  -> C++ library implementation
  -> C++ result conversion
  -> C return code/output parameter
```

## Lifetimes

Every handle has ownership rules documented by the generated API and enforced
by release functions or language runtimes.

Rules include:

- Constructed handles must be released
- Borrowed handles remain valid only for the documented call scope
- Const objects reject mutating calls
- Overrides receive valid object references only during the override call
- Shared library versions must be ABI-compatible

## CMake target

CMake creates:

```text
ExampleLibrary_capi
```

This target:

- Compiles the generated C ABI C++ implementation
- Links `ExampleLibrary`
- Exports a shared C library
- Produces C headers
- Copies dependent shared libraries when needed

For Java and C#, CMake builds this target automatically when selected.
