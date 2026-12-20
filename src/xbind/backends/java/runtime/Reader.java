// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
package io.xbind;

import java.lang.foreign.MemorySegment;
import java.lang.foreign.ValueLayout;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

/** Reads a packed buffer whose objects now belong to Java. Used by generated code only. */
public final class Reader {
    final Library library;
    private final MemorySegment data;
    private final List<NativeObject> lent = new ArrayList<>();
    private long at;

    Reader(Library library, MemorySegment data) {
        this.library = library;
        this.data = data;
    }

    byte getByte() {
        return data.get(ValueLayout.JAVA_BYTE, at++);
    }

    long getLong() {
        long value = data.get(ValueLayout.JAVA_LONG_UNALIGNED, at);
        at += 8;
        return value;
    }

    double getDouble() {
        double value = data.get(ValueLayout.JAVA_DOUBLE_UNALIGNED, at);
        at += 8;
        return value;
    }

    int getCount() {
        return Math.toIntExact(getLong());
    }

    double[] getDoubles() {
        double[] values = new double[getCount()];
        MemorySegment.copy(data, ValueLayout.JAVA_DOUBLE_UNALIGNED, at, values, 0, values.length);
        at += 8L * values.length;
        return values;
    }

    String getString() {
        byte[] bytes = new byte[getCount()];
        MemorySegment.copy(data, ValueLayout.JAVA_BYTE, at, bytes, 0, bytes.length);
        at += bytes.length;
        return new String(bytes, StandardCharsets.UTF_8);
    }

    /** An object C++ lends for the duration of a callback: closed when the callback returns. */
    public <T extends NativeObject> T lent(Codec<T> codec) {
        T value = codec.read(this);
        if (value != null && !value.nativeIsScript()) {
            lent.add(value);
        }
        return value;
    }

    void closeLent() {
        lent.forEach(NativeObject::close);
    }
}
