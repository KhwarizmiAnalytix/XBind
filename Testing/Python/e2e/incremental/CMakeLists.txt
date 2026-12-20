# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

cmake_minimum_required(VERSION 3.20)
project(Incremental LANGUAGES CXX)
add_library(amounts INTERFACE)
target_compile_features(amounts INTERFACE cxx_std_20)
target_include_directories(amounts INTERFACE include "private headers")
find_package(XBind REQUIRED)
xbind_add_bindings(amounts PREFIX AMOUNTS NAMESPACE amounts HEADERS amount.h)
