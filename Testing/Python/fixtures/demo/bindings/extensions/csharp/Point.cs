// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

namespace XsbDemo;

/// <summary>Adds methods to the generated Point.</summary>
public partial class Point
{
    public double[] ToArray() => new[] { X(), Y() };
}
