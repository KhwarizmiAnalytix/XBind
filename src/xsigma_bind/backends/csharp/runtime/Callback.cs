// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
#nullable enable
using System;
using System.Collections.Concurrent;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace Xsigma.Bind;

/// <summary>
/// .NET code that C++ can call: a function, or an object whose class overrides virtual methods.
/// </summary>
/// <remarks>
/// C++ knows it by number. It is held strongly only while C++ (or a running call) keeps it, so
/// an object that C++ has let go of can be collected.
/// </remarks>
internal sealed unsafe class Callback
{
    /// <summary>Runs method <c>method</c>: reads the arguments, calls .NET, writes the result.</summary>
    internal delegate void Body(object target, int method, Reader input, Writer output);

    private static readonly ConcurrentDictionary<long, Callback> Live = new();
    private static long next;

    /// <summary>The exception behind this thread's last failed callback, so it can be thrown again.</summary>
    [ThreadStatic]
    private static Exception? failed;

    private readonly long id = Interlocked.Increment(ref next);
    private readonly Library library;
    private readonly WeakReference<object> target;
    private readonly Body body;

    /// <summary>Whether a .NET object owns this callback (else only C++ and running calls do).</summary>
    private bool owned;
    private object? strong;
    private int kept;

    /// <summary>Starts kept once, for the call that passes it to C++.</summary>
    internal Callback(Library library, object target, Body body, bool owned)
    {
        this.library = library;
        this.target = new WeakReference<object>(target);
        this.body = body;
        this.owned = owned;
        strong = target;
        kept = 1;
        Live[id] = this;
    }

    internal static Callback? Find(long id) => Live.TryGetValue(id, out Callback? c) ? c : null;

    internal object? Target => target.TryGetTarget(out object? t) ? t : null;

    internal void Keep()
    {
        lock (this)
        {
            ++kept;
            strong = Target;
        }
    }

    internal void Drop()
    {
        lock (this)
        {
            if (--kept == 0)
            {
                strong = null;
                if (!owned)
                {
                    Live.TryRemove(id, out _);
                }
            }
        }
    }

    internal void OwnerClosed()
    {
        lock (this)
        {
            owned = false;
            if (kept == 0)
            {
                Live.TryRemove(id, out _);
            }
        }
    }

    /// <summary>A C <c>xsigma_callback</c>, in memory that <paramref name="call"/> frees.</summary>
    internal nint Struct(Call call)
    {
        nint* s = (nint*)call.Allocate(4 * sizeof(nint));
        s[0] = (nint)id;
        s[1] = (nint)(delegate* unmanaged[Cdecl]<nint, int, nint, long, nint, nint, int>)&Invoke;
        s[2] = (nint)(delegate* unmanaged[Cdecl]<nint, void>)&Retain;
        s[3] = (nint)(delegate* unmanaged[Cdecl]<nint, void>)&Release;
        return (nint)s;
    }

    internal static Exception? TakeFailure()
    {
        Exception? t = failed;
        failed = null;
        return t;
    }

    internal static string Describe(Exception t) => t.GetType().FullName + ": " + t.Message;

    // ---- called from C++, on any thread; an exception must not leave these methods

    [UnmanagedCallersOnly(CallConvs = new[] { typeof(CallConvCdecl) })]
    private static void Retain(nint user)
    {
        if (Live.TryGetValue(user, out Callback? c))
        {
            c.Keep();
        }
    }

    [UnmanagedCallersOnly(CallConvs = new[] { typeof(CallConvCdecl) })]
    private static void Release(nint user)
    {
        if (Live.TryGetValue(user, out Callback? c))
        {
            c.Drop();
        }
    }

    [UnmanagedCallersOnly(CallConvs = new[] { typeof(CallConvCdecl) })]
    private static int Invoke(nint user, int method, nint args, long size, nint result, nint resultSize)
    {
        if (!Live.TryGetValue(user, out Callback? c) || c.Target is not { } self)
        {
            return 1;
        }
        Reader input = new(c.library, args, size);
        Writer output = new(c.library, true);
        try
        {
            try
            {
                c.body(self, method, input, output);
            }
            finally
            {
                input.CloseLent();
            }
            output.Give(result, resultSize);
            return 0;
        }
        catch (Exception t)
        {
            try
            {
                failed = t;
                output.Discard();
                byte[] text = Encoding.UTF8.GetBytes(Describe(t));
                nint message = c.library.Allocate(text.Length);
                Marshal.Copy(text, 0, message, text.Length);
                *(nint*)result = message;
                *(long*)resultSize = text.Length;
            }
            catch (Exception)
            {
                // Out of memory: C++ reports "callback failed".
            }
            return 1;
        }
    }
}
