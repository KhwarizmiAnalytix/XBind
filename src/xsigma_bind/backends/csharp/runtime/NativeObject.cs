// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
#nullable enable
using System;

namespace Xsigma.Bind;

/// <summary>
/// Base of every generated class: a C++ object shared between .NET and C++.
/// </summary>
/// <remarks>
/// The garbage collector releases .NET's share eventually; <see cref="Dispose"/> does it at
/// once. C++ keeps the object for as long as it uses it. Do not dispose an object while another
/// thread is calling one of its methods.
/// </remarks>
public abstract class NativeObject : IDisposable
{
    private Handle? handle;

    protected NativeObject(Handle? handle)
    {
        if (handle is not null)
        {
            NativeAttach(handle);
        }
    }

    internal Handle NativeHandle =>
        handle ?? throw new InvalidOperationException("the native object has not been constructed");

    /// <summary>Whether C++ calls this object's .NET methods.</summary>
    protected bool NativeIsScript => NativeHandle.Callback is not null;

    internal bool IsScript => NativeIsScript;

    internal void NativeAttach(Handle value) => handle = value;

    /// <summary>Releases .NET's share of the C++ object. Any later call on this object throws.</summary>
    public void Dispose() => handle?.Release();
}
