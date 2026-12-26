# The bindings in each language

What an annotated C++ API looks like to the people who use it. How to annotate it is in
[annotations.md](annotations.md).

| C++ | Python | Java | C# | Excel |
|---|---|---|---|---|
| `bool`, integers, `double` | `bool`, `int`, `float` | `boolean`, `int` or `long`, `double` | `bool`, `int` or `long`, `double` | `TRUE`/`FALSE`, number |
| `std::string` | `str` | `String` | `string` | text |
| enum | `enum.Enum` | `enum` | `enum` | name of the value, in any case |
| `VALUE(ymd)` | `datetime.date`, also accepts Excel serials and text when supported | `LocalDate` | `DateOnly` | date serial, also accepts text when supported |
| `VALUE(string)`, `VALUE(real)` | `str`, `float` | `String`, `double` | `string`, `double` | text, number |
| other exposed class | class | class | class | text such as `circle:k3x9q0-7`, or the text that makes it (see below) |
| `std::optional<T>`, or a `VALUE` with `invalid()` | `None` when empty | `null` when empty | `null` when empty (`T?`) | empty cell in, `#N/A` out |
| `std::vector<T>` | `list` | `double[]`, `int[]`, `long[]`, else `List<T>` | `double[]`, `int[]`, `long[]`, else `List<T>` | row or column in, column out |
| vector of tuples or vectors | `list` | `List<…>` | `List<…>` | table |
| `std::map<K, V>` | `dict` | `Map<K, V>` | `Dictionary<K, V>` | table: the key, then the value |
| `std::pair`, `std::tuple` | `tuple` | `Tuple2` … `Tuple4` | `(A, B, …)`, up to 7 | row |
| `std::variant<A, B>` | what `A` or `B` accepts | `Object`: one of them | `object`: one of them | what `A` or `B` accepts |
| `std::function` | callable | lambda | `Func<…>`, `Action<…>` | not available |
| `EXTENSIBLE` class | subclass it | extend it | derive from it | not available |
| `std::invalid_argument`, `domain_error`, `length_error`, `range_error` | `ValueError` | `IllegalArgumentException` | `ArgumentException` | `#VALUE!` |
| `std::out_of_range` | `IndexError` | `IndexOutOfBoundsException` | `IndexOutOfRangeException` | `#VALUE!` |
| `std::overflow_error` | `OverflowError` | `ArithmeticException` | `OverflowException` | `#VALUE!` |
| `std::bad_alloc` | `MemoryError` | `OutOfMemoryError` | `OutOfMemoryException` | `#VALUE!` |
| an exposed exception class | class | class | class | `#VALUE!` |
| other exceptions | `RuntimeError` | `NativeException` | `XBind.NativeException` | `#VALUE!` |

A `std::variant` argument becomes the first alternative that takes the value, so one C++ function
with a variant serves every language where overloads would not (Excel has none, and Java would
need one for each combination). Python tries the value as it is before converting it. Java and C#
go by the object's class, and widen `int` to `long` to `double`; the generated documentation says
which types an `Object` may be. A cell is read by each alternative in turn. Alternatives that a
script could not tell apart (`double` and `float`, or two that are text) fail the build when they
are an argument.

## Python

```python
DayCountFraction("ACT/360").fraction(date(2026, 1, 15), date(2026, 7, 15))
BusinessDayConvention("FOLLOWING,GBLO").roll(46037, "3M")       # 46037: 2026-01-15 in Excel
BusinessDayConvention("IMM").roll("2026-12-25", "3M")
```

- A class whose static `from_string` returns an object of that class can be constructed from the
  text. Further parameters need a default, as in `DayCountFraction("BUS/252", calendar)`.
  A constructor backed by a factory returning `shared_ptr<const T>` preserves the factory's
  read-only protection. For abstract extensible classes, text lookup returns the registered
  Python object itself. Each overload accepts its own text keyword. These classes can be
  combined as Python bases even when they come from separate generated packages.
- Where a date is expected, a number is an Excel date (1900 date system), as in the Excel add-in.
  Types with a `T(double)` constructor handle fractional days themselves. Other types
  require a valid whole-day serial. Types with a compatible `T::from_string` also accept
  text. Dates come back as `datetime.date`. Passing `datetime.datetime` raises `TypeError`.
  A date outside years 1 to 9999 comes back as an `OverflowError` that names the date.
- An abstract `EXTENSIBLE` class cannot be instantiated (`TypeError`); a script subclass can, and a
  factory such as `from_string` may still return a concrete object.
- A plain struct (default constructible, no constructor that takes arguments, writable public
  fields) takes its fields as keywords, as Excel's `.MAKE` takes them as pairs:
  `SwapTerms(fixed_rate=0.02, legs=[LegTerms(spread=0.001)])`. Each keyword is converted as
  `obj.field = value` would be, an omitted one keeps its C++ default, and an unknown name raises
  `TypeError` listing the fields. Fields of exposed base classes count too.
- A writable list property (a `std::vector` field, or a getter with `set_x`) returns a list that
  writes itself back: `obj.items.append(x)` changes the C++ object, and a change that the setter
  rejects is not kept. A read-only list property (a getter with no `set_x`) returns a list that
  refuses every change with `TypeError`, because a change would be kept nowhere.
- Pickling and `copy` work for a class that offers one of these, tried in order: a public
  constructor whose parameters can all be read back under the same names (properties or
  fields); `to_string()` plus a static `from_string(text)` that makes the class (an empty text
  raises `pickle.PicklingError`; whoever reads it needs the same registrations); a plain
  struct with writable fields. A script's own subclass of an `EXTENSIBLE` class is pickled
  too, whichever of these the class offers and when an object has no text: it is rebuilt by
  calling its class without arguments (a class that needs some raises `pickle.PicklingError`
  when it is pickled) and restoring its attributes. An object that C++ made from such a class
  raises `pickle.PicklingError`. Any other class raises pickle's own `TypeError`. A module
  can still give a class its own `__reduce__` in `bindings/extensions/python/<class>.py`.
- Changing an object that C++ returned as `const` is a `TypeError`. An object that C++ lent to an
  override raises `ReferenceError` when it is used after the call.
- Importing a package checks that the packages it uses were built from the same headers, by the
  same compiler and with the same class sizes; if not, it raises `ImportError` and says which.

## Java

```java
class Weekdays extends Calendar {                       // an EXTENSIBLE class
    @Override public boolean isBusinessDay(LocalDate d) { ... }
    ...
}
Calendar.registerCalendar("MINE", new Weekdays());           // C++ now calls it
LocalDate next = new BusinessDayConvention("FOLLOWING,MINE").adjust(day);
```

- It needs JDK 22 or later. A jar built with JDK 21 works on Java 21 only, with
  `--enable-preview`. Pass `--enable-native-access=ALL-UNNAMED` to avoid a warning.
- The jar holds the native library of the platform it was built on.
- `close()` rejects new calls immediately. Active calls retain their handles until they return. An object that C++
  passes to an overridden method by reference is closed when that method returns.
- Changing an object that C++ returned as `const` is an `IllegalArgumentException`.
- `equals` uses the C++ `==`, and `hashCode` the C++ `hash()`. Without a `hash()` all objects of
  the class have one hash code, so large hash maps are slow.
- A class extends its first exposed base. `asX()` gives it as its other base `X`.
- C++ calls overridden methods of `EXTENSIBLE` classes only.
- An exception thrown in Java code that C++ calls comes out of the C++ call unchanged, unless
  C++ called it on a thread of its own: then it is a `NativeException` with the same message.
- Two overloads that differ only in ways Java cannot see (`long` and `size_t`) become one, with
  a warning.
- Methods named like one of `Object`'s, or like a keyword, get a final `_`.
- A class whose static `from_string` returns an object of that class also has a constructor that
  calls it, with the same parameters: `new DayCountFraction("ACT/360")`, as in Python. A class
  that scripts may extend (`EXTENSIBLE`) keeps only its own constructors, and a public
  constructor with the same parameters wins. The static `fromString` stays.
  Both entry points preserve the read-only status of a `shared_ptr<const T>` result.

## C#

```csharp
class Weekdays : Calendar                                // an EXTENSIBLE class
{
    public override bool IsBusinessDay(DateOnly d) { ... }
}
Calendar.RegisterCalendar("MINE", new Weekdays());           // C++ now calls it
DateOnly next = new BusinessDayConvention("FOLLOWING,MINE").Adjust(day);
```

- It needs .NET 8 or later (no .NET Framework) and C# 9 or later; the generated code uses
  function pointers, so the assembly is compiled with `unsafe` code allowed.
- The classes are in the namespace of the library's package, each dot-separated part in
  Pascal case (`xsb_demo` becomes `XsbDemo`), and the runtime is in `XBind`.
  Methods and enumerators are Pascal case too (`FOLLOWING_DAY` is `FollowingDay`); when that
  would make two enumerators equal, the C++ names are kept.
- Every class is `partial`: `bindings/extensions/csharp/<Class>.cs` adds members to it.
- The native library is found through `XBIND_LIBRARY_PATH`, then beside the assembly
  (or in `runtimes/<rid>/native`), then in the application's folder. Its dependent shared
  libraries are listed in `<prefix>_capi.libraries` next to it and loaded first.
- `Dispose()` rejects new calls immediately. Active calls retain their handles until they return. An object that C++
  passes to an overridden method by reference is closed when that method returns, and using it
  later throws `ObjectDisposedException`.
- Changing an object that C++ returned as `const` is an `ArgumentException`.
- `Equals` uses the C++ `==`, and `GetHashCode` the C++ `hash()`. Without a `hash()` all
  objects of the class have one hash code, so large hash tables are slow. `ToString()` is the
  C++ `to_string()`.
- A class derives from its first exposed base. `AsX()` gives it as its other base `X`.
- A method that overrides a virtual one is `override` when the return type is the same or
  derived, and `new` when it is not.
- C++ calls overridden methods of `EXTENSIBLE` classes only.
- An exception thrown in C# code that C++ calls comes out of the C++ call unchanged, unless
  C++ called it on a thread of its own: then it is a `NativeException` with the same message.
- Two overloads that differ only in ways C# cannot see (`long` and `size_t`) become one, with
  a warning.
- A method named like one of `object`'s, like a keyword, or like its class gets a final `_`.
- A method named like a type (`Color()` next to `enum Color`) hides that type in the derived
  classes: write `Namespace.Color` there.
- Optionals of a `VALUE` that has `invalid()` are one `T?`, never `T??`. An optional of an
  optional is refused when the bindings are generated.
- A class whose static `from_string` returns an object of that class also has a constructor that
  calls it, as in Java: `new DayCountFraction("ACT/360")`.
  A `shared_ptr<const T>` result stays read-only through this constructor.

## Excel

```
A1: =DT.DAY_COUNT_FRACTION.NEW("ACT/360")        ->  day_count_fraction:k3x9q0-1
A2: =DT.YEARFRAC(A1, B1, C1)                     ->  0.502777…
A3: =EXAMPLETYPES.IBOR_INDEX_CONVENTION.MAKE("currency", "EUR", "tenor", "3M")
```

- Names are `<PREFIX>.<CLASS>.<METHOD>`, or what `EXCEL("…")` says. The first argument of a
  method is the cell with the object. An object is accepted wherever one of its bases is:
  inherited methods are under the name of the base class.
- Where an object is expected, a cell may hold the text that makes it, if its class has a public
  static `from_string` that takes the text and returns the class (the rule that makes
  `DayCountFraction("ACT/360")` work in Python): `=DT.EXAMPLETYPES_TENOR.KIND("1ECB")`,
  `=DT.BUSINESS_DAY_CONVENTION.ROLL_EXAMPLETYPES_TENOR(A1, B1, "2IM")`. No cell has to make the object
  first, and the object that a cell does make is accepted in the same places. The text is read each
  time the formula is calculated, and the object it makes lasts for that call only.
  Excel looks up live handles before trying `from_string`. Text containing a colon
  always goes through handle lookup. An expired custom handle without a colon
  can therefore be interpreted as input to `from_string`. A method that a class inherits is under the name of the base class, so it takes
  text only if that base class has the `from_string`.
- `.NEW` calls a constructor. A class without a public constructor whose `from_string` makes it
  (an abstract class too) gets a `.NEW` that calls `from_string`:
  `=DT.BUSINESS_DAY_CONVENTION.NEW("FOLLOWING,GBLO")`. `.MAKE` builds a class that has public fields: give the name of a
  field, its value, the next name, and so on, in any order. The others keep their default.
- When `from_string` returns `shared_ptr<const T>`, both literal text and a handle from
  `.NEW` give a read-only object. Passing it to a method or argument that requires
  mutable access returns `#VALUE!`.
- Loading an add-in opens a log window, one for each Excel. It shows, as they happen, what
  every add-in loaded, the reason of every `#VALUE!` and, for a library built with Logging,
  everything it logs. Closing it only hides it: `=<PREFIX>.SHOWLOG()` shows it again.
- For a button instead of a formula, `tools/excel_ribbon/install.ps1 -Destination <folder>`
  adds an XSigma tab to the ribbon for the current user (`-Uninstall` removes it).
- After a `#VALUE!`, `=<PREFIX>.LASTERROR()` gives the reason. An error value in an argument is
  passed on.
- An object belongs to the cell that made it and is replaced when that cell is calculated
  again. The last 256 replaced ones still work, because inserting a row moves cells without
  calculating them. `=<PREFIX>.HANDLES()` lists them all. Pasting an object as a value therefore
  breaks it sooner or later.
- By default a handle looks like `calendar:k3x9q0-7`. The middle part identifies the
  session. A library can [customize the handle in xbind.toml](annotations.md#excel-object-names)
  to show `Calendar[LDN].12:35:24-7` or `Calendar[LDN]-7`. The final index distinguishes
  objects within the add-in session, even when their labels and times match.
- Custom handles omit the session identifier and can repeat after restarting Excel.
  Press Ctrl+Alt+F9 when reopening a workbook to recalculate the cells that create objects
  before using their saved values.
- Functions that only change an object are left out, because Excel would not know to
  calculate the cells that use it again.
- Dates use the same serial and text conversions as Python. Format the result cell
  as a date to display the returned calendar day.
- Each add-in has its own objects: one made by one add-in cannot be used by another.
- Excel for Windows only, 64-bit or 32-bit. Many companies block add-ins that are not signed.

### 32-bit and 64-bit add-ins

An add-in loads only in the Excel of its own width (File > Account > About Excel). One build
tree makes one of them, so build twice. With Ninja and `clang-cl`, each in the matching Visual
Studio prompt (`vcvarsall.bat x64`, then `vcvarsall.bat x64_x86` for 32-bit):

```
cmake -S . -B build-x64 -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=clang-cl
cmake -S . -B build-x86 -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=clang-cl ^
      -DCMAKE_CXX_COMPILER_TARGET=i686-pc-windows-msvc
```

The libraries must be static (`-DBUILD_SHARED_LIBS=OFF`), and a 32-bit build takes
`LANGUAGES excel` alone: the Python module would need a 32-bit Python. A 32-bit add-in needs
MSVC or `clang-cl`. With `INSTALL`, `cmake --install` puts the 64-bit add-in in `excel/` and
the 32-bit one, which has the same name, in `excel/x86/`.

## C

`<module>_capi.h` documents every function. `xsigma_capi.h` describes how values are passed and
who releases them. It is meant for other languages' bindings more than for use by hand.
