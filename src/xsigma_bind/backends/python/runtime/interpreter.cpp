// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

// A Python interpreter that finds the modules of one build tree: the program to start in a C++
// debugger when a script fails in the library (see xsigma_add_python_interpreter). It takes
// the same arguments as `python` and uses the same installed packages.
#include <pybind11/pybind11.h>  // first: includes Python.h so that MSVC Debug builds link

#include <cstdio>
#include <cstdlib>
#include <exception>
#include <string>

// Written by CMake: xsb_python, the interpreter the build was configured with, and
// xsb_modules, the module directories of the build tree.
#include "interpreter_paths.h"

namespace
{
// The environment rather than sys.path, so that the Python processes a script starts
// (multiprocessing, pytest-xdist) find the same modules.
bool prepend_to_python_path()
{
#if defined(_WIN32)
    std::wstring         path = xsb_modules;
    const wchar_t* const old  = _wgetenv(L"PYTHONPATH");
    if (old != nullptr && *old != L'\0')
    {
        path += L';';
        path += old;
    }
    return _wputenv_s(L"PYTHONPATH", path.c_str()) == 0;
#else
    std::string       path = xsb_modules;
    const char* const old  = std::getenv("PYTHONPATH");
    if (old != nullptr && *old != '\0')
    {
        path += ':';
        path += old;
    }
    return setenv("PYTHONPATH", path.c_str(), 1) == 0;
#endif
}

template <typename Char> int run(int argc, Char** argv)
{
    if (!prepend_to_python_path())
    {
        return 1;
    }
    PyConfig config;
    PyConfig_InitPythonConfig(&config);
    // On a crash or abort(), print the Python stack that led to it.
    config.faulthandler = 1;

    // Arguments first: options such as -X utf8 apply to how the rest is decoded. Posing as
    // the configured interpreter selects its standard library and virtual environment.
#if defined(_WIN32)
    PyStatus status = PyConfig_SetArgv(&config, argc, argv);
    if (PyStatus_Exception(status) == 0)
    {
        status = PyConfig_SetString(&config, &config.program_name, xsb_python);
    }
    // See XsigmaBind.cmake. PYTHONHOME, when set, still wins.
    if (PyStatus_Exception(status) == 0 && _wgetenv(L"PYTHONHOME") == nullptr)
    {
        status = PyConfig_SetString(&config, &config.home, xsb_home);
    }
#else
    PyStatus status = PyConfig_SetBytesArgv(&config, argc, argv);
    if (PyStatus_Exception(status) == 0)
    {
        status = PyConfig_SetBytesString(&config, &config.program_name, xsb_python);
    }
#endif
    if (PyStatus_Exception(status) == 0)
    {
        status = Py_InitializeFromConfig(&config);
    }
    PyConfig_Clear(&config);
    if (PyStatus_IsExit(status) != 0)
    {
        return status.exitcode;
    }
    if (PyStatus_Exception(status) != 0)
    {
        Py_ExitStatusException(status);
    }
    return Py_RunMain();
}
}  // namespace

// To call in the debugger while it is stopped in C++: prints the Python stack.
//   lldb: expr python_stack()    gdb: call python_stack()    Visual Studio: Immediate window
#if defined(_WIN32)
extern "C" __declspec(dllexport) void python_stack()
#else
extern "C" __attribute__((used, visibility("default"))) void python_stack()
#endif
{
    const pybind11::gil_scoped_acquire gil;
    const pybind11::error_scope        keep_current_error;
    try
    {
        pybind11::module_::import("faulthandler").attr("dump_traceback")();
    }
    catch (const std::exception& e)
    {
        std::fprintf(stderr, "python_stack: %s\n", e.what());
    }
}

#if defined(_WIN32)
int wmain(int argc, wchar_t** argv)
#else
int main(int argc, char** argv)
#endif
{
    return run(argc, argv);
}
