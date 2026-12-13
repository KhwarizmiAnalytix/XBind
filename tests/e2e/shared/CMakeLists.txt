# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

# Two packages built on their own, as two repositories would: each build
# compiles the shared demo library, but only the package of the demo ships it
# (D1 in the design review). -DPART=demo, then -DPART=second with the first
# package importable and -DDEMO_JAR=<jar>
cmake_minimum_required(VERSION 3.20)
project(SharedLibrary VERSION 1.0 LANGUAGES CXX)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_WINDOWS_EXPORT_ALL_SYMBOLS ON)
set(DEMO_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../../fixtures/demo")

# A shared library of the library's own, which the package must ship as well.
file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/base.cpp"
     "int demo_base() { return 1; }\n"
)
file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/user.cpp"
     "int demo_base();\nint demo_user() { return demo_base(); }\n"
)
add_library(demobase SHARED "${CMAKE_CURRENT_BINARY_DIR}/base.cpp")
add_library(
  demo SHARED "${DEMO_DIR}/src/demo.cpp" "${CMAKE_CURRENT_BINARY_DIR}/user.cpp"
)
set_target_properties(demo PROPERTIES VERSION 1.2.3 SOVERSION 1)
target_include_directories(demo PUBLIC "${DEMO_DIR}/include")
target_link_libraries(demo PRIVATE demobase)

find_package(XsigmaBind REQUIRED)
set(LANGUAGES python capi CACHE STRING "")
if(PART STREQUAL "demo")
  xsigma_add_bindings(
    demo
    PREFIX
    DEMO
    NAMESPACE
    demo
    MODULE
    Demo
    PACKAGE
    xsb.demo
    LANGUAGES
    ${LANGUAGES}
    INCLUDE_DIR
    "${DEMO_DIR}/include"
    INSTALL
  )
else()
  add_library(second INTERFACE)
  target_include_directories(
    second INTERFACE "${CMAKE_CURRENT_SOURCE_DIR}/../second/include"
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
    ${LANGUAGES}
    INCLUDE_DIR
    "${CMAKE_CURRENT_SOURCE_DIR}/../second/include"
    IMPORTS
    xsb.demo
    IMPORT_JARS
    ${DEMO_JAR}
    INSTALL
  )
endif()
