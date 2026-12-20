# Documentation generation potential

XBind already captures enough API metadata to generate useful reference
documentation, but it does not currently have a dedicated documentation
generator or a published documentation-site build.

## What XBind already knows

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

`api.json` is therefore a strong source for a generated API reference. A
documentation generator could consume it directly without reparsing C++.

## Documentation generated today

| Target | Current output | Current limitation |
| --- | --- | --- |
| Python | Runtime docstrings, including parameter and return descriptions | No `.pyi` files |
| C | Brief comments in the generated C header | Does not include full parameter documentation |
| Java | Javadoc comments in generated Java source | The current JAR build compiles classes; it does not generate a Javadoc site or package sources |
| C# | XML documentation comments in generated C# source | The current compiler invocation does not emit a separate XML documentation file |
| Excel | Function Wizard descriptions and parameter help from comments | Formula help, not a browsable API reference |

These features are implemented in the [Python backend](../src/xbind/backends/python/__init__.py),
[C API backend](../src/xbind/backends/capi/__init__.py),
[Java backend](../src/xbind/backends/java/__init__.py),
[C# backend](../src/xbind/backends/csharp/__init__.py), and
[Excel backend](../src/xbind/backends/excel/__init__.py).

## Possible additions

### 1. Language-neutral API reference

Generate Markdown or HTML from `api.json`, with pages or sections for:

- Classes, constructors, methods and fields
- Free functions and overloads
- Enums and enum values
- Signatures, defaults, parameter descriptions and return descriptions
- Inheritance and links to imported dependencies
- Source locations and version information

This would provide a browsable reference without duplicating C++ declarations
or maintaining language-specific documentation by hand.

### 2. Python typing stubs

Generate `.pyi` declarations from the model's signatures, defaults, overloads
and docstrings. Model-based stubs should be more predictable than inferring
types from a compiled extension. Stubs are currently listed as not started in
the [development status](development.md).

### 3. Distribute language-native documentation

- Add an optional Javadoc-generation step and package its output.
- Emit and install a C# XML documentation file.
- Include parameter-level descriptions in generated C API headers.

### 4. Documentation quality checks

Add an opt-in validator that warns when exposed classes, functions, or
parameters have no useful description. XBind already supports validator
plugins; see [`plugins.py`](../src/xbind/plugins.py).

## Limitations of the current comment model

The comment model is intentionally small. It handles common Doxygen tags such
as `@brief`, `@param`, and `@return`, and turns exception, note, warning,
precondition and postcondition text into plain text. It does not preserve a
rich structured representation of examples, deprecation metadata,
cross-references or formatting. Some unrecognized tags are flattened into
plain text. See the [comment parser](../src/xbind/model/docs.py).

Generated reference pages can describe only what the C++ comments and API
model provide. They cannot replace tutorials, usage rationale, migration
guidance or other conceptual documentation that is not present in the model.

## Suggested direction

Treat documentation as a generated artifact rather than another binding
language. A command such as:

```bash
xbind docs --model build/xbind/api.json --format markdown --out build/docs
```

could generate Markdown pages for publication by an existing site tool.
Keep the current language-specific docstrings and comments; the new output
would add a browsable reference.

A custom backend plugin could prototype this, but a dedicated `xbind docs`
command is a clearer long-term interface because documentation is an output
format, not a runtime binding language.
