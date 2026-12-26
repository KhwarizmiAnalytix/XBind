# C# binding pipeline

The C# backend uses XBind's C ABI through generated function pointers.

```text
api.json
  -> C ABI model
  -> C ABI shared library
  -> generated C# classes
  -> .NET assembly
  -> C# caller
```

The C ABI is described in [the C binding pipeline](c-binding-pipeline.md).
Shared parsing is described in [the shared binding pipeline](binding-pipeline-overview.md).

## Requirements

C# bindings require:

- .NET 8 or later
- C# 9 or later
- An unsafe-code-capable compiler
- A native C ABI library built for the same platform

.NET Framework is not supported.

## Generate C# bindings

```bash
python -m xbind generate \
  --model <build>/xbind/api.json \
  --lang csharp \
  --out <build>/xbind/cs
```

Generated sources resemble:

```text
<build>/xbind/cs/
└── src/
    └── Example/
        └── Library/
            ├── ExampleLibrary.cs
            └── ExampleType.cs
```

The assembly is linked to the native C ABI library at runtime.

## Native calls

Generated C# classes use function pointers instead of `DllImport`.

The call path is:

```text
C# object
  -> generated C# method
  -> native C ABI function pointer
  -> C ABI handle lookup
  -> C++ library implementation
  -> C ABI result
  -> C# result
```

Object handles are retained until `Dispose()` closes them.

## Generated C# types

Typical mappings:

| C++ type | C# type |
| --- | --- |
| `bool` | `bool` |
| integer types | `int` or `long` |
| `double` | `double` |
| `std::string` | `string` |
| enum | C# `enum` |
| optional | nullable object |
| variant | `object` |
| vector | array or `List<T>` |
| exposed class | C# class |

Methods and enum names use Pascal case. A final underscore is added if a
generated name conflicts with a C# keyword or `object` member.

The complete mapping is in [the language guide](languages.md).

## Classes and inheritance

Generated classes are `partial`, allowing handwritten additions:

```text
bindings/extensions/csharp/<Class>.cs
```

Each class derives from its first exposed C++ base.
Additional bases are exposed through `AsX()` methods.

For extensible C++ classes, C# classes can override virtual methods.
Callbacks are delivered through the C ABI.

Example:

```csharp
using Example.Library;

using var value = new ExampleType();
double result = value.Calculate(2.0);
```

## Native library discovery

The runtime looks for the native library in:

1. `XBIND_LIBRARY_PATH`
2. Beside the assembly
3. In `runtimes/<rid>/native`
4. In the application directory

Dependent shared libraries are loaded from the generated
`<prefix>_capi.libraries` manifest next to the native library.

## Exceptions and disposal

C++ exceptions become C# exceptions through the C ABI bridge.
Native callback exceptions are reported as `XBind.NativeException` where the
C++ call has returned to another thread.

`Dispose()` rejects new calls immediately. Active calls retain native handles
until the call returns.

## Packaging

Build the C# assembly and native library with CMake:

```bash
cmake -S bindings -B build \
  -DCMAKE_BUILD_TYPE=Release \
  -DBINDINGS_LANGUAGES=csharp
cmake --build build --target ExampleLibrary_csharp
```

Keep the assembly and native library together. Build for each required runtime
identifier and retain matching C++ headers, compiler settings and dependency
versions.
