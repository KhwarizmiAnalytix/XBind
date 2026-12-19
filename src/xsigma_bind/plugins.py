# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Plugin discovery through Python entry points (plan section 4.6).

=========================  ===========================================  ====================
Entry-point group          Object                                       Example
=========================  ===========================================  ====================
``xsigma_bind.backends``     class implementing ``backends.Backend``        R, MATLAB, WASM
``xsigma_bind.value_kinds``  ``model.value_kinds.ValueKind`` instance       ``money``
``xsigma_bind.validators``   callable ``(Module, TypeIndex) -> [Diagnostic]``  doc-comment policy
=========================  ===========================================  ====================

The built-in backends and value kinds are registered under the same groups in
``pyproject.toml``. If the distribution metadata is missing (running from a source
checkout without ``pip install -e .``), the built-ins are still available.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import cache
from importlib.metadata import EntryPoint, entry_points
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from xsigma_bind.backends import Backend
    from xsigma_bind.diagnostics import Diagnostic
    from xsigma_bind.model.api import Module, TypeIndex
    from xsigma_bind.model.value_kinds import ValueKind

GROUPS = ("backends", "value_kinds", "validators")


Validator = Callable[["Module", "TypeIndex"], "list[Diagnostic]"]


def _entry_points(group: str) -> list[EntryPoint]:
    # New group wins when an extension advertises both names.
    found = {
        ep.name: ep
        for prefix in ("xsigma_bind", "xbind")
        for ep in entry_points(group=f"{prefix}.{group}")
    }
    return [found[name] for name in sorted(found)]


def _builtin_backends() -> dict[str, type[Backend]]:
    from xsigma_bind.backends.capi import CApiBackend
    from xsigma_bind.backends.csharp import CSharpBackend
    from xsigma_bind.backends.excel import ExcelBackend
    from xsigma_bind.backends.java import JavaBackend
    from xsigma_bind.backends.python import PythonBackend

    return {
        "python": PythonBackend,
        "capi": CApiBackend,
        "csharp": CSharpBackend,
        "java": JavaBackend,
        "excel": ExcelBackend,
    }


@cache
def backends() -> dict[str, type[Backend]]:
    found: dict[str, Any] = {ep.name: ep.load() for ep in _entry_points("backends")}
    for name, cls in _builtin_backends().items():
        found.setdefault(name, cls)
    return found


@cache
def value_kinds() -> dict[str, ValueKind]:
    from xsigma_bind.model.value_kinds import BUILTIN_KINDS

    found: dict[str, Any] = {ep.name: ep.load() for ep in _entry_points("value_kinds")}
    for name, kind in BUILTIN_KINDS.items():
        found.setdefault(name, kind)
    return found


@cache
def validators() -> list[Validator]:
    return [ep.load() for ep in _entry_points("validators")]


def describe() -> dict[str, list[str]]:
    """Plugin names per group, for ``xsigma-bind info``."""
    return {
        "backends": sorted(backends()),
        "value_kinds": sorted(value_kinds()),
        "validators": [getattr(v, "__name__", repr(v)) for v in validators()],
    }
