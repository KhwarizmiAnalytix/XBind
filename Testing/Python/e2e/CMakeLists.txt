# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

# End-to-end check: build the demo fixture library and its generated Python
# module. cmake -S Testing/Python/e2e -B build-e2e -G Ninja
# -DXsigmaBind_DIR=$(xsigma-bind cmake-dir) \ -DPython3_EXECUTABLE=$(which
# python)
cmake_minimum_required(VERSION 3.20)
project(XsigmaBindDemo VERSION 0.1.0 LANGUAGES CXX)

# What users get: some casts across modules only fail when optimized.
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(DEMO_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../fixtures/demo")

add_library(demo STATIC "${DEMO_DIR}/src/demo.cpp")
target_include_directories(demo PUBLIC "${DEMO_DIR}/include")
set_target_properties(
  demo PROPERTIES POSITION_INDEPENDENT_CODE ON CXX_STANDARD 20
)

find_package(XsigmaBind REQUIRED)
option(DEMO_JAVA "Also build the jars (needs a JDK)" OFF)
option(DEMO_CSHARP "Also build the assemblies (needs .NET 8 and Roslyn)" OFF)
set(_languages python capi excel)
if(DEMO_JAVA)
  list(APPEND _languages java)
endif()
if(DEMO_CSHARP)
  list(APPEND _languages csharp)
endif()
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
  ${_languages}
  INCLUDE_DIR
  "${DEMO_DIR}/include"
  EXTENSIONS_DIR
  "${DEMO_DIR}/bindings/extensions"
)

message("  Demo Python dir     : ${demo_PYTHON_DIR}")

add_executable(capi_codec capi_codec.cpp)
target_include_directories(
  capi_codec
  PRIVATE
    "${CMAKE_CURRENT_SOURCE_DIR}/../../../src/xsigma_bind/backends/capi/runtime"
)

# A library that depends on the demo and reuses its generated types.
add_library(second INTERFACE)
target_include_directories(
  second INTERFACE "${CMAKE_CURRENT_SOURCE_DIR}/second/include"
)
target_link_libraries(second INTERFACE demo)
xsigma_add_bindings(
  second
  PREFIX
  SECOND
  NAMESPACE
  second
  MODULE
  Second
  PACKAGE
  xsb_second
  LANGUAGES
  ${_languages}
  INCLUDE_DIR
  "${CMAKE_CURRENT_SOURCE_DIR}/second/include"
  IMPORTS
  "${demo_API_JSON}"
  IMPORT_JARS
  ${demo_JAR}
  IMPORT_ASSEMBLIES
  ${demo_ASSEMBLY}
  OUTPUT_DIR
  "${CMAKE_CURRENT_BINARY_DIR}/second"
)

# Every case of docs/design-review-2026-12-12.md that must bind correctly.
set(CASES_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../fixtures/cases")
add_library(cases INTERFACE)
target_include_directories(cases INTERFACE "${CASES_DIR}/include")
xbind_add_bindings(
  cases
  CONFIG
  "${CASES_DIR}/xbind.toml"
  MODULE
  Cases
  PACKAGE
  xsb_cases
  LANGUAGES
  ${_languages}
  INCLUDE_DIR
  "${CASES_DIR}/include"
  OUTPUT_DIR
  "${CMAKE_CURRENT_BINARY_DIR}/cases"
)

# One interpreter for the modules of both libraries.
xsigma_add_python_interpreter(demopython demo second)

# Build the exact same generated source twice, changing only the layout macro.
add_library(layout INTERFACE)
set(_probe "${CMAKE_CURRENT_BINARY_DIR}/layout")
xbind_add_bindings(layout CONFIG layout/xbind.toml OUTPUT_DIR "${_probe}")
add_library(layout_alt SHARED "${_probe}/c/cpp/layout_capi.cpp")
target_compile_definitions(layout_alt PRIVATE ALTERNATIVE_LAYOUT=1)
target_include_directories(layout_alt PRIVATE "${_probe}/c/include" "${_probe}/c/cpp" layout)
set_target_properties(layout_alt PROPERTIES
  RUNTIME_OUTPUT_DIRECTORY "${_probe}/alt" LIBRARY_OUTPUT_DIRECTORY "${_probe}/alt")
