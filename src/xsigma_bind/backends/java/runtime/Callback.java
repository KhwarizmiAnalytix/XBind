// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
package io.xsigma.bind;

import java.lang.foreign.Arena;
import java.lang.foreign.FunctionDescriptor;
import java.lang.foreign.Linker;
import java.lang.foreign.MemorySegment;
import java.lang.foreign.ValueLayout;
import java.lang.invoke.MethodHandles;
import java.lang.invoke.MethodType;
import java.lang.ref.WeakReference;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicLong;

/**
 * Java code that C++ can call: a function, or an object whose class overrides virtual methods.
 *
 * <p>C++ knows it by number. It is held strongly only while C++ (or a running call) keeps it, so
 * a Java object that C++ has let go of can be collected.
 */
final class Callback {
    /** Runs method number {@code method}: reads the arguments, calls Java, writes the result. */
    interface Body {
        void run(Object target, int method, Reader in, Writer out);
    }

    private static final Map<Long, Callback> LIVE = new ConcurrentHashMap<>();
    private static final AtomicLong NEXT = new AtomicLong(1);
    /** The exception behind this thread's last failed callback, so it can be thrown again. */
    private static final ThreadLocal<Throwable> FAILED = new ThreadLocal<>();

    private static final MemorySegment INVOKE;
    private static final MemorySegment RETAIN;
    private static final MemorySegment RELEASE;

    static {
        var p = ValueLayout.ADDRESS;
        var l = ValueLayout.JAVA_LONG;
        var i = ValueLayout.JAVA_INT;
        var seg = MemorySegment.class;
        INVOKE = stub("invoke",
                MethodType.methodType(int.class, seg, int.class, seg, long.class, seg, seg),
                FunctionDescriptor.of(i, p, i, p, l, p, p));
        RETAIN = stub("retain", MethodType.methodType(void.class, seg),
                FunctionDescriptor.ofVoid(p));
        RELEASE = stub("release", MethodType.methodType(void.class, seg),
                FunctionDescriptor.ofVoid(p));
    }

    private static MemorySegment stub(String name, MethodType type, FunctionDescriptor descriptor) {
        try {
            return Linker.nativeLinker().upcallStub(
                    MethodHandles.lookup().findStatic(Callback.class, name, type), descriptor,
                    Arena.global());
        } catch (ReflectiveOperationException e) {
            throw new ExceptionInInitializerError(e);
        }
    }

    private final long id = NEXT.getAndIncrement();
    private final Library library;
    private final WeakReference<Object> target;
    private final Body body;
    /** Whether a Java object owns this callback (else only C++ and running calls do). */
    private boolean owned;
    private Object strong;
    private int kept;

    /** Starts kept once, for the call that passes it to C++. */
    Callback(Library library, Object target, Body body, boolean owned) {
        this.library = library;
        this.target = new WeakReference<>(target);
        this.body = body;
        this.owned = owned;
        this.strong = target;
        this.kept = 1;
        LIVE.put(id, this);
    }

    static Callback find(long id) {
        return LIVE.get(id);
    }

    Object target() {
        return target.get();
    }

    synchronized void keep() {
        ++kept;
        strong = target.get();
    }

    synchronized void drop() {
        if (--kept == 0) {
            strong = null;
            if (!owned) {
                LIVE.remove(id);
            }
        }
    }

    synchronized void ownerClosed() {
        owned = false;
        if (kept == 0) {
            LIVE.remove(id);
        }
    }

    /** A C {@code xsigma_callback}. */
    MemorySegment struct(Arena arena) {
        MemorySegment s = arena.allocate(32, 8);
        s.set(ValueLayout.ADDRESS, 0, MemorySegment.ofAddress(id));
        s.set(ValueLayout.ADDRESS, 8, INVOKE);
        s.set(ValueLayout.ADDRESS, 16, RETAIN);
        s.set(ValueLayout.ADDRESS, 24, RELEASE);
        return s;
    }

    static Throwable takeFailure() {
        Throwable t = FAILED.get();
        FAILED.remove();
        return t;
    }

    // ---- called from C++, on any thread; an exception must not leave these methods

    private static void retain(MemorySegment user) {
        Callback c = LIVE.get(user.address());
        if (c != null) {
            c.keep();
        }
    }

    private static void release(MemorySegment user) {
        Callback c = LIVE.get(user.address());
        if (c != null) {
            c.drop();
        }
    }

    private static int invoke(MemorySegment user, int method, MemorySegment args, long size,
            MemorySegment result, MemorySegment resultSize) {
        MemorySegment to = result.reinterpret(8);
        MemorySegment toSize = resultSize.reinterpret(8);
        Callback c = LIVE.get(user.address());
        Object self = c == null ? null : c.target.get();
        if (self == null) {
            return 1;
        }
        Reader in = new Reader(c.library, args.reinterpret(size));
        Writer out = new Writer(c.library, null);
        try {
            try {
                c.body.run(self, method, in, out);
            } finally {
                in.closeLent();
            }
            out.give(to, toSize);
            return 0;
        } catch (Throwable t) {
            try {
                FAILED.set(t);
                out.discard();
                byte[] text = t.toString().getBytes(java.nio.charset.StandardCharsets.UTF_8);
                MemorySegment message = c.library.allocate(text.length);
                MemorySegment.copy(text, 0, message, ValueLayout.JAVA_BYTE, 0, text.length);
                to.set(ValueLayout.ADDRESS, 0, message);
                toSize.set(ValueLayout.JAVA_LONG, 0, text.length);
            } catch (Throwable ignored) {
                // Out of memory: C++ reports "callback failed".
            }
            return 1;
        }
    }
}
