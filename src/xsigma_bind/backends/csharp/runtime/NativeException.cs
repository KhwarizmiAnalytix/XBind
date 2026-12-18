// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
#nullable enable
using System;

namespace Xsigma.Bind;

/// <summary>A C++ exception with no closer .NET equivalent.</summary>
public class NativeException : Exception
{
    public NativeException(string message) : base(message)
    {
    }
}
