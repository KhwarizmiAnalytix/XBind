// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
package io.xsigma.bind;

import java.lang.foreign.Arena;
import java.lang.foreign.MemorySegment;
import java.lang.foreign.ValueLayout;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

/** Builds a packed buffer (format: xsigma_capi.h). Used by generated code only. */
public final class Writer {
    private final Library library;
    private final Call call;
    private final List<MemorySegment> given = new ArrayList<>();
    private MemorySegment data = MemorySegment.ofArray(new byte[64]);
    private long size;

    /** @param call owns argument leases, or null for a callback returning owned copies. */
    Writer(Library library, Call call) {
        this.library = library;
        this.call = call;
    }

    private long grow(long bytes) {
        long at = size;
        size = Math.addExact(size, bytes);
        if (size > data.byteSize()) {
            MemorySegment larger =
                    MemorySegment.ofArray(new byte[Math.toIntExact(Math.max(size, 2 * at))]);
            MemorySegment.copy(data, 0, larger, 0, at);
            data = larger;
        }
        return at;
    }

    void putByte(int value) {
        data.set(ValueLayout.JAVA_BYTE, grow(1), (byte) value);
    }

    void putLong(long value) {
        long at = grow(8); // before reading `data`, which it may replace
        data.set(ValueLayout.JAVA_LONG_UNALIGNED, at, value);
    }

    void putDouble(double value) {
        long at = grow(8);
        data.set(ValueLayout.JAVA_DOUBLE_UNALIGNED, at, value);
    }

    void putDoubles(double[] values) {
        putLong(values.length);
        long at = grow(8L * values.length);
        MemorySegment.copy(values, 0, data, ValueLayout.JAVA_DOUBLE_UNALIGNED, at, values.length);
    }

    void putString(String value) {
        byte[] bytes = value.getBytes(StandardCharsets.UTF_8);
        putLong(bytes.length);
        MemorySegment.copy(bytes, 0, data, ValueLayout.JAVA_BYTE, grow(bytes.length), bytes.length);
    }

    void putObject(NativeObject value) {
        if (value == null) {
            putLong(0);
            return;
        }
        MemorySegment address;
        if (call != null) {
            address = call.in(value);
        } else {
            address = value.nativeHandle().copyFor(library);
            given.add(address);
        }
        putLong(address.address());
    }

    long size() {
        return size;
    }

    MemorySegment copyTo(Arena arena) {
        MemorySegment out = arena.allocate(Math.max(size, 1), 8);
        MemorySegment.copy(data, 0, out, 0, size);
        return out;
    }

    /** Hands the buffer to C++, as the result of a callback. */
    void give(MemorySegment result, MemorySegment resultSize) {
        MemorySegment out = library.allocate(size);
        MemorySegment.copy(data, 0, out, 0, size);
        result.set(ValueLayout.ADDRESS, 0, out);
        resultSize.set(ValueLayout.JAVA_LONG, 0, size);
        given.clear();
    }

    void discard() {
        given.forEach(library::release);
        given.clear();
        size = 0;
    }
}
