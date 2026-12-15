# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial
<#
.SYNOPSIS
Starts Excel, drives the XSigma log window from outside and checks what it does.
.DESCRIPTION
Checks the level filter, the search, the file shown beside the live log (with its Reload and
Close), the colors, the splitter, and how the window takes a burst of lines (its speed, and that
the oldest lines go once it holds too many).

It needs Excel to load the three XLLs when it starts (see xsigma_ribbon / the add-in folder),
because the window belongs to them. It starts its own Excel, so close Excel first, and stops
only that one when it ends. It sends messages to the window and reads it back: it does not move
the mouse or type, so you can go on working, but the window shows up on the screen.

Run it once for each Excel (64-bit and 32-bit). It exits with 1 if a check failed.
.EXAMPLE
.\test_log_window.ps1 -Excel 'C:\Program Files\Microsoft Office\root\Office16\EXCEL.EXE' -Tag x64
.EXAMPLE
.\test_log_window.ps1 -Excel 'C:\Program Files (x86)\Microsoft Office\Office12\EXCEL.EXE' -Tag x86
#>
param(
    [Parameter(Mandatory)] [string]$Excel,
    # Names the screenshots: <Tag>-colors.png, <Tag>-nocolors.png, <Tag>-end.png.
    [string]$Tag = 'excel',
    # Where the screenshots and the sample log go.
    [string]$OutDir = (Join-Path ([IO.Path]::GetTempPath()) 'xsigma_log_test')
)
$ErrorActionPreference = 'Stop'
if (Get-Process EXCEL -ErrorAction SilentlyContinue) { throw 'Close Excel first.' }
if (-not (Test-Path $Excel)) { throw "No such file: $Excel" }
New-Item -ItemType Directory -Force $OutDir | Out-Null

# A log to open beside the live one: three formats, and lines with no level of their own.
$sample = Join-Path $OutDir 'sample.log'
@'
[2026-12-15 10:00:00.101] [info] pricer started
[2026-12-15 10:00:00.205] [warning] curve USD-SOFR is stale
[2026-12-15 10:00:00.310] [error] bootstrap failed for 10Y
   at Market::bootstrap (curve.cpp:88)
   at Instruments::price (swap.cpp:41)
[2026-12-15 10:00:01.002] [debug] cache hit for key 77
E1215 10:00:02.000000 1234 glog_style.cc:12] glog fatal-ish error line
W1215 10:00:02.100000 1234 glog_style.cc:15] glog warning line
I1215 10:00:02.200000 1234 glog_style.cc:19] glog info line
plain continuation of the info line above
'@ | Set-Content -Path $sample -Encoding utf8

#---------------------------------------------------------------- talking to the window
if (-not ('XsigmaLogTest.W' -as [type])) {
    Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.Text;

namespace XsigmaLogTest
{
    public static class W
    {
        public delegate bool EnumProc(IntPtr h, IntPtr l);
        [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
        [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc p, IntPtr l);
        [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr h, EnumProc p, IntPtr l);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassNameW(IntPtr h, StringBuilder s, int n);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowTextW(IntPtr h, StringBuilder s, int n);
        [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
        [DllImport("user32.dll")] public static extern IntPtr GetDlgItem(IntPtr h, int id);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr SendMessageW(IntPtr h, uint m, IntPtr w, IntPtr l);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr SendMessageW(IntPtr h, uint m, IntPtr w, string l);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern IntPtr SendMessageW(IntPtr h, uint m, IntPtr w, StringBuilder l);
        [DllImport("user32.dll")] public static extern bool PostMessageW(IntPtr h, uint m, IntPtr w, IntPtr l);
        [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
        [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out RECT r);
        [DllImport("user32.dll")] static extern bool PrintWindow(IntPtr h, IntPtr dc, uint flags);
        [StructLayout(LayoutKind.Sequential)] struct RECT { public int L, T, R, B; }
        [StructLayout(LayoutKind.Sequential)] struct COPYDATA { public IntPtr dwData; public int cbData; public IntPtr lpData; }

        public static List<IntPtr> TopLevel() { var r = new List<IntPtr>(); EnumWindows((h, l) => { r.Add(h); return true; }, IntPtr.Zero); return r; }
        public static List<IntPtr> Children(IntPtr p) { var r = new List<IntPtr>(); EnumChildWindows(p, (h, l) => { r.Add(h); return true; }, IntPtr.Zero); return r; }
        public static string Class(IntPtr h) { var s = new StringBuilder(256); GetClassNameW(h, s, 256); return s.ToString(); }
        public static string Title(IntPtr h) { var s = new StringBuilder(1024); GetWindowTextW(h, s, 1024); return s.ToString(); }
        public static uint Pid(IntPtr h) { uint p; GetWindowThreadProcessId(h, out p); return p; }
        public static int Width(IntPtr h) { RECT r; GetWindowRect(h, out r); return r.R - r.L; }

        [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr h, out RECT r);
        [DllImport("user32.dll")] static extern int MapWindowPoints(IntPtr from, IntPtr to, ref RECT r, int n);
        [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int w, int h2, uint flags);
        [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);

        // Resizes a window from outside, keeping its top left corner.
        public static void Resize(IntPtr h, int width, int height) { SetWindowPos(h, IntPtr.Zero, 100, 100, width, height, 0x0010 | 0x0004); }  // NOACTIVATE | NOZORDER
        // The size of the inside of a window: { width, height }.
        public static int[] Client(IntPtr h) { RECT r; GetClientRect(h, out r); return new[] { r.R, r.B }; }
        // A child's rectangle in the client coordinates of its parent: { left, top, right, bottom }.
        public static int[] ChildRect(IntPtr parent, IntPtr child)
        {
            RECT r; GetWindowRect(child, out r);
            MapWindowPoints(IntPtr.Zero, parent, ref r, 2);
            return new[] { r.L, r.T, r.R, r.B };
        }

        public static string Text(IntPtr h)
        {
            int n = (int)SendMessageW(h, 0x000E, IntPtr.Zero, IntPtr.Zero);  // WM_GETTEXTLENGTH
            var s = new StringBuilder(n + 2);
            SendMessageW(h, 0x000D, (IntPtr)(n + 1), s);                     // WM_GETTEXT
            return s.ToString();
        }

        public static void Shot(IntPtr h, string path)
        {
            RECT r; GetWindowRect(h, out r);
            using (var bmp = new Bitmap(r.R - r.L, r.B - r.T))
            using (var g = Graphics.FromImage(bmp))
            {
                IntPtr dc = g.GetHdc();
                PrintWindow(h, dc, 2);
                g.ReleaseHdc(dc);
                bmp.Save(path, ImageFormat.Png);
            }
        }

        // How many pixels of a picture are near a color (every other pixel is looked at).
        public static int CountNear(string png, int red, int green, int blue, int slack)
        {
            int n = 0;
            using (var bmp = new Bitmap(png))
                for (int y = 0; y < bmp.Height; y += 2)
                    for (int x = 0; x < bmp.Width; x += 2)
                    {
                        Color c = bmp.GetPixel(x, y);
                        if (Math.Abs(c.R - red) < slack && Math.Abs(c.G - green) < slack && Math.Abs(c.B - blue) < slack) n++;
                    }
            return n;
        }

        // A line for the log window, as an add-in sends it: severity 0 info, 1 warning, 2 error.
        public static void Line(IntPtr h, int severity, string text)
        {
            byte[] bytes = Encoding.Unicode.GetBytes(text + "\n");
            IntPtr mem = Marshal.AllocHGlobal(bytes.Length);
            Marshal.Copy(bytes, 0, mem, bytes.Length);
            var data = new COPYDATA { dwData = (IntPtr)(0x58534C00 + severity), cbData = bytes.Length, lpData = mem };
            IntPtr p = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(COPYDATA)));
            Marshal.StructureToPtr(data, p, false);
            SendMessageW(h, 0x004A, IntPtr.Zero, p);  // WM_COPYDATA
            Marshal.FreeHGlobal(p);
            Marshal.FreeHGlobal(mem);
        }
    }
}
'@
}
[void][XsigmaLogTest.W]::SetProcessDPIAware()  # else a scaled screen shows scaled sizes

# The window is of this Excel and has this class; the controls have the ids of xsigma_log_window.cpp.
function Get-LogWindow([int]$ExcelPid) {
    foreach ($h in [XsigmaLogTest.W]::TopLevel()) {
        if ([XsigmaLogTest.W]::Class($h) -eq 'XSigmaLogWindow1' -and [XsigmaLogTest.W]::Pid($h) -eq $ExcelPid) { return $h }
    }
    return [IntPtr]::Zero
}
$Id = @{ Info = 101; Warn = 102; Error = 103; Colors = 104; Search = 105; Prev = 106; Next = 107
         Only = 108; Open = 109; Reload = 110; Close = 111 }
$BM_CLICK = 0x00F5; $WM_SETTEXT = 0x000C; $WM_COMMAND = 0x0111
$WM_MOUSEMOVE = 0x0200; $WM_LBUTTONDOWN = 0x0201; $WM_LBUTTONUP = 0x0202

function Click([string]$name) {
    [void][XsigmaLogTest.W]::SendMessageW([XsigmaLogTest.W]::GetDlgItem($lw, $Id[$name]), $BM_CLICK, [IntPtr]::Zero, [IntPtr]::Zero)
}
function Set-Search([string]$text) {
    [void][XsigmaLogTest.W]::SendMessageW([XsigmaLogTest.W]::GetDlgItem($lw, $Id.Search), $WM_SETTEXT, [IntPtr]::Zero, $text)
}
# The two text panes: the live log, then the file (hidden while no file is open).
function Get-Panes { @([XsigmaLogTest.W]::Children($lw) | Where-Object { [XsigmaLogTest.W]::Class($_) -like 'RichEdit*' }) }
# The captions over the panes that are showing ("Live log - 8 of 8 lines - match 2 of 2").
function Get-Headers {
    @([XsigmaLogTest.W]::Children($lw) | Where-Object {
        [XsigmaLogTest.W]::Class($_) -eq 'Static' -and [XsigmaLogTest.W]::IsWindowVisible($_) -and
        [XsigmaLogTest.W]::Title($_) -match 'lines' } | ForEach-Object { [XsigmaLogTest.W]::Title($_) })
}
function Burst([int]$count, [bool]$mixed) {  # microseconds a line took
    $watch = [Diagnostics.Stopwatch]::StartNew()
    for ($i = 0; $i -lt $count; $i++) {
        $severity = if ($mixed) { $i % 3 } else { 0 }
        [XsigmaLogTest.W]::Line($lw, $severity, "10:02:00.000  INFO   [Burst] message number $i about swap pricing and curves padding padding")
    }
    [int]($watch.ElapsedMilliseconds / $count * 1000)
}

$results = @()
function Check([string]$name, [bool]$ok, [string]$detail = '') {
    $script:results += [pscustomobject]@{ Check = $name; Result = $(if ($ok) { 'pass' } else { 'FAIL' }); Detail = $detail }
}

#---------------------------------------------------------------- the test
$proc = Start-Process $Excel -ArgumentList '/e' -PassThru
try {
    $lw = [IntPtr]::Zero
    for ($i = 0; $i -lt 60 -and $lw -eq [IntPtr]::Zero; $i++) {
        Start-Sleep -Milliseconds 500
        $lw = Get-LogWindow $proc.Id
    }
    Check 'log window appears' ($lw -ne [IntPtr]::Zero)
    if ($lw -eq [IntPtr]::Zero) { throw 'no log window: does Excel load the XLLs at startup?' }
    Start-Sleep 2
    $live = (Get-Panes)[0]
    $first = [XsigmaLogTest.W]::Text($live)
    Check 'three add-ins logged on load' (($first -match 'DateTime') -and ($first -match 'Market') -and ($first -match 'Instruments'))

    # The level filter.
    $lines = @(@(0, 'pricing swap 1'), @(1, 'curve stale'), @(2, 'bootstrap failed'), @(0, 'pricing swap 2'), @(1, 'cache miss'))
    foreach ($one in $lines) {
        $name = @('INFO ', 'WARN ', 'ERROR')[$one[0]]
        [XsigmaLogTest.W]::Line($lw, $one[0], "10:00:00.000  $name  [Test] $($one[1])")
    }
    Start-Sleep -Milliseconds 300
    Check 'new live lines appear' ([XsigmaLogTest.W]::Text($live) -match 'cache miss')
    Click Info; Start-Sleep -Milliseconds 300; $text = [XsigmaLogTest.W]::Text($live)
    Check 'Info off hides info lines' (($text -notmatch 'INFO') -and ($text -match 'WARN') -and ($text -match 'ERROR'))
    Click Info; Click Warn; Click Error; Start-Sleep -Milliseconds 300; $text = [XsigmaLogTest.W]::Text($live)
    Check 'Warn and Error off leave only info' (($text -match 'INFO') -and ($text -notmatch 'WARN') -and ($text -notmatch 'ERROR'))
    Click Warn; Click Error; Start-Sleep -Milliseconds 300
    Check 'all levels back' ([XsigmaLogTest.W]::Text($live) -match 'bootstrap failed')

    # The search.
    Set-Search 'swap'; Start-Sleep -Milliseconds 700
    Check 'search counts matches' (@(Get-Headers)[0] -match 'match \d+ of 2') (@(Get-Headers)[0])
    Click Only; Start-Sleep -Milliseconds 400; $text = [XsigmaLogTest.W]::Text($live)
    Check 'Only matches keeps just the hits' (($text -match 'swap 1') -and ($text -match 'swap 2') -and ($text -notmatch 'stale'))
    Click Only; Start-Sleep -Milliseconds 300

    # A file beside the live log, chosen in the Open dialog.
    [void][XsigmaLogTest.W]::PostMessageW([XsigmaLogTest.W]::GetDlgItem($lw, $Id.Open), $BM_CLICK, [IntPtr]::Zero, [IntPtr]::Zero)
    $dialog = [IntPtr]::Zero; $nameBox = [IntPtr]::Zero
    for ($i = 0; $i -lt 60 -and $nameBox -eq [IntPtr]::Zero; $i++) {
        Start-Sleep -Milliseconds 300
        foreach ($h in [XsigmaLogTest.W]::TopLevel()) {
            if ([XsigmaLogTest.W]::Pid($h) -eq $proc.Id -and [XsigmaLogTest.W]::Title($h) -like 'Open a log file*') {
                # Typing before the dialog has its File name box (id 1148) is lost without a sign.
                $box = [XsigmaLogTest.W]::GetDlgItem($h, 1148)
                if ($box -ne [IntPtr]::Zero) { $dialog = $h; $nameBox = $box }
            }
        }
    }
    Check 'Open dialog appears' ($nameBox -ne [IntPtr]::Zero)
    if ($nameBox -eq [IntPtr]::Zero) { throw 'no Open dialog' }
    Start-Sleep -Seconds 1
    $edit = [XsigmaLogTest.W]::Children($nameBox) | Where-Object { [XsigmaLogTest.W]::Class($_) -eq 'Edit' } | Select-Object -First 1
    if ($null -eq $edit) { $edit = $nameBox }
    [void][XsigmaLogTest.W]::SendMessageW($edit, $WM_SETTEXT, [IntPtr]::Zero, $sample)
    [void][XsigmaLogTest.W]::SendMessageW($dialog, $WM_COMMAND, [IntPtr]1, [XsigmaLogTest.W]::GetDlgItem($dialog, 1))  # OK
    Start-Sleep -Seconds 1
    $panes = Get-Panes
    $fileHeader = @(Get-Headers) | Where-Object { $_ -match 'sample.log' }
    Check 'file shown beside the live log' ($fileHeader -match '10 of 10 lines') $fileHeader
    Check 'search applies to the file pane too' ($fileHeader -match 'match 1 of 1')
    Click Next; Start-Sleep -Milliseconds 200
    Check 'Next on a single match stays valid' ((@(Get-Headers) | Where-Object { $_ -match 'sample.log' }) -match 'match 1 of 1')

    # The colors: red and amber text with them on, none with them off. Black text has colored
    # fringes (ClearType), so amber only has to fall by half.
    Set-Search ''; Start-Sleep -Milliseconds 700
    $on = Join-Path $OutDir "$Tag-colors.png"; $off = Join-Path $OutDir "$Tag-nocolors.png"
    [XsigmaLogTest.W]::Shot($lw, $on)
    $red = [XsigmaLogTest.W]::CountNear($on, 200, 0, 0, 30); $amber = [XsigmaLogTest.W]::CountNear($on, 170, 100, 0, 30)
    Check 'colors on: red error text drawn' ($red -gt 200) "$red red px"
    Check 'colors on: amber warning text drawn' ($amber -gt 200) "$amber amber px"
    Click Colors; Start-Sleep -Milliseconds 700
    [XsigmaLogTest.W]::Shot($lw, $off)
    $red2 = [XsigmaLogTest.W]::CountNear($off, 200, 0, 0, 30); $amber2 = [XsigmaLogTest.W]::CountNear($off, 170, 100, 0, 30)
    Check 'colors off: no red or amber text' (($red2 -lt 20) -and ($amber2 -lt ($amber / 2))) "$red2 red px (was $red), $amber2 amber px (was $amber)"
    Click Colors; Start-Sleep -Milliseconds 500

    # The splitter: a drag from the gap between the panes.
    # Low in the window: the title bar, toolbar and headers (about 150 px at 150%) are above it.
    $before = [XsigmaLogTest.W]::Width($panes[0]); $gap = $before + 4; $row = 400
    [void][XsigmaLogTest.W]::SendMessageW($lw, $WM_LBUTTONDOWN, [IntPtr]1, [IntPtr]($gap -bor ($row -shl 16)))
    [void][XsigmaLogTest.W]::SendMessageW($lw, $WM_MOUSEMOVE, [IntPtr]1, [IntPtr](($gap - 150) -bor ($row -shl 16)))
    [void][XsigmaLogTest.W]::SendMessageW($lw, $WM_LBUTTONUP, [IntPtr]0, [IntPtr](($gap - 150) -bor ($row -shl 16)))
    $after = [XsigmaLogTest.W]::Width($panes[0])
    Check 'splitter drag resizes the panes' (($before - $after) -gt 100) "$before -> $after px"

    Click Reload; Start-Sleep -Milliseconds 500
    Check 'Reload keeps the file' ((@(Get-Headers) -match 'sample.log') -and (@(Get-Headers) -match '10 of 10 lines'))
    Click Close; Start-Sleep -Milliseconds 500
    Check 'Close file removes the pane' (-not (@(Get-Headers) -match 'sample.log'))

    # The size: after the window is resized, maximized and restored, the toolbar and the live pane
    # must still end at its edges (a file is not open now, so the live pane takes the whole width).
    function Test-Fit([string]$when) {
        Start-Sleep -Milliseconds 400
        $c = [XsigmaLogTest.W]::Client($lw)
        $pane = [XsigmaLogTest.W]::ChildRect($lw, (Get-Panes)[0])
        $close = [XsigmaLogTest.W]::ChildRect($lw, [XsigmaLogTest.W]::GetDlgItem($lw, $Id.Close))
        $theme = [XsigmaLogTest.W]::ChildRect($lw, [XsigmaLogTest.W]::GetDlgItem($lw, 112))
        $m = 14 * 1.5  # the right margin (14 px at 96 dpi), 150 % screen; a few pixels of slack
        Check "$when`: pane fills the width" ($pane[0] -eq 0 -and $pane[2] -eq $c[0]) "pane $($pane -join ',') in $($c -join 'x')"
        Check "$when`: pane fills the height" ($pane[3] -eq $c[1]) "pane bottom $($pane[3]) in $($c[1])"
        Check "$when`: toolbar sticks to the right edge" ([Math]::Abs(($c[0] - $close[2]) - $m) -le 6) "Close ends $($c[0] - $close[2]) px from the edge"
        Check "$when`: look switch sticks to the right edge" ([Math]::Abs(($c[0] - $theme[2]) - $m) -le 6) "switch ends $($c[0] - $theme[2]) px from the edge"
    }
    Test-Fit 'at its first size'
    [XsigmaLogTest.W]::Resize($lw, 1500, 900); Test-Fit 'bigger'
    [XsigmaLogTest.W]::Resize($lw, 1400, 500); Test-Fit 'smaller'
    [XsigmaLogTest.W]::Shot($lw, (Join-Path $OutDir "$Tag-resized.png"))
    [void][XsigmaLogTest.W]::ShowWindow($lw, 3); Test-Fit 'maximized'  # SW_MAXIMIZE
    [void][XsigmaLogTest.W]::ShowWindow($lw, 9); Test-Fit 'restored'   # SW_RESTORE
    $restored = [XsigmaLogTest.W]::Client($lw)
    Check 'restore returns to the size before' (($restored[0] -eq 1400) -and ($restored[1] -gt 400)) "$($restored -join 'x')"

    # A burst of lines: the time a line takes is the time an add-in's calculation waits for it.
    # These limits suit a desktop PC; a slow or busy machine may need larger ones.
    $mixed = Burst 5000 $true; $single = Burst 5000 $false
    Check 'mixed-level burst under 1 ms a line' ($mixed -lt 1000) "$mixed us/line"
    Check 'single-level burst under 0.2 ms a line' ($single -lt 200) "$single us/line"
    [void](Burst 12000 $true); Start-Sleep -Seconds 1
    $header = @(Get-Headers)[0]
    $held = [int]($header -replace '.* of (\d+) lines.*', '$1')
    Check 'oldest lines are dropped (22,000 sent)' ($held -lt 22000) $header
    Check 'newest line is still there' ([XsigmaLogTest.W]::Text($live) -match 'number 11999')
    Check 'window still responds' ([XsigmaLogTest.W]::Title($lw) -eq 'XSigma log')
    [XsigmaLogTest.W]::Shot($lw, (Join-Path $OutDir "$Tag-end.png"))
}
catch {
    Check 'test ran to the end' $false $_.Exception.Message
}
finally {
    # Close Excel the way a user does (WM_CLOSE to its main window): a killed Excel makes Office
    # switch off the add-ins that were loading, such as the XSigma ribbon tab.
    foreach ($h in [XsigmaLogTest.W]::TopLevel()) {
        if ([XsigmaLogTest.W]::Class($h) -eq 'XLMAIN' -and [XsigmaLogTest.W]::Pid($h) -eq $proc.Id) {
            [void][XsigmaLogTest.W]::PostMessageW($h, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero)  # WM_CLOSE
        }
    }
    for ($i = 0; $i -lt 30 -and -not $proc.HasExited; $i++) { Start-Sleep -Milliseconds 500 }
    if (-not $proc.HasExited) {  # a dialog is holding it open
        'Excel did not close by itself; stopping it.'
        Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue  # only the one started here
    }
    Start-Sleep 2
}

$results | Format-Table -AutoSize -Wrap
$failed = @($results | Where-Object Result -eq 'FAIL').Count
"$Tag : $(@($results | Where-Object Result -eq 'pass').Count) passed, $failed failed. Screenshots in $OutDir"
exit [int]($failed -gt 0)
