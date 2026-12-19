// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
package io.xsigma.bind;

import java.io.IOException;
import java.io.InputStream;
import java.lang.foreign.Arena;
import java.lang.foreign.FunctionDescriptor;
import java.lang.foreign.Linker;
import java.lang.foreign.MemoryLayout;
import java.lang.foreign.MemorySegment;
import java.lang.foreign.SymbolLookup;
import java.lang.foreign.ValueLayout;
import java.lang.invoke.MethodHandle;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.function.Function;

/**
 * The C ABI library of one module. Used by generated code only.
 *
 * <p>It is taken from the directory named by the system property {@value #PATH_PROPERTY} if that
 * is set, else from {@code /native/<os>-<arch>/} in the module's jar.
 */
public final class Library {
    public static final String PATH_PROPERTY = "xsigma.bind.library.path";
    private static final int CAPI_VERSION = 3;

    private record Type(Class<? extends NativeObject> type,
            Function<Handle, ? extends NativeObject> make) {}

    /** C++ class name to Java class, for every loaded module. */
    private static final Map<String, Type> TYPES = new ConcurrentHashMap<>();
    /** C++ exception class to what makes its Java one, for every loaded module. */
    private static final Map<String, Function<String, Throwable>> ERRORS = new ConcurrentHashMap<>();
    private static final List<Library> LOADED = new CopyOnWriteArrayList<>();

    static {
        // C++ objects that outlive the virtual machine must not call into it.
        Runtime.getRuntime().addShutdownHook(new Thread(() -> LOADED.forEach(Library::shutdown)));
    }

    private static Path folder;

    private final String prefix;
    private final SymbolLookup symbols;
    private final MethodHandle lastError;
    private final MethodHandle lastErrorType;
    private final MethodHandle buildId;
    private final MethodHandle allocate;
    private final MethodHandle free;
    private final MethodHandle release;
    private final MethodHandle copy;
    private final MethodHandle typeName;
    private final MethodHandle scriptUser;
    private final MethodHandle shutdown;

    private Library(String prefix, Path file) {
        this.prefix = prefix;
        symbols = SymbolLookup.libraryLookup(file, Arena.global());
        var p = ValueLayout.ADDRESS;
        var l = ValueLayout.JAVA_LONG;
        lastError = find("_last_error", FunctionDescriptor.of(p));
        lastErrorType = find("_last_error_type", FunctionDescriptor.of(p));
        buildId = find("_build_id", FunctionDescriptor.of(p, p));
        allocate = find("_alloc", FunctionDescriptor.of(p, l));
        free = find("_free", FunctionDescriptor.ofVoid(p));
        release = find("_release", FunctionDescriptor.ofVoid(p));
        copy = find("_clone", FunctionDescriptor.of(ValueLayout.JAVA_INT, p, p));
        typeName = find("_type_name", FunctionDescriptor.of(p, p));
        scriptUser = find("_script_user", FunctionDescriptor.of(l, p));
        shutdown = find("_shutdown", FunctionDescriptor.ofVoid());
    }

    /**
     * Loads {@code <prefix>_capi}.
     *
     * @param anchor a class from the jar that holds the library
     * @param module the C++ module's name
     * @param imports libraries whose objects this one uses, by module name
     */
    public static Library load(Class<?> anchor, String prefix, String module,
            Map<String, Library> imports) {
        try {
            Library lib = new Library(prefix, locate(anchor, prefix));
            int version = (int) lib.find("_capi_version",
                    FunctionDescriptor.of(ValueLayout.JAVA_INT)).invokeExact();
            if (version != CAPI_VERSION) {
                throw new IllegalStateException(module + ": native library has C ABI version "
                        + version + ", this jar needs " + CAPI_VERSION);
            }
            imports.forEach((name, other) -> {
                String mine = lib.buildId(name);
                String theirs = other.buildId(name);
                if (mine == null || !mine.equals(theirs)) {
                    throw new IllegalStateException(module + " and the loaded " + name
                            + " library were not built with the same C++ headers of " + name
                            + ", compiler and options (" + mine + ", not " + theirs
                            + "); rebuild them together");
                }
            });
            LOADED.add(lib);
            return lib;
        } catch (Throwable t) {
            throw Call.failure(t);
        }
    }

    private static Path locate(Class<?> anchor, String prefix) throws IOException {
        String file = System.mapLibraryName(prefix + "_capi");
        String directory = System.getProperty(PATH_PROPERTY);
        if (directory != null) {
            for (String d : directory.split(java.io.File.pathSeparator)) {
                Path found = Path.of(d, file);
                if (Files.exists(found)) {
                    return found.toAbsolutePath();
                }
            }
        }
        // The C++ library itself, when it is a shared one that other jars use too.
        try (InputStream list = anchor.getResourceAsStream(
                "/native/" + platform() + "/" + prefix + "_capi.libraries")) {
            String names = list == null ? "" : new String(list.readAllBytes(), StandardCharsets.UTF_8);
            for (String name : names.lines().filter(n -> !n.isBlank()).toList()) {
                SymbolLookup.libraryLookup(extract(anchor, name), Arena.global()); // loads it
            }
        }
        return extract(anchor, file);
    }

    /** Copies a library out of the jar, next to the ones of other jars: they refer to it there. */
    private static Path extract(Class<?> anchor, String file) throws IOException {
        String resource = "/native/" + platform() + "/" + file;
        try (InputStream in = anchor.getResourceAsStream(resource)) {
            if (in == null) {
                throw new IllegalStateException(file + " was not found: not " + resource
                        + " in the jar of " + anchor.getName() + ", nor in -D" + PATH_PROPERTY);
            }
            synchronized (LOADED) {
                if (folder == null) {
                    folder = Files.createTempDirectory("xsigma-bind");
                    folder.toFile().deleteOnExit(); // deleted in reverse order: the files first
                }
            }
            Path out = folder.resolve(file);
            Files.copy(in, out);
            out.toFile().deleteOnExit();
            return out;
        }
    }

    private static String platform() {
        String os = System.getProperty("os.name").toLowerCase(Locale.ROOT);
        String arch = System.getProperty("os.arch").toLowerCase(Locale.ROOT);
        return (os.contains("mac") ? "macos" : os.contains("win") ? "windows" : "linux") + "-"
                + switch (arch) {
                    case "aarch64", "arm64" -> "arm64";
                    case "amd64", "x86_64" -> "x86_64";
                    default -> arch;
                };
    }

    private MethodHandle find(String suffix, FunctionDescriptor descriptor) {
        String name = prefix + suffix;
        return Linker.nativeLinker().downcallHandle(
                symbols.find(name).orElseThrow(() -> new IllegalStateException(
                        "the native library has no function " + name
                        + "; the jar and the library do not match")), descriptor);
    }

    /** {@code signature}: one letter per argument, P(ointer), I(nt), L(ong) or D(ouble). */
    public MethodHandle function(String suffix, String signature) {
        MemoryLayout[] args = signature.chars().mapToObj(c -> (MemoryLayout) switch (c) {
            case 'P' -> ValueLayout.ADDRESS;
            case 'I' -> ValueLayout.JAVA_INT;
            case 'L' -> ValueLayout.JAVA_LONG;
            default -> ValueLayout.JAVA_DOUBLE;
        }).toArray(MemoryLayout[]::new);
        return find(suffix, FunctionDescriptor.of(ValueLayout.JAVA_INT, args));
    }

    public <T extends NativeObject> void register(String cppName, Class<T> type,
            Function<Handle, T> make) {
        TYPES.put(cppName, new Type(type, make));
    }

    public void registerError(String cppName, Function<String, Throwable> make) {
        ERRORS.put(cppName, make);
    }

    public Call call() {
        return new Call(this);
    }

    /** The same C++ object as another of its classes. */
    public <T extends NativeObject> T view(NativeObject object, Class<T> type, String cppName) {
        MemorySegment mine = object.nativeHandle().copyFor(this);
        java.lang.ref.Reference.reachabilityFence(object);
        return type.cast(TYPES.get(cppName).make().apply(new Handle(this, mine, null)));
    }

    /**
     * The Java object for a handle that Java now owns: the original one if it is implemented in
     * Java, else one of the most derived class known, as long as that is a {@code declared}.
     */
    NativeObject wrap(long address, String declared) {
        if (address == 0) {
            return null;
        }
        MemorySegment object = MemorySegment.ofAddress(address);
        Type wanted = TYPES.get(declared);
        try {
            long user = (long) scriptUser.invokeExact(object);
            Callback c = user == 0 ? null : Callback.find(user);
            if (c != null && wanted.type().isInstance(c.target())) {
                NativeObject original = (NativeObject) c.target();
                release(object);
                return original;
            }
            Type actual = TYPES.get(text((MemorySegment) typeName.invokeExact(object)));
            if (actual == null || !wanted.type().isAssignableFrom(actual.type())) {
                actual = wanted;
            }
            return actual.make().apply(new Handle(this, object, null));
        } catch (Throwable t) {
            throw Call.failure(t);
        }
    }

    // ------------------------------------------------------------------ fixed C functions

    static String text(MemorySegment cString) {
        MemorySegment s = cString.reinterpret(Long.MAX_VALUE);
        int n = 0;
        while (s.get(ValueLayout.JAVA_BYTE, n) != 0) {
            ++n;
        }
        byte[] bytes = new byte[n];
        MemorySegment.copy(s, ValueLayout.JAVA_BYTE, 0, bytes, 0, n);
        return new String(bytes, StandardCharsets.UTF_8);
    }

    private String buildId(String module) {
        try (Arena arena = Arena.ofConfined()) {
            byte[] bytes = module.getBytes(StandardCharsets.UTF_8);
            MemorySegment name = arena.allocate(bytes.length + 1L);
            MemorySegment.copy(bytes, 0, name, ValueLayout.JAVA_BYTE, 0, bytes.length);
            MemorySegment s = (MemorySegment) buildId.invokeExact(name);
            return s.address() == 0 ? null : text(s);
        } catch (Throwable t) {
            throw Call.failure(t);
        }
    }

    String lastError() {
        try {
            return text((MemorySegment) lastError.invokeExact());
        } catch (Throwable t) {
            throw Call.failure(t);
        }
    }

    /** The exception for the last error if the C++ library declares its class, else null. */
    Throwable ownError(String message) {
        try {
            MemorySegment type = (MemorySegment) lastErrorType.invokeExact();
            Function<String, Throwable> make = type.address() == 0 ? null : ERRORS.get(text(type));
            return make == null ? null : make.apply(message);
        } catch (Throwable t) {
            throw Call.failure(t);
        }
    }

    MemorySegment allocate(long size) {
        try {
            MemorySegment s = (MemorySegment) allocate.invokeExact(size);
            if (s.address() == 0) {
                throw new OutOfMemoryError("native memory");
            }
            return s.reinterpret(Math.max(size, 1));
        } catch (Throwable t) {
            throw Call.failure(t);
        }
    }

    void free(MemorySegment memory) {
        try {
            free.invokeExact(memory);
        } catch (Throwable t) {
            throw Call.failure(t);
        }
    }

    void release(MemorySegment object) {
        try {
            release.invokeExact(object);
        } catch (Throwable t) {
            throw Call.failure(t);
        }
    }

    MemorySegment copy(MemorySegment object) {
        try (Call c = call()) {
            c.check((int) copy.invokeExact(object, c.out()));
            return MemorySegment.ofAddress(c.getLong());
        } catch (Throwable t) {
            throw Call.failure(t);
        }
    }

    private void shutdown() {
        try {
            shutdown.invokeExact();
        } catch (Throwable t) {
            throw Call.failure(t);
        }
    }
}
