# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

<#
.SYNOPSIS
Runs test spreadsheets of an Excel add-in in a real Excel and lists the rows that fail. Exit code 1
on a failure. Each workbook has a "Tests" sheet: the number of tests in D1, then from row 4 one test
per row (A case, B formula, C actual, D expected, E PASS or FAIL). xsigma_add_binding_tests() runs it
on <repository>/Testing/Excel/spreadsheets as the ctest test <target>.bindings.excel_app.

.DESCRIPTION
Starts an Excel of its own, so one that is already open is left alone, and works on copies of
the spreadsheets. -Bits 64 uses the Excel that COM starts and loads -Xll into it. -Bits 32 starts
-Excel32, which loads the add-ins registered for it at startup: keep -Xll the registered one.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File run_spreadsheets.ps1 -Xll <build>\xsigma_bind\excel\datetime.xll -Folder C:\dev\Lego\DateTime\Testing\Excel\spreadsheets

.EXAMPLE
powershell -ExecutionPolicy Bypass -File run_spreadsheets.ps1 -Bits 32 -Xll C:\dev\Lego\dist\excel\x86\datetime.xll -Folder C:\dev\Lego\DateTime\Testing\Excel\spreadsheets
#>
param(
    [Parameter(Mandatory = $true)][string]$Xll,
    [ValidateSet(32, 64)][int]$Bits = 64,
    [string]$Folder,
    [string[]]$Spreadsheets,
    [string]$Excel32 = 'C:\Program Files (x86)\Microsoft Office\Office12\EXCEL.EXE'
)
$ErrorActionPreference = 'Stop'
$Xll = (Resolve-Path -LiteralPath $Xll).Path
if (-not $Spreadsheets) {
    if (-not $Folder) { throw 'give -Folder (a folder of .xlsx) or -Spreadsheets' }
    $Spreadsheets = @(Get-ChildItem (Join-Path $Folder '*.xlsx') | ForEach-Object FullName)
}
if (-not $Spreadsheets) { throw "no spreadsheets in $Folder" }

Add-Type -Namespace Xsb -Name User32 -MemberDefinition @'
[DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(System.IntPtr window, out uint process);
'@
function Get-ExcelProcessId($app) {
    [uint32]$id = 0
    [void][Xsb.User32]::GetWindowThreadProcessId([IntPtr]$app.Hwnd, [ref]$id)
    $id
}

# The rows of "Tests": A case, B formula, C actual, D expected, E result; the first test is row 4.
function Test-Workbook($app, $book, $name) {
    $app.CalculateFull()
    $sheet = $book.Worksheets.Item('Tests')
    $count = [int]$sheet.Range('D1').Value2
    $failed = 0
    for ($row = 4; $row -lt 4 + $count; $row++) {
        if ($sheet.Range("E$row").Text -ne 'PASS') {
            $failed++
            Write-Host ("FAIL {0} row {1}: {2}: {3} -> {4}, expected {5}" -f $name, $row,
                $sheet.Range("A$row").Text, $sheet.Range("B$row").Text.Trim(),
                $sheet.Range("C$row").Text, $sheet.Range("D$row").Text)
        }
    }
    if ($count -eq 0) { $failed = 1; Write-Host "FAIL ${name}: it has no tests" }
    Write-Host ("{0}: {1} of {2} passed" -f $name, ($count - $failed), $count)
    $failed
}

$work = Join-Path ([IO.Path]::GetTempPath()) ("xsb_sheets_" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $work | Out-Null
$failures = 0
try {
    foreach ($source in $Spreadsheets) {
        $name = Split-Path $source -Leaf
        $copy = Join-Path $work $name
        Copy-Item -LiteralPath $source -Destination $copy

        $started = $null
        if ($Bits -eq 32) {
            # COM would start the 64-bit Excel, so start this one and attach to it by its file
            $started = Start-Process $Excel32 -ArgumentList '/e', "`"$copy`"" -PassThru
            $started.WaitForInputIdle(30000) | Out-Null
            Start-Sleep -Seconds 8
            $book = [Runtime.InteropServices.Marshal]::BindToMoniker($copy)
            $app = $book.Application
            if ((Get-ExcelProcessId $app) -ne $started.Id) {
                throw "$name was opened by another Excel than the one started; nothing was closed"
            }
        }
        else {
            $app = New-Object -ComObject Excel.Application
            $started = Get-Process -Id (Get-ExcelProcessId $app)
        }

        try {
            $app.DisplayAlerts = $false
            if (-not $app.RegisterXLL($Xll)) { throw "Excel did not load $Xll" }
            if ($Bits -eq 64) { $book = $app.Workbooks.Open($copy) }
            $failures += Test-Workbook $app $book $name
            $book.Close($false)
        }
        finally {
            $app.DisplayAlerts = $false
            $app.Quit()
            [void][Runtime.InteropServices.Marshal]::ReleaseComObject($app)
            $book = $app = $null
            [GC]::Collect()
            # The add-in's log window can keep the process alive; only the one started here
            if (-not $started.WaitForExit(10000)) { Stop-Process -Id $started.Id -Force -Confirm:$false }
        }
    }
}
finally {
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
if ($failures) { Write-Host "$failures FAILED"; exit 1 }
Write-Host 'ALL SPREADSHEET TESTS PASSED'
