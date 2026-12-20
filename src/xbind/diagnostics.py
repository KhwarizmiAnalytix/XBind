# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Errors and warnings reported to library authors.

Every diagnostic carries ``file:line`` and, where possible, the fix to apply, so a
failing build tells the author exactly which annotation to add.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Severity(Enum):
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True)
class Diagnostic:
    severity: Severity
    message: str
    file: str = ""
    line: int = 0
    hint: str = ""
    related: tuple[str, ...] = ()

    def format(self) -> str:
        where = f"{self.file}:{self.line}: " if self.file else ""
        text = f"{where}{self.severity.value}: {self.message}"
        if self.hint:
            text += f"\n  fix: {self.hint}"
        for rel in self.related:
            text += f"\n  note: {rel}"
        return text


@dataclass
class DiagnosticSink:
    items: list[Diagnostic] = field(default_factory=list)

    def error(
        self,
        message: str,
        file: str = "",
        line: int = 0,
        hint: str = "",
        related: tuple[str, ...] = (),
    ) -> None:
        self.items.append(
            Diagnostic(Severity.ERROR, message, file, line, hint, related)
        )

    def warning(
        self,
        message: str,
        file: str = "",
        line: int = 0,
        hint: str = "",
        related: tuple[str, ...] = (),
    ) -> None:
        self.items.append(
            Diagnostic(Severity.WARNING, message, file, line, hint, related)
        )

    def extend(self, other: list[Diagnostic]) -> None:
        self.items.extend(other)

    @property
    def errors(self) -> list[Diagnostic]:
        return [d for d in self.items if d.severity is Severity.ERROR]

    @property
    def warnings(self) -> list[Diagnostic]:
        return [d for d in self.items if d.severity is Severity.WARNING]


class BindError(Exception):
    """Raised when parsing, validation or generation cannot continue."""

    def __init__(self, diagnostics: list[Diagnostic]) -> None:
        self.diagnostics = diagnostics
        super().__init__("\n".join(d.format() for d in diagnostics))
