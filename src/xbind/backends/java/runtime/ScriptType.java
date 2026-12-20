// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
package io.xbind;

import java.lang.reflect.Method;
import java.util.List;

/** The C++ virtual methods of a class that Java may override. Used by generated code only. */
public final class ScriptType<T extends NativeObject> {
    /** Runs method number {@code method} of {@code self}. */
    public interface Dispatch<T> {
        void run(T self, int method, Reader in, Writer out);
    }

    /** A virtual method; its position in the list is its number. */
    public record Virtual(String name, Class<?>... parameters) {}

    final Class<T> type;
    final Dispatch<T> dispatch;
    private final ClassValue<Long> overridden;

    public ScriptType(Class<T> type, Dispatch<T> dispatch, List<Virtual> methods) {
        this.type = type;
        this.dispatch = dispatch;
        this.overridden = new ClassValue<>() {
            @Override
            protected Long computeValue(Class<?> c) {
                long mask = 0;
                for (int i = 0; i < methods.size(); ++i) {
                    if (overrides(c, methods.get(i))) {
                        mask |= 1L << i;
                    }
                }
                return mask;
            }
        };
    }

    /** Looks between the object's class and {@code type}: everything there is user code. */
    private boolean overrides(Class<?> c, Virtual v) {
        for (Class<?> k = c; k != null && k != type; k = k.getSuperclass()) {
            for (Method m : k.getDeclaredMethods()) {
                if (m.getName().equals(v.name())
                        && java.util.Arrays.equals(m.getParameterTypes(), v.parameters())) {
                    return true;
                }
            }
        }
        return false;
    }

    /** Bit n says that the class of {@code self} overrides method n. */
    public long overridden(T self) {
        return overridden.get(self.getClass());
    }
}
