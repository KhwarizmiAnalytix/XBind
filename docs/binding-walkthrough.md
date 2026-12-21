# Trace a C++ binding from declaration to call

Where does Python's `Circle(2).area()` come from? Start in
[`demo/shape.h`](../Testing/Python/fixtures/demo/include/demo/shape.h#L59-L78).
XBind records the class in `api.json` and generates the Python registration in
[`demo__shape_h.cpp`](../Testing/Python/golden/python/cpp/demo__shape_h.cpp#L125-L144).
The calculation stays in [`demo.cpp`](../Testing/Python/fixtures/demo/src/demo.cpp#L82-L85).

This walkthrough follows three declarations through the same build.

| C++ declaration | Where to look in `api.json` | Python call |
| --- | --- | --- |
| `demo::circle` | `classes` → `qualname == "demo::circle"` → `constructors` | `c = d.Circle(2.0)` |
| `demo::circle::area() const` | That class's `methods` → `name == "area"` | `c.area()` |
| [`demo::total_area`](../Testing/Python/fixtures/demo/include/demo/shape.h#L95-L96) | Top-level `functions` → `qualname == "demo::total_area"` | `d.total_area([c, d.Circle()])` |

[Build the example](#build-the-example) · [Inspect the model](#inspect-the-model) ·
[Find all five outputs](#find-the-generated-files) · [Trace your own API](#trace-your-own-api)

## Build the example

Run these commands from the XBind checkout in an active virtual environment
with a C++20 compiler and Python development headers. The commands use a
POSIX shell and single-configuration Ninja.

```bash
python -m pip install ".[build]"
cmake -S Testing/Python/e2e -B build/trace -G Ninja \
  -DXBind_DIR="$(xbind cmake-dir)" \
  -DPython3_EXECUTABLE="$(python -c 'import sys; print(sys.executable)')"
cmake --build build/trace --target demo_bindings_model
```

The last command stops at **`build/trace/xbind/api.json`**. This is a useful
place to check which declarations XBind found before compiling the wrappers.

The demo also triggers a warning about `shape::sides() noexcept`. A script
override that throws through that method can terminate the process. The
warning leaves the model available for the `area()` example.

The [demo CMake project](../Testing/Python/e2e/CMakeLists.txt#L18-L53)
defines the target `demo` and calls `xbind_add_bindings`. Its settings explain
why the same class appears under several names.

| Setting | Effect in this example |
| --- | --- |
| `PREFIX DEMO` | [Header discovery](../src/xbind/frontend/headers.py) looks for `DEMO_EXPOSE` and macros that expand to it. |
| `NAMESPACE demo` | C++ declarations belong to `demo`. |
| `MODULE Demo` | The generated Python extension is `_demo` and C symbols start with `demo_`. |
| `PACKAGE xsb_demo` | Use `import xsb_demo` in Python. |
| `EXCEL_PREFIX DEMO` | Worksheet functions start with `DEMO.`. |
| `EXTENSIONS_DIR` | The build includes handwritten additions from [the demo extensions](../Testing/Python/fixtures/demo/bindings/extensions). |

## How XBind selects the declarations

The relevant parts of [`shape.h`](../Testing/Python/fixtures/demo/include/demo/shape.h)
look like this, with unrelated members omitted.

```cpp
class DEMO_EXPOSE circle final : public shape
{
public:
    explicit circle(double radius = 1.0, color_enum c = color_enum::BLUE);
    double area() const override;
    DEMO_HIDE void internal_only() {}

private:
    double radius_;
};

DEMO_EXPOSE double total_area(const std::vector<ptr_const<shape>>& shapes);
```

1. **Read the headers.** [XBind.cmake](../src/xbind/cmake/XBind.cmake)
   collects include paths, definitions and compiler options from the target.
   [The parser](../src/xbind/frontend/parser.py) defines `__XSIGMA_WRAP__`
   while parsing. Under that define, [`demo_export.h`](../Testing/Python/fixtures/demo/include/demo/demo_export.h)
   expands `DEMO_EXPOSE` to a Clang annotation carrying `xsigma:expose`.
   During normal compilation the macro expands to nothing.
2. **Select the class and function.** In [`_Parser.visit_scope`](../src/xbind/frontend/parser.py#L453-L503),
   XBind processes the class and free function separately. [`read_class`](../src/xbind/frontend/parser.py#L542-L655)
   collects eligible public members, so `area()` needs no extra annotation.
   The private field `radius_` and the explicitly hidden `internal_only()`
   stay out of the public binding. The free function needs its own selection.
3. **Resolve and validate.** [`cmd_parse`](../src/xbind/cli.py#L103-L200)
   calls [`resolve`](../src/xbind/model/resolve.py) to resolve types, inheritance
   and overload suffixes. [Validation](../src/xbind/model/validate.py) checks
   the requested languages. On errors, the command exits without writing a
   new model. An older `api.json` can still be on disk.

**Using TOML instead?** The [Arithmetic example](../Testing/Python/fixtures/standalone/xbind.toml)
selects `sample::interpolate` under `[expose].functions` without modifying
[`math.hpp`](../Testing/Python/fixtures/standalone/public/math.hpp).
[`select`](../src/xbind/frontend/selection.py) matches names or signatures
to Clang declaration IDs. [`_Parser.selection`](../src/xbind/frontend/parser.py#L385-L411)
combines those matches with annotations. Both routes produce the same model
structure. Use the [integration guide](integration.md#external-toml) for an
example with a class and one specific overload.

## Inspect the model

Run this from the checkout to print the actual entries from your build.
You can also browse the [checked-in reference model](../Testing/Python/golden/demo.api.json).

```bash
python - <<'PY'
import json
from pathlib import Path

model = json.loads(Path("build/trace/xbind/api.json").read_text(encoding="utf-8"))
circle = next(c for c in model["classes"] if c["qualname"] == "demo::circle")
area = next(m for m in circle["methods"] if m["name"] == "area")
total = next(f for f in model["functions"] if f["qualname"] == "demo::total_area")
print(circle["header"], circle["effective_bases"])
for item in (circle["constructors"][0], area, total):
    print(json.dumps(item, indent=2))
PY
```

- The class records `demo/shape.h` and the base `demo::shape`. The constructor
  records both defaults, so `Circle()` uses radius 1 and color blue.
- The method returns `double`, is `const` and virtual, and has the overload
  suffix `void`. Here `void` means **no explicit parameters**. The C wrapper
  still receives the object and an output pointer.
- The free function's parameter resolves to
  `const std::vector<std::shared_ptr<const demo::shape>>&`. Each nested type
  appears in `params[0].type.args`. Its suffix is `vector_shared_ptr_shape`.
  Searching by qualified name distinguishes it from the unrelated static
  method `demo::shape_registry::total_area()`.

## Find the generated files

Build the three targets enabled by default in this demo.

```bash
cmake --build build/trace --target demo_python demo_capi demo_excel
```

For Java and C#, install a JDK 22+ and a .NET 8+ SDK with Roslyn, then run
the optional commands below. Set `JAVA_HOME` to your JDK. You can enable and
build either target independently.

```bash
cmake -S Testing/Python/e2e -B build/trace -DDEMO_JAVA=ON -DDEMO_CSHARP=ON
cmake --build build/trace --target demo_java demo_csharp
```

All paths in the table are relative to **`build/trace/xbind/`**. Links open
the corresponding snapshots in `Testing/Python/golden/`. Those snapshots are
test expectations. The compiler uses the files in your build directory.

| Target | Generated source | Built output |
| --- | --- | --- |
| `demo_python` | [`py/cpp/demo__shape_h.cpp`](../Testing/Python/golden/python/cpp/demo__shape_h.cpp) and [`py/cpp/module.cpp`](../Testing/Python/golden/python/cpp/module.cpp) | `python/xsb_demo/_demo*.so` or `_demo*.pyd`, with `__init__.py`, [`__init__.pyi`](../Testing/Python/golden/python/python/xsb_demo/__init__.pyi) and `py.typed` |
| `demo_capi` | [`c/include/demo_capi.h`](../Testing/Python/golden/capi/include/demo_capi.h) and [`c/cpp/demo_capi.cpp`](../Testing/Python/golden/capi/cpp/demo_capi.cpp) | `capi/libdemo_capi.so`, `libdemo_capi.dylib` or `demo_capi.dll` |
| `demo_java` | [`j/src/xsb_demo/Circle.java`](../Testing/Python/golden/java/src/xsb_demo/Circle.java) and [`Demo.java`](../Testing/Python/golden/java/src/xsb_demo/Demo.java) | `java/demo.jar` with the native library inside |
| `demo_csharp` | [`cs/src/XsbDemo/Circle.cs`](../Testing/Python/golden/csharp/src/XsbDemo/Circle.cs) and [`Demo.cs`](../Testing/Python/golden/csharp/src/XsbDemo/Demo.cs) | `csharp/demo.dll` alongside the native library |
| `demo_excel` | [`xl/cpp/demo_xll.cpp`](../Testing/Python/golden/excel/cpp/demo_xll.cpp) | `excel/demo.xll` for Excel on Windows |

## Follow the Python call

[`cmd_generate`](../src/xbind/cli.py#L205-L234) loads `api.json`, selects a
backend by language and writes its generated files.
[The Python backend](../src/xbind/backends/python/__init__.py) groups classes
by `header` and free functions by `location.file`. [`header_id`](../src/xbind/model/naming.py#L128)
turns `demo/shape.h` into `demo__shape_h`, so both examples land in the
same generated C++ file.

1. [`module.cpp`](../Testing/Python/golden/python/cpp/module.cpp#L192-L220)
   runs the registration functions when Python imports `_demo`. It declares
   the base `Shape` before `Circle`.
2. [`xsb_declare_demo__circle`](../Testing/Python/golden/python/cpp/demo__shape_h.cpp#L125-L130)
   creates the Python type `Circle` with `py::class_<demo::circle, demo::shape, py::smart_holder>`.
3. [`xsb_define_demo__circle`](../Testing/Python/golden/python/cpp/demo__shape_h.cpp#L132-L144)
   registers the constructor with `py::init` and binds `area` to the exact
   C++ member pointer. The [header template](../src/xbind/backends/python/templates/header.cpp.j2)
   emits the lines prepared by `class_view` and `def_lines`.

   ```cpp
   cls.def("area", static_cast<double (demo::circle::*)() const>(&demo::circle::area), "");
   ```

4. [`xsb_functions_demo__shape_h`](../Testing/Python/golden/python/cpp/demo__shape_h.cpp#L166-L173)
   registers `total_area` with `m.def` on the module. Its argument is a list of
   shapes. [The C++ implementation](../Testing/Python/fixtures/demo/src/demo.cpp#L166-L172)
   iterates over them and calls each shape's virtual `area()`.

Run this from the checkout to load the build directly without installing the demo.

```bash
PYTHONPATH=build/trace/xbind/python python - <<'PY'
import xsb_demo as d

c = d.Circle(2.0)
print(d.__file__)
print(round(c.area(), 6))                    # 12.566371
print(round(d.total_area([c, d.Circle()]), 6))  # 15.707963
print(c.diameter())                         # 4.0
assert not hasattr(c, "internal_only")
PY
```

**Why is `diameter()` missing from the model?** The handwritten
[`circle.cpp` extension](../Testing/Python/fixtures/demo/bindings/extensions/python/circle.cpp)
adds it in `xsigma_extend_circle`. XBind calls this hook after registering
the generated members. Put custom Python behavior in an extension so that
regenerating the wrappers preserves it.

## Follow the other four calls

- **C.** [`make_plan`](../src/xbind/backends/capi/plan.py) determines the symbols
  and parameter forms. The [C ABI generator](../src/xbind/backends/capi/__init__.py)
  writes declarations and guarded C++ bodies. `demo_circle_new__double`
  creates a handle. [`demo_circle_area__void`](../Testing/Python/golden/capi/cpp/demo_capi.cpp#L540-L546)
  retrieves a const circle, calls `object.area()`, writes the `double` through
  the output pointer and returns zero on success. Release the handle with
  `demo_release`. [`demo_total_area__vector_shared_ptr_shape`](../Testing/Python/golden/capi/cpp/demo_capi.cpp#L913-L919)
  unpacks a byte buffer and length before calling `demo::total_area`.
- **Java and C#.** The [Java](../src/xbind/backends/java/__init__.py) and
  [C#](../src/xbind/backends/csharp/__init__.py) generators use the same C ABI
  plan. Search both generated `Circle` files for `_circle_area__void`.
  Java's `area()` calls the symbol through a method handle. C#'s `Area()`
  uses a native function pointer. Free functions live on `Demo` as
  `Demo.totalArea(shapes)` and `Demo.TotalArea(shapes)` respectively.
- **Excel.** [`plan_excel`](../src/xbind/model/excel.py) determines worksheet
  names and arguments. The [Excel generator](../src/xbind/backends/excel/__init__.py)
  emits the registration table and [native wrapper](../Testing/Python/golden/excel/cpp/demo_xll.cpp#L288-L297).
  With the add-in loaded, enter `=DEMO.CIRCLE.NEW(2)` in A1 and
  `=DEMO.CIRCLE.NEW(1)` in A2. Use `=DEMO.CIRCLE.AREA(A1)` for the first area
  and `=DEMO.TOTAL_AREA(A1:A2)` for their sum.

## Trace your own API

1. **Locate the model.** For a CMake target `MyLib`, build
   `cmake --build build --target MyLib_bindings_model`. After
   `xbind_add_bindings(MyLib ...)`, `message(STATUS "${MyLib_API_JSON}")`
   prints the exact path during configuration. The default directory is
   `${CMAKE_CURRENT_BINARY_DIR}/xbind` unless you set `OUTPUT_DIR`.
2. **Find the declaration.** Search for the C++ qualified name. For a method,
   find its class first and inspect `methods`. Check `location.file`,
   `location.line`, `exposed_name`, parameters and any language restrictions.
   If it is missing, check the selected headers, `[expose]`, annotations,
   access level and parser diagnostics.
3. **Find the wrapper.** Build the language target. Search the generated
   directory for the exposed name, C++ member pointer or C symbol. For the demo,
   try `rg -n 'demo::circle::area|_circle_area__void|DEMO.CIRCLE.AREA' build/trace/xbind`.
   To see the exact parse and generate commands, use `cmake --build build --verbose`
   when the target needs rebuilding.
4. **Check what the caller loads.** In Python, print `package.__file__` to catch
   a stale installation. For Java or C#, check the packaged native library too.
   Change the header, TOML or extension and rebuild. Run `xbind init .` again
   after changing the generated packaging project's configuration.
