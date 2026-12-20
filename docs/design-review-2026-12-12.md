# Design review, 2026-12-12

Reviewed at commit `7662f36` (branch `java-excel-bindings`). No code was changed by the review.

**Verdict.** The architecture is sound and worth keeping, but it is not ready to ship. The
Python backend accepts C++ that it cannot bind correctly, then crashes or returns wrong numbers
without a warning. Libraries cannot share C++ state in any packaging that is supported, and the
Windows CI job is failing.

How each finding was established:

- **Run**: reproduced by generating, building and running bindings on macOS.
- **CI**: taken from the GitHub Actions logs.
- **Read**: found by reading the code only, and not reproduced.

## 1. Problems to settle first

### D1. Two packages do not share C++ state (Run)

A shape registered through `xsb_demo` was not visible to C++ code in `xsb_second`
(`is_registered` returned true in one and false in the other). Each module links its own static
copy of the library.

[decisions/README.md](decisions/README.md) records this limit and says to build the library
shared when modules must share state. That advice cannot be followed for a packaged library:
[XBind.cmake:290](../src/xbind/cmake/XBind.cmake#L290) stops with an error when
`INSTALL` is used with a shared target, and the `init` template forces
`BUILD_SHARED_LIBS OFF`.

**Fix:** support packaging one shared core library that every module loads.

### D2. Mismatched Python packages load without an error (Run)

A virtual method was added to `demo::shape`, and only the first module was rebuilt. The second
module then reported the area of the same circle as -1.0 instead of 12.57.

[README.md](../README.md#L129) says that matching headers are checked. Java checks at load
([Library.java:93](../src/xbind/backends/java/runtime/Library.java#L93)); Python does not
check at import. Also (Read): the digest is not computed when there is more than one include root
([parser.py:159](../src/xbind/frontend/parser.py#L159)), and it covers neither defines, the
compiler, the standard library nor the build type.

**Fix:** compare a header digest and an ABI tag at import.

### D3. Python skips the type check that the other backends use (Run)

`crossing_problem` ([lowering.py:67](../src/xbind/model/lowering.py#L67)) decides whether a
type can cross the language boundary. The C ABI, Java and Excel use it; Python does not. W5 and
B4 follow from this.

**Fix:** apply it to Python, with the few exceptions Python needs.

## 2. Crashes and memory errors

| # | Case | Result | Fix | Basis |
|---|---|---|---|---|
| M1 | `None` or `NULL` passed as a `shared_ptr` argument | Segfault in Python and in the C ABI. Java passes null down the same path (Read) | Refuse null unless the parameter is declared nullable | Run |
| M2 | C++ passes a derived object by `const&` to a Python override | The object is sliced but is still typed as the derived class, so its fields read invalid memory | Lend polymorphic arguments, as the C ABI does | Run |
| M3 | `THREADSAFE` class whose constructor runs a worker thread that calls Python | Deadlock: constructors and properties never release the GIL, although the tag is documented as covering every member | Release the GIL in both | Run |
| M4 | Python subclass stored by a static setter that is not named `register_*` | The process aborts when the interpreter exits | Extend the registry check in [validate.py:84](../src/xbind/model/validate.py#L84) to setters and free functions | Run |

## 3. Wrong results with no warning

| # | Case | Result | Basis |
|---|---|---|---|
| W1 | `using second::source;`, the documented fix for a name conflict | Python calls `first`'s method. The generated Java `Both` inherits `First`'s method (Read) | Run |
| W2 | `using base::f` next to new overloads | The base overloads disappear | Run |
| W3 | `using impl::g` from a base that is not exposed | The method disappears and is not reported as skipped | Run |
| W4 | The same free function in two namespaces | Merged: `price(1.0)` gives 1001 (credit), and the rates version, which gives 2, cannot be reached | Run |
| W5 | Results returned through `T&` parameters | Discarded | Run |
| W6 | Defaults such as `now()` or `make_shared<options>()` | Evaluated once at import and shared by every call. The other backends let C++ apply the default on each call (Read) | Run |
| W7 | `shared_ptr<const T>` returned to a script | The script can modify it: a shared 0.05 curve became 8.88 in Python and 8.05 through the C ABI | Run |
| W8 | Excel workbook reopened | Handle ids restart at 1, so a saved `circle:1` named a different circle (radius 6.0 instead of 1.0) | Run, in the mock host |
| W9 | Alias of a template that inherits from a base template | The inherited members are missing | Run |

Where to fix them:

- **W1 to W3:** `using_names` records the name but not which member it brings in
  ([parser.py:454](../src/xbind/frontend/parser.py#L454),
  [resolve.py:67](../src/xbind/model/resolve.py#L67),
  [validate.py:144](../src/xbind/model/validate.py#L144)).
- **W4:** check names across the whole module, not per namespace
  ([validate.py:204](../src/xbind/model/validate.py#L204)).
- **W6:** treat a default that contains a call as opaque
  ([python/\_\_init\_\_.py:219](../src/xbind/backends/python/__init__.py#L219)).
- **W7:** refuse changes through an object that came from C++ as `const`
  ([python/\_\_init\_\_.py:370](../src/xbind/backends/python/__init__.py#L370)).
- **W8:** put a session token in the ids
  ([xsigma_xll.cpp:184](../src/xbind/backends/excel/runtime/xsigma_xll.cpp#L184)).

## 4. Valid C++ that fails late or with a misleading error

| # | Case | Result | Basis |
|---|---|---|---|
| B1 | Implicitly deleted default constructor; inherited constructors; `const &` methods; reference, bit-field and non-copyable fields; protected pure virtual from a base that is not `EXTENSIBLE`; explicit template specialization | The generated code does not compile, and no diagnostic is given first | Run |
| B2 | Template using `value_type` or `size_type`, or with a non-type parameter | Parsing fails with a message that blames libclang. This will block matrix libraries | Run |
| B3 | The same class name in two namespaces | The whole Python module fails at import | Run |
| B4 | `std::span`, documented as supported | `TypeError` for arguments and results | Run |
| B5 | `EXTENSIBLE` class whose virtual destructor comes from a base that is not exposed | Wrongly rejected ([validate.py:99](../src/xbind/model/validate.py#L99)) | Run |
| B6 | `PROPERTY` on a virtual method of an `EXTENSIBLE` class | Overriding it with `@property` raises `TypeError` when C++ calls it | Run |

## 5. Windows and CI

- **C1. CI on `main` is failing.** The last six runs failed. In the three that were opened, only
  the Windows job failed. (CI)
- **C2. The Excel add-in does not link on Windows** (`LNK1149`). The log points to the import
  library of `demo.xll` having the same path as the static `demo.lib`. Setting
  `ARCHIVE_OUTPUT_DIRECTORY` near
  [XBind.cmake:388](../src/xbind/cmake/XBind.cmake#L388) should fix it; that has
  not been tried. (CI)
- **C3. The model depends on the platform.** Windows records `unsigned long long` where the test
  expects `std::size_t`. Golden tests fail there too, but their cause was not checked one by one.
  (CI)
- **C4. Lint is off.** `ruff` is disabled in CI and reports 13 errors locally, although
  `AGENTS.md` requires it. (Run)

## 6. Smaller gaps

- **S1.** Exceptions map differently in each language, and a library cannot expose its own
  exception types. (Read)
- **S2.** No annotation describes the lifetime of stored raw pointers or references. (Read)
- **S3.** Java's `hashCode` is the same for every object of a class, so large hash maps will be
  slow. (Read)
- **S4.** A C++ `hash()` above the signed 64-bit maximum fails through the C ABI. (Run)
- **S5.** Excel `.MAKE` arguments follow the C++ field order, so reordering fields changes
  existing formulas. (Read)
- **S6.** Excel handles are keyed by cell position. After a row is inserted, an object can be
  dropped while its cell still shows the id; the formula then fails with a clear message. (Run,
  in the mock host)
- **S7.** The plan's zero-copy matrices, function registry and shared test spec are missing, and
  the README does not list them as not started. (Read)
- **S8.** `pyyaml` is a dependency that nothing imports. (Read)

## 7. What to keep

- Backends read a language-neutral model and never the Clang AST.
- Annotations add no dependency to the libraries.
- Most diagnostics give a file, a line and a fix.
- Java is built on the C ABI, so the two cannot drift apart.
- Output is deterministic, with golden tests and real end-to-end tests.

## 8. Recommended order

1. [ ] Get Windows CI green and turn `ruff` back on (C1 to C4).
2. [x] Make Python reject what it cannot bind (D3, M1, W4, W5, B3, B4).
3. [x] Fix `using`, defaults, GIL release and sliced arguments (W1 to W3, W6, M2, M3).
4. [x] Add the import-time ABI check and the Excel session token (D2, W8).
5. [x] Decide on shared-library packaging before binding a third library (D1).
6. [x] Fix template aliases before starting on matrix libraries (B2, W9).
7. [x] Fix or diagnose the rest (M4, W7, B1, B5, B6, then section 6).

Each case should become a fixture: either it binds correctly, or it fails with a clear message.

**Status.** Steps 2 to 7 are done. The code for step 1 is done too, but it stays open until the
Windows job has passed. The cases that must bind are in `tests/fixtures/cases/`, called from
every language by `tests/e2e/check_cases*.py` and `CheckCases.java`; the ones that must fail are in
`tests/fixtures/invalid/`. For S7, the missing parts are now listed in the README, not built.

## 9. What was checked

- **Passed on macOS:** `python -m pytest` (86 tests) and `mypy --config-file mypy-strict.ini`.
- **Failed:** `ruff check src tests` (13 errors).
- **Probes:** 28 small headers through the real generator, a scratch build of the two-library
  demo in `tests/e2e`, and a small C ABI build called through `ctypes`.
- **Tools:** Python 3.13.7, pybind11 3.1.0, Homebrew clang 23.1.7, CMake 4.1.2.
- **Not tested:** real Excel, running Java for these cases, local Linux or Windows builds, and
  the ExampleCore and ExampleTypes packages themselves.

## Appendix: headers that reproduce the main findings

`PR_*` is the usual macro block with the prefix `PR`.

```cpp
// M1, W7: price(None) crashes; official().set_rate(8.88) changes it for everyone.
class PR_EXPOSE curve
{
public:
    double rate() const { return rate_; }
    void   set_rate(double r) { rate_ = r; }
private:
    double rate_ = 0.05;
};
PR_EXPOSE inline double price(std::shared_ptr<const curve> c) { return 100 * c->rate(); }
PR_EXPOSE inline std::shared_ptr<const curve> official()
{
    static const auto c = std::make_shared<const curve>();
    return c;
}

// M2: in a Python override of price(), type(i) is Swap, but i is a sliced copy.
class PR_EXPOSE inst
{
public:
    virtual ~inst() = default;
    virtual int kind() const { return 1; }
};
class PR_EXPOSE swap : public inst
{
public:
    int         kind() const override { return 2; }
    std::string ccy_ = "a currency text longer than the small buffer";
};
class PR_EXPOSE PR_EXTENSIBLE pricer
{
public:
    virtual ~pricer() = default;
    virtual double price(const inst& i) const = 0;
    double         run() const { swap s; return price(s); }
};

// M3: job(python_fn) deadlocks.
class PR_EXPOSE PR_EXTENSIBLE fn
{
public:
    virtual ~fn() = default;
    virtual double f(double x) const = 0;
};
class PR_EXPOSE PR_THREADSAFE job
{
public:
    explicit job(std::shared_ptr<const fn> f) { std::thread([&] { v_ = f->f(2.0); }).join(); }
private:
    double v_ = 0;
};

// W1: both().source() gives "first" in Python and "second" in C++.
class PR_EXPOSE first  { public: std::string source() const { return "first"; } };
class PR_EXPOSE second { public: std::string source() const { return "second"; } };
class PR_EXPOSE both : public first, public second { public: using second::source; };

// W4: rates::price cannot be reached.
namespace rates  { PR_EXPOSE inline double price(double x) { return x + 1; } }
namespace credit { PR_EXPOSE inline double price(double x) { return x + 1000; } }

// W5: x stays empty in Python.
PR_EXPOSE inline void solve(const std::vector<double>& b, std::vector<double>& x) { x = b; }

// W6: Python keeps the options object of the first call.
class PR_EXPOSE options { public: int uses = 0; };
PR_EXPOSE inline int uses(std::shared_ptr<options> o = std::make_shared<options>())
{
    return ++o->uses;
}

// B2: parsing fails with "unknown type name 'size_type'".
template <typename T>
class matrix
{
public:
    using size_type = std::size_t;
    size_type rows() const { return r_; }
private:
    size_type r_ = 0;
};
using matrix_d PR_EXPOSE = matrix<double>;
```
