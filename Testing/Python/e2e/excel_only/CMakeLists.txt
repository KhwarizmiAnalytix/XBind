# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

# The demo Excel add-ins alone, loaded by a C++ host: needs no 32-bit Python, so
# it builds for both widths of Excel. Windows only. cmake -S
# Testing/Python/e2e/excel_only -B build-excel -G Ninja -DXsigmaBind_DIR=$(xsigma-bind
# cmake-dir)
cmake_minimum_required(VERSION 3.20)
project(XsigmaBindExcelOnly VERSION 0.1.0 LANGUAGES CXX)

if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(DEMO_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../../fixtures/demo")

add_library(demo STATIC "${DEMO_DIR}/src/demo.cpp")
target_include_directories(demo PUBLIC "${DEMO_DIR}/include")

find_package(XsigmaBind REQUIRED)
xsigma_add_bindings(
  demo
  PREFIX
  DEMO
  NAMESPACE
  demo
  MODULE
  Demo
  PACKAGE
  xsb_demo
  EXCEL_PREFIX
  DEMO
  LANGUAGES
  excel
  INCLUDE_DIR
  "${DEMO_DIR}/include"
  EXTENSIONS_DIR
  "${DEMO_DIR}/bindings/extensions"
)

add_executable(excel_host excel_host.cpp)

enable_testing()
add_test(NAME excel_add_in_loads COMMAND excel_host "${demo_XLL}")
