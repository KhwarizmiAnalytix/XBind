# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

from pathlib import Path
from zipfile import ZipFile

import pytest

from xsigma_bind.cli import main
from xsigma_bind.diagnostics import BindError
from xsigma_bind.project.jars import merge_jars


def _build(root: Path, platform: str, bytecode: bytes = b"same") -> Path:
    path = root / f"{platform}.jar"
    with ZipFile(path, "w") as jar:
        jar.writestr("META-INF/MANIFEST.MF", "Implementation-Version: 1.0\r\n")
        jar.writestr("demo/Example.class", bytecode)
        jar.writestr(f"native/{platform}/demo_capi.libraries", b"")
        file = "demo_capi.dll" if platform.startswith("windows") else "libdemo_capi.so"
        jar.writestr(f"native/{platform}/{file}", platform.encode())
    return path


def test_portable_jar_is_deterministic(tmp_path: Path) -> None:
    linux = _build(tmp_path, "linux-x86_64")
    windows = _build(tmp_path, "windows-arm64")
    out = tmp_path / "dist" / "demo.jar"
    assert main(["merge-jars", str(linux), str(windows), "--out", str(out)]) == 0
    with ZipFile(out) as jar:
        assert jar.namelist()[0] == "META-INF/MANIFEST.MF"
        assert jar.read("demo/Example.class") == b"same"
        assert jar.read("native/linux-x86_64/libdemo_capi.so") == b"linux-x86_64"
        assert jar.read("native/windows-arm64/demo_capi.dll") == b"windows-arm64"
    before = out.read_bytes()
    merge_jars([windows, linux], out)
    assert before == out.read_bytes()


def test_incompatible_builds_preserve_output(tmp_path: Path) -> None:
    linux = _build(tmp_path, "linux-x86_64")
    windows = _build(tmp_path, "windows-arm64", b"different")
    out = tmp_path / "demo.jar"
    out.write_bytes(b"keep")
    with pytest.raises(BindError, match="manifest differ"):
        merge_jars([linux, windows], out)
    with pytest.raises(BindError, match="duplicate platforms"):
        merge_jars([linux, linux], out)
    with pytest.raises(BindError, match="must differ"):
        merge_jars([linux], linux)
    assert out.read_bytes() == b"keep"
