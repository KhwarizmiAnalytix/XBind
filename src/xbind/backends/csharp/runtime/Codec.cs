// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
#nullable enable
using System;
using System.Collections.Generic;

namespace XBind;

/// <summary>A codec whose type is known at run time only: one of the types of a variant.</summary>
public abstract class Codec
{
    internal abstract Type Type { get; }

    internal abstract bool Takes(object value);

    internal abstract void WriteObject(Writer w, object value);

    internal abstract object? ReadObject(Reader r);
}

/// <summary>How a .NET type is packed (format: xsigma_capi.h). Used by generated code only.</summary>
public abstract class Codec<T> : Codec
{
    public abstract void Write(Writer w, T value);

    public abstract T Read(Reader r);

    internal override Type Type => Nullable.GetUnderlyingType(typeof(T)) ?? typeof(T);

    internal override bool Takes(object value) => value is T;

    internal override void WriteObject(Writer w, object value) => Write(w, (T)value);

    internal override object? ReadObject(Reader r) => Read(r);
}

internal sealed class DelegateCodec<T> : Codec<T>
{
    private readonly Action<Writer, T> write;
    private readonly Func<Reader, T> read;

    internal DelegateCodec(Action<Writer, T> write, Func<Reader, T> read)
    {
        this.write = write;
        this.read = read;
    }

    public override void Write(Writer w, T value) => write(w, value);

    public override T Read(Reader r) => read(r);
}

/// <summary>The codecs of the types C++ code can use. Used by generated code only.</summary>
public static class Codecs
{
    private static Codec<T> Make<T>(Action<Writer, T> write, Func<Reader, T> read) =>
        new DelegateCodec<T>(write, read);

    public static readonly Codec<bool> Bool = Make<bool>((w, v) => w.PutByte(v ? 1 : 0), r => r.GetByte() != 0);

    public static readonly Codec<int> Int = Make<int>((w, v) => w.PutLong(v), r => checked((int)r.GetLong()));

    public static readonly Codec<long> Long = Make<long>((w, v) => w.PutLong(v), r => r.GetLong());

    public static readonly Codec<double> Double = Make<double>((w, v) => w.PutDouble(v), r => r.GetDouble());

    public static readonly Codec<string> String = Make<string>((w, v) => w.PutString(v), r => r.GetString());

    public static readonly Codec<DateOnly> Date = Make<DateOnly>(
        (w, v) => w.PutLong(Call.DateIn(v)),
        r => Call.DateOut(checked((int)r.GetLong())) ?? throw new InvalidOperationException("C++ returned no date"));

    public static readonly Codec<double[]> Doubles = Make<double[]>((w, v) => w.PutDoubles(v), r => r.GetDoubles());

    public static readonly Codec<int[]> Ints = Make<int[]>(
        (w, v) =>
        {
            w.PutLong(v.Length);
            foreach (int x in v)
            {
                w.PutLong(x);
            }
        },
        r =>
        {
            int[] values = new int[r.GetCount()];
            for (int i = 0; i < values.Length; ++i)
            {
                values[i] = checked((int)r.GetLong());
            }
            return values;
        });

    public static readonly Codec<long[]> Longs = Make<long[]>(
        (w, v) =>
        {
            w.PutLong(v.Length);
            foreach (long x in v)
            {
                w.PutLong(x);
            }
        },
        r =>
        {
            long[] values = new long[r.GetCount()];
            for (int i = 0; i < values.Length; ++i)
            {
                values[i] = r.GetLong();
            }
            return values;
        });

    public static Codec<T> Enumeration<T>()
        where T : struct, Enum =>
        Make<T>((w, v) => w.PutLong(Convert.ToInt32(v)), r => Call.EnumOut<T>(r.GetLong()));

    public static Codec<T> Object<T>(string cppName)
        where T : NativeObject =>
        Make<T>((w, v) => w.PutObject(v), r => (T)r.Library.Wrap(r.GetLong(), cppName)!);

    /// <summary><c>std::optional</c>, and VALUE types with an invalid state: absent is null.</summary>
    public static Codec<T?> OptionalStruct<T>(Codec<T> value)
        where T : struct =>
        Make<T?>(
            (w, v) =>
            {
                w.PutByte(v.HasValue ? 1 : 0);
                if (v.HasValue)
                {
                    value.Write(w, v.Value);
                }
            },
            r => r.GetByte() == 0 ? null : value.Read(r));

    public static Codec<T?> OptionalClass<T>(Codec<T> value)
        where T : class =>
        Make<T?>(
            (w, v) =>
            {
                w.PutByte(v is null ? 0 : 1);
                if (v is not null)
                {
                    value.Write(w, v);
                }
            },
            r => r.GetByte() == 0 ? null : value.Read(r));

    /// <summary>
    /// An optional of a type that is already nullable: one nullable type, packed as the flag
    /// of the optional and the flag of the inner type.
    /// </summary>
    public static Codec<T?> PresentStruct<T>(Codec<T?> inner)
        where T : struct =>
        Make<T?>(
            (w, v) =>
            {
                w.PutByte(v.HasValue ? 1 : 0);
                if (v.HasValue)
                {
                    inner.Write(w, v);
                }
            },
            r => r.GetByte() == 0 ? null : inner.Read(r));

    public static Codec<T?> PresentClass<T>(Codec<T?> inner)
        where T : class =>
        Make<T?>(
            (w, v) =>
            {
                w.PutByte(v is null ? 0 : 1);
                if (v is not null)
                {
                    inner.Write(w, v);
                }
            },
            r => r.GetByte() == 0 ? null : inner.Read(r));

    public static Codec<List<T>> ListOf<T>(Codec<T> element) =>
        Make<List<T>>(
            (w, v) =>
            {
                w.PutLong(v.Count);
                foreach (T x in v)
                {
                    element.Write(w, x);
                }
            },
            r =>
            {
                int n = r.GetCount();
                List<T> values = new(Math.Min(n, 1 << 16));
                for (int i = 0; i < n; ++i)
                {
                    values.Add(element.Read(r));
                }
                return values;
            });

    public static Codec<Dictionary<K, V>> MapOf<K, V>(Codec<K> key, Codec<V> value)
        where K : notnull =>
        Make<Dictionary<K, V>>(
            (w, v) =>
            {
                w.PutLong(v.Count);
                foreach (KeyValuePair<K, V> pair in v)
                {
                    key.Write(w, pair.Key);
                    value.Write(w, pair.Value);
                }
            },
            r =>
            {
                Dictionary<K, V> values = new();
                for (int n = r.GetCount(); n > 0; --n)
                {
                    K k = key.Read(r);
                    values[k] = value.Read(r);
                }
                return values;
            });

    public static Codec<(A, B)> TupleOf<A, B>(Codec<A> a, Codec<B> b) =>
        Make<(A, B)>(
            (w, v) =>
            {
                a.Write(w, v.Item1);
                b.Write(w, v.Item2);
            },
            r => (a.Read(r), b.Read(r)));

    public static Codec<(A, B, C)> TupleOf<A, B, C>(Codec<A> a, Codec<B> b, Codec<C> c) =>
        Make<(A, B, C)>(
            (w, v) =>
            {
                a.Write(w, v.Item1);
                b.Write(w, v.Item2);
                c.Write(w, v.Item3);
            },
            r => (a.Read(r), b.Read(r), c.Read(r)));

    public static Codec<(A, B, C, D)> TupleOf<A, B, C, D>(Codec<A> a, Codec<B> b, Codec<C> c, Codec<D> d) =>
        Make<(A, B, C, D)>(
            (w, v) =>
            {
                a.Write(w, v.Item1);
                b.Write(w, v.Item2);
                c.Write(w, v.Item3);
                d.Write(w, v.Item4);
            },
            r => (a.Read(r), b.Read(r), c.Read(r), d.Read(r)));

    public static Codec<(A, B, C, D, E)> TupleOf<A, B, C, D, E>(Codec<A> a, Codec<B> b, Codec<C> c, Codec<D> d, Codec<E> e) =>
        Make<(A, B, C, D, E)>(
            (w, v) =>
            {
                a.Write(w, v.Item1);
                b.Write(w, v.Item2);
                c.Write(w, v.Item3);
                d.Write(w, v.Item4);
                e.Write(w, v.Item5);
            },
            r => (a.Read(r), b.Read(r), c.Read(r), d.Read(r), e.Read(r)));

    public static Codec<(A, B, C, D, E, F)> TupleOf<A, B, C, D, E, F>(Codec<A> a, Codec<B> b, Codec<C> c, Codec<D> d, Codec<E> e, Codec<F> f) =>
        Make<(A, B, C, D, E, F)>(
            (w, v) =>
            {
                a.Write(w, v.Item1);
                b.Write(w, v.Item2);
                c.Write(w, v.Item3);
                d.Write(w, v.Item4);
                e.Write(w, v.Item5);
                f.Write(w, v.Item6);
            },
            r => (a.Read(r), b.Read(r), c.Read(r), d.Read(r), e.Read(r), f.Read(r)));

    public static Codec<(A, B, C, D, E, F, G)> TupleOf<A, B, C, D, E, F, G>(Codec<A> a, Codec<B> b, Codec<C> c, Codec<D> d, Codec<E> e, Codec<F> f, Codec<G> g) =>
        Make<(A, B, C, D, E, F, G)>(
            (w, v) =>
            {
                a.Write(w, v.Item1);
                b.Write(w, v.Item2);
                c.Write(w, v.Item3);
                d.Write(w, v.Item4);
                e.Write(w, v.Item5);
                f.Write(w, v.Item6);
                g.Write(w, v.Item7);
            },
            r => (a.Read(r), b.Read(r), c.Read(r), d.Read(r), e.Read(r), f.Read(r), g.Read(r)));

    /// <summary>
    /// <c>std::variant</c>: an object of one of the types; a number may widen, as in C#.
    /// </summary>
    public static Codec<object> Variant(params Codec[] alternatives) =>
        Make<object>(
            (w, v) =>
            {
                for (object? x = v; x is not null; x = Wider(x))
                {
                    int i = Array.FindIndex(alternatives, a => a.Takes(x));
                    if (i >= 0)
                    {
                        w.PutByte(i);
                        alternatives[i].WriteObject(w, x);
                        return;
                    }
                }
                string types = string.Join(" or ", Array.ConvertAll(alternatives, a => a.Type.Name));
                throw new ArgumentException($"expected {types}, got {v?.GetType().Name ?? "null"}");
            },
            r => alternatives[r.GetByte()].ReadObject(r)!);

    private static object? Wider(object value) => value switch
    {
        int i => (object)(long)i,
        long l => (object)(double)l,
        float f => (object)(double)f,
        _ => null,
    };
}
