# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

# The XSigma tab of Excel's ribbon (Windows only). One build tree for each width
# of Excel; install.ps1 builds both and registers them.
cmake_minimum_required(VERSION 3.20)
project(XSigmaRibbon LANGUAGES CXX)

add_library(xsigma_ribbon MODULE xsigma_ribbon.cpp xsigma_ribbon.def)
target_compile_features(xsigma_ribbon PRIVATE cxx_std_17)
# Excel need not find a C++ runtime for it.
set_property(
  TARGET xsigma_ribbon PROPERTY MSVC_RUNTIME_LIBRARY "MultiThreaded"
)
target_link_libraries(
  xsigma_ribbon PRIVATE advapi32 oleaut32 user32 uuid
)
install(TARGETS xsigma_ribbon LIBRARY DESTINATION .)
