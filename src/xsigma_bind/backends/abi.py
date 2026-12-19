# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""C++ expression shared by the C ABI and Python build checks."""

from __future__ import annotations

import re

from xsigma_bind.model.api import Module

# Inspect the compiler actually building the wrapper, including imported headers.
_TOOLCHAIN = [
    "__clang_major__",
    "__clang_minor__",
    "__GNUC__",
    "__GNUC_MINOR__",
    "_MSC_VER",
    "_MSVC_LANG",
    "__cplusplus",
    "__GXX_ABI_VERSION",
    "__SIZEOF_POINTER__",
    "_WIN64",
    "_M_X64",
    "_M_IX86",
    "_M_ARM64",
    "__aarch64__",
    "__arm__",
    "__x86_64__",
    "__i386__",
    "__riscv",
    "__powerpc64__",
    "__BYTE_ORDER__",
    "__AVX__",
    "__AVX2__",
    "__AVX512F__",
    "__ARM_NEON",
    "__SSE2__",
    "__EXCEPTIONS",
    "__GXX_RTTI",
    "_CPPUNWIND",
    "_CPPRTTI",
    "_MT",
    "_DLL",
    "_DEBUG",
    "_ITERATOR_DEBUG_LEVEL",
    "_MSVC_STL_VERSION",
    "_GLIBCXX_USE_CXX11_ABI",
    "_GLIBCXX_DEBUG",
    "_GLIBCXX_RELEASE",
    "_LIBCPP_ABI_VERSION",
    "_LIBCPP_ABI_BOUNDED_ITERATORS",
    "_LIBCPP_VERSION",
]


def expression(module: Module) -> str:
    """Hash compiler-observed settings and named offsets without exposing values in errors."""
    lines = [
        "[]() {",
        "        std::uint64_t state = 14695981039346656037ULL;",
        "        auto mix = [&](std::uint64_t n) { state = (state ^ n) * 1099511628211ULL; };",
        "        mix(sizeof(void*));",
        "#define XBIND_TEXT_RAW(...) #__VA_ARGS__",
        "#define XBIND_TEXT(...) XBIND_TEXT_RAW(__VA_ARGS__)",
        "        constexpr char settings[] =",
        f'            "{module.abi_digest}"',
    ]
    for macro in sorted(set(_TOOLCHAIN) | set(module.abi_macros)):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", macro) or macro.startswith(
            "__has_"
        ):
            continue
        lines.extend(
            [
                f"#ifdef {macro}",
                f'            "|{macro}=" XBIND_TEXT({macro})',
                "#endif",
            ]
        )
    lines.extend(
        [
            "            ;",
            "#undef XBIND_TEXT",
            "#undef XBIND_TEXT_RAW",
            "        for (unsigned char c : settings) { mix(c); }",
        ]
    )
    for cls in sorted(module.classes, key=lambda c: c.qualname):
        if cls.kind != "handle":
            continue
        for field in sorted(cls.fields, key=lambda f: f.name):
            if field.static or field.no_pointer or not field.name.isidentifier():
                continue
            lines.extend(
                [
                    "        [&]<class T>() {",
                    f"            if constexpr (std::is_standard_layout_v<T> && requires {{ &T::{field.name}; }})",
                    "            {",
                    f"                mix(offsetof(T, {field.name}));",
                    "            }",
                    f"        }}.template operator()<{cls.qualname}>();",
                ]
            )
    lines.extend(["        return std::to_string(state);", "    }()"])
    return "\n".join(lines)
