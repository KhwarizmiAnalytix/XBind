# XBind migration plan

**First release goal** — Install XBind from a wheel in a clean environment and bind an unrelated C++ library without a KhwarizmiAnalytix checkout, credentials, naming conventions or build tools. Support two ways to select the API. Keep the existing C++ annotation macros and add an external TOML file for unmodified headers.

## Implementation status

The repository is now [XBind](https://github.com/KhwarizmiAnalytix/XBind). The
[standalone test](../Testing/Python/e2e/check_wheel.py) installs a consumer outside
the source tree using the installed wheel. The CLI, Python package and CMake configuration use the XBind name. The [selection tests](../Testing/Python/test_selection.py) compare
the API from annotations, TOML and mixed input. The native and managed runtime tests
cover reordered fields, callbacks and concurrent close. See [migration instructions](integration.md#upgrade-to-xbind)
before rebuilding existing bindings. Publication and Linux/macOS verification remain
release tasks.

## Review baseline and decisions

| Area | At `a3ab6a0` and in the working tree | Decision |
|---|---|---|
| Reuse | libclang, `api.json`, plugins and five backends already exist. CMake accepts arbitrary targets. | Keep one parser and one model. Treat existing libraries as consumers. |
| Independence | [Project inference](../src/xbind/project/__init__.py) defaults to `example.<target>`. [Excel test discovery](../src/xbind/cmake/XBind.cmake) relies on checkout paths. A disabled lint workflow references the organization. | Use neutral defaults, ship test helpers and run self-contained CI. |
| API selection | [Discovery](../src/xbind/frontend/headers.py) and [parsing](../src/xbind/frontend/parser.py) support annotation macros. Existing TOML configures packaging. | Keep macros as a first-class interface. Add TOML selection without requiring macros. |
| Packaging | Wheel builds, JAR merging, Maven metadata and project license headers landed in `a3ab6a0`. | Test clean installs and distribution on Windows, Linux and macOS. |
| Correctness | Local changes pass Ruff 0.17.8, mypy 2.5.0 and 29 Java/C# tests. Handle leases are uncommitted and concurrent disposal remains untested. Split target flags and same-size layout changes remain unresolved. | Finish the safety work before release. |

## Delivery order

1. **Make the installation standalone.** Derive package names from the target unless explicitly configured. Accept explicit header roots, target and namespace without requiring `include/`, an export macro or a matching CMake project name. Move project-specific examples and checks out of the default path. Test the installed wheel outside the source tree.
2. **Use XBind consistently.** Use `xbind` for the CLI and Python package, `find_package(XBind)` for CMake and `xbind.toml` for configuration. Preserve existing library package identities, annotation strings and native C symbols.
3. **Add TOML selection alongside existing macros.** Resolve both to the same Clang declarations before building `api.json`. Use qualified names and signatures for overloads. Allow either input alone or both together. Merge identical rules and report conflicting, missing or ambiguous selections with source locations. Keep adapters as ordinary C++ for APIs needing a façade.
4. **Gate the release on correctness.** Share normalized compiler settings across parsing and native targets. Fingerprint relevant definitions, target, compiler, standard library, field offsets, bases and dependency identities. Reject the review's swapped-field example. Test concurrent close during direct calls, packed arguments, callbacks and errors in Java and C#. Require consistent lint and typing checks.

## Two ways to select the same API

**Existing C++ macros** — Each library keeps its own prefix. ExampleCore continues to use `EXAMPLECORE_EXPOSE`, `EXAMPLECORE_HIDE` and its other annotations unchanged. Numerical uses the same pattern.

```cpp
namespace numerical {
class NUMERICAL_EXPOSE interpolator {
public:
    double evaluate(double x) const;
};
}
```

**External TOML** — Select the same class in `xbind.toml` without adding any annotations to the original header.

```toml
[library]
target = "Numerical"
namespace = "numerical"
headers = ["include/numerical/interpolator.hpp"]

[bindings]
languages = ["python", "capi", "java", "csharp", "excel"]

[expose]
classes = ["numerical::interpolator"]
```

**Acceptance test** — Compare normalized API models and run the same interpolation call through all five backends for both inputs. Exercise a mixed configuration and a deliberate conflict. Keep an existing macro-based consumer as a compatibility test. Excel stays native and `day_count_fraction` stays non-virtual.

**Documentation and typing** — The [Markdown reference](documentation-generation-potential.md) and [Python type stubs](python-binding-pipeline.md) are implemented. The reference uses the same API model as the bindings. Python packages include `__init__.pyi` and `py.typed`.

**Later** — Version the C ABI for length-aware strings and unsigned integers. Follow with a shared function registry and cross-language test cases. Keep stable CPU buffers opt-in. Defer GPU support, Bazel and alternative backends until the standalone release works.
