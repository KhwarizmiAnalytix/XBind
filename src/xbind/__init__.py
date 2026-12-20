# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""XBind: language bindings generated from annotated C++ headers.

Pipeline (see README.md):

    annotated headers --libclang--> api.json --backends--> Python / C ABI / C# / Java / Excel
"""

# No `from __future__ import annotations` here: it would bind the name `annotations`
# in the package namespace and shadow the xbind.annotations submodule.

__version__ = "0.1.0"

#: Version of the ``api.json`` schema written by this release. Backends and plugins
#: declare which schema versions they understand.
SCHEMA_VERSION = 1

#: Preprocessor symbol defined only while XBind parses headers. The annotation
#: macros in each library's export header expand to ``annotate`` attributes when it
#: is defined and to nothing otherwise.
WRAP_DEFINE = "__XSIGMA_WRAP__"

__all__ = ["SCHEMA_VERSION", "WRAP_DEFINE", "__version__"]
