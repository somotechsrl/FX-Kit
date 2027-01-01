param(
    [Parameter(Mandatory=$true)][string]$Bundle,
    [Parameter(Mandatory=$true)][string]$Probe,
    [string]$AudioRoot = $Bundle,
    [switch]$ReuseJack,
    [int]$InputSwitches = 0,
    # The options FX-Kit starts JACK with on Windows.
    [string]$JackOptions = '-S',
    [switch]$CheckEditor,
    [switch]$CheckPluginEditor
)
$ErrorActionPreference = 'Stop'
$Bundle = (Resolve-Path $Bundle).Path
$AudioRoot = (Resolve-Path $AudioRoot).Path
$env:JACK_DRIVER_DIR = Join-Path $AudioRoot 'jack\jack'
if (-not $ReuseJack) {
    $env:JACK_DEFAULT_SERVER = "fxkit_test_$([guid]::NewGuid().ToString('N').Substring(0,8))"
}
$env:PATH = "$AudioRoot\jack;$AudioRoot\jack\tools;$AudioRoot\bin;$env:PATH"
$base = Join-Path ([IO.Path]::GetTempPath()) "fx-kit-qa-$([guid]::NewGuid().ToString('N').Substring(0,8))"
# Short: the Carla socket path inside it must stay below 108 characters.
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

# Where the engine and JACK are standing when a step fails.
function Show-Stacks {
    $gdb = Get-Command gdb -ErrorAction SilentlyContinue
    if (-not $gdb -or -not $engine -or $engine.HasExited) { return }
    # With every process of the engine, such as the Carla host.
    $ids = @($engine.Id) + @(Get-Process jackd, $engine.ProcessName -ErrorAction SilentlyContinue |
        Where-Object Id -ne $engine.Id | ForEach-Object Id)
    # A command file: gdb may be a wrapper that splits quoted arguments.
    $script = Join-Path $base 'stacks.gdb'
    Set-Content -Encoding Ascii $script "set pagination off`ninfo sharedlibrary`nthread apply all bt 24"
    foreach ($id in $ids) {
        Write-Output "== Stack $id ($($gdb.Source))"
        & $gdb.Source -p $id -batch -x $script 2>$null
    }
}

# JACK connections as the server sees them; a stuck server must not stop the test.
function Show-Graph([string]$Title) {
    $out = Join-Path $base 'lsp.log'
    $lsp = Start-Process (Join-Path $AudioRoot 'jack\tools\jack_lsp.exe') '-c' -NoNewWindow -PassThru -RedirectStandardOutput $out -RedirectStandardError "$out.err"
    if (-not $lsp.WaitForExit(8000)) { $lsp.Kill(); "== Grafo $Title`: jack_lsp non risponde"; return }
    "== Grafo $Title"
    $port = ''
    foreach ($line in Get-Content $out) {
        if ($line -match '^\s+(\S.*)') { "GRAFO $port -> $($Matches[1])" } else { $port = $line }
    }
}

# What a loop really holds: peak of eight equal slices of its exported audio.
function Get-LoopAudio([int]$Loop) {
    $wav = Join-Path $base "loop-$Loop.wav"
    Invoke-WebRequest "$($session.origin)/api/loop/audio/$Loop`?format=wav" -UseBasicParsing -TimeoutSec 20 `
        -Headers @{ Authorization = "Bearer $($session.token)" } -OutFile $wav
    $bytes = [IO.File]::ReadAllBytes($wav)
    $at = 12
    while ([Text.Encoding]::ASCII.GetString($bytes, $at, 4) -ne 'data') { $at += 8 + [BitConverter]::ToInt32($bytes, $at + 4) }
    $start = $at + 8
    $frames = [Math]::Floor(($bytes.Length - $start) / 6)   # stereo, 24 bit
    $slices = foreach ($slice in 0..7) {
        $peak = 0.0
        for ($i = [Math]::Floor($slice * $frames / 8); $i -lt [Math]::Floor(($slice + 1) * $frames / 8); $i += 16) {
            $k = $start + 6 * $i
            $peak = [Math]::Max($peak, [Math]::Abs([BitConverter]::ToInt32([byte[]](0, $bytes[$k], $bytes[$k + 1], $bytes[$k + 2]), 0) / 2147483648))
        }
        $peak.ToString('0.000', [Globalization.CultureInfo]::InvariantCulture)
    }
    "ESITO loop $Loop, $frames campioni, picchi: $($slices -join ' ')"
}

# Short and long recordings, measured with the input silent.
function Show-Recordings {
    try { Get-LoopAudio 1 } catch { "ESITO loop 1 non esportato: $_" }
    foreach ($case in @(@(2, 450), @(3, 1500), @(1, 450))) {
        $loop, $ms = $case
        try {
            if ($loop -eq 1) { Api command @{kind='loop';loop=1;action='clear'} | Out-Null; Start-Sleep 1 }
            $signal.StandardInput.WriteLine('.25'); $signal.StandardInput.Flush()
            Start-Sleep -Milliseconds 300
            Api command @{kind='loop';loop=$loop;action='record_play'} | Out-Null
            Start-Sleep -Milliseconds $ms
            Api command @{kind='loop';loop=$loop;action='record_play'} | Out-Null
            Start-Sleep -Milliseconds 400
            $live = (Api state).loops[$loop - 1]
            $signal.StandardInput.WriteLine('0'); $signal.StandardInput.Flush()
            Start-Sleep -Milliseconds 2500
            $quiet = (Api state).loops[$loop - 1]
            "ESITO loop $loop ($ms ms): stato $($quiet.state), ingresso acceso $($live.output_db) dB, spento $($quiet.output_db) dB"
            Get-LoopAudio $loop
        } catch { "ESITO loop $loop non riuscito: $_" }
    }
}

# Every switch closes and opens JACK clients while the audio runs.
function Switch-Input([string]$Title) {
    $slowest = 0
    $slow = 0
    foreach ($n in 1..$InputSwitches) {
        foreach ($on in $false, $true) {
            $clock = [Diagnostics.Stopwatch]::StartNew()
            try {
                Api command @{kind='routing';role='input';ports=@('Audio_Test:capture_1','Audio_Test:capture_2');enabled=$on} | Out-Null
                $state = Api state
                if (-not $state.ready) { throw "motore non pronto: $($state.engine.error)" }
            } catch { throw "Cambio ingresso $n $Title (acceso: $on): $_" }
            $slowest = [Math]::Max($slowest, $clock.ElapsedMilliseconds)
            if ($clock.ElapsedMilliseconds -gt 1000) {
                $slow++
                Write-Output "LENTO: cambio $n $Title (acceso: $on) $($clock.ElapsedMilliseconds) ms; JACK: $((Get-Content (Join-Path $base 'jack-error.log') -Tail 3) -join ' | ')"
            }
        }
    }
    Write-Output "PASS: $InputSwitches spegnimenti e accensioni dell'ingresso $Title, il piu lento $slowest ms, oltre un secondo: $slow"
}

function Wait-State([scriptblock]$Condition) {
    $end = (Get-Date).AddSeconds(55)
    do {
        $value = Api state
        if ($value.engine.phase -eq 'error') { throw $value.engine.error }
        if (& $Condition $value) { return $value }
        Start-Sleep -Milliseconds 100
    } while ((Get-Date) -lt $end)
    Write-Output "Loop 1: $(ConvertTo-Json $value.loops[0] -Compress)" | Out-Host
    Write-Output "Drums: $(ConvertTo-Json $value.drums -Compress -Depth 4)" | Out-Host
    Write-Output "Effects: $($value.effects.device) $($value.effects.error)" | Out-Host
    throw "Timeout: $($value.status) ($($value.engine.phase)), attesa: $Condition"
}

# The private server of this test.
function Start-Jack {
    $process = Start-Process @jackArgs
    $deadline = (Get-Date).AddSeconds(25)
    do {
        & $enginePath jack-probe | Out-Null
        if ($LASTEXITCODE -eq 0) { return $process }
        if ($process.HasExited) { throw 'JACK si e arrestato' }
        Start-Sleep -Milliseconds 250
    } while ((Get-Date) -lt $deadline)
    throw 'JACK non pronto'
}

function Stop-Jack {
    $server = [regex]::Escape($env:JACK_DEFAULT_SERVER)
    $jackPath = Join-Path $AudioRoot 'jack\jackd.exe'
    Get-CimInstance Win32_Process -Filter "Name = 'jackd.exe'" |
        Where-Object { $_.ExecutablePath -ieq $jackPath -and $_.CommandLine -match "\s-n\s+$server\s" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

try {
    $enginePath = Join-Path $Bundle 'bin\fx-kit-engine.exe'
    & $enginePath self-test --resources $Bundle
    if ($LASTEXITCODE -ne 0) { throw 'Self-test non riuscito' }

    $jackArgs = @{
        FilePath = (Join-Path $AudioRoot 'bin\bash.exe')
        ArgumentList = "--noprofile --norc ./jack-start.sh -r $JackOptions -n $env:JACK_DEFAULT_SERVER -d dummy -r 48000 -p 1024 -w 21333"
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
        $jack = Start-Jack
    }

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
    $null = $engine.Handle   # Keeps the exit code readable.
    $deadline = (Get-Date).AddSeconds(30)
    while (-not (Test-Path -LiteralPath $manifest)) {
        if ($engine.HasExited -or (Get-Date) -ge $deadline) { throw 'Manifest del motore mancante' }
        Start-Sleep -Milliseconds 150
    }
    $session = Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
    $config = Get-Content (Join-Path $Bundle 'apps\tlzoom-kit\config\kit.json') -Raw | ConvertFrom-Json
    $instances = [int]$config.instances
    $state = Wait-State { param($s) $s.ready -and $s.loops.Count -eq $instances }
    if ($state.output_levels.jack.sample_rate -ne 48000) { throw 'Frequenza JACK inattesa' }
    $udp = netstat.exe -an -p UDP
    foreach ($port in ([int]$config.osc_port)..([int]$config.osc_port + $instances - 1)) {
        $listeners = @($udp | Where-Object { $_ -match "\s\S+:${port}\s" })
        if ($listeners.Count -ne 1 -or $listeners[0] -notmatch "\s127\.0\.0\.1:${port}\s") {
            throw "Listener OSC non locale o assente sulla porta $port"
        }
    }
    Write-Output "PASS: motore Rust e $instances SooperLooper su Windows"

    Api command @{kind='context';context=1} | Out-Null
    if ((Api state).status -ne "Contesto Chocolate $([char]0xB7) Loop 1") {
        throw 'Messaggio operativo del motore inatteso'
    }

    Api command @{kind='drum-settings';settings=@{quantized=$false;intro=0;stop_fade_seconds=0}} | Out-Null
    Api command @{kind='routing';role='input';ports=@('Audio_Test:capture_1','Audio_Test:capture_2')} | Out-Null
    Api command @{kind='routing';role='output';ports=@('Audio_Test:playback_1','Audio_Test:playback_2');enabled=$true} | Out-Null
    Api command @{kind='monitor';enabled=$false} | Out-Null
    # The input straight into the Master Out, with the volume of the mix.
    $master = @(,@('Audio_Test:capture_1','FXKit_Rust_Output:input_1'))
    Api command @{kind='jack-connection';pairs=$master;enabled=$true} | Out-Null
    Wait-State {param($s) $s.output_levels.master -gt -40} | Out-Null
    Api command @{kind='master-volume';db=-60} | Out-Null
    Wait-State {param($s) $s.output_levels.master -lt -90} | Out-Null
    Api command @{kind='master-volume';db=0} | Out-Null
    Api command @{kind='jack-connection';pairs=$master;enabled=$false} | Out-Null
    Wait-State {param($s) $s.output_levels.master -lt -90} | Out-Null
    Write-Output 'Master Out: OK'
    $signal.StandardInput.WriteLine('.25')
    $signal.StandardInput.Flush()
    # Connections follow the command: record only once the signal arrives.
    Wait-State {param($s) @($s.channels | Where-Object { $_.peak_db -gt -20 }).Count -gt 0} | Out-Null
    Show-Graph 'prima della registrazione'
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
    # A loop above full scale is lowered in the exported file and never folds.
    $rate = [int](Api state).jack.sample_rate
    if (-not $rate) { $rate = 48000 }
    $loud = New-Object IO.MemoryStream
    $w = New-Object IO.BinaryWriter $loud
    $w.Write([Text.Encoding]::ASCII.GetBytes('RIFF')); $w.Write([int](36 + $rate * 8)); $w.Write([Text.Encoding]::ASCII.GetBytes('WAVEfmt '))
    $w.Write([int]16); $w.Write([int16]3); $w.Write([int16]2); $w.Write([int]$rate); $w.Write([int]($rate * 8)); $w.Write([int16]8); $w.Write([int16]32)
    $w.Write([Text.Encoding]::ASCII.GetBytes('data')); $w.Write([int]($rate * 8))
    foreach ($n in 0..($rate - 1)) { $v = [single](1.212 * [Math]::Sin(2 * [Math]::PI * 100 * $n / $rate)); $w.Write($v); $w.Write($v) }
    $w.Flush()
    Invoke-RestMethod "$($session.origin)/api/loop/audio/2" -Method Post -ContentType 'application/octet-stream' -TimeoutSec 20 `
        -Headers @{ Authorization = "Bearer $($session.token)" } -Body $loud.ToArray() | Out-Null
    $deadline = (Get-Date).AddSeconds(15)
    while ((Api state).loops[1].loop_seconds -lt 0.9 -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 200 }
    $wav = Join-Path $base 'loud.wav'
    Invoke-WebRequest "$($session.origin)/api/loop/audio/2`?format=wav" -UseBasicParsing -TimeoutSec 20 -Headers @{ Authorization = "Bearer $($session.token)" } -OutFile $wav
    $bytes = [IO.File]::ReadAllBytes($wav); $at = 12
    while ([Text.Encoding]::ASCII.GetString($bytes, $at, 4) -ne 'data') { $at += 8 + [BitConverter]::ToInt32($bytes, $at + 4) }
    $last = $null; $jump = 0.0; $peak = 0.0
    for ($k = $at + 8; $k + 6 -le $bytes.Length -and $k -lt $at + 8 + 6 * 24000; $k += 6) {
        $v = [BitConverter]::ToInt32([byte[]](0, $bytes[$k], $bytes[$k + 1], $bytes[$k + 2]), 0) / 2147483648
        if ($null -ne $last) { $jump = [Math]::Max($jump, [Math]::Abs($v - $last)) }
        $peak = [Math]::Max($peak, [Math]::Abs($v)); $last = $v
    }
    if ($peak -lt 0.95 -or $peak -gt 0.985 -or $jump -gt 0.05) { throw "Loop oltre il fondo scala: picco $peak, salto $jump" }
    Api command @{kind='loop';loop=2;action='clear'} | Out-Null
    Write-Output 'PASS: loop oltre il fondo scala esportato senza distorsione'

    if ($InputSwitches) { Switch-Input 'senza effetti' }

    Api command @{kind='device';device='carla'} | Out-Null
    Wait-State {param($s) $s.effects.device -eq 'carla' -and $s.effects.state.connected} | Out-Null
    $project = Join-Path $base 'carla.carxp'
    $projectUrl = "$($session.origin)/api/carla/project/pre"
    $headers = @{ Authorization = "Bearer $($session.token)" }
    Invoke-WebRequest $projectUrl -UseBasicParsing -Headers $headers -OutFile $project -TimeoutSec 30
    if (-not (Select-String -LiteralPath $project -SimpleMatch '<CARLA-PROJECT')) {
        throw 'Progetto Carla esportato non valido'
    }
    $upload = @{
        Method = 'Post'
        Headers = $headers
        ContentType = 'application/octet-stream'
        InFile = $project
        TimeoutSec = 30
    }
    # Many times: an answer of the Carla host lost now and then must show up.
    foreach ($round in 1..60) {
        $reply = Invoke-RestMethod $projectUrl @upload
        if (-not $reply.ok) { throw "Ripristino del progetto Carla non riuscito, giro $round" }
        Wait-State {param($s) -not $s.effects.busy} | Out-Null
    }
    Write-Output 'PASS: rack PRE Carla e salvataggio/ricaricamento del progetto'

    if ($InputSwitches) { Switch-Input 'con Carla' }

    if ($CheckEditor) {
        $editorPath = Join-Path $Bundle 'carla\control\Carla-Control.exe'
        foreach ($opening in 1..3) {
            Api command @{kind='effect';command=@{op='plugin-editor';slot=$card.slot;effect_id=$card.id}} | Out-Null
            $deadline = (Get-Date).AddSeconds(20)
            do {
                $editor = Get-Process Carla-Control -ErrorAction SilentlyContinue |
                    Where-Object { $_.Path -ieq $editorPath -and $_.MainWindowTitle -match '^Carla' } |
                    Select-Object -First 1
                if (-not $editor) { Start-Sleep -Milliseconds 250 }
            } until ($editor -or (Get-Date) -ge $deadline)
            if (-not $editor) { throw "Finestra Carla assente all apertura $opening" }
            if (-not $editor.CloseMainWindow() -or -not $editor.WaitForExit(10000)) {
                throw "Chiusura della finestra Carla non riuscita"
            }
        }
        Write-Output 'PASS: tre aperture e chiusure consecutive di Carla Control'
    }

    if ($CheckPluginEditor) {
        Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class FxKitPluginWindow {
    [DllImport("user32.dll", SetLastError = true)]
    public static extern IntPtr SendMessageTimeoutW(IntPtr window, uint message, UIntPtr wParam,
        IntPtr lParam, uint flags, uint timeout, out UIntPtr result);
    [DllImport("user32.dll")]
    public static extern bool IsWindowVisible(IntPtr window);
}
'@
        Api command @{kind='device';device='carla'} | Out-Null
        Wait-State {param($s) $s.effects.device -eq 'carla' -and $s.effects.state.connected} | Out-Null
        $plugin = (Api plugins).plugins | Where-Object { $_.format -eq 'vst3' -and $_.name -match 'ToneLib.*GFX' } |
            Select-Object -First 1
        if (-not $plugin) { throw 'VST3 ToneLib GFX assente dall elenco dei plug-in' }
        Api command @{kind='effect';command=@{op='add-plugin';plugin=$plugin.id}} | Out-Null
        $state = Wait-State {param($s) @($s.effects.state.effects | Where-Object { $_.name -match 'ToneLib.*GFX' }).Count -gt 0}
        $card = $state.effects.state.effects | Where-Object { $_.name -match 'ToneLib.*GFX' } | Select-Object -First 1
        foreach ($opening in 1..2) {
            Api command @{kind='effect';command=@{op='plugin-editor';slot=$card.slot;effect_id=$card.id}} | Out-Null
            $deadline = (Get-Date).AddSeconds(20)
            do {
                $editor = Get-Process fx-kit-engine -ErrorAction SilentlyContinue |
                    Where-Object { $_.Path -ieq $enginePath -and $_.MainWindowTitle -match 'ToneLib.*GFX' } |
                    Select-Object -First 1
                if (-not $editor) { Start-Sleep -Milliseconds 100 }
            } until ($editor -or (Get-Date) -ge $deadline)
            if (-not $editor) { throw "Finestra VST3 assente all apertura $opening" }
            $window = $editor.MainWindowHandle
            $result = [UIntPtr]::Zero
            # WM_NULL must be handled by the window thread even when it has no input.
            $reply = [FxKitPluginWindow]::SendMessageTimeoutW($window, 0,
                [UIntPtr]::Zero, [IntPtr]::Zero, 2, 2000, [ref]$result)
            if ($reply -eq [IntPtr]::Zero) { throw "Finestra VST3 non risponde all apertura $opening" }
            $reply = [FxKitPluginWindow]::SendMessageTimeoutW($window, 0x0010,
                [UIntPtr]::Zero, [IntPtr]::Zero, 2, 2000, [ref]$result)
            if ($reply -eq [IntPtr]::Zero) { throw 'Chiusura della finestra VST3 non riuscita' }
            $deadline = (Get-Date).AddSeconds(5)
            while ([FxKitPluginWindow]::IsWindowVisible($window) -and (Get-Date) -lt $deadline) {
                Start-Sleep -Milliseconds 100
            }
            if ([FxKitPluginWindow]::IsWindowVisible($window)) { throw 'La finestra VST3 e ancora aperta' }
            if ($editor.HasExited -or -not (Api state).effects.state.connected) { throw 'Rack VST3 disconnesso' }
        }
        Write-Output 'PASS: due aperture e chiusure della finestra VST3 ToneLib GFX con rack attivo'
    }

    # JACK ends under the engine: it must survive, switch off and play again.
    if ($jack) {
        foreach ($round in 1..4) {
            Stop-Jack
            $null = $jack.WaitForExit(10000)
            # Without JACK each loop may use its whole closing time, one after
            # the other: the engine answers no request meanwhile.
            $clock = [Diagnostics.Stopwatch]::StartNew()
            do {
                if ($engine.HasExited) { throw "Motore terminato: $($engine.ExitCode)" }
                Start-Sleep -Milliseconds 200
                $state = try { Api state } catch { $null }
            } until (($state -and $state.engine.phase -eq 'stopped') -or $clock.Elapsed.TotalSeconds -gt 90)
            if (-not $state -or $state.engine.phase -ne 'stopped') { throw 'Motore fermo dopo la fine di JACK' }
            Write-Output "Motore spento $([int]$clock.Elapsed.TotalSeconds) s dopo la fine di JACK"
            if (-not $state.engine.error) { throw 'Motivo dello spegnimento assente' }
            $jack = Start-Jack
            Api command @{kind='engine-start'} | Out-Null
            Wait-State {param($s) $s.ready -and $s.loops.Count -eq $instances} | Out-Null
            if ($engine.HasExited) { throw 'Motore terminato' }
        }
        Write-Output 'PASS: JACK interrotto quattro volte, motore riacceso'
    }
} catch {
    $ErrorActionPreference = 'Continue'
    Write-Output "Errore: $_ $($_.InvocationInfo.PositionMessage) $($_.ScriptStackTrace)"
    if ($engine -and $engine.HasExited) {
        Write-Output ('Uscita del motore: 0x{0:X8}' -f $engine.ExitCode)
        Start-Sleep 3   # Windows writes its report after the end.
        Get-WinEvent -FilterHashtable @{LogName='Application';ProviderName='Application Error'} -MaxEvents 3 -ErrorAction SilentlyContinue |
            ForEach-Object { "RAPPORTO $($_.TimeCreated) $($_.Message -replace '\s*\r?\n\s*', ' | ')" }
    }
    Show-Graph "dopo l'errore"
    Show-Stacks
    Show-Recordings
    foreach ($wait in 1..3) {
        try { Write-Output "Motore dopo l'errore: $((Api state).status)"; break }
        catch { Write-Output "Motore ancora fermo: $_" }
    }
    throw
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
        Stop-Jack
    }
    Write-Output "Log: $base"
}
