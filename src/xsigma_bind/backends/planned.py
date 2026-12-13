# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Backends that are planned but not implemented yet.

They are registered so ``xsigma-bind info`` and the CMake function know the full set of
languages, and so asking for one fails with a clear message instead of "unknown
language". Each delivers in the plan phase named below (KX_BIND_PLAN.md section 9).
"""

from __future__ import annotations

from typing import ClassVar

from xsigma_bind.backends import GeneratedFile, GenerateOptions, OutputSpec
from xsigma_bind.diagnostics import BindError, Diagnostic, Severity
from xsigma_bind.model.api import Module, TypeIndex


class _Planned:
    name: ClassVar[str] = ""
    phase: ClassVar[str] = ""
    depends: ClassVar[str] = ""
    schema_versions: ClassVar[tuple[int, ...]] = (1,)
    implemented: ClassVar[bool] = False

    def _fail(self) -> BindError:
        return BindError(
            [
                Diagnostic(
                    Severity.ERROR,
                    f"the {self.name} backend is not implemented yet (plan phase {self.phase}"
                    + (f", after {self.depends}" if self.depends else "")
                    + ")",
                    hint="build with LANGUAGES python for now",
                )
            ]
        )

    def outputs(self, spec: OutputSpec) -> list[str]:
        raise self._fail()

    def generate(
        self, module: Module, index: TypeIndex, options: GenerateOptions
    ) -> list[GeneratedFile]:
        raise self._fail()


class CSharpBackend(_Planned):
    name = "csharp"
    phase = "7"
    depends = "the C ABI"
