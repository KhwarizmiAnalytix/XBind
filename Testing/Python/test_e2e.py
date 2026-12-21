# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Build the demo fixture with CMake and run the generated module (plan section 9.6)."""

from __future__ import annotations

import ctypes
import json
import keyword
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import ROOT, libclang_problem

from xbind.project.jars import merge_jars

pytestmark = pytest.mark.e2e


def _tool(name: str) -> str | None:
    return shutil.which(name) or next(
        (
            p
            for p in (f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}")
            if Path(p).exists()
        ),
        None,
    )


def java_home() -> Path | None:
    """A JDK 21 or later: JAVA_HOME, Homebrew's, or the one of the `javac` on PATH."""
    found = [
        os.environ.get("JAVA_HOME"),
        *sorted(
            map(str, Path("/opt/homebrew/opt").glob("openjdk*/libexec/*/Contents/Home"))
        ),
    ]
    javac = shutil.which("javac")
    if javac and Path(javac).resolve().parent != Path("/usr/bin"):  # macOS: a stub
        found.append(str(Path(javac).resolve().parents[1]))
    for home in (Path(h) for h in found if h):
        release = home / "release"
        if release.is_file():
            m = re.search(r'JAVA_VERSION="(\d+)', release.read_text(encoding="utf-8"))
            if m and int(m.group(1)) >= 21:
                return home
    return None


def dotnet_available() -> bool:
    """.NET 8 or later, and a Roslyn C# compiler: what the C# binding needs."""
    found = [
        os.environ.get("DOTNET_ROOT"),
        f"{os.environ['ProgramFiles']}/dotnet"
        if "ProgramFiles" in os.environ
        else None,
        "/usr/share/dotnet",
        "/usr/lib/dotnet",
        "/usr/local/share/dotnet",
        "/opt/homebrew/opt/dotnet/libexec",
        str(Path.home() / ".dotnet"),
    ]
    host = shutil.which("dotnet")
    if host:
        found.insert(0, str(Path(host).resolve().parent))
    for root in (Path(r) for r in found if r):
        runtimes = root / "shared" / "Microsoft.NETCore.App"
        majors = [
            int(m.group(1))
            for d in (runtimes.iterdir() if runtimes.is_dir() else [])
            if (m := re.match(r"(\d+)\.", d.name))
        ]
        if not majors or max(majors) < 8:
            continue
        if list(root.glob("sdk/*/Roslyn/bincore/csc.dll")):
            return True
        csc = shutil.which("csc") or str(
            Path(os.environ.get("VSINSTALLDIR", "."))
            / "MSBuild"
            / "Current"
            / "Bin"
            / "Roslyn"
            / "csc.exe"
        )
        if Path(csc).is_file():
            version = subprocess.run(
                [csc, "-version"], capture_output=True, text=True, check=False
            )
            if version.returncode == 0 and re.match(r"[4-9]\.|\d\d\.", version.stdout):
                return True
    return False


def run_cmake(
    source: Path,
    build: Path,
    generator: str,
    configs: tuple[str, ...] = ("",),
    *options: str,
) -> None:
    cmake, ninja = _tool("cmake"), _tool("ninja")
    if not cmake or not ninja:
        pytest.skip("CMake and Ninja are needed")
    if libclang_problem():
        pytest.skip(libclang_problem())
    try:
        import pybind11  # noqa: F401
    except ImportError:
        pytest.skip("pybind11 is not installed")
    cmake_dir = ROOT / "src" / "xbind" / "cmake"
    env = {**os.environ, "JAVA_HOME": str(java_home() or "")}
    proc = subprocess.run(
        [
            cmake,
            "-S",
            str(source),
            "-B",
            str(build),
            "-G",
            generator,
            f"-DCMAKE_MAKE_PROGRAM={ninja}",
            f"-DXBind_DIR={cmake_dir}",
            f"-DPython3_EXECUTABLE={sys.executable}",
            *options,
        ],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    for config in configs:
        args = ["--config", config] if config else []
        proc = subprocess.run(
            [cmake, "--build", str(build), *args],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.fixture(scope="session")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    build = tmp_path_factory.mktemp("e2e")
    run_cmake(
        ROOT / "Testing" / "Python" / "e2e",
        build,
        "Ninja",
        ("",),
        f"-DDEMO_JAVA={'ON' if java_home() else 'OFF'}",
        f"-DDEMO_CSHARP={'ON' if dotnet_available() else 'OFF'}",
    )
    return build


def _run(build: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONPATH": str(build / "xbind" / "python")}
    return subprocess.run(
        [
            sys.executable,
            str(ROOT / "Testing" / "Python" / "e2e" / "check_demo.py"),
            *args,
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_generated_module_behaves(built: Path) -> None:
    proc = _run(built)
    assert proc.returncode == 0, proc.stdout + proc.stderr


#: What stubtest reports for every pybind11 package, which a stub cannot say: classes use
#: pybind11's own metaclass, native enums carry a marker, a method named like a Python
#: keyword cannot be declared, and the guards that XBind wraps around constructors (no
#: direct instances of an abstract class, fields as keywords) take any arguments and
#: forward them to the constructors that the stub declares. (mypy 1.x says "argument",
#: 2.x "parameter".)
_STUBTEST_EXPECTED = (
    re.compile(r"\S+ is inconsistent, metaclass differs"),
    re.compile(r"\S+\.__pybind11_native_enum__ is not present in stub"),
    re.compile(rf"\S+\.(?:{'|'.join(keyword.kwlist)}) is not present in stub"),
    re.compile(
        r"\S+\.__init__ is inconsistent, stub does not have \*{1,2}(args|kwargs) "
        r'(argument|parameter) "(args|kwargs|fields)"'
    ),
)


@pytest.mark.parametrize(
    ("package", "folder"),
    [("xsb_demo", ("xbind", "python")), ("xsb_cases", ("cases", "python"))],
)
def test_stubs_match_the_built_module(
    built: Path, tmp_path: Path, package: str, folder: tuple[str, ...]
) -> None:
    pytest.importorskip("mypy.stubtest", reason="mypy is a dev dependency")
    path = str(built.joinpath(*folder))
    proc = subprocess.run(
        [sys.executable, "-m", "mypy.stubtest", "--concise", package],
        env={**os.environ, "PYTHONPATH": path, "MYPYPATH": path},
        cwd=tmp_path,  # mypy's cache
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    lines = [x for x in proc.stdout.splitlines() if x.strip()]
    problems = [x for x in lines if not any(p.fullmatch(x) for p in _STUBTEST_EXPECTED)]
    assert not problems, "\n".join(problems) + proc.stderr
    # A stub that mypy cannot read is reported on stderr, with no line on stdout.
    assert lines or proc.returncode == 0, proc.stderr


def test_clean_shutdown_with_registered_script_object(built: Path) -> None:
    proc = _run(built, "shutdown")
    assert proc.returncode == 0, proc.stdout + proc.stderr


def _library(directory: Path) -> str:
    return next(
        str(p) for p in directory.iterdir() if p.suffix in (".dylib", ".so", ".dll")
    )


def _check(script: str, *args: str, **env: str) -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "Testing" / "Python" / "e2e" / script), *args],
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_equal_size_field_swap_changes_build_id(built: Path) -> None:
    def identity(directory: str) -> bytes:
        lib = ctypes.CDLL(_library(built / "layout" / directory))
        lib.layout_build_id.restype = ctypes.c_char_p
        result: bytes = lib.layout_build_id(b"layout")
        return result

    normal, swapped = identity("capi"), identity("alt")
    assert normal.split(b":")[0] == swapped.split(b":")[0]
    assert normal != swapped


def test_cases_in_python(built: Path) -> None:
    _check("check_cases.py", PYTHONPATH=str(built / "cases" / "python"))


def test_text_bases_from_separate_packages(built: Path) -> None:
    path = os.pathsep.join(str(built / x / "python") for x in ("xbind", "cases"))
    subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import xsb_cases, xsb_demo\n"
                "class Both(xsb_demo.Shape, xsb_cases.RateFilter): pass"
            ),
        ],
        env={**os.environ, "PYTHONPATH": path},
        check=True,
    )


def test_cases_in_the_c_abi(built: Path) -> None:
    _check("check_cases_capi.py", _library(built / "cases" / "capi"))


def test_cases_in_excel(built: Path) -> None:
    _check("check_cases_excel.py", str(built / "cases" / "excel" / "cases.xll"))


def test_cases_in_java(built: Path, tmp_path: Path) -> None:
    if java_home() is None:
        pytest.skip("a JDK 21 or later is needed (JAVA_HOME)")
    merged = tmp_path / "cases.jar"
    merge_jars([built / "cases" / "java" / "cases.jar"], merged)
    _java("CheckCases", [merged], tmp_path)


def test_c_abi_behaves(built: Path) -> None:
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "Testing" / "Python" / "e2e" / "check_capi.py"),
            _library(built / "xbind" / "capi"),
            _library(built / "second" / "capi"),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_excel_add_in_behaves(built: Path) -> None:
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "Testing" / "Python" / "e2e" / "check_excel.py"),
            str(built / "xbind" / "excel" / "demo.xll"),
            str(built / "second" / "excel" / "second.xll"),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def _java(program: str, libraries: list[Path], tmp_path: Path, *args: str) -> None:
    home = java_home()
    if home is None:
        pytest.skip("a JDK 21 or later is needed (JAVA_HOME)")
    preview = '"21' in (home / "release").read_text(encoding="utf-8")
    jars = list(map(str, libraries))
    flags = ["--release", "21", "--enable-preview"] if preview else []
    proc = subprocess.run(
        [
            str(home / "bin" / "javac"),
            *flags,
            "-cp",
            os.pathsep.join(jars),
            "-d",
            str(tmp_path),
            str(ROOT / "Testing" / "Python" / "e2e" / f"{program}.java"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    proc = subprocess.run(
        [
            str(home / "bin" / "java"),
            *(["--enable-preview"] if preview else []),
            "--enable-native-access=ALL-UNNAMED",
            "-cp",
            os.pathsep.join([*jars, str(tmp_path)]),
            program,
            *args,
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.parametrize("mode", [(), ("shutdown",)])
def test_java_behaves(built: Path, tmp_path: Path, mode: tuple[str, ...]) -> None:
    _java(
        "CheckJava",
        [
            built / "xbind" / "java" / "demo.jar",
            built / "second" / "java" / "second.jar",
        ],
        tmp_path,
        *mode,
    )


def _csharp(
    program: str, build: Path, modules: list[str], tmp_path: Path, *args: str
) -> None:
    """Compiles e2e/<program>.cs against the assemblies of ``modules`` and runs it."""
    if not dotnet_available():
        pytest.skip(".NET 8 or later and a Roslyn C# compiler are needed")
    cache = (build / "CMakeCache.txt").read_text(encoding="utf-8")

    def cached(name: str) -> str:
        m = re.search(rf"^{name}:[A-Z]+=(.*)$", cache, re.MULTILINE)
        assert m, f"{name} is not in CMakeCache.txt"
        return m.group(1)

    folder = tmp_path / "csharp"
    assemblies = []
    for module in modules:
        # Beside each assembly: its C ABI library, and the libraries that it loads.
        source = build / ("xbind" if module == "demo" else module) / "csharp"
        shutil.copytree(source, folder, dirs_exist_ok=True)
        assemblies.append(f"-r:{folder / (module + '.dll')}")
    proc = subprocess.run(
        [
            *cached("XBIND_CSC").split(";"),
            "-nologo",
            "-noconfig",
            "-nostdlib",
            "-unsafe",
            "-nullable:enable",
            "-langversion:latest",
            f"@{cached('XBIND_CSHARP_REFS')}",
            *assemblies,
            "-target:exe",
            f"-out:{folder / (program + '.dll')}",
            str(ROOT / "Testing" / "Python" / "e2e" / f"{program}.cs"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    (folder / f"{program}.runtimeconfig.json").write_text(
        json.dumps(
            {
                "runtimeOptions": {
                    "tfm": cached("XBIND_CSHARP_TFM"),
                    "rollForward": "LatestMajor",
                    "framework": {"name": "Microsoft.NETCore.App", "version": "8.0.0"},
                }
            }
        ),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [cached("XBIND_DOTNET"), str(folder / f"{program}.dll"), *args],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.parametrize("mode", [(), ("shutdown",)])
def test_csharp_behaves(built: Path, tmp_path: Path, mode: tuple[str, ...]) -> None:
    _csharp("CheckCSharp", built, ["demo", "second"], tmp_path, *mode)


def test_cases_in_csharp(built: Path, tmp_path: Path) -> None:
    _csharp("CheckCases", built, ["cases"], tmp_path)


def test_packed_types_round_trip(built: Path) -> None:
    proc = subprocess.run(
        [str(built / "capi_codec")],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_python_module_uses_another_modules_classes(built: Path) -> None:
    code = (
        "import xsb_demo as d, xsb_second as s; h = s.Holder(); h.keep(d.Circle(2.0)); "
        "assert type(h.kept()) is d.Circle and isinstance(s.UnitSquare(), d.Shape)"
    )
    path = os.pathsep.join(str(built / x / "python") for x in ("xbind", "second"))
    proc = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, "PYTHONPATH": path},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.parametrize(
    ("key", "value", "why"),
    [
        ("configuration", "wrong-layout", "incompatible class layouts"),
        ("headers", "0" * 64, "they were built from different headers"),
        ("abi", "other", "it was built for other, this module for "),
        (
            "classes",
            {"demo::shape": (1, 1)},
            "demo::shape does not have the same size in both",
        ),
    ],
)
def test_python_module_built_differently_is_refused(
    built: Path, key: str, value: object, why: str
) -> None:
    code = (
        "import xsb_demo; build = xsb_demo._ext.__xbind__\n"
        f"if {key!r} == 'classes': build['classes'].update({value!r})\n"
        f"else: build[{key!r}] = {value!r}\n"
        "try: import xsb_second\nexcept ImportError as e: print(e)"
    )
    path = os.pathsep.join(str(built / x / "python") for x in ("xbind", "second"))
    proc = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, "PYTHONPATH": path},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "xsb_demo and this module cannot exchange C++ objects" in proc.stdout, (
        proc.stdout
    )
    assert why in proc.stdout and "Build both from the same sources" in proc.stdout, (
        proc.stdout
    )


def _interpreter(
    directory: Path, *args: str, name: str = "demopython", **env: str
) -> subprocess.CompletedProcess[str]:
    clean = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    exe = directory / (f"{name}.exe" if os.name == "nt" else name)
    return subprocess.run(
        [str(exe), *args],
        env={**clean, **env},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_interpreter_runs_scripts(built: Path) -> None:
    proc = _interpreter(
        built, str(ROOT / "Testing" / "Python" / "e2e" / "check_demo.py")
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_interpreter_is_the_configured_python(built: Path, tmp_path: Path) -> None:
    """Same environment as the Python of the build, and both libraries' modules, also in the
    Python processes a script starts; PYTHONPATH and the exit code still work."""
    (tmp_path / "mine.py").write_text("", encoding="utf-8")
    code = (
        "import subprocess, sys, pybind11, mine, xsb_demo, xsb_second; "
        "print(sys.prefix, sys.argv[1], sep='\\n'); "
        "sys.exit(3 + subprocess.call([sys.executable, '-c', 'import xsb_demo']))"
    )
    proc = _interpreter(built, "-c", code, "a b", PYTHONPATH=str(tmp_path))
    assert proc.returncode == 3, proc.stdout + proc.stderr
    prefix, argument = proc.stdout.splitlines()
    assert Path(prefix) == Path(sys.prefix) and argument == "a b"


def test_interpreter_prints_the_python_stack_of_a_crash(built: Path) -> None:
    proc = _interpreter(built, "-c", "import os\ndef failing(): os.abort()\nfailing()")
    assert proc.returncode != 0 and "in failing" in proc.stderr, proc.stderr


@pytest.mark.skipif(
    os.name == "nt", reason="not on Windows: ctypes cannot open the program"
)
def test_python_stack_for_the_debugger(built: Path) -> None:
    """What a debugger calls; here called from C while a Python error is being handled."""
    code = (
        "import ctypes\ndef outer(): ctypes.CDLL(None).python_stack()\n"
        "try: 1 / 0\nexcept ZeroDivisionError: outer()\nprint('went on')"
    )
    proc = _interpreter(built, "-c", code)
    assert proc.returncode == 0 and "went on" in proc.stdout, proc.stdout + proc.stderr
    assert "in outer" in proc.stderr, proc.stderr


@pytest.fixture(scope="session")
def header_only(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Include paths of an INTERFACE target, an unannotated header that cannot compile,
    and Debug and Release modules side by side."""
    build = tmp_path_factory.mktemp("header only")  # and a space in the path
    run_cmake(
        ROOT / "Testing" / "Python" / "e2e" / "header_only",
        build,
        "Ninja Multi-Config",
        ("Debug", "Release"),
    )
    return build


@pytest.mark.parametrize(
    ("config", "expected"), [("Debug", "42 True"), ("Release", "42 False")]
)
def test_interface_library_with_two_configurations(
    header_only: Path, config: str, expected: str
) -> None:
    code = "import xsb_hdr; t = xsb_hdr.Thing(); print(t.answer(), t.debug())"
    env = {
        **os.environ,
        "PYTHONPATH": str(header_only / "xbind" / "python" / config),
    }
    proc = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.stdout.strip() == expected, proc.stdout + proc.stderr
    proc = _interpreter(header_only / config, "-c", code, name="hdrpython")
    assert proc.stdout.strip() == expected, proc.stdout + proc.stderr


def _debugger() -> list[str] | None:
    """Stop at the first C++ throw, then print the Python and the C++ stack."""
    gdb, lldb = shutil.which("gdb"), shutil.which("lldb")
    if gdb:
        gdb_steps = (
            "set breakpoint pending on",
            "catch throw",
            "run",
            "call python_stack()",
            "bt",
        )
        return [
            gdb,
            "--batch",
            "-nx",
            *(a for s in gdb_steps for a in ("-ex", s)),
            "--args",
        ]
    if lldb:
        lldb_steps = ("breakpoint set -E c++", "run", "expr python_stack()", "bt")
        return [
            lldb,
            "--batch",
            "--no-lldbinit",
            *(a for s in lldb_steps for a in ("-o", s)),
            "--",
        ]
    return None


@pytest.mark.skipif(
    os.name == "nt", reason="not on Windows: no debugger to run from a script"
)
def test_debugger_stops_where_the_library_throws(
    header_only: Path, tmp_path: Path
) -> None:
    """What docs/debugging.md promises: the C++ line that throws, and the script line."""
    debugger = _debugger()
    if debugger is None:
        pytest.skip("gdb or lldb is needed")
    script = tmp_path / "script.py"
    script.write_text(
        "import xsb_hdr\n\ndef call_library():\n    xsb_hdr.Thing().fail(-1)\n\n"
        "call_library()\n",
        encoding="utf-8",
    )
    header = (
        ROOT
        / "Testing"
        / "Python"
        / "e2e"
        / "header_only"
        / "include"
        / "hdr"
        / "hdr.h"
    )
    line = 1 + next(
        i
        for i, text in enumerate(header.read_text(encoding="utf-8").splitlines())
        if "throw std::out_of_range" in text
    )
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    proc = subprocess.run(
        [*debugger, str(header_only / "Debug" / "hdrpython"), str(script)],
        env={**env, "DEBUGINFOD_URLS": ""},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    output = proc.stdout + proc.stderr
    assert "line 4 in call_library" in output, output
    assert f"hdr.h:{line}" in output, output


def test_incremental_transitive_header(tmp_path: Path) -> None:
    """Changing only an indirectly included alias must regenerate the constructor."""
    source = shutil.copytree(
        Path(__file__).parent / "e2e" / "incremental", tmp_path / "source"
    )
    header = source / "private headers" / "scalar.h"
    header.parent.mkdir()
    header.write_text("using scalar = double;\n", encoding="utf-8")
    build = tmp_path / "build with spaces"
    run_cmake(source, build, "Ninja")
    model = build / "xbind" / "api.json"
    before = model.read_bytes()
    env = {**os.environ, "PYTHONPATH": str(model.parent / "python")}
    call = [
        sys.executable,
        "-c",
        "from amounts import Amount; print(Amount(3.7).get())",
    ]
    assert subprocess.check_output(call, env=env, text=True).strip() == "3.7"

    header.write_text("using scalar = int;\n", encoding="utf-8")
    cmake = _tool("cmake")
    assert cmake
    subprocess.run([cmake, "--build", str(build)], check=True)
    assert model.read_bytes() != before
    proc = subprocess.run(call, env=env, text=True, capture_output=True, check=False)
    assert proc.returncode != 0 and "TypeError" in proc.stderr, (
        proc.stdout + proc.stderr
    )
