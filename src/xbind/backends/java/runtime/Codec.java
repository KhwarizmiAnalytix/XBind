// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
package io.xbind;

import java.time.LocalDate;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.BiConsumer;
import java.util.function.Function;
import java.util.function.LongFunction;
import java.util.function.ToIntFunction;
import java.util.stream.Collectors;
import java.util.stream.Stream;

/** How a Java type is packed (format: xsigma_capi.h). Used by generated code only. */
public interface Codec<T> {
    void write(Writer w, T value);

    T read(Reader r);

    static <T> Codec<T> of(BiConsumer<Writer, T> write, Function<Reader, T> read) {
        return new Codec<>() {
            @Override
            public void write(Writer w, T value) {
                write.accept(w, value);
            }

            @Override
            public T read(Reader r) {
                return read.apply(r);
            }
        };
    }

    Codec<Boolean> BOOL = of((w, v) -> w.putByte(v ? 1 : 0), r -> r.getByte() != 0);
    Codec<Integer> INT = of((w, v) -> w.putLong(v), r -> Math.toIntExact(r.getLong()));
    Codec<Long> LONG = of((w, v) -> w.putLong(v), Reader::getLong);
    Codec<Double> DOUBLE = of((w, v) -> w.putDouble(v), Reader::getDouble);
    Codec<String> STRING = of(Writer::putString, Reader::getString);
    Codec<LocalDate> DATE =
            of((w, v) -> w.putLong(Call.date(v)), r -> Call.date(Math.toIntExact(r.getLong())));
    Codec<double[]> DOUBLES = of(Writer::putDoubles, Reader::getDoubles);
    Codec<int[]> INTS = of(
            (w, v) -> {
                w.putLong(v.length);
                for (int x : v) {
                    w.putLong(x);
                }
            },
            r -> {
                int[] out = new int[r.getCount()];
                for (int i = 0; i < out.length; ++i) {
                    out[i] = Math.toIntExact(r.getLong());
                }
                return out;
            });
    Codec<long[]> LONGS = of(
            (w, v) -> {
                w.putLong(v.length);
                for (long x : v) {
                    w.putLong(x);
                }
            },
            r -> {
                long[] out = new long[r.getCount()];
                for (int i = 0; i < out.length; ++i) {
                    out[i] = r.getLong();
                }
                return out;
            });

    static <E extends Enum<E>> Codec<E> enumeration(ToIntFunction<E> value, LongFunction<E> of) {
        return of((w, v) -> w.putLong(value.applyAsInt(v)), r -> of.apply(r.getLong()));
    }

    static <T extends NativeObject> Codec<T> object(Class<T> type, String cppName) {
        return of(Writer::putObject,
                r -> type.cast(r.library.wrap(r.getLong(), cppName)));
    }

    /** {@code std::optional}, and VALUE types with an invalid state: absent is null. */
    static <T> Codec<T> optional(Codec<T> value) {
        return of(
                (w, v) -> {
                    w.putByte(v == null ? 0 : 1);
                    if (v != null) {
                        value.write(w, v);
                    }
                },
                r -> r.getByte() == 0 ? null : value.read(r));
    }

    static <T> Codec<List<T>> list(Codec<T> element) {
        return of(
                (w, v) -> {
                    w.putLong(v.size());
                    v.forEach(x -> element.write(w, x));
                },
                r -> {
                    int n = r.getCount();
                    List<T> out = new ArrayList<>(n);
                    for (int i = 0; i < n; ++i) {
                        out.add(element.read(r));
                    }
                    return out;
                });
    }

    static <K, V> Codec<Map<K, V>> map(Codec<K> key, Codec<V> value) {
        return of(
                (w, v) -> {
                    w.putLong(v.size());
                    v.forEach((k, x) -> {
                        key.write(w, k);
                        value.write(w, x);
                    });
                },
                r -> {
                    Map<K, V> out = new LinkedHashMap<>();
                    for (int n = r.getCount(); n > 0; --n) {
                        K k = key.read(r);
                        out.put(k, value.read(r));
                    }
                    return out;
                });
    }

    static <A, B> Codec<Tuple2<A, B>> tuple(Codec<A> a, Codec<B> b) {
        return of(
                (w, v) -> {
                    a.write(w, v.first());
                    b.write(w, v.second());
                },
                r -> new Tuple2<>(a.read(r), b.read(r)));
    }

    static <A, B, C> Codec<Tuple3<A, B, C>> tuple(Codec<A> a, Codec<B> b, Codec<C> c) {
        return of(
                (w, v) -> {
                    a.write(w, v.first());
                    b.write(w, v.second());
                    c.write(w, v.third());
                },
                r -> new Tuple3<>(a.read(r), b.read(r), c.read(r)));
    }

    static <A, B, C, D> Codec<Tuple4<A, B, C, D>> tuple(
            Codec<A> a, Codec<B> b, Codec<C> c, Codec<D> d) {
        return of(
                (w, v) -> {
                    a.write(w, v.first());
                    b.write(w, v.second());
                    c.write(w, v.third());
                    d.write(w, v.fourth());
                },
                r -> new Tuple4<>(a.read(r), b.read(r), c.read(r), d.read(r)));
    }

    /** One of the types of a {@code std::variant}. */
    record Alternative<T>(Class<?> type, Codec<T> codec) {
        @SuppressWarnings("unchecked")
        void write(Writer w, Object value) {
            codec.write(w, (T) value);
        }
    }

    static <T> Alternative<T> alternative(Class<?> type, Codec<T> codec) {
        return new Alternative<>(type, codec);
    }

    /** {@code std::variant}: an object of one of the types; a number may widen, as in Java. */
    static Codec<Object> variant(Alternative<?>... alternatives) {
        return of(
                (w, v) -> {
                    for (Object x = v; x != null; x = wider(x)) {
                        for (int i = 0; i < alternatives.length; ++i) {
                            if (alternatives[i].type().isInstance(x)) {
                                w.putByte(i);
                                alternatives[i].write(w, x);
                                return;
                            }
                        }
                    }
                    throw new IllegalArgumentException("expected "
                            + Stream.of(alternatives).map(a -> a.type().getSimpleName())
                                    .collect(Collectors.joining(" or "))
                            + ", got " + (v == null ? "null" : v.getClass().getSimpleName()));
                },
                r -> alternatives[r.getByte()].codec().read(r));
    }

    private static Object wider(Object value) {
        if (value instanceof Integer i) {
            return i.longValue();
        }
        return value instanceof Long || value instanceof Float
                ? ((Number) value).doubleValue() : null;
    }
}
