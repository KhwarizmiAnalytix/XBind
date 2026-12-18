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

    internal nint Address
    {
        get
        {
            lock (gate)
            {
                if (address == 0)
                {
                    throw new ObjectDisposedException(null, "the native object has been closed");
                }
                return address;
            }
        }
    }

    /// <summary>Releases the native object; does nothing the second time.</summary>
    internal void Release()
    {
        nint old;
        lock (gate)
        {
            old = address;
            address = 0;
        }
        if (old != 0)
        {
            GC.SuppressFinalize(this);
            Library.Release(old);
            Callback?.OwnerClosed();
        }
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
