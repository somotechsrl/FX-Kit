param([switch]$ConfigureAudio)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms

$root = $PSScriptRoot
$engine = Join-Path $root 'bin\fx-kit-engine.exe'
$jack = Join-Path $root 'jack'
$env:JACK_DRIVER_DIR = Join-Path $jack 'jack'
$env:PATH = "$jack;$jack\tools;$root\bin;$env:PATH"
$env:FX_KIT_RUNTIME_VERSION = (Get-Content (Join-Path $root 'VERSION') -Raw).Trim()
$run = Join-Path $env:LOCALAPPDATA 'FX-Kit\run\fx-kit-rust'
$manifest = Join-Path $run 'web.json'

function Get-Session {
    try {
        $session = Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
        $origin = [uri]$session.origin
        if ($origin.Scheme -ne 'http' -or $origin.Host -ne '127.0.0.1' -or
            $origin.AbsolutePath -ne '/' -or $origin.UserInfo -or
            $session.token -notmatch '^[a-zA-Z0-9_-]{43,64}$') { return }
        $running = Get-Process -Id $session.pid -ErrorAction Stop
        if ($running.Path -ine $engine) { return }
        $headers = @{ Authorization = "Bearer $($session.token)" }
        $null = Invoke-RestMethod "$($session.origin)/api/state" -Headers $headers -TimeoutSec 2
        return $session
    } catch { return }
}

try {
    if ($ConfigureAudio) {
        Start-Process (Join-Path $jack 'qjackctl\qjackctl.exe') -WorkingDirectory $jack
        exit
    }

    New-Item -ItemType Directory -Force $run | Out-Null
    $session = Get-Session
    if (-not $session) {
        $launch = @{
            FilePath = $engine
            ArgumentList = "web --start-jack --port 0 --runtime `"$run`""
            WorkingDirectory = $root
            WindowStyle = 'Hidden'
            PassThru = $true
            RedirectStandardOutput = (Join-Path $run 'engine.log')
            RedirectStandardError = (Join-Path $run 'engine-errors.log')
        }
        $process = Start-Process @launch
        $deadline = (Get-Date).AddSeconds(75)
        do {
            $session = Get-Session
            if ($session -or $process.HasExited) { break }
            Start-Sleep -Milliseconds 200
        } while ((Get-Date) -lt $deadline)
        if (-not $session) {
            $details = Get-Content (Join-Path $run 'engine-errors.log') -Encoding UTF8 -Tail 10 -ErrorAction SilentlyContinue
            $newline = [Environment]::NewLine
            throw "Avvio FX-Kit non riuscito. Consulta $run.$newline$($details -join $newline)"
        }
    }

    $url = "$($session.origin)/#$($session.token)"
    $edge = Join-Path ${env:ProgramFiles(x86)} 'Microsoft\Edge\Application\msedge.exe'
    if (Test-Path -LiteralPath $edge) {
        Start-Process $edge -ArgumentList "--app=$url"
    } else {
        Start-Process $url
    }
} catch {
    [System.Windows.Forms.MessageBox]::Show($_.Exception.Message, 'FX-Kit Windows 11', 'OK', 'Error') | Out-Null
    exit 1
}
