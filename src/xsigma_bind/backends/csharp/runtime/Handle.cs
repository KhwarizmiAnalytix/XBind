// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
#nullable enable
using System;

namespace Xsigma.Bind;

/// <summary>Owns one <c>xsigma_object*</c>. Used by generated code only.</summary>
/// <remarks>
/// A finalizer releases the C++ object when the <see cref="NativeObject"/> that holds this
/// handle is collected, so the object itself needs none.
/// </remarks>
public sealed class Handle
{
    private readonly object gate = new();
    private nint address;

    internal Handle(Library library, nint address, Callback? callback)
    {
        Library = library;
        this.address = address;
        Callback = callback;
    }

    internal Library Library { get; }

    /// <summary>The .NET side of an object implemented in .NET, else null.</summary>
    internal Callback? Callback { get; }

    private int users;
    private bool closed;

    internal nint Acquire()
    {
        lock (gate)
        {
            if (closed)
            {
                throw new ObjectDisposedException(null, "the native object has been closed");
            }
            ++users;
            return address;
        }
    }

    internal nint CopyFor(Library target)
    {
        nint source = Acquire();
        try
        {
            return target.Copy(source);
        }
        finally
        {
            ReleaseUse();
        }
    }

    internal void ReleaseUse() => Finish(false);
    internal void Release() => Finish(true);

    // Never hold the gate across native destruction or a managed callback.
    private void Finish(bool closing)
    {
        nint old;
        lock (gate)
        {
            if (closing)
            {
                closed = true;
            }
            else
            {
                --users;
            }
            if (!closed || users != 0 || address == 0)
            {
                return;
            }
            old = address;
            address = 0;
        }
        GC.SuppressFinalize(this);
        Library.Release(old);
        Callback?.OwnerClosed();
    }

    ~Handle()
    {
        try
        {
            Release();
        }
        catch (Exception)
        {
            // A finalizer must not throw.
        }
    }
}
