// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
#nullable enable
using System;
using System.Collections.Generic;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Text;

namespace Xsigma.Bind;

/// <summary>Reads a packed buffer whose objects now belong to .NET. Used by generated code only.</summary>
public sealed unsafe class Reader
{
    private readonly byte* data;
    private readonly long length;
    private readonly List<NativeObject> lent = new();
    private long at;

    internal Reader(Library library, nint data, long length)
    {
        Library = library;
        this.data = (byte*)data;
        this.length = length;
    }

    internal Library Library { get; }

    private void Need(long bytes)
    {
        if (bytes < 0 || at + bytes > length)
        {
            throw new InvalidOperationException("the packed data ends too early");
        }
    }

    internal byte GetByte()
    {
        Need(1);
        return data[at++];
    }

    internal long GetLong()
    {
        Need(8);
        long value = Unsafe.ReadUnaligned<long>(data + at);
        at += 8;
        return value;
    }

    internal double GetDouble()
    {
        Need(8);
        double value = Unsafe.ReadUnaligned<double>(data + at);
        at += 8;
        return value;
    }

    internal int GetCount()
    {
        long count = GetLong();
        if (count < 0 || count > int.MaxValue)
        {
            throw new InvalidOperationException("the packed data holds an invalid count");
        }
        return (int)count;
    }

    internal double[] GetDoubles()
    {
        double[] values = new double[GetCount()];
        Need(8L * values.Length);
        Marshal.Copy((nint)(data + at), values, 0, values.Length);
        at += 8L * values.Length;
        return values;
    }

    internal string GetString()
    {
        int size = GetCount();
        Need(size);
        string value = Encoding.UTF8.GetString(data + at, size);
        at += size;
        return value;
    }

    /// <summary>An object C++ lends for the duration of a callback: closed when the callback returns.</summary>
    public T Lent<T>(Codec<T> codec)
    {
        T value = codec.Read(this);
        if (value is NativeObject { IsScript: false } o)
        {
            lent.Add(o);
        }
        return value;
    }

    internal void CloseLent()
    {
        foreach (NativeObject value in lent)
        {
            value.Dispose();
        }
    }
}
