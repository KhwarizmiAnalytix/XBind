# Debugging a Python script into C++

A Python traceback ends where the script calls the library. To see what happened after that,
run the script in the library's own interpreter, under a C++ debugger. Like `vtkpython`, it is
Python as an ordinary program of the build: `examplecorepython` for ExampleCore, `exampletypespython` for
ExampleTypes.

```bash
cmake -S bindings -B build-debug -DCMAKE_BUILD_TYPE=Debug -DBINDINGS_LANGUAGES=python
cmake --build build-debug --target examplecorepython

build-debug/examplecorepython script.py            # same arguments as python
build-debug/examplecorepython -m pytest Testing/Python
build-debug/examplecorepython -m pdb script.py     # the Python side only
```

It uses the modules of that build tree, before any installed copy, and the installed packages of
the Python (or virtual environment) that CMake was configured with. `PYTHONPATH` adds more.

## Stop where the C++ throws

The traceback only says `ValueError: … unregistered calendar 'TARGET'`. To stop at the throw:

```
$ lldb -- build-debug/examplecorepython script.py
(lldb) breakpoint set -E c++
(lldb) run
(lldb) bt                        # the C++ stack
(lldb) expr python_stack()       # the Python stack: which line of the script called it
(lldb) frame select 2
(lldb) frame variable
```

| | lldb | gdb | Visual Studio |
|---|---|---|---|
| Start | `lldb -- examplecorepython script.py` | `gdb --args examplecorepython script.py` | startup project `examplecorepython`, script in *Command Arguments* |
| Stop at a throw | `breakpoint set -E c++` | `catch throw` | *Exception Settings*: C++ Exceptions |
| Stop at a line | `b calendar.cpp:120` | `b calendar.cpp:120` | click in the margin |
| Python stack | `expr python_stack()` | `call python_stack()` | `python_stack()` in the *Immediate* window |

A breakpoint set before `run` is pending until the script imports the module; gdb asks whether
to allow that. `python_stack()` needs a thread that can take Python's lock: don't call it while
stopped in a C++ worker thread.

In VS Code, with the CodeLLDB extension, `.vscode/launch.json`:

```json
{
  "version": "0.2.0",
  "configurations": [{
    "name": "Python script (C++)",
    "type": "lldb",
    "request": "launch",
    "program": "${workspaceFolder}/build-debug/examplecorepython",
    "args": ["${file}"],
    "cwd": "${workspaceFolder}"
  }]
}
```

Open the script, tick *C++: on throw* under Breakpoints, and press F5.

## Crashes

On a segmentation fault or `abort()`, the interpreter prints the Python stack even without a
debugger. For the C++ stack, run the same command in the debugger: it stops at the crash.

## Several libraries

ExampleTypes's module contains its own copy of ExampleCore, so stepping from ExampleTypes into ExampleCore's C++
works. `import example.core` is a separate module: the installed one, unless `PYTHONPATH`
names a debug build of it:

```bash
PYTHONPATH=../ExampleCore/build-debug/xbind/python build-debug/exampletypespython script.py
```

On Windows a Debug module cannot exchange objects with an installed Release one. Build the
libraries alike, or use `-DCMAKE_BUILD_TYPE=RelWithDebInfo`.

## In your own CMake project

```cmake
xbind_add_bindings(ExampleCore ...)
xbind_add_python_interpreter(examplecorepython ExampleCore)   # one or more targets with bindings
```

It needs a shared `libpython` (Debian and Ubuntu: `python3-dev`). Without one CMake warns and
leaves it out. It is not built for wheels.
