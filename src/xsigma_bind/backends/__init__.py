# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Backend interface. Every backend reads only the API model.

Third-party backends register a class with this shape under the
``xsigma_bind.backends`` entry-point group (plan section 4.6).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar, Protocol

from xsigma_bind.model.api import Module, TypeIndex


@dataclass(frozen=True)
class GeneratedFile:
    #: Path relative to the backend's output directory.
    path: str
    content: str


@dataclass
class GenerateOptions:
    #: ``bindings/extensions/<language>/`` code to merge (plan section 4.5).
    extensions_dir: Path | None = None
    #: ``bindings/templates/<backend>/`` overrides (discouraged; warns).
    templates_dir: Path | None = None
    extra: dict[str, str] = field(default_factory=dict)
    license_header: str = ""

    def source(self, path: str, content: str) -> GeneratedFile:
        """Add the project's notice only to sources we generate from the model."""
        if self.license_header.strip():
            marker = "#" if path.endswith(".py") else "//"
            lines = self.license_header.strip().splitlines()
            notice = "\n".join(f"{marker} {line}".rstrip() for line in lines)
            content = f"{notice}\n\n{content}"
        return GeneratedFile(path, content)


@dataclass(frozen=True)
class OutputSpec:
    module: str
    package: str
    headers: tuple[str, ...]
    extension_files: tuple[str, ...] = ()


class Backend(Protocol):
    name: ClassVar[str]
    #: api.json schema versions this backend reads.
    schema_versions: ClassVar[tuple[int, ...]]
    #: Plan phase that delivers it, for not-yet-implemented backends.
    implemented: ClassVar[bool]

    def outputs(self, spec: OutputSpec) -> list[str]:
        """Files ``generate`` writes, known before parsing (for build-system rules)."""
        ...

    def generate(
        self, module: Module, index: TypeIndex, options: GenerateOptions
    ) -> list[GeneratedFile]: ...


def write_files(out_dir: Path, files: list[GeneratedFile]) -> list[Path]:
    """Write generated files, touching only those whose content changed."""
    written: list[Path] = []
    for f in files:
        path = out_dir / f.path
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists() or path.read_text(encoding="utf-8") != f.content:
            path.write_text(f.content, encoding="utf-8")
        written.append(path)
    return written
