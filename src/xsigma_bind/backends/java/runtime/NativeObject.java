// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
package io.xsigma.bind;

import java.lang.ref.Cleaner;

/**
 * Base of every generated class: a C++ object shared between Java and C++.
 *
 * <p>{@link #close()} rejects new uses immediately. Calls already using the handle
 * retain it until they return. This does not synchronize mutations of the C++ object.
 */
public abstract class NativeObject implements AutoCloseable {
    private static final Cleaner CLEANER = Cleaner.create();

    private Handle handle;
    private Cleaner.Cleanable cleanable;

    protected NativeObject(Handle handle) {
        if (handle != null) {
            nativeAttach(handle);
        }
    }

    final void nativeAttach(Handle value) {
        handle = value;
        cleanable = CLEANER.register(this, value);
    }

    final Handle nativeHandle() {
        if (handle == null) {
            throw new IllegalStateException("the native object has not been constructed");
        }
        return handle;
    }

    /** Whether C++ calls this object's Java methods. */
    protected final boolean nativeIsScript() {
        return nativeHandle().callback != null;
    }

    /** Releases Java's share of the C++ object. Any later call on this object throws. */
    @Override
    public void close() {
        if (cleanable != null) {
            cleanable.clean();
        }
    }
}
