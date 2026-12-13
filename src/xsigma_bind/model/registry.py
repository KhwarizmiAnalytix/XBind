# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Registries: static ``register_x(key, ...)`` / ``unregister_x(key)`` pairs.

Whatever a script registers must be unregistered before its runtime shuts down,
otherwise C++ static destructors release script objects that no longer exist.
"""

from __future__ import annotations

from dataclasses import dataclass

from xsigma_bind.model.api import Class, Function, TypeIndex


@dataclass(frozen=True)
class Registration:
    register: Function
    #: The matching ``unregister_x(key)``; None when the class has none.
    unregister: Function | None


def registrations(cls: Class) -> list[Registration]:
    """Every ``register_x(key, ...)`` of ``cls``, by name."""
    statics = [m for m in cls.methods if m.kind == "static" and not m.override_only]
    undo = {m.name: m for m in statics if len(m.params) == 1}
    return [
        Registration(m, undo.get("un" + m.name))
        for m in sorted(statics, key=lambda m: m.name)
        if m.name.startswith("register_") and m.params
    ]


def keeps_script_object(fn: Function, index: TypeIndex) -> bool:
    """True if a script can pass ``fn`` an object it implements: an instance of an
    ``EXTENSIBLE`` class (or of a class derived from the parameter's), or a callable."""
    for param in fn.params:
        for t in param.type.walk():
            if t.category == "function":
                return True
            if t.category == "record" and any(
                c.extensible and t.name in (c.qualname, *c.ancestors)
                for c in index.classes.values()
            ):
                return True
    return False
