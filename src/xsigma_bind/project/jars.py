# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Assemble the native platform directories of matching XsigmaBind jars."""

from __future__ import annotations

import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile, ZipInfo

from xsigma_bind.project import _fail

_MANIFEST = "META-INF/MANIFEST.MF"


def _read(path: Path) -> tuple[dict[str, bytes], dict[str, bytes]]:
    common: dict[str, bytes] = {}
    native: dict[str, bytes] = {}
    try:
        with ZipFile(path) as jar:
            for entry in jar.infolist():
                name = entry.filename
                if entry.is_dir():
                    continue
                if "\\" in name or set(name.split("/")) & {"", ".", ".."}:
                    raise _fail(f"{path}: invalid jar entry {name}")
                if name in native or name in common:
                    raise _fail(f"{path}: duplicate jar entry {name}")
                if name.startswith("native/"):
                    if not re.fullmatch(
                        r"native/(linux|windows|macos)-[\w.-]+/[^/]+", name
                    ):
                        raise _fail(f"{path}: invalid native resource {name}")
                    native[name] = jar.read(entry)
                elif name == _MANIFEST or name.endswith(".class"):
                    common[name] = jar.read(entry)
                else:
                    raise _fail(
                        f"{path}: unexpected resource {name}",
                        "merge unsigned XsigmaBind jars",
                    )
    except BadZipFile as exc:
        raise _fail(f"{path}: invalid jar: {exc}") from exc
    if _MANIFEST not in common or len(common) < 2 or not native:
        raise _fail(f"{path}: expected a manifest, Java classes and native libraries")
    return common, native


def merge_jars(paths: list[Path], out: Path) -> None:
    """Require identical bytecode and manifest, including the implementation version."""
    if any(out.resolve() == path.resolve() for path in paths):
        raise _fail("the output jar must differ from every input")
    common, native = _read(paths[0])
    platforms = {name.split("/")[1] for name in native}
    for path in paths[1:]:
        other, resources = _read(path)
        if common != other:
            raise _fail(
                f"{path}: Java classes or manifest differ from {paths[0]}",
                "build the same sources and version with the same JDK on every platform",
            )
        incoming = {name.split("/")[1] for name in resources}
        if platforms & incoming:
            raise _fail(f"{path}: duplicate platforms {sorted(platforms & incoming)}")
        platforms.update(incoming)
        native.update(resources)

    out.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=out.parent, delete=False) as tmp:
        temporary = Path(tmp.name)
    try:
        with ZipFile(temporary, "w") as jar:
            jar.writestr(ZipInfo(_MANIFEST), common.pop(_MANIFEST))
            for name, data in sorted({**common, **native}.items()):
                jar.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
        temporary.replace(out)
    finally:
        temporary.unlink(missing_ok=True)
