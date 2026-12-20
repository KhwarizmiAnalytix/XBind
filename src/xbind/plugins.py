# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Plugin discovery through Python entry points (plan section 4.6).

=========================  ===========================================  ====================
Entry-point group          Object                                       Example
=========================  ===========================================  ====================
``xbind.backends``     class implementing ``backends.Backend``        R, MATLAB, WASM
``xbind.value_kinds``  ``model.value_kinds.ValueKind`` instance       ``money``
``xbind.validators``   callable ``(Module, TypeIndex) -> [Diagnostic]``  doc-comment policy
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
    from xbind.backends import Backend
    from xbind.diagnostics import Diagnostic
    from xbind.model.api import Module, TypeIndex
    from xbind.model.value_kinds import ValueKind

GROUPS = ("backends", "value_kinds", "validators")


Validator = Callable[["Module", "TypeIndex"], "list[Diagnostic]"]


def _entry_points(group: str) -> list[EntryPoint]:
    return sorted(entry_points(group=f"xbind.{group}"), key=lambda ep: ep.name)


def _builtin_backends() -> dict[str, type[Backend]]:
    from xbind.backends.capi import CApiBackend
    from xbind.backends.csharp import CSharpBackend
    from xbind.backends.excel import ExcelBackend
    from xbind.backends.java import JavaBackend
    from xbind.backends.python import PythonBackend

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
    from xbind.model.value_kinds import BUILTIN_KINDS

    found: dict[str, Any] = {ep.name: ep.load() for ep in _entry_points("value_kinds")}
    for name, kind in BUILTIN_KINDS.items():
        found.setdefault(name, kind)
    return found


@cache
def validators() -> list[Validator]:
    return [ep.load() for ep in _entry_points("validators")]


def describe() -> dict[str, list[str]]:
    """Plugin names per group, for ``xbind info``."""
    return {
        "backends": sorted(backends()),
        "value_kinds": sorted(value_kinds()),
        "validators": [getattr(v, "__name__", repr(v)) for v in validators()],
    }
