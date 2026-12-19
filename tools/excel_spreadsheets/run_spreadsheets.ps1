# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

# Keep the old checkout command line working.
param(
    [Parameter(Mandatory = $true)][string]$Xll,
    [ValidateSet(32, 64)][int]$Bits = 64,
    [string]$Folder,
    [string[]]$Spreadsheets,
    [string]$Excel32 = 'C:\Program Files (x86)\Microsoft Office\Office12\EXCEL.EXE'
)
& (Join-Path $PSScriptRoot '../../src/xsigma_bind/testing/run_spreadsheets.ps1') @PSBoundParameters
exit $LASTEXITCODE
