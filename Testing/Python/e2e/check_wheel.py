# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Exercise the installed wheel in a fresh directory with no generator checkout."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def main() -> None:
    fixture = Path(__file__).resolve().parents[1] / "fixtures" / "standalone"
    with tempfile.TemporaryDirectory() as work:
        root = shutil.copytree(fixture, Path(work) / "consumer")
        header = root / "public/math.hpp"
        original = header.read_bytes()

        def run(*args: str) -> None:
            subprocess.run(args, cwd=root, check=True, timeout=300)

        run("xbind", "info")
        run(sys.executable, "-I", "-m", "xbind", "--version")
        run(
            sys.executable,
            "-I",
            "-c",
            "from pathlib import Path; import xbind.testing as t; "
            "assert (Path(t.__file__).parent/'run_spreadsheets.ps1').is_file(); "
            "import xbind.testing.mock_excel",
        )
        run("xbind", "init", ".")
        run(
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-index",
            "--no-build-isolation",
            "--no-deps",
            "--target",
            "installed",
            "./bindings",
        )
        run(
            sys.executable,
            "-I",
            "-c",
            "import sys; sys.path.insert(0, 'installed'); import arithmetic; "
            "assert arithmetic.interpolate(4.0) == 9.0",
        )
        # Type checkers read the package's stub (PEP 561).
        package = root / "installed" / "arithmetic"
        stub = (package / "__init__.pyi").read_text(encoding="utf-8")
        assert "def interpolate(" in stub, stub
        assert (package / "py.typed").is_file()
        assert header.read_bytes() == original


if __name__ == "__main__":
    main()
