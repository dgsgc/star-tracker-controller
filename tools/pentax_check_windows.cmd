<# :
@echo off
title Pentax camera check
set "SELF=%~f0"
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "& ([scriptblock]::Create((Get-Content -LiteralPath $env:SELF -Raw)))"
if not defined PENTAX_CHECK_AUTO pause
exit /b
#>
# Pentax camera check for Windows, for Star Tracker Controller. No Raspberry Pi needed.
# Double-click it. It needs the program pktriggercord (0.85.00, Windows version) unzipped into the same folder:
#   https://github.com/asalamon74/pktriggercord/releases/tag/v0.85.00
# It reads the camera's settings, takes a 10 s and a 30 s photo with the camera on B, and writes pentax-report.txt.
# It installs nothing and doesn't touch the photos on the camera's card. It sends nothing anywhere.

$here = Split-Path -Parent $env:SELF
$auto = [bool]$env:PENTAX_CHECK_AUTO          # for testing this script: no questions, no Notepad
$script:lines = New-Object System.Collections.Generic.List[string]

function Say($text, $colour = 'Gray') { Write-Host $text -ForegroundColor $colour }
function Note($state, $what, $detail = '') {
    $line = ('{0,-5} {1}' -f $state, $what) + $(if ($detail) { ": $detail" })
    $script:lines.Add($line)
    Say "  $line" $(switch ($state) { 'PASS' { 'Green' } 'FAIL' { 'Red' } default { 'Gray' } })
}
function Finish($verdict) {
    $out = @('----- paste from here -----', 'Pentax camera check (Windows)',
             ('Windows ' + [Environment]::OSVersion.Version), "Result: $verdict", '') + $script:lines + '----- to here -----'
    $file = Join-Path $here 'pentax-report.txt'
    $out | Set-Content -LiteralPath $file -Encoding UTF8
    Say ''
    Say "Result: $verdict" 'White'
    Say 'The report is saved as pentax-report.txt, next to this file. Please send it back, pass or fail.' 'White'
    if (-not $auto) { Start-Process notepad.exe -ArgumentList "`"$file`"" }
}

# Run the camera program and return what it said. It must run in its own folder: it looks there for pentax_settings.json.
function Camera([string[]]$arguments, [int]$seconds) {
    $o = [IO.Path]::GetTempFileName(); $e = [IO.Path]::GetTempFileName()
    try {
        $p = Start-Process -FilePath $exe.FullName -ArgumentList $arguments -WorkingDirectory $exe.DirectoryName `
            -NoNewWindow -PassThru -RedirectStandardOutput $o -RedirectStandardError $e
        $ended = $p.WaitForExit($seconds * 1000)
        if (-not $ended) { $p.Kill(); $p.WaitForExit() }
        [pscustomobject]@{ Ended = $ended; Text = (((Get-Content -LiteralPath $o) + (Get-Content -LiteralPath $e)) -join "`n") }
    } finally { Remove-Item -LiteralPath $o, $e -ErrorAction SilentlyContinue }
}

# The biggest ordinary JPEG inside a DNG, as "width x height", or nothing. The rig needs one for plate solving.
function Preview($path) {
    $b = [IO.File]::ReadAllBytes($path)
    if ($b.Length -lt 1000) { return }
    $little = $b[0] -eq 0x49
    $num = { param($at, $n)
        if ($at -lt 0 -or $at + $n -gt $b.Length) { return 0 }
        $v = [long]0
        for ($i = 0; $i -lt $n; $i++) { $v = $v * 256 + $b[$(if ($little) { $at + $n - 1 - $i } else { $at + $i })] }
        $v }
    $todo = New-Object System.Collections.Queue; $todo.Enqueue((& $num 4 4)); $seen = @{}; $best = 0; $found = $null
    while ($todo.Count -and $seen.Count -lt 40) {
        $at = $todo.Dequeue()
        if ($at -lt 8 -or $at -ge $b.Length -or $seen[$at]) { continue }
        $seen[$at] = $true; $tag = @{}; $n = & $num $at 2
        for ($i = 0; $i -lt $n; $i++) {
            $p = $at + 2 + 12 * $i; $id = & $num $p 2; $kind = & $num ($p + 2) 2; $count = & $num ($p + 4) 4
            if ($id -notin 0x111, 0x117, 0x14A, 0x201, 0x202) { continue }
            if ($count -gt 1 -and $id -ne 0x14A) { continue }
            $w = $(if ($kind -eq 3) { 2 } else { 4 })
            $from = $(if ($count * $w -gt 4) { & $num ($p + 8) 4 } else { $p + 8 })
            $tag[[int]$id] = @(for ($k = 0; $k -lt [Math]::Min($count, 8); $k++) { & $num ($from + $k * $w) $w })
        }
        $todo.Enqueue((& $num ($at + 2 + 12 * $n) 4))
        foreach ($s in $tag[0x14A]) { $todo.Enqueue($s) }
        foreach ($pair in @(0x111, 0x117), @(0x201, 0x202)) {
            if (-not $tag[$pair[0]] -or -not $tag[$pair[1]]) { continue }
            $p = $tag[$pair[0]][0]; $len = $tag[$pair[1]][0]
            if ($len -le $best -or (& $num $p 1) -ne 0xFF -or (& $num ($p + 1) 1) -ne 0xD8) { continue }
            $little2 = $little; $little = $false; $q = $p + 2
            while ($q -lt $p + $len -and $b[$q] -eq 0xFF) {
                $m = $b[$q + 1]
                if ($m -in 0xC0, 0xC1, 0xC2) { $best = $len; $found = "$(& $num ($q + 7) 2) x $(& $num ($q + 5) 2)"; break }
                if ($m -in 0xC3, 0xDA) { break }
                $q += 2 + (& $num ($q + 2) 2)
            }
            $little = $little2
        }
    }
    $found
}

function Photo($seconds) {
    $name = "check_$($seconds)s"
    Get-ChildItem -LiteralPath $exe.DirectoryName -Filter "$name-*" | Remove-Item
    Say "  Taking a $seconds s photo. Listen for the shutter opening and closing..." 'White'
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $r = Camera @('--file_format', 'DNG', '-t', "$seconds", '-F', '1', '-i', '800', '--timeout', '10', '-o', $name) ($seconds + 90)
    $took = [Math]::Round($clock.Elapsed.TotalSeconds)
    $f = Get-ChildItem -LiteralPath $exe.DirectoryName -Filter "$name-*" | Sort-Object Length | Select-Object -Last 1
    if (-not $r.Ended) {
        Note 'FAIL' "$seconds s photo" "no photo came back after $took s"
        Say '  Switch the camera off now, in case its shutter is still open.' 'Yellow'
        return $false
    }
    if (-not $f -or $f.Length -lt 100000) {
        Note 'FAIL' "$seconds s photo" "no photo. The program said: $(($r.Text -split "`n" | Select-Object -Last 3) -join ' / ')"
        return $false
    }
    Note 'PASS' "$seconds s photo" ('{0:N1} MB, {1} s in all' -f ($f.Length / 1MB), $took)
    if ($took -lt $seconds) { Note 'FAIL' 'exposure length' "it came back after $took s, sooner than $seconds s"; return $false }
    $p = Preview $f.FullName
    if ($p) { Note 'PASS' 'picture inside the RAW, for plate solving' $p } else { Note 'FAIL' 'picture inside the RAW, for plate solving' 'none found' }
    [bool]$p
}

Say 'Pentax camera check' 'White'
Say ''
$exe = Get-ChildItem -LiteralPath $here -Filter 'pktriggercord-cli.exe' -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $exe) {
    Say 'The camera program isn''t here yet. Download pktriggercord-0.85.00-win.zip from:' 'Yellow'
    Say '  https://github.com/asalamon74/pktriggercord/releases/tag/v0.85.00' 'Yellow'
    Say 'Unzip it into the same folder as this file, then double-click this file again.' 'Yellow'
    return
}
# Without this file the program can't set the Bulb timer, and the shutter could stay open.
$settings = Join-Path $exe.DirectoryName 'pentax_settings.json'
if (-not (Test-Path -LiteralPath $settings) -or -not (Select-String -LiteralPath $settings -Pattern 'bulb_timer_sec' -Quiet)) {
    Note 'FAIL' 'pentax_settings.json' 'missing or too old, so no photos were taken'
    Finish 'the camera program is incomplete'
    return
}
if (-not $auto) {
    Say 'Before you start:'
    Say '  1. In the camera''s setup menu, set USB Connection to MSC. Put a memory card in it.'
    Say '  2. Turn the mode dial to B. Lens cap on. Manual focus. Drive mode single.'
    Say '  3. Turn off shake reduction and long-exposure noise reduction.'
    Say '  4. Plug the camera in and switch it on. Close any window Windows opens for it.'
    [void](Read-Host 'Then press Enter')
    Say ''
}
$s = Camera @('--status', '--timeout', '5') 30
$model = [regex]::Match($s.Text, ':\s*(\S.*?) Connected').Groups[1].Value
if (-not $model) {
    $admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole('Administrators')
    Note 'FAIL' 'connect over USB' "no answer. The program said: $(($s.Text -split "`n" | Select-Object -Last 3) -join ' / ')"
    Note 'INFO' 'run as administrator' $(if ($admin) { 'yes' } else { 'no' })
    Say '  Check that the camera is on, set to MSC, and was plugged in after changing that.' 'Yellow'
    if (-not $admin) { Say '  If it is: right-click this file, choose Run as administrator, and try again.' 'Yellow' }
    Finish 'the camera didn''t answer'
    return
}
Note 'PASS' 'connect over USB' $model
$got = @{}
foreach ($line in $s.Text -split "`n") {
    $k, $v = $line -split ':', 2
    if ($v) { $got[$k.Trim()] = $v.Trim() }
}
foreach ($k in 'current iso', 'set aperture', 'image format', 'raw format', 'drive mode', 'shake reduction', 'lens', 'battery', 'buffer mask') {
    if ($got[$k]) { Note 'INFO' $k $got[$k] }
}
$mode = "$($got['exposure mode'])"
$modes = 'Green', 'P', 'Sv', 'Tv', 'Av', 'TAv', 'M', 'B', 'X'
if ($mode -ne '7') {
    Note 'FAIL' 'mode dial on B' "it reads $(if ($mode -match '^[0-8]$') { $modes[[int]$mode] } else { "'$mode'" })"
    Finish 'turn the mode dial to B and run it again'
    return
}
Note 'PASS' 'mode dial on B'
if ($model -match 'KP|K-3 ?II|645Z') {
    Note 'INFO' 'photos' 'not tried: the camera program can''t set this body''s Bulb timer'
    Finish 'answers over USB, but this body isn''t supported'
    return
}
$ok = (Photo 10)
if ($ok) { $ok = (Photo 30) }
$after = Camera @('--status', '--timeout', '5') 30
Note $(if ($after.Text -match 'Connected') { 'PASS' } else { 'FAIL' }) 'answers after the photos'
Finish $(if ($ok) { 'works: Bulb photos over USB' } else { 'photos don''t work yet' })
