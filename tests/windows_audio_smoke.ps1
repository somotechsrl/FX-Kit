param(
    [Parameter(Mandatory=$true)][string]$Bundle,
    [Parameter(Mandatory=$true)][string]$Probe,
    [string]$AudioRoot = $Bundle,
    [switch]$ReuseJack
)
$ErrorActionPreference = 'Stop'
$Bundle = (Resolve-Path $Bundle).Path
$AudioRoot = (Resolve-Path $AudioRoot).Path
$env:JACK_DRIVER_DIR = Join-Path $AudioRoot 'jack\jack'
if (-not $ReuseJack) {
    $env:JACK_DEFAULT_SERVER = "fxkit_test_$([guid]::NewGuid().ToString('N').Substring(0,8))"
}
$env:PATH = "$AudioRoot\jack;$AudioRoot\jack\tools;$AudioRoot\bin;$env:PATH"
$base = Join-Path ([IO.Path]::GetTempPath()) "fx-kit-qa-$([guid]::NewGuid().ToString('N'))"
New-Item -ItemType Directory -Force $base | Out-Null
$env:XDG_CONFIG_HOME = Join-Path $base 'config'
$env:FX_KIT_DEVICE_SETTINGS = Join-Path $env:XDG_CONFIG_HOME 'fx-kit\device.json'
$manifest = Join-Path $base 'web.json'
$engine = $null
$jack = $null
$signal = $null
$session = $null

function Api([string]$Name, $Data = $null) {
    $args = @{
        Uri = "$($session.origin)/api/$Name"
        Headers = @{ Authorization = "Bearer $($session.token)" }
        TimeoutSec = 10
    }
    if ($null -ne $Data) {
        $args.Method = 'Post'
        $args.ContentType = 'application/json'
        $args.Body = ConvertTo-Json $Data -Compress -Depth 8
    }
    Invoke-RestMethod @args
}

function Wait-State([scriptblock]$Condition) {
    $end = (Get-Date).AddSeconds(55)
    do {
        $value = Api state
        if ($value.engine.phase -eq 'error') { throw $value.engine.error }
        if (& $Condition $value) { return $value }
        Start-Sleep -Milliseconds 100
    } while ((Get-Date) -lt $end)
    throw "Timeout: $($value.status) ($($value.engine.phase))"
}

try {
    $enginePath = Join-Path $Bundle 'bin\fx-kit-engine.exe'
    & $enginePath self-test --resources $Bundle
    if ($LASTEXITCODE -ne 0) { throw 'Self-test non riuscito' }

    $jackArgs = @{
        FilePath = (Join-Path $AudioRoot 'bin\bash.exe')
        ArgumentList = "--noprofile --norc ./jack-start.sh -r -S -t 5000 -n $env:JACK_DEFAULT_SERVER -d dummy -r 48000 -p 1024 -w 21333"
        WorkingDirectory = (Join-Path $AudioRoot 'jack')
        RedirectStandardOutput = (Join-Path $base 'jack.log')
        RedirectStandardError = (Join-Path $base 'jack-error.log')
        PassThru = $true
    }
    & $enginePath jack-probe
    if ($ReuseJack) {
        if ($LASTEXITCODE -ne 0) { throw 'Il server JACK di prova non risponde' }
    } else {
        if ($LASTEXITCODE -eq 0) { throw 'Usa una VM di collaudo con JACK fermo' }
        $jack = Start-Process @jackArgs
        $deadline = (Get-Date).AddSeconds(25)
        do {
            & $enginePath jack-probe
            if ($LASTEXITCODE -eq 0) { break }
            if ($jack.HasExited) { throw 'JACK si e arrestato' }
            Start-Sleep -Milliseconds 250
        } while ((Get-Date) -lt $deadline)
    }
    if ($LASTEXITCODE -ne 0) { throw 'JACK non pronto' }

    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName = (Resolve-Path $Probe).Path
    $info.UseShellExecute = $false
    $info.RedirectStandardInput = $true
    $info.CreateNoWindow = $true
    $signal = [Diagnostics.Process]::Start($info)

    $engineArgs = @{
        FilePath = $enginePath
        ArgumentList = "web --port 0 --resources ""$Bundle"" --root ""$base\kit"" --runtime ""$base"""
        WorkingDirectory = $Bundle
        RedirectStandardOutput = (Join-Path $base 'engine.log')
        RedirectStandardError = (Join-Path $base 'engine-error.log')
        PassThru = $true
    }
    $engine = Start-Process @engineArgs
    $deadline = (Get-Date).AddSeconds(30)
    while (-not (Test-Path -LiteralPath $manifest)) {
        if ($engine.HasExited -or (Get-Date) -ge $deadline) { throw 'Manifest del motore mancante' }
        Start-Sleep -Milliseconds 150
    }
    $session = Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
    $state = Wait-State { param($s) $s.ready -and $s.loops.Count -eq 4 }
    if ($state.output_levels.jack.sample_rate -ne 48000) { throw 'Frequenza JACK inattesa' }
    $config = Get-Content (Join-Path $Bundle 'apps\tlzoom-kit\config\kit.json') -Raw | ConvertFrom-Json
    $udp = netstat.exe -an -p UDP
    foreach ($port in ([int]$config.osc_port)..([int]$config.osc_port + 3)) {
        $listeners = @($udp | Where-Object { $_ -match "\s\S+:${port}\s" })
        if ($listeners.Count -ne 1 -or $listeners[0] -notmatch "\s127\.0\.0\.1:${port}\s") {
            throw "Listener OSC non locale o assente sulla porta $port"
        }
    }
    Write-Output 'PASS: motore Rust e quattro SooperLooper su Windows'

    Api command @{kind='drum-settings';settings=@{quantized=$false;intro=0;stop_fade_seconds=0}} | Out-Null
    Api command @{kind='routing';role='input';ports=@('Audio_Test:capture_1','Audio_Test:capture_2')} | Out-Null
    Api command @{kind='routing';role='output';ports=@('Audio_Test:playback_1','Audio_Test:playback_2');enabled=$true} | Out-Null
    Api command @{kind='monitor';enabled=$false} | Out-Null
    $signal.StandardInput.WriteLine('.25')
    $signal.StandardInput.Flush()
    Api command @{kind='loop';loop=1;action='record_play'} | Out-Null
    Wait-State {param($s) $s.loops[0].state -eq 2} | Out-Null
    Start-Sleep -Milliseconds 450
    Api command @{kind='loop';loop=1;action='record_play'} | Out-Null
    $state = Wait-State {param($s) $s.loops[0].state -eq 4 -and $s.loops[0].loop_seconds -gt .2}
    $length = $state.loops[0].loop_seconds
    $signal.StandardInput.WriteLine('0')
    $signal.StandardInput.Flush()
    Wait-State {param($s) $s.loops[0].output_db -gt -25} | Out-Null
    Api command @{kind='loop';loop=1;action='pause'} | Out-Null
    Wait-State {param($s) $s.loops[0].state -eq 14 -and -not $s.loops[0].transport_busy} | Out-Null
    Api command @{kind='scene';action='save';name='Windows QA'} | Out-Null
    Api command @{kind='loop';loop=1;action='clear'} | Out-Null
    Wait-State {param($s) $s.loops[0].state -eq 0 -and -not $s.loops[0].transport_busy} | Out-Null
    Api command @{kind='scene';action='load';name='Windows QA'} | Out-Null
    Wait-State {param($s) [Math]::Abs($s.loops[0].loop_seconds - $length) -lt .02} | Out-Null
    Write-Output 'PASS: registrazione, riproduzione, pausa e salvataggio/ripristino scena'
    Write-Output 'Avvio della batteria'
    Api command @{kind='drums';action='start'} | Out-Null
    Wait-State {param($s) $s.drums.activity -eq 'playing' -and $s.drums.output_db -gt -65} | Out-Null
    Write-Output 'PASS: riproduzione PCM della batteria'
    Api command @{kind='drums';action='stop'} | Out-Null
    Wait-State {param($s) $s.drums.activity -eq 'stopped'} | Out-Null
    Write-Output 'PASS: arresto della batteria'
} finally {
    if ($session -and $engine -and -not $engine.HasExited) {
        try { Api command @{kind='shutdown'} | Out-Null } catch {}
        $null = $engine.WaitForExit(10000)
    }
    foreach ($process in $engine, $signal, $jack) {
        if ($process -and -not $process.HasExited) {
            $process.Kill()
            $process.WaitForExit()
        }
    }
    if ($jack) {
        $server = [regex]::Escape($env:JACK_DEFAULT_SERVER)
        $jackPath = Join-Path $AudioRoot 'jack\jackd.exe'
        Get-CimInstance Win32_Process -Filter "Name = 'jackd.exe'" |
            Where-Object { $_.ExecutablePath -ieq $jackPath -and $_.CommandLine -match "\s-n\s+$server\s" } |
            ForEach-Object { Stop-Process -Id $_.ProcessId -ErrorAction SilentlyContinue }
    }
    Write-Output "Log: $base"
}
