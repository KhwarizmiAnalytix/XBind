# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
<#
.SYNOPSIS
Adds the XSigma tab to Excel's ribbon for the current user, or removes it (-Uninstall).
.DESCRIPTION
Builds the COM add-in for 64-bit and 32-bit Excel (needs Visual Studio, CMake and Ninja),
puts xsigma_ribbon.dll into <Destination> and <Destination>\x86 and registers both.
Close Excel first.
.EXAMPLE
.\install.ps1 -Destination C:\dev\Lego\dist\excel
#>
param(
    [Parameter(Mandatory)] [string]$Destination,
    [switch]$Uninstall
)
$ErrorActionPreference = 'Stop'
if (Get-Process EXCEL -ErrorAction SilentlyContinue) { throw 'Close Excel first.' }
$Destination = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Destination)

$widths = @(
    @{ Name = 'x64'; Arch = 'x64'; Folder = $Destination; System = 'System32' },
    @{ Name = 'x86'; Arch = 'x64_x86'; Folder = (Join-Path $Destination 'x86'); System = 'SysWOW64' })

function Register([string]$system, [string]$dll, [switch]$Remove) {
    $arguments = @('/s') + $(if ($Remove) { '/u' }) + "`"$dll`""
    $run = Start-Process "$env:SystemRoot\$system\regsvr32.exe" -ArgumentList $arguments -Wait -PassThru
    if ($run.ExitCode -ne 0) { throw "regsvr32 failed for $dll (exit $($run.ExitCode))" }
}

if ($Uninstall) {
    foreach ($w in $widths) {
        $dll = Join-Path $w.Folder 'xsigma_ribbon.dll'
        if (Test-Path $dll) { Register $w.System $dll -Remove; "Removed: $dll" }
    }
    return
}

$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$studio = & $vswhere -latest -prerelease -property installationPath
if (-not $studio) { throw 'Visual Studio was not found.' }
$vcvars = Join-Path $studio 'VC\Auxiliary\Build\vcvarsall.bat'
foreach ($w in $widths) {
    $build = Join-Path $PSScriptRoot "build-$($w.Name)"
    # A batch file, because vcvarsall only changes the environment of the cmd that calls it.
    $batch = Join-Path $env:TEMP "xsigma_ribbon_$($w.Name).cmd"
    @(
        '@echo off'
        "call `"$vcvars`" $($w.Arch) >nul || exit /b 1"
        "cmake -S `"$PSScriptRoot`" -B `"$build`" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=cl || exit /b 1"
        "cmake --build `"$build`" || exit /b 1"
        "cmake --install `"$build`" --prefix `"$($w.Folder)`" || exit /b 1"
    ) | Set-Content $batch -Encoding Oem
    & $batch
    $failed = $LASTEXITCODE -ne 0
    Remove-Item $batch
    if ($failed) { throw "The $($w.Name) build failed." }
    Register $w.System (Join-Path $w.Folder 'xsigma_ribbon.dll')
    "Registered for $($w.Name) Excel: $(Join-Path $w.Folder 'xsigma_ribbon.dll')"
}
