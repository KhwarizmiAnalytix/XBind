# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

from __future__ import annotations

import json

import pytest

from xsigma_bind.cli import schema_errors
from xsigma_bind.diagnostics import BindError
from xsigma_bind.model import io
from xsigma_bind.model.api import Class, Function, Module, Param, TypeRef


def _module() -> Module:
    fn = Function(
        name="f",
        exposed_name="f",
        kind="method",
        params=[Param("x", TypeRef("builtin", "int"), default="3")],
        returns=TypeRef("builtin", "double"),
    )
    return Module(
        name="M",
        prefix="M",
        classes=[
            Class(
                qualname="ns::b", name="b", exposed_name="b", header="b.h", methods=[fn]
            ),
            Class(qualname="ns::a", name="a", exposed_name="a", header="a.h"),
        ],
    )


def test_round_trip_and_defaults_omitted() -> None:
    text = io.dumps(_module())
    data = json.loads(text)
    assert [c["qualname"] for c in data["classes"]] == ["ns::a", "ns::b"]  # sorted
    assert "abstract" not in data["classes"][0]  # default omitted
    again = io.loads(text)
    assert again.classes[1].methods[0].params[0].default == "3"
    assert io.dumps(again) == text
    assert not schema_errors(data)


def test_schema_rejects_unknown_keys() -> None:
    data = json.loads(io.dumps(_module()))
    data["classes"][0]["surprise"] = True
    assert schema_errors(data)


def test_schema_version_mismatch() -> None:
    data = json.loads(io.dumps(_module()))
    data["schema_version"] = 99
    with pytest.raises(BindError):
        io.loads(json.dumps(data))
