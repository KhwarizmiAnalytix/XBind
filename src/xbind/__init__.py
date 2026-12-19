# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Public entry point for XBind. The original xsigma_bind modules remain importable."""
from xsigma_bind import SCHEMA_VERSION, WRAP_DEFINE, __version__

__all__ = ["SCHEMA_VERSION", "WRAP_DEFINE", "__version__"]
