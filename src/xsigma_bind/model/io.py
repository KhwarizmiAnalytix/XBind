# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Reading and writing ``api.json``.

Output is stable: top-level entities are sorted by qualified name, members keep their
declaration order, keys keep the dataclass field order, and fields equal to their
default are omitted. A header change therefore shows up as a small, readable diff.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import types
from functools import cache
from pathlib import Path
from typing import Any, TypeVar, Union, cast, get_args, get_origin, get_type_hints

from xsigma_bind import SCHEMA_VERSION
from xsigma_bind.diagnostics import BindError, Diagnostic, Severity
from xsigma_bind.model import api

T = TypeVar("T")


def _default_of(f: dataclasses.Field[Any]) -> Any:
    if f.default is not dataclasses.MISSING:
        return f.default
    if f.default_factory is not dataclasses.MISSING:
        return f.default_factory()
    return dataclasses.MISSING


def to_dict(obj: Any) -> Any:
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        out: dict[str, Any] = {}
        for f in dataclasses.fields(obj):
            value = getattr(obj, f.name)
            default = _default_of(f)
            if default is not dataclasses.MISSING and value == default:
                continue
            out[f.name] = to_dict(value)
        return out
    if isinstance(obj, list):
        return [to_dict(v) for v in obj]
    if isinstance(obj, dict):
        return {k: to_dict(v) for k, v in sorted(obj.items())}
    return obj


@cache
def _hints(cls: Any) -> dict[str, Any]:
    return get_type_hints(cls, vars(api))


def _convert(tp: Any, value: Any) -> Any:
    origin = get_origin(tp)
    if origin in (Union, types.UnionType):
        inner = [a for a in get_args(tp) if a is not type(None)]
        return None if value is None else _convert(inner[0], value)
    if origin is list:
        (item,) = get_args(tp)
        return [_convert(item, v) for v in value]
    if origin is dict:
        _, val_tp = get_args(tp)
        return {k: _convert(val_tp, v) for k, v in value.items()}
    if isinstance(tp, type) and dataclasses.is_dataclass(tp):
        return from_dict(tp, value)
    return value


def from_dict(cls: type[T], data: dict[str, Any]) -> T:
    hints = _hints(cast(Any, cls))
    kwargs: dict[str, Any] = {}
    for f in dataclasses.fields(cls):  # type: ignore[arg-type]
        if f.name in data:
            kwargs[f.name] = _convert(hints[f.name], data[f.name])
    return cls(**kwargs)


def canonical_order(module: api.Module) -> api.Module:
    """Sort top-level entities in place (resolution calls this, so every consumer
    sees the same order whether or not the model went through api.json)."""
    module.classes.sort(key=lambda c: c.qualname)
    module.enums.sort(key=lambda e: e.qualname)
    module.functions.sort(key=lambda f: (f.qualname, f.overload_suffix))
    module.skipped.sort(key=lambda s: (s.location.file, s.location.line, s.name))
    module.headers.sort()
    return module


def dumps(module: api.Module) -> str:
    return (
        json.dumps(
            to_dict(canonical_order(copy.deepcopy(module))),
            indent=2,
            ensure_ascii=False,
        )
        + "\n"
    )


def save(module: api.Module, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = dumps(module)
    # Rewrite only on change so build systems don't rebuild dependants needlessly.
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8")


def loads(text: str, source: str = "<api.json>") -> api.Module:
    data = json.loads(text)
    version = data.get("schema_version", 1)
    if version != SCHEMA_VERSION:
        raise BindError(
            [
                Diagnostic(
                    Severity.ERROR,
                    f"{source} uses api.json schema version {version}; this XsigmaBind reads "
                    f"version {SCHEMA_VERSION}",
                    hint="regenerate it with the same XsigmaBind version",
                )
            ]
        )
    return from_dict(api.Module, data)


def load(path: Path) -> api.Module:
    return loads(path.read_text(encoding="utf-8"), str(path))


__all__ = ["canonical_order", "dumps", "from_dict", "load", "loads", "save", "to_dict"]
