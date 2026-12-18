// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
#nullable enable
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Reflection;

namespace Xsigma.Bind;

/// <summary>
/// The C++ virtual methods of a class that .NET may override. Used by generated code only.
/// </summary>
public sealed class ScriptType<T> where T : NativeObject
{
    /// <summary>Runs method number <paramref name="method"/> of <paramref name="self"/>.</summary>
    public delegate void Dispatch(T self, int method, Reader input, Writer output);

    /// <summary>A virtual method; its position in the list is its number.</summary>
    public sealed class Virtual
    {
        public Virtual(string name, params Type[] parameters)
        {
            Name = name;
            Parameters = parameters;
        }

        public string Name { get; }

        public Type[] Parameters { get; }
    }

    private readonly Dispatch dispatch;
    private readonly IReadOnlyList<Virtual> methods;
    private readonly ConcurrentDictionary<Type, long> overridden = new();

    public ScriptType(Dispatch dispatch, IReadOnlyList<Virtual> methods)
    {
        this.dispatch = dispatch;
        this.methods = methods;
    }

    internal void Run(T self, int method, Reader input, Writer output) =>
        dispatch(self, method, input, output);

    /// <summary>Bit n says that the class of <paramref name="self"/> overrides method n.</summary>
    public long Overridden(T self) => overridden.GetOrAdd(self.GetType(), Compute);

    private long Compute(Type type)
    {
        long mask = 0;
        for (int i = 0; i < methods.Count; ++i)
        {
            if (Overrides(type, methods[i]))
            {
                mask |= 1L << i;
            }
        }
        return mask;
    }

    /// <summary>Looks between the object's class and T: everything there is user code.</summary>
    private static bool Overrides(Type type, Virtual v)
    {
        const BindingFlags flags = BindingFlags.Instance | BindingFlags.Public
            | BindingFlags.NonPublic | BindingFlags.DeclaredOnly;
        for (Type? k = type; k is not null && k != typeof(T); k = k.BaseType)
        {
            MethodInfo? m = k.GetMethod(v.Name, flags, null, v.Parameters, null);
            if (m is not null && m.IsVirtual && (m.Attributes & MethodAttributes.NewSlot) == 0)
            {
                return true;
            }
        }
        return false;
    }
}
