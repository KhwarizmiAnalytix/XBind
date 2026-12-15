// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
//
// The log window: one for each Excel, shared by all the add-ins it has loaded. Each add-in
// sends it its own messages and, when built with Logging, everything its libraries log.
// All three functions do nothing unless Excel itself has loaded the add-in.
#pragma once

#include <string>

namespace xsigma_xll
{
// Opens the window unless another add-in has, and starts sending it this add-in's messages.
// `addin` names them and must stay valid.
void open_log(const char* addin);

// Shows the window again after it was closed.
void show_log();

// Logs a message of the add-in itself. Safe from any thread.
void write_log(bool error, const std::string& text);
}  // namespace xsigma_xll
