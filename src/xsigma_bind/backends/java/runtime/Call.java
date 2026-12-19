// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
package io.xsigma.bind;

import java.lang.foreign.Arena;
import java.lang.foreign.MemorySegment;
import java.lang.foreign.ValueLayout;
import java.lang.ref.Reference;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.List;

/**
 * One call of a C function: converts arguments and results, and keeps everything passed to C++
 * alive until it returns. Used by generated code only.
 */
public final class Call implements AutoCloseable {
    private static final int CALLBACK_FAILED = 4;

    private final Library library;
    private final Arena arena = Arena.ofConfined();
    private final List<NativeObject> used = new ArrayList<>();
    private final List<Callback> passed = new ArrayList<>();
    private MemorySegment out;
    private long size;
    private boolean closed;
    private Callback script;

    Call(Library library) {
        this.library = library;
    }

    @Override
    public void close() {
        if (closed) {
            return;
        }
        closed = true;
        for (NativeObject value : used) {
            value.nativeHandle().releaseUse();
        }
        passed.forEach(Callback::drop);
        if (script != null) {
            script.ownerClosed(); // the constructor failed
        }
        arena.close();
        Reference.reachabilityFence(used);
    }

    // ------------------------------------------------------------------ arguments

    public MemorySegment in(NativeObject value) {
        if (value == null) {
            return MemorySegment.NULL;
        }
        if (closed) {
            throw new IllegalStateException("call is closed");
        }
        Handle handle = value.nativeHandle();
        MemorySegment address = handle.acquire();
        try {
            used.add(value);
        } catch (Throwable error) {
            handle.releaseUse();
            throw error;
        }
        return address;
    }

    public MemorySegment in(String value) {
        if (value == null) {
            return MemorySegment.NULL;
        }
        if (value.indexOf('\0') >= 0) {
            throw new IllegalArgumentException("the text contains a NUL character");
        }
        byte[] bytes = value.getBytes(StandardCharsets.UTF_8);
        MemorySegment s = arena.allocate(bytes.length + 1L);
        MemorySegment.copy(bytes, 0, s, ValueLayout.JAVA_BYTE, 0, bytes.length);
        return s;
    }

    /** yyyymmdd, 0 for null. */
    public static int date(LocalDate d) {
        return d == null ? 0 : d.getYear() * 10000 + d.getMonthValue() * 100 + d.getDayOfMonth();
    }

    public static LocalDate date(int d) {
        return d == 0 ? null : LocalDate.of(d / 10000, d / 100 % 100, d % 100);
    }

    /** {@link #size()} then gives its size, the next C argument. */
    public <T> MemorySegment pack(Codec<T> codec, T value) {
        Writer w = new Writer(library, this);
        codec.write(w, value);
        size = w.size();
        return w.copyTo(arena);
    }

    public long size() {
        return size;
    }

    public MemorySegment function(Object function, Callbacks body) {
        if (function == null) {
            return MemorySegment.NULL;
        }
        Callback c = new Callback(library, function, (f, method, in, w) -> body.run(in, w), false);
        passed.add(c);
        return c.struct(arena);
    }

    /** Reads the arguments of a function, calls it and writes its result. */
    public interface Callbacks {
        void run(Reader in, Writer out);
    }

    public <T extends NativeObject> MemorySegment script(ScriptType<T> type, T self) {
        script = new Callback(library, self,
                (o, method, in, w) -> type.dispatch.run(type.type.cast(o), method, in, w), true);
        passed.add(script);
        return script.struct(arena);
    }

    // ------------------------------------------------------------------ results

    public MemorySegment out() {
        out = arena.allocate(16, 8);
        return out.asSlice(0, 8);
    }

    public MemorySegment outSize() {
        return out.asSlice(8, 8);
    }

    public void check(int status) {
        if (status == 0) {
            return;
        }
        String message = library.lastError();
        Throwable own = library.ownError(message);
        if (own != null) {
            throw failure(own);
        }
        if (status == CALLBACK_FAILED) {
            Throwable cause = Callback.takeFailure();
            if (cause != null && message.equals(cause.toString())) {
                throw failure(cause);
            }
        }
        throw switch (status) {
            case 1 -> new IllegalArgumentException(message);
            case 2 -> new IndexOutOfBoundsException(message);
            case 5 -> new ArithmeticException(message);
            case 6 -> throw new OutOfMemoryError(message);
            default -> new NativeException(message);
        };
    }

    /** {@code t} as something a method without a throws clause can throw. */
    public static RuntimeException failure(Throwable t) {
        if (t instanceof Error e) {
            throw e;
        }
        return t instanceof RuntimeException r ? r : new RuntimeException(t);
    }

    public boolean getBool() {
        return getInt() != 0;
    }

    public int getInt() {
        return out.get(ValueLayout.JAVA_INT, 0);
    }

    public long getLong() {
        return out.get(ValueLayout.JAVA_LONG, 0);
    }

    public double getDouble() {
        return out.get(ValueLayout.JAVA_DOUBLE, 0);
    }

    public LocalDate getDate() {
        return date(getInt());
    }

    public String getString() {
        MemorySegment s = out.get(ValueLayout.ADDRESS, 0);
        if (s.address() == 0) {
            return null;
        }
        try {
            return Library.text(s);
        } finally {
            library.free(s);
        }
    }

    public <T extends NativeObject> T getObject(Class<T> type, String cppName) {
        return type.cast(library.wrap(getLong(), cppName));
    }

    public <T> T unpack(Codec<T> codec) {
        MemorySegment data = out.get(ValueLayout.ADDRESS, 0);
        try {
            long n = out.get(ValueLayout.JAVA_LONG, 8);
            return codec.read(new Reader(library, data.reinterpret(n)));
        } finally {
            library.free(data);
        }
    }

    /** Gives a new Java object the C++ object this call made. */
    public void attach(NativeObject object) {
        object.nativeAttach(
                new Handle(library, MemorySegment.ofAddress(getLong()), script));
        script = null;
    }
}
