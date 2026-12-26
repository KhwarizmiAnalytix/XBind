# Java binding pipeline

The Java backend uses XBind's C ABI for native calls. It does not use pybind11.

```text
api.json
  -> C ABI model
  -> C ABI shared library
  -> generated Java classes
  -> JAR
  -> Java caller
```

The C ABI is described in [the C binding pipeline](c-binding-pipeline.md).
Shared parsing is described in [the shared binding pipeline](binding-pipeline-overview.md).

## Generate Java bindings

Java requires JDK 22 or later, or JDK 21 with preview enabled.

```bash
python -m xbind generate \
  --model <build>/xbind/api.json \
  --lang java \
  --out <build>/xbind/j
```

Generated Java sources resemble:

```text
<build>/xbind/j/
└── src/
    └── example/
        └── library/
            ├── ExampleLibrary.java
            └── ExampleType.java
```

CMake also creates a JAR containing the Java classes and the native library
for the platform where it was built.

## Native calls

Java generated classes use `java.lang.foreign` method handles to call symbols
exported by the C ABI library.

The call path is:

```text
Java object
  -> generated Java method
  -> native C ABI function
  -> handle lookup
  -> C++ library implementation
  -> C ABI result
  -> Java result
```

Objects are held in Java through native handles. Their C++ lifetime is
managed by closeable Java objects and native reference counting.

## Generated Java types

Typical mappings:

| C++ type | Java type |
| --- | --- |
| `bool` | `boolean` |
| integer types | `int` or `long` |
| `double` | `double` |
| `std::string` | `String` |
| enum | Java `enum` |
| optional | nullable object |
| variant | `Object` |
| vector | array or `List<T>` |
| exposed class | Java class |

The language guide lists complete mappings in
[the language guide](languages.md).

## Objects and inheritance

Each generated Java class follows its first exposed C++ base class.
Additional bases are exposed through `asX()` methods.

Example:

```java
ExampleType object = new ExampleType();
double value = object.calculate(2.0);
object.close();
```

If a C++ class is marked extensible, Java may extend it and override virtual
methods. C++ calls those overrides through the C ABI callback bridge.

Java extensions may implement default interface methods. With CMake, place
Java extension files in:

```text
bindings/extensions/java/
```

## Exceptions

C++ exceptions are translated into Java exceptions by the C ABI implementation.

Native callback exceptions and C++ worker-thread behavior follow the rules
documented in [the language guide](languages.md).

## Packaging

Build a JAR through CMake:

```bash
cmake -S bindings -B build \
  -DCMAKE_BUILD_TYPE=Release \
  -DBINDINGS_LANGUAGES=java
cmake --build build --target ExampleLibrary_java
```

The JAR contains:

- Generated Java classes
- The platform native C ABI library
- Required native libraries
- JAR metadata

Build once per target platform. Keep the JAR and native library together.

When a JAR is built with JDK 21, it requires preview-enabled Java 21.
For JDK 22 or later, run Java with native access enabled where needed:

```bash
java --enable-native-access=ALL-UNNAMED
```
