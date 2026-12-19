// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
#nullable enable
using System;

namespace Xsigma.Bind;

/// <summary>
/// Base of every generated class: a C++ object shared between .NET and C++.
/// </summary>
/// <remarks>
/// <see cref="Dispose"/> rejects new uses immediately. Calls already using the handle
/// retain it until they return. This does not synchronize mutations of the C++ object.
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
