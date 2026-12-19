# Decisions

Status of the open decisions in `KX_BIND_PLAN.md` §11. Each settled decision gets its
own short record here (context, options, decision, consequences).

| # | Question | Status in this repository |
|---|---|---|
| 1 | Java: JDK 22+ (Panama FFM)? | JDK 22+ with Panama FFM, as recommended; JDK 21 works with preview features enabled |
| 2 | Excel: native XLL or Excel-DNA? | Native XLL, as recommended, without the Excel SDK: the few types and numbers needed are written out in `xsigma_xll.h` |
| 3 | Python: pybind11 3.x or nanobind? | Implemented with pybind11 3.x, as recommended (multiple inheritance, `smart_holder`, embedding) |
| 4 | C#: .NET Framework 4.x support? | No: .NET 8 or later only, because the generated code uses function pointers and `NativeLibrary` |
| 5 | License header for generated code | Keep the generated-file notice. Accept a [project-supplied header](../../README.md#add-a-project-notice) without changing copied code |
| 6 | Commit `api.json` for API review? | Supported: `xsigma-bind parse … --check` fails when the committed file is stale |
| 7 | DateTime day counts and `unregister_*` on registries | [Keep `day_count_fraction` final and non-virtual](day-count.md). DateTime provides `unregister_calendar`. |
| 8 | Python embedded in the Excel XLL? | No. Keep the native XLL independent of Python. Python is used for generation and mock tests only |
| 9 | C++ worker threads calling script implementations | Allowed: members marked `THREADSAFE` release the GIL so worker threads can call overrides without deadlock |

## Deviations from the plan, made while building

- **Name.** The tool is XsigmaBind. Annotation strings are `xsigma:*`, the parse define
  is `__XSIGMA_WRAP__`, and the CMake function is `xsigma_add_bindings()`.
- **libclang.** The newest system LLVM is used before the pinned wheel, because
  libclang 18 (the latest wheel) cannot parse current Xcode libc++ headers.
- **CMake package location.** The CMake files ship inside the Python package
  (`src/xsigma_bind/cmake/`, printed by `xsigma-bind cmake-dir`) rather than a top-level
  `cmake/`, so the CMake code always matches the installed generator.
- **Static or shared libraries.** A static library, the default, is linked into every module
  that uses it, so each module gets its own copy of the library's global state: a calendar
  registered through `khwarizmi.datetime` is not visible to the C++ code inside another module.
  When modules must share such state, package the library as a shared one
  (`shared = true` in `xsigma-bind.toml`, or a `SHARED` target with `INSTALL`):
  - The package of the library ships it next to its own module, with the shared libraries of the
    same build that it needs. `api.json` records this under `libraries`.
  - A package that imports it links to its own build of the same shared library but does not ship
    it. At run time it loads the first package's copy: that package is imported first, and the
    module looks for the library there (rpath; on Windows the copy already loaded is used). The
    import check refuses a copy built from other headers or options.
  - One package therefore owns each library. The alternative, a separate package for the C++
    library alone, would need one more release per library and gain nothing.
  - Excel add-ins stay static: an `.xll` is a single file.
  - Functions defined in headers are still compiled into each module. A `static` variable inside
    one is shared only if the library exports the function or its class.
- **Java classes instead of interfaces.** The plan gives every class in a hierarchy an
  interface. A base class that can itself be constructed, such as Market's
  `term_index_convention`, cannot be one, and `super(…)` needs a class. So a Java class extends
  its first base, and `asX()` reaches the others.
- **Excel calls C++ directly**, not through the C ABI: there is no second runtime between them.
  Only the object model is shared.
- **Excel overloads** that only add parameters at the end become one function, so far fewer
  need an `EXCEL("…")` name.
- **Excel `.MAKE`** takes pairs of a field's name and its value, not values in the order of the
  C++ fields: reordering the fields would silently change the meaning of existing formulas.
- **One add-in per library.** With static libraries, objects cannot pass between add-ins.
- **`THREADSAFE`** also controls GIL release in Python (decision 9 above).
