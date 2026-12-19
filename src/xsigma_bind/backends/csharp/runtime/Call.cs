// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
#nullable enable
using System;
using System.Collections.Generic;
using System.Runtime.ExceptionServices;
using System.Runtime.InteropServices;
using System.Text;

namespace Xsigma.Bind;

/// <summary>
/// One call of a C function: converts arguments and results, and keeps everything passed to C++
/// alive until it returns. Used by generated code only.
/// </summary>
public sealed unsafe class Call : IDisposable
{
    private const int CallbackFailed = 4;

    private readonly Library library;
    private readonly List<nint> memory = new();
    private readonly List<NativeObject> used = new();
    private readonly List<Callback> passed = new();
    private nint result;
    private long packedSize;
    private bool disposed;
    private Callback? script;

    internal Call(Library library)
    {
        this.library = library;
    }

    public void Dispose()
    {
        if (disposed)
        {
            return;
        }
        disposed = true;
        foreach (NativeObject value in used)
        {
            value.NativeHandle.ReleaseUse();
        }
        used.Clear();
        foreach (Callback callback in passed)
        {
            callback.Drop();
        }
        script?.OwnerClosed(); // the constructor failed
        foreach (nint block in memory)
        {
            NativeMemory.Free((void*)block);
        }
        memory.Clear();
        GC.KeepAlive(used);
    }

    /// <summary>Zeroed memory that is freed when the call ends.</summary>
    internal nint Allocate(long size)
    {
        ObjectDisposedException.ThrowIf(disposed, this);
        nint block = (nint)NativeMemory.AllocZeroed((nuint)Math.Max(size, 1));
        memory.Add(block);
        return block;
    }

    // ------------------------------------------------------------------ arguments

    public nint In(NativeObject? value)
    {
        if (value is null)
        {
            return 0;
        }
        ObjectDisposedException.ThrowIf(disposed, this);
        Handle handle = value.NativeHandle;
        nint address = handle.Acquire();
        try
        {
            used.Add(value);
        }
        catch
        {
            handle.ReleaseUse();
            throw;
        }
        return address;
    }

    public nint In(string? value)
    {
        if (value is null)
        {
            return 0;
        }
        if (value.Contains('\0'))
        {
            throw new ArgumentException("the text contains a NUL character");
        }
        int length = Encoding.UTF8.GetByteCount(value);
        nint text = Allocate(length + 1L);
        Encoding.UTF8.GetBytes(value, new Span<byte>((void*)text, length));
        return text;
    }

    /// <summary>yyyymmdd, 0 for no date.</summary>
    public static int DateIn(DateOnly? value) =>
        value is { } d ? d.Year * 10000 + d.Month * 100 + d.Day : 0;

    public static DateOnly? DateOut(int value) =>
        value == 0 ? null : new DateOnly(value / 10000, value / 100 % 100, value % 100);

    /// <summary>The C++ enumerator for the number C++ gave.</summary>
    public static T EnumOut<T>(long value)
        where T : struct, Enum
    {
        int number = checked((int)value);
        T converted = Unsafe(number);
        if (!Enum.IsDefined(converted))
        {
            throw new ArgumentException($"{typeof(T).Name} has no value {value}");
        }
        return converted;

        static T Unsafe(int number) => System.Runtime.CompilerServices.Unsafe.As<int, T>(ref number);
    }

    /// <summary><see cref="Size"/> then gives its size, the next C argument.</summary>
    public nint Pack<T>(Codec<T> codec, T value)
    {
        Writer writer = new(library, this);
        codec.Write(writer, value);
        packedSize = writer.Size;
        return writer.CopyTo(this);
    }

    public long Size() => packedSize;

    public nint Function(object? function, Action<Reader, Writer> body)
    {
        if (function is null)
        {
            return 0;
        }
        Callback callback = new(library, function, (_, _, input, output) => body(input, output), false);
        passed.Add(callback);
        return callback.Struct(this);
    }

    public nint Script<T>(ScriptType<T> type, T self)
        where T : NativeObject
    {
        script = new Callback(
            library, self, (o, method, input, output) => type.Run((T)o, method, input, output), true);
        passed.Add(script);
        return script.Struct(this);
    }

    // ------------------------------------------------------------------ results

    /// <summary>Where the result goes: the first of two eight-byte slots.</summary>
    public nint Out()
    {
        result = Allocate(16);
        return result;
    }

    public nint OutSize() => result + 8;

    public void Check(int status)
    {
        if (status == 0)
        {
            return;
        }
        string message = library.LastError();
        Exception? own = library.OwnError(message);
        if (own is not null)
        {
            throw own;
        }
        if (status == CallbackFailed)
        {
            Exception? cause = Callback.TakeFailure();
            if (cause is not null && message == Callback.Describe(cause))
            {
                ExceptionDispatchInfo.Capture(cause).Throw();
            }
        }
        throw status switch
        {
            1 => new ArgumentException(message),
            2 => new IndexOutOfRangeException(message),
            5 => new OverflowException(message),
            6 => new OutOfMemoryException(message),
            _ => new NativeException(message),
        };
    }

    public bool GetBool() => GetInt() != 0;

    public int GetInt() => *(int*)result;

    public long GetLong() => *(long*)result;

    public double GetDouble() => *(double*)result;

    public DateOnly GetDate() =>
        DateOut(GetInt()) ?? throw new InvalidOperationException("C++ returned no date");

    public DateOnly? GetDateOrNull() => DateOut(GetInt());

    public string GetString() =>
        GetStringOrNull() ?? throw new InvalidOperationException("C++ returned no text");

    public string? GetStringOrNull()
    {
        nint text = *(nint*)result;
        if (text == 0)
        {
            return null;
        }
        try
        {
            return Library.Text(text);
        }
        finally
        {
            library.Free(text);
        }
    }

    public T? GetObject<T>(string cppName)
        where T : NativeObject => (T?)library.Wrap(GetLong(), cppName);

    public T Unpack<T>(Codec<T> codec)
    {
        nint data = *(nint*)result;
        try
        {
            return codec.Read(new Reader(library, data, *(long*)(result + 8)));
        }
        finally
        {
            library.Free(data);
        }
    }

    /// <summary>Gives a new .NET object the C++ object this call made.</summary>
    public void Attach(NativeObject value)
    {
        value.NativeAttach(new Handle(library, (nint)GetLong(), script));
        script = null;
    }
}
