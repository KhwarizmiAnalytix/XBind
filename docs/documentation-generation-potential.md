# Documentation generation

XBind uses the build's `api.json` to generate a Markdown API reference,
comments in the bindings and Python type stubs. Run `xbind docs` for the
Markdown pages. The language generators produce the other files when
you build the bindings.

## What XBind knows

The C++ frontend reads Doxygen-style comments and stores them in `api.json` as:

- Brief description
- Main comment text
- Per-parameter descriptions
- Return description

The model also records qualified names, signatures, defaults, inheritance,
enum values, source locations, language restrictions and binding metadata.
See [`Doc` in the API model](../src/xbind/model/api.py), the
[comment parser](../src/xbind/model/docs.py), and the
[frontend comment capture](../src/xbind/frontend/parser.py).

## Generate the API reference

Run the first command for all available reference backends or the second
for Python and C only. Use separate output directories when switching
language sets. XBind updates the requested files and leaves other pages
in the directory untouched.

```bash
xbind docs --model build/xbind/api.json --out build/docs
xbind docs --model build/xbind/api.json --languages python,capi --out build/docs-python-c
```

The built-in language names are `python`, `java`, `csharp`, `capi` and
`excel`. For a library that uses types from another module, repeat
`--import path/to/api.json` for each dependency used by the build. Add
`-v` to list the output paths.

Open [`index.md`](../Testing/Python/golden/docs/index.md) to find a type
or free function by its qualified C++ name. Functions in different namespaces
have separate rows, even when they share a short name. The value types table
shows how the bindings represent classes marked `VALUE`.

Each language page describes loading the library, object lifetimes and error
handling. Follow a type link for its constructors, methods and fields. The
Python, Java and C# pages list the [standard exception mappings](../src/xbind/model/lowering.py).
Python signatures show `= ...` for optional arguments and the parameter
tables include the C++ defaults when available. The Excel page lists
omissions reported by the Excel planner and their reasons.

## Python typing

The [Python generator](../src/xbind/backends/python/stubs.py) writes
`__init__.pyi` and the PEP 561 marker `py.typed` beside `__init__.py`.
The stub describes accepted inputs and returned values separately. For
example, a vector parameter accepts a sequence and a vector result is a list.
The Markdown pages use shorter type names and describe conversions in prose.

Members added by hand-written extensions are outside the C++ model. Declare
their types in `bindings/extensions/python/<class>.pyi` as described in the
[Python binding guide](python-binding-pipeline.md). Those declarations extend
the package stub. They do not add entries to the Markdown reference.

## How to check for drift

Regenerate the pages from the same build or packaged model that you ship.
Compare the output in a fresh directory with the reference you intend to
publish. For XBind itself, the [development guide](development.md#run-the-checks)
shows how to compare the demo pages and Python stubs with their stored
snapshots and how to refresh them after an intentional change.

## Backend support

Each backend describes its own language through an optional
`reference(module, index, options)` method that returns a
[`Reference`](../src/xbind/reference.py). The method uses the backend's own
naming, overload and type code. In Java and C#, for example, the generated
classes and the reference get the same constructor groups and the same free
functions from shared methods. A third-party backend can offer a reference the
same way, and `xbind docs --languages` then accepts it. The
[golden pages](../Testing/Python/golden/docs/index.md) for the demo library
show the output.

The pages are plain Markdown with HTML anchors, ready for an existing site tool
such as MkDocs or a repository's own documentation.

## Documentation inside the generated code

| Target | Current output | Current limitation |
| --- | --- | --- |
| Python | Runtime docstrings and type descriptions in `__init__.pyi` | Extension members need their own stub declarations |
| C | Brief comments in the generated C header | Parameter documentation only in `xbind docs` |
| Java | Javadoc comments in generated Java source | The JAR build does not generate a Javadoc site or package sources |
| C# | XML documentation comments in generated C# source | The compiler invocation does not emit a separate XML documentation file |
| Excel | Function Wizard descriptions and parameter help from comments | The same help text is in the Excel page of `xbind docs` |

These features are implemented in the [Python backend](../src/xbind/backends/python/__init__.py),
[C API backend](../src/xbind/backends/capi/__init__.py),
[Java backend](../src/xbind/backends/java/__init__.py),
[C# backend](../src/xbind/backends/csharp/__init__.py), and
[Excel backend](../src/xbind/backends/excel/__init__.py).

## Not done yet

- A CMake target that runs `xbind docs` next to `xbind_add_bindings()`.
- Language-native documentation in the packages: a Javadoc step, a C# XML
  documentation file, parameter descriptions in the C header.
- An opt-in validator that warns when exposed classes, functions or parameters
  have no description. XBind already supports validator plugins; see
  [`plugins.py`](../src/xbind/plugins.py).

## Limitations of the comment model

The comment model is intentionally small. It handles common Doxygen tags such
as `@brief`, `@param`, and `@return`, and turns exception, note, warning,
precondition and postcondition text into plain text. It does not preserve a
rich structured representation of examples, deprecation metadata,
cross-references or formatting. Some unrecognized tags are flattened into
plain text. See the [comment parser](../src/xbind/model/docs.py).

The reference can describe only what the C++ comments and the API model
provide. It cannot replace tutorials, usage rationale, migration guidance or
other conceptual documentation that is not in the model.
