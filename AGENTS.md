# XsigmaBind engineering guidance

XsigmaBind generates language bindings from annotated C++ headers. The design is in the
KhwarizmiAnalytix bindings plan (`KX_BIND_PLAN.md`, outside this repository). The
status and deviations are in `README.md` and `docs/decisions/`.

- Backends read only the API model (`model/api.py`, `api.json`), never the Clang AST.
  When a backend needs something new, add it to the model and the JSON Schema
  (`model/schema/api.schema.json`) together.
- Nothing is per class: never special-case a library type in a backend. Add a value kind or
  annotation instead.
- Generated output must be deterministic. Update golden files with
  `XSIGMA_BIND_UPDATE_GOLDEN=1 python -m pytest` and review the diff.
- The C++, C, Java and C# files in `backends/*/runtime/` are copied into every build as they are.
  Change `XSIGMA_CAPI_VERSION` (and `CAPI_VERSION` in `Library.java`, `CapiVersion` in
  `Library.cs`) when the packing or a fixed C function changes.
- Never rely on `dynamic_cast` or `typeid` addresses for objects of another module: each has its
  own copy of a statically linked class. Test such code in a Release build.
- New validation rules need a fixture in `Testing/Python/fixtures/invalid/` and a test that checks
  the message (`file:line`, the problem and the fix).
- Fixture C++ follows the fleet rules: enums use `int` and `UPPER_SNAKE_CASE`
  enumerators; data members end with `_`.
- CMake summary messages align the colon at character 24 and print `ENABLE_*` options.
- `mypy-strict.ini` is managed by the shared lint policy; don't edit it. Generated code and
  fixtures are excluded on the command line instead.
- Before reporting: `python -m pytest`,
  `python -m mypy --config-file mypy-strict.ini src Testing/Python --exclude '^Testing/Python/(fixtures|golden|e2e)/'`,
  `ruff check src Testing/Python`. Report which commands ran and anything skipped (the e2e test
  skips without CMake/Ninja/pybind11, its Java part without a JDK, its C# part without a
  .NET 8+ runtime and a Roslyn `csc` (a .NET SDK or Visual Studio), and its debugger part
  without gdb or lldb; `XSIGMA_BIND_NO_SKIP=1` makes a skip fail, as in CI).

## Test layout

- `Testing/` is the single folder for all tests: no `tests/`, `test/` or `bindings/tests/`
  anywhere else.
- One subfolder per kind of test: `Testing/Cxx` (C++), `Testing/Python`, `Testing/Java`,
  `Testing/CSharp`, `Testing/Excel`. Support folders stay beside them (`tools` keeps the manual test scripts that libraries reuse).
- New tests go into the matching subfolder. Tests found elsewhere are moved there, together
  with every path that names them (CMake, Bazel, pytest, lint, CI, scripts and docs).
- XsigmaBind's own tests are in `Testing/Python` (`fixtures`, `golden`, `e2e` below it).
- `xsigma_add_binding_tests()` reads the same layout in the libraries that use XsigmaBind:
  `Testing/Python/test_*.py`, `Testing/Java/<Name>Check.java`, `Testing/CSharp/<Name>Check.cs`, `Testing/Excel/check_*.py` and
  `Testing/Excel/spreadsheets/*.xlsx`. Keep that function, this list and the libraries'
  AGENTS.md in step.
