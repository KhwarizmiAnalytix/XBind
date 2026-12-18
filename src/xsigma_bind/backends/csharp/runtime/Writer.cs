// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
#nullable enable
using System;
using System.Collections.Generic;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Text;

namespace Xsigma.Bind;

/// <summary>Builds a packed buffer (format: xsigma_capi.h). Used by generated code only.</summary>
public sealed unsafe class Writer
{
    private readonly Library library;
    private readonly bool givesObjects;
    private readonly List<nint> given = new();
    private readonly List<object> used = new();
    private byte[] data = new byte[64];
    private int size;

    /// <param name="library">the library that owns the objects</param>
    /// <param name="givesObjects">the reader will own the packed objects, so pack new handles</param>
    internal Writer(Library library, bool givesObjects)
    {
        this.library = library;
        this.givesObjects = givesObjects;
    }

    private int Grow(int bytes)
    {
        int at = size;
        size = checked(size + bytes);
        if (size > data.Length)
        {
            Array.Resize(ref data, Math.Max(size, checked(2 * at)));
        }
        return at;
    }

    internal void PutByte(int value) => data[Grow(1)] = (byte)value;

    internal void PutLong(long value)
    {
        int at = Grow(8); // before reading `data`, which it may replace
        Unsafe.WriteUnaligned(ref data[at], value);
    }

    internal void PutDouble(double value)
    {
        int at = Grow(8);
        Unsafe.WriteUnaligned(ref data[at], value);
    }

    internal void PutDoubles(double[] values)
    {
        PutLong(values.Length);
        int at = Grow(checked(8 * values.Length));
        Buffer.BlockCopy(values, 0, data, at, 8 * values.Length);
    }

    internal void PutString(string value)
    {
        ArgumentNullException.ThrowIfNull(value);
        int bytes = Encoding.UTF8.GetByteCount(value);
        PutLong(bytes);
        int at = Grow(bytes);
        Encoding.UTF8.GetBytes(value, 0, value.Length, data, at);
    }

    internal void PutObject(NativeObject? value)
    {
        if (value is null)
        {
            PutLong(0);
            return;
        }
        used.Add(value);
        nint address = value.NativeHandle.Address;
        if (givesObjects)
        {
            address = library.Copy(address);
            given.Add(address);
        }
        PutLong(address);
    }

    internal long Size => size;

    /// <summary>The objects whose handles were packed; they must stay reachable during the call.</summary>
    internal List<object> Used => used;

    internal nint CopyTo(Call call)
    {
        nint copy = call.Allocate(size);
        Marshal.Copy(data, 0, copy, size);
        return copy;
    }

    /// <summary>Hands the buffer to C++, as the result of a callback.</summary>
    internal void Give(nint result, nint resultSize)
    {
        nint copy = library.Allocate(size);
        Marshal.Copy(data, 0, copy, size);
        *(nint*)result = copy;
        *(long*)resultSize = size;
        given.Clear();
    }

    internal void Discard()
    {
        foreach (nint value in given)
        {
            library.Release(value);
        }
        given.Clear();
        size = 0;
    }
}
