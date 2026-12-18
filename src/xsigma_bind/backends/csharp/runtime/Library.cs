// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
#nullable enable
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;

namespace Xsigma.Bind;

/// <summary>
/// The C ABI library of one module. Used by generated code only.
/// </summary>
/// <remarks>
/// It is looked for in the folders named by the environment variable
/// <c>XSIGMA_BIND_LIBRARY_PATH</c>, then next to the assembly of the module (also in
/// <c>runtimes/&lt;rid&gt;/native</c> there), then in the application's folder.
/// </remarks>
public sealed unsafe class Library
{
    public const string PathVariable = "XSIGMA_BIND_LIBRARY_PATH";
    private const int CapiVersion = 2;

    private sealed record Registered(Type Type, Func<Handle, NativeObject> Make);

    /// <summary>C++ class name to .NET class, for every loaded module.</summary>
    private static readonly ConcurrentDictionary<string, Registered> Types = new();

    /// <summary>C++ exception class to what makes its .NET one, for every loaded module.</summary>
    private static readonly ConcurrentDictionary<string, Func<string, Exception>> Errors = new();

    private static readonly List<Library> Loaded = new();

    static Library()
    {
        // C++ objects that outlive the runtime must not call into it.
        AppDomain.CurrentDomain.ProcessExit += static (_, _) =>
        {
            lock (Loaded)
            {
                foreach (Library library in Loaded)
                {
                    library.Shutdown();
                }
            }
        };
    }

    private readonly string prefix;
    private readonly nint module;
    private readonly delegate* unmanaged[Cdecl]<nint> lastError;
    private readonly delegate* unmanaged[Cdecl]<nint> lastErrorType;
    private readonly delegate* unmanaged[Cdecl]<nint, nint> buildId;
    private readonly delegate* unmanaged[Cdecl]<long, nint> allocate;
    private readonly delegate* unmanaged[Cdecl]<nint, void> free;
    private readonly delegate* unmanaged[Cdecl]<nint, void> release;
    private readonly delegate* unmanaged[Cdecl]<nint, nint, int> clone;
    private readonly delegate* unmanaged[Cdecl]<nint, nint> typeName;
    private readonly delegate* unmanaged[Cdecl]<nint, long> scriptUser;
    private readonly delegate* unmanaged[Cdecl]<void> shutdown;

    private Library(string prefix, nint module)
    {
        this.prefix = prefix;
        this.module = module;
        lastError = (delegate* unmanaged[Cdecl]<nint>)Find("_last_error");
        lastErrorType = (delegate* unmanaged[Cdecl]<nint>)Find("_last_error_type");
        buildId = (delegate* unmanaged[Cdecl]<nint, nint>)Find("_build_id");
        allocate = (delegate* unmanaged[Cdecl]<long, nint>)Find("_alloc");
        free = (delegate* unmanaged[Cdecl]<nint, void>)Find("_free");
        release = (delegate* unmanaged[Cdecl]<nint, void>)Find("_release");
        clone = (delegate* unmanaged[Cdecl]<nint, nint, int>)Find("_clone");
        typeName = (delegate* unmanaged[Cdecl]<nint, nint>)Find("_type_name");
        scriptUser = (delegate* unmanaged[Cdecl]<nint, long>)Find("_script_user");
        shutdown = (delegate* unmanaged[Cdecl]<void>)Find("_shutdown");
    }

    /// <summary>Loads <c>&lt;prefix&gt;_capi</c>.</summary>
    /// <param name="anchor">a class of the assembly that holds the library</param>
    /// <param name="prefix">the C prefix of the module's functions</param>
    /// <param name="module">the C++ module's name</param>
    /// <param name="imports">libraries whose objects this one uses, by module name</param>
    public static Library Load(
        Type anchor, string prefix, string module, IReadOnlyDictionary<string, Library> imports)
    {
        string file = Locate(anchor, prefix);
        Library library = new(prefix, NativeLibrary.Load(file));
        int version = ((delegate* unmanaged[Cdecl]<int>)library.Find("_capi_version"))();
        if (version != CapiVersion)
        {
            throw new InvalidOperationException(
                $"{module}: native library has C ABI version {version}, this assembly needs {CapiVersion}");
        }
        foreach ((string name, Library other) in imports)
        {
            string? mine = library.BuildId(name);
            string? theirs = other.BuildId(name);
            if (mine is not null && mine != theirs)
            {
                throw new InvalidOperationException(
                    $"{module} and the loaded {name} library were not built with the same C++ "
                    + $"headers of {name}, compiler and options ({mine}, not {theirs}); "
                    + "rebuild them together");
            }
        }
        lock (Loaded)
        {
            Loaded.Add(library);
        }
        return library;
    }

    private static string FileName(string name) =>
        OperatingSystem.IsWindows() ? name + ".dll"
        : OperatingSystem.IsMacOS() ? "lib" + name + ".dylib"
        : "lib" + name + ".so";

    private static string Platform()
    {
        string os = OperatingSystem.IsWindows() ? "win" : OperatingSystem.IsMacOS() ? "osx" : "linux";
        string arch = RuntimeInformation.ProcessArchitecture switch
        {
            Architecture.X64 => "x64",
            Architecture.Arm64 => "arm64",
            Architecture.X86 => "x86",
            Architecture.Arm => "arm",
            var other => other.ToString().ToLowerInvariant(),
        };
        return os + "-" + arch;
    }

    private static string Locate(Type anchor, string prefix)
    {
        string file = FileName(prefix + "_capi");
        List<string> folders = new();
        string? variable = Environment.GetEnvironmentVariable(PathVariable);
        if (!string.IsNullOrEmpty(variable))
        {
            folders.AddRange(variable.Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries));
        }
        string location = anchor.Assembly.Location;
        if (!string.IsNullOrEmpty(location))
        {
            folders.Add(Path.GetDirectoryName(location)!);
        }
        folders.Add(AppContext.BaseDirectory);
        foreach (string folder in folders.ToArray())
        {
            folders.Add(Path.Combine(folder, "runtimes", Platform(), "native"));
        }
        foreach (string folder in folders)
        {
            string found = Path.GetFullPath(Path.Combine(folder, file));
            if (!File.Exists(found))
            {
                continue;
            }
            // The C++ library itself, when it is a shared one that other assemblies use too.
            string list = Path.Combine(Path.GetDirectoryName(found)!, prefix + "_capi.libraries");
            if (File.Exists(list))
            {
                foreach (string name in File.ReadAllLines(list))
                {
                    if (!string.IsNullOrWhiteSpace(name))
                    {
                        NativeLibrary.Load(Path.Combine(Path.GetDirectoryName(found)!, name.Trim()));
                    }
                }
            }
            return found;
        }
        throw new DllNotFoundException(
            $"{file} was not found next to {anchor.Assembly.GetName().Name}, nor in {PathVariable}");
    }

    private nint Find(string suffix)
    {
        string name = prefix + suffix;
        if (!NativeLibrary.TryGetExport(module, name, out nint address))
        {
            throw new InvalidOperationException(
                $"the native library has no function {name}; the assembly and the library do not match");
        }
        return address;
    }

    /// <summary>The address of the C function <c>&lt;prefix&gt;&lt;suffix&gt;</c>.</summary>
    public nint Function(string suffix) => Find(suffix);

    public void Register<T>(string cppName, Type type, Func<Handle, T> make)
        where T : NativeObject => Types[cppName] = new Registered(type, h => make(h));

    public void RegisterError(string cppName, Func<string, Exception> make) => Errors[cppName] = make;

    public Call NewCall() => new(this);

    /// <summary>The same C++ object as another of its classes.</summary>
    public T View<T>(NativeObject value, string cppName)
        where T : NativeObject
    {
        nint mine = Copy(value.NativeHandle.Address);
        GC.KeepAlive(value);
        return (T)Types[cppName].Make(new Handle(this, mine, null));
    }

    /// <summary>
    /// The .NET object for a handle that .NET now owns: the original one if it is implemented in
    /// .NET, else one of the most derived class known, as long as that is a <c>declared</c>.
    /// </summary>
    internal NativeObject? Wrap(long address, string declared)
    {
        if (address == 0)
        {
            return null;
        }
        nint pointer = (nint)address;
        if (!Types.TryGetValue(declared, out Registered? wanted))
        {
            throw new InvalidOperationException($"{declared} has no .NET class registered");
        }
        long user = scriptUser(pointer);
        Callback? callback = user == 0 ? null : Callback.Find(user);
        if (callback?.Target is NativeObject original && wanted.Type.IsInstanceOfType(original))
        {
            Release(pointer);
            return original;
        }
        Registered actual = wanted;
        if (Types.TryGetValue(Text(typeName(pointer)), out Registered? found)
            && wanted.Type.IsAssignableFrom(found.Type))
        {
            actual = found;
        }
        return actual.Make(new Handle(this, pointer, null));
    }

    // ------------------------------------------------------------------ fixed C functions

    internal static string Text(nint cString) => Marshal.PtrToStringUTF8(cString) ?? "";

    private string? BuildId(string name)
    {
        nint text = Marshal.StringToCoTaskMemUTF8(name);
        try
        {
            nint id = buildId(text);
            return id == 0 ? null : Text(id);
        }
        finally
        {
            Marshal.FreeCoTaskMem(text);
        }
    }

    internal string LastError() => Text(lastError());

    /// <summary>The exception for the last error if the C++ library declares its class, else null.</summary>
    internal Exception? OwnError(string message)
    {
        nint type = lastErrorType();
        return type != 0 && Errors.TryGetValue(Text(type), out Func<string, Exception>? make)
            ? make(message)
            : null;
    }

    internal nint Allocate(long size)
    {
        nint memory = allocate(size);
        if (memory == 0)
        {
            throw new OutOfMemoryException("native memory");
        }
        return memory;
    }

    internal void Free(nint memory) => free(memory);

    internal void Release(nint value) => release(value);

    internal nint Copy(nint value)
    {
        using Call call = NewCall();
        call.Check(clone(value, call.Out()));
        return (nint)call.GetLong();
    }

    private void Shutdown()
    {
        try
        {
            shutdown();
        }
        catch (Exception)
        {
            // The process is ending.
        }
    }
}
