# Excel binding pipeline

The Excel backend generates a native `.xll` add-in. It does not call the Python
module or use COM wrappers.

```text
api.json
  -> Excel type plan
  -> generated XLL C++
  -> native add-in
  -> Excel worksheet formula
```

Shared parsing is described in [the shared binding pipeline](binding-pipeline-overview.md).

## Requirements

Excel bindings require:

- Windows
- Excel with the same architecture as the add-in
- A 64-bit build for 64-bit Excel
- A 32-bit build for 32-bit Excel
- Static C++ libraries

A build tree produces one architecture. Build twice when both Excel widths are
required.

## Generate the XLL

```bash
python -m xbind generate \
  --model <build>/xbind/api.json \
  --lang excel \
  --out <build>/xbind/xl
```

The generator writes native registration and wrapper C++ sources:

```text
<build>/xbind/xl/
└── cpp/
    └── examplelibrary_xll.cpp
```

CMake creates:

```text
examplelibrary.xll
```

The macro prefix is configurable through the `excel.prefix` setting or
`EXCEL_PREFIX`.

## Worksheet functions

Functions follow this shape:

```text
PREFIX.CLASS.METHOD
PREFIX.FUNCTION
```

For example:

```text
=EXAMPLE.EXAMPLETYPE.NEW(...)
=EXAMPLE.EXAMPLETYPE.CALCULATE(A1, 2.0)
```

The first argument of a method is normally the cell holding the object handle.
An inherited method is registered under the base class name.

## Object handles

Excel objects belong to the cells that create them.

```text
A1: =EXAMPLE.EXAMPLETYPE.NEW()
A2: =EXAMPLE.EXAMPLETYPE.CALCULATE(A1,2.0)
```

The default handle text looks like:

```text
example_type:k3x9q0-7
```

The label identifies the object type, the middle component identifies the Excel
session and the final number distinguishes handles in that session.

Handles can be customized with `excel_handle` annotations or `xbind.toml`
templates.

Handles do not necessarily survive as values after copying, reopening or
recalculating a workbook. Text that is saved from a handle is not sufficient
for later use unless a `from_string` factory is available.

## From-string objects

If a C++ class has a public static `from_string(text)` that creates it, Excel
can accept literal text directly:

```text
=EXAMPLE.EXAMPLETYPE.CALCULATE_TEXT("text")
```

This also allows `.NEW` to construct through a text factory.

Literal text is parsed for each formula calculation. Objects made this way live
for the call unless the formula stores a normal handle.

## `.NEW`, `.MAKE` and methods

The generated Excel API has these constructor forms:

- `.NEW`: calls a public constructor or `from_string`
- `.MAKE`: constructs a plain struct from pairs of field names and values
- Class methods: registered under the class name
- Inherited methods: registered under the base class name
- Free functions: registered under the module prefix

Functions that only mutate an object are excluded when Excel cannot cause every
dependent cell to recalculate correctly.

## Errors

Excel represents failures with `#VALUE!`, `#N/A`, or the appropriate generated
error type.

After an error:

```text
=PREFIX.LASTERROR()
```

returns the reason for the last error.

Loading an add-in also opens an optional log window showing:

- Add-in load state
- Formula errors
- C++ library logs
- Native object lifecycle events

Use `PREFIX.SHOWLOG()` to reopen the log window.

## Dates and vectors

Excel dates use the Excel serial date system, matching the Python and C++ date
caster behavior:

- 1 is 1900-01-01
- Serial 60 is rejected because 1900-02-29 did not exist
- Date results can be formatted as Excel dates

Vectors are accepted as rows or columns and are returned as columns or tables
where a C++ API naturally represents a table.

## Add-in isolation

Objects belong to the add-in that creates them. A handle created by one add-in
cannot be passed to another add-in.

Excel add-ins remain static: a 32-bit or 64-bit `.xll` is a single native
add-in file and cannot package independently built shared C++ libraries.

## 32-bit and 64-bit builds

Build one architecture per build tree:

```bash
cmake -S . -B build-x64 \
  -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_COMPILER=clang-cl

cmake -S . -B build-x86 \
  -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_COMPILER=clang-cl \
  -DCMAKE_CXX_COMPILER_TARGET=i686-pc-windows-msvc
```

After building, install components separately:

```text
64-bit add-in -> excel/
32-bit add-in -> excel/x86/
```

Only the add-in of the matching Excel architecture can be loaded.
