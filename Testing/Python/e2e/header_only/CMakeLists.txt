# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

# Bindings for an INTERFACE library, built by test_e2e.py with a multi-config
# generator.
cmake_minimum_required(VERSION 3.20)
project(XsigmaBindHeaderOnly VERSION 0.1.0 LANGUAGES CXX)

add_library(hdr INTERFACE)
target_include_directories(hdr INTERFACE include dep)
target_compile_features(hdr INTERFACE cxx_std_20)

find_package(XsigmaBind REQUIRED)
xsigma_add_bindings(
  hdr
  PREFIX
  HDR
  NAMESPACE
  hdr
  PACKAGE
  xsb_hdr
)
xsigma_add_python_interpreter(hdrpython hdr)
