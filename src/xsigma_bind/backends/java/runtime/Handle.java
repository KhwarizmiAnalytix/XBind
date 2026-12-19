// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
package io.xsigma.bind;

import java.lang.foreign.MemorySegment;

/** Owns one {@code xsigma_object*}. Used by generated code only. */
public final class Handle implements Runnable {
    final Library library;
    /** The Java side of an object implemented in Java, else null. */
    final Callback callback;
    private MemorySegment address;

    Handle(Library library, MemorySegment address, Callback callback) {
        this.library = library;
        this.address = address;
        this.callback = callback;
    }

    private int users;
    private boolean closed;

    synchronized MemorySegment acquire() {
        if (closed) {
            throw new IllegalStateException("the native object has been closed");
        }
        ++users;
        return address;
    }

    MemorySegment copyFor(Library target) {
        MemorySegment source = acquire();
        try {
            return target.copy(source);
        } finally {
            releaseUse();
        }
    }

    void releaseUse() {
        finish(false);
    }

    @Override
    public void run() {
        finish(true);
    }

    // Never hold the monitor across a native call: destruction can call into Java.
    private void finish(boolean closing) {
        MemorySegment old;
        synchronized (this) {
            if (closing) {
                closed = true;
            } else {
                --users;
            }
            if (!closed || users != 0 || address == null) {
                return;
            }
            old = address;
            address = null;
        }
        library.release(old);
        if (callback != null) {
            callback.ownerClosed();
        }
    }
}
