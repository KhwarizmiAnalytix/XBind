// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
package io.xbind;

/** Types of {@code std::function} parameters; pass a lambda. F returns a value, A does not. */
public final class Functions {
    private Functions() {}

    @FunctionalInterface public interface F0<R> { R apply(); }
    @FunctionalInterface public interface F1<A, R> { R apply(A a); }
    @FunctionalInterface public interface F2<A, B, R> { R apply(A a, B b); }
    @FunctionalInterface public interface F3<A, B, C, R> { R apply(A a, B b, C c); }
    @FunctionalInterface public interface F4<A, B, C, D, R> { R apply(A a, B b, C c, D d); }
    @FunctionalInterface public interface A0 { void apply(); }
    @FunctionalInterface public interface A1<A> { void apply(A a); }
    @FunctionalInterface public interface A2<A, B> { void apply(A a, B b); }
    @FunctionalInterface public interface A3<A, B, C> { void apply(A a, B b, C c); }
    @FunctionalInterface public interface A4<A, B, C, D> { void apply(A a, B b, C c, D d); }
}
