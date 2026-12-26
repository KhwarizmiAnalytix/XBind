# Annotation reference

For library authors: how to mark the C++ API that XBind exposes.

## Macro block

Each library defines its own macro family in its export header. The prefix matches the
library's `*_API` macros. XBind only reads the `xsigma:` strings, so libraries share
no header.

```cpp
// __XSIGMA_WRAP__ is defined only while XBind parses the headers (with libclang,
// so __clang__ is set). The __clang__ check also lets a build compile the headers with
// __XSIGMA_WRAP__ defined on any compiler, e.g. for an annotation build check.
#if defined(__XSIGMA_WRAP__) && defined(__clang__)
#define EXAMPLECORE_EXPOSE      __attribute__((annotate("xsigma:expose")))
#define EXAMPLECORE_HIDE        __attribute__((annotate("xsigma:hide")))
#define EXAMPLECORE_NAME(n)     __attribute__((annotate("xsigma:name=" n)))
#define EXAMPLECORE_EXCEL(n)    __attribute__((annotate("xsigma:excel=" n)))
#define EXAMPLECORE_EXCEL_HANDLE(n) __attribute__((annotate("xsigma:excel_handle=" n)))
#define EXAMPLECORE_ONLY(langs) __attribute__((annotate("xsigma:only=" langs)))  // "python,csharp"
#define EXAMPLECORE_PROPERTY    __attribute__((annotate("xsigma:property")))
#define EXAMPLECORE_THREADSAFE  __attribute__((annotate("xsigma:threadsafe")))
#define EXAMPLECORE_VALUE(kind) __attribute__((annotate("xsigma:value=" #kind)))
#define EXAMPLECORE_BUFFER(layout) __attribute__((annotate("xsigma:buffer=" #layout)))
#define EXAMPLECORE_EXTENSIBLE  __attribute__((annotate("xsigma:extensible")))
#define EXAMPLECORE_NULLABLE    __attribute__((annotate("xsigma:nullable")))
#define EXAMPLECORE_KEPT        __attribute__((annotate("xsigma:kept")))
#else
#define EXAMPLECORE_EXPOSE
#define EXAMPLECORE_HIDE
#define EXAMPLECORE_NAME(n)
#define EXAMPLECORE_EXCEL(n)
#define EXAMPLECORE_EXCEL_HANDLE(n)
#define EXAMPLECORE_ONLY(langs)
#define EXAMPLECORE_PROPERTY
#define EXAMPLECORE_THREADSAFE
#define EXAMPLECORE_VALUE(kind)
#define EXAMPLECORE_BUFFER(layout)
#define EXAMPLECORE_EXTENSIBLE
#define EXAMPLECORE_NULLABLE
#define EXAMPLECORE_KEPT
#endif
```

In normal builds the macros expand to nothing, so they cost nothing on MSVC, GCC or
Clang. Keep the macro values unaligned if the library's clang-format style says so
(ExampleCore's does).

To catch misplaced macros in the normal build, compile one file that includes every
annotated header with `__XSIGMA_WRAP__` defined and `-Werror=ignored-attributes`
(ExampleCore: `Testing/Cxx/binding_annotations_check.cpp`). Clang rejects, for example,
`EXAMPLECORE_EXPOSE class date` (the macro must come after `class`).

Standard attributes come first: write `EXAMPLECORE_NODISCARD EXAMPLECORE_HIDE static int f();`,
not `EXAMPLECORE_HIDE EXAMPLECORE_NODISCARD …`. An unknown `xsigma:` tag (for example a typo such as `xsigma:exposee`) fails the
parse.

## Placement

| Declaration | Where the macro goes |
|---|---|
| Class / struct | `class EXAMPLECORE_EXPOSE date { … };` (after any `*_VISIBILITY` macro) |
| Enum | `enum class EXAMPLECORE_EXPOSE frequency_enum : int { … };` |
| Member | `EXAMPLECORE_HIDE void helper();` (before the declaration) |
| Free function | `EXAMPLECORE_EXPOSE double f(…);` (on the declaration in the header) |
| Template instantiation | `using matrix_d EXAMPLECORE_EXPOSE = matrix<double>;` |
| Parameter | `double price(EXAMPLECORE_NULLABLE std::shared_ptr<const curve> c);` (before its type) |

## Tags

| Tag | Meaning |
|---|---|
| `EXPOSE` | Bind this class, enum, free function or template alias. On a class, every public constructor, method, static method, operator, field and nested enum is bound. |
| `HIDE` | Leave out one public member. Hidden virtual methods are still overridden by the forwarding class, but scripts can't call them. |
| `NAME("x")` | Language-neutral exposed name; each language then applies its case rule. |
| `EXCEL_HANDLE("Calendar-{to_string}-{time}")` | Sets the Excel object label for a handle class. See [Excel object names](#excel-object-names). |
| `EXCEL("P.X")` | Excel function name. Needed on overloads that differ in more than extra parameters at the end, when Excel is a target language. |
| `ONLY("python,…")` | Bind only for these languages: `python`, `capi`, `csharp`, `java`, `excel`. |
| `PROPERTY` | A getter becomes a property; a matching `set_<name>(x)` makes it writable. |
| `THREADSAFE` | Safe to call concurrently. Registered thread-safe in Excel; in Python the call runs without the GIL, so C++ worker threads it starts can call script overrides. On a class, it applies to every member. |
| `VALUE(kind)` | Converted to a native type rather than wrapped (see below). |
| `BUFFER(layout)` | Export a dense handle as a two-dimensional Python buffer. Choose `row_major` or `column_major`. |
| `EXTENSIBLE` | Scripts may subclass it. Needs a virtual destructor and must not be `final`. More than three pure-virtual methods triggers a warning. So does a `noexcept` virtual method: C++ cannot pass on an error raised by the script, so the process ends. |
| `NULLABLE` | On a `std::shared_ptr` parameter: the caller may pass nothing (`None`, `null`, an empty cell). Otherwise that is an error before C++ is called. A default of `nullptr` implies it. |
| `KEPT` | On a reference or pointer parameter: the object stores it, so the bindings keep the argument alive as long as the object. A `std::shared_ptr` needs no annotation. |

## Dense matrices in Python

```cpp
using matrix_d LA_EXPOSE LA_BUFFER(row_major) = matrix<double>;
```

The C++ type must provide public `rows()`, `columns()`, `size()` (number of elements)
and `data()` (pointer to contiguous arithmetic elements, excluding bool). Use
`LA_HIDE` on the pointer accessor. Methods used by the buffer can be hidden from
all scripting languages. The annotation promises a stable allocation and shape
for the object's lifetime, including during assignment and mutation. Do not opt in
resizable, padded, bit-packed or externally invalidated storage.

In Python, `memoryview(m)` and `numpy.asarray(m)` share the allocation and keep
the exporting object alive. A const data pointer or a read-only handle yields a
read-only view. Borrowed references cannot export storage. Synchronize concurrent
writes in the application. NumPy is optional at runtime. Passing an arbitrary
NumPy array to a C++ matrix parameter still requires an explicit conversion.

## Exceptions

Expose a class derived from `std::exception` to give it a class of its own in Python and Java,
with the bases it has in C++:

```cpp
class EXAMPLECORE_EXPOSE date_error : public std::runtime_error { using std::runtime_error::runtime_error; };
```

Scripts catch it by name (`DateError`); it can only be thrown, not passed as an argument. Any
other exception becomes the nearest one in the table of [languages.md](languages.md).

## What scripts may change, and for how long

- An object that C++ returns as `const` (`std::shared_ptr<const T>`, `const T&`) is read-only in
  a script: its setters, fields and non-const methods raise an error, and so does passing it where
  C++ wants a `T&`.
- An object returned by reference keeps the object it belongs to alive.
- An object that C++ passes by reference to a script's override or callback is only lent. Using it
  after the call raises an error, instead of reading memory that is gone.

## Value kinds

| Kind | Members used | Python ([other languages](languages.md)) |
|---|---|---|
| `ymd` | `T()`, `T(int, int, int)`, `int year()`, `int month()`, `int day()` | `datetime.date` |
| `string` | `T()`, `static T from_string(std::string_view or const std::string&)`, `std::string to_string()` | `str` |
| `real` | `T()`, `T(double)`, `double value()` | `float` |

For `ymd` inputs, Python and Excel pass numeric serials to a public `T(double)`
constructor when available, preserving fractional days for the constructor.
Otherwise the generator requires a whole-day Excel serial. If the class exposes
a public static `from_string` returning `T` that takes a string or string view
and only optional trailing arguments, both bindings also accept date text.
Python accepts `datetime.date` and rejects `datetime.datetime` (`TypeError`).
Use `x.date()` to pass just the day. The build warns if the class has an `hour()`
because date results omit the time of day.

If the class also has `bool invalid() const`, an invalid value maps to `None`. Missing
members fail the build and are listed. Plugins can add kinds through
`xbind.value_kinds`.

## Rules the build enforces

1. Private and protected members are never bound. The exception: an `EXTENSIBLE` class
   keeps its protected constructors and all virtual methods, so script subclasses can
   construct the class and override every virtual.
2. A bound member whose type is not built-in, a supported standard type (`std::string`,
   `std::string_view`, `std::vector`, `std::optional`, `std::span`, `std::map`,
   `std::pair`/`std::tuple`, `std::variant`, `std::function`, `std::shared_ptr`), a `VALUE`
   type, or an exposed (or imported) class or enum fails the build. The error names the annotation
   to add. So does a type that a script could not use as C++ means it: an output parameter
   (`std::vector<double>&`, `std::span<double>`), an object of a class that cannot be copied
   passed by value, or a pointer to anything but an exposed class.
3. An `auto` return type fails; declare the concrete type, or `HIDE` the member.
4. Classes that are not `VALUE` types are handles, shared through `std::shared_ptr`
   (`ptr_const<T>` / `ptr_mutable<T>`).
5. Exposed public base classes stay base classes in every language. The public members
   of an unexposed public base are copied into the derived class.
6. Inheriting the same method name from two bases fails unless the class resolves it
   with `using Base::name;`, `NAME(...)` or `HIDE`. A `using` declaration binds what it names
   as a member of the class, also from a base that is not exposed or not public.
7. A non-virtual diamond whose shared base is exposed fails. Inherit that base virtually.
8. Default arguments are rewritten with fully qualified names. A default that can't be
   named from generated code (a macro, a template parameter, a private member), or that runs
   code (`now()`, `std::make_shared<options>()`), is kept in C++: Python gets one overload per
   arity and C++ applies the default on each call.
9. Namespaces do not exist outside C++. Two classes, enums or functions of one name in different
   namespaces fail; rename one with `NAME("…")`.
10. A pure-virtual method of an `EXTENSIBLE` class fails if a script cannot implement it, for
    example because it returns a `std::string_view` or writes to a parameter.
11. An exposed class without a public destructor fails.

A static `register_x(key, …)` that can keep an object implemented in a script (an `EXTENSIBLE`
class or a `std::function`) gives a warning without a matching `unregister_x(key)`: nothing can
release the object before the process ends.

Only headers that use `<PREFIX>_EXPOSE`, directly or through a macro of the library, are
parsed, with whatever they include. Back-end headers that can't be compiled on every
machine (AVX, CUDA) can stay in the public include directory as long as no annotated
header includes them.

## Class templates

Expose an alias for each instantiation. Types named through the template's own aliases
(`value_type`, `size_type`), non-type parameters, explicit specializations, and members inherited
from a base template or brought in with `using` are all bound. A member with a `requires` clause is
left out; `xbind parse -v` lists everything that is.

## Naming

- Classes: `snake_case` becomes `PascalCase` (`day_count_fraction` → `DayCountFraction`).
- Enums: `X_enum` becomes `X`, or `XType` when that collides with a class name.
- Python methods keep `snake_case`; Java methods become `camelCase`; Excel names are upper case.
- Data members lose their trailing `_` (`holidays_` → `holidays`).
- Operators map to Python's special methods (`==` → `__eq__`, `+` → `__add__`, unary
  `-` → `__neg__`, `()` → `__call__`). A defaulted `<=>` adds `<`, `<=`, `>` and `>=`.
- `to_string()` provides `__str__` and `__repr__`; `hash()` provides `__hash__`.
- Static `register_x(key, …)` / `unregister_x(key)` pairs are treated as a registry:
  anything Python registers is unregistered at interpreter exit. Python keeps one entry per
  key, so unregistering a key (or registering it again) does not make the list grow.

## Excel object names

Use `excel_handle` to control the text a formula returns for an object.
Use `excel` to rename the worksheet function itself. Each handle class can
have its own template.

For example, assume the exposed class `calendar` has a public method
`std::string to_string() const` that returns `"LDN"`. In `xbind.toml`, add
the template to the class under `[annotations]`. Keep any existing tags in
the same list.

```toml
[annotations]
calendar = ["excel_handle=Calendar[{to_string}].{time}"]
```

Choose one template per class. These examples assume local time 12:35:24
and index 7. Brackets, dots, spaces and other literal text appear as written.

| Template after `excel_handle=` | Excel cell |
| --- | --- |
| `Calendar[{to_string}].{time}` | `Calendar[LDN].12:35:24-7` |
| `Calendar[{to_string}]` | `Calendar[LDN]-7` |
| `Calendar-{to_string}-{time}` | `Calendar-LDN-12:35:24-7` |
| `{to_string} / Calendar` | `LDN / Calendar-7` |
| `Calendar` | `Calendar-7` |

For a class already marked `extensible`, the shorter layout would be
`calendar = ["extensible", "excel_handle=Calendar[{to_string}]"]`.
If you use C++ annotations, the equivalent of the first template is
`EXAMPLECORE_EXCEL_HANDLE("Calendar[{to_string}].{time}")` on the class.

Regenerate the bindings, rebuild the Excel add-in and reload it in Excel.
Reference the cell containing the full handle in dependent formulas.

- Use the C++ name of a public, bound, zero-argument const method returning
  `std::string` or `std::string_view`. It runs when Excel creates the handle.
- `{time}` is the computer's local time in 24-hour format. Omit it or move it
  anywhere. Use `{{` and `}}` for literal braces.
- The add-in always appends a hyphen and a unique sequential index for the
  current session, even when two objects have identical labels.
- Without a template, handles keep the default `class:session-index` format.
  Custom names omit the session token and can repeat after restarting Excel.
  Recalculate saved workbooks before using these handles.
