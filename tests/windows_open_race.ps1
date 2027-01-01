# Programs that open JACK clients at the same moment must all get their answer.
param(
    [Parameter(Mandatory=$true)][string]$Bundle,
    [Parameter(Mandatory=$true)][string]$Race,
    # Another libjack64.dll to test.
    [string]$Library = (Join-Path $Bundle 'bin\libjack64.dll'),
    [int]$Seconds = 30
)
$ErrorActionPreference = 'Stop'
$folder = Join-Path ([IO.Path]::GetTempPath()) "jack-race-$([guid]::NewGuid().ToString('N').Substring(0,8))"
New-Item -ItemType Directory $folder | Out-Null
Copy-Item $Race (Join-Path $folder 'race.exe')
Copy-Item $Library (Join-Path $folder 'libjack64.dll')
$env:JACK_DEFAULT_SERVER = "fxkit_race_$PID"
$env:JACK_DRIVER_DIR = Join-Path $Bundle 'jack\jack'
$server = Start-Process (Join-Path $Bundle 'jack\jackd.exe') "-r -S -n $env:JACK_DEFAULT_SERVER -d dummy -r 48000 -p 1024 -w 21333" `
    -WorkingDirectory (Join-Path $Bundle 'jack') -PassThru -RedirectStandardOutput "$folder\jack.log" -RedirectStandardError "$folder\jack-error.log"
$null = $server.Handle
$programs = @()
try {
    Start-Sleep -Seconds 3
    foreach ($n in 1..6) {
        $program = Start-Process (Join-Path $folder 'race.exe') "race_$n $Seconds" -PassThru -RedirectStandardOutput "$folder\$n.txt" -RedirectStandardError "$folder\$n.err"
        $null = $program.Handle
        $programs += $program
    }
    foreach ($program in $programs) { $null = $program.WaitForExit(($Seconds + 20) * 1000) }
    Get-Content "$folder\[1-6].txt"
    $failed = @($programs | Where-Object { -not $_.HasExited -or $_.ExitCode }).Count
    if ($server.HasExited) { "JACK ended: $($server.ExitCode)"; $failed++ }
    if ($failed) {
        Get-Content "$folder\jack-error.log" -Tail 15
        throw "$failed programs lost the answer of JACK"
    }
    'PASS: every program got its JACK clients'
} finally {
    foreach ($process in $programs + $server) { if (-not $process.HasExited) { $process.Kill(); $process.WaitForExit() } }
}
