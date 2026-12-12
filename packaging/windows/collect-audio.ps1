param(
    [Parameter(Mandatory=$true)][string]$Cygwin,
    [Parameter(Mandatory=$true)][string]$Jack,
    [Parameter(Mandatory=$true)][string]$JackClientDll,
    [Parameter(Mandatory=$true)][string]$SooperLooper,
    [Parameter(Mandatory=$true)][string]$Sources,
    [Parameter(Mandatory=$true)][string]$Destination
)
$ErrorActionPreference = 'Stop'
$SooperLooper = (Resolve-Path -LiteralPath $SooperLooper).Path
$audioBuild = Split-Path -Parent $SooperLooper
$liblo = @(Get-ChildItem -LiteralPath $audioBuild -File -Filter 'cyglo-*.dll')
if ($liblo.Count -ne 1) { throw "Libreria OSC del looper mancante o ambigua." }
if (Test-Path -LiteralPath $Destination) {
    throw "La cartella di destinazione deve essere nuova."
}

$bin = Join-Path $Destination 'bin'
$driver = Join-Path $Destination 'jack'
$licenses = Join-Path $Destination 'licenses'
New-Item -ItemType Directory -Force $bin, $driver, $licenses | Out-Null
$env:PATH = "$audioBuild;$Cygwin\bin;$Cygwin\usr\local\bin;$Jack;$env:PATH"
$dependencies = & "$Cygwin\bin\cygcheck.exe" $SooperLooper "$Cygwin\bin\bash.exe"
if ($LASTEXITCODE -ne 0) { throw "Dipendenze SooperLooper incomplete." }
foreach ($line in $dependencies) {
    $item = $line.Trim()
    if ($item.StartsWith("$Cygwin\", [StringComparison]::OrdinalIgnoreCase) -and
        $item.EndsWith('.dll', [StringComparison]::OrdinalIgnoreCase) -and
        [IO.Path]::GetFileName($item) -ine 'libjack64.dll') {
        Copy-Item -LiteralPath $item -Destination $bin -Force
    }
}
Copy-Item -LiteralPath $SooperLooper -Destination $bin
Copy-Item -LiteralPath $liblo[0].FullName -Destination $bin
Copy-Item -LiteralPath "$Cygwin\bin\bash.exe" -Destination $bin
Copy-Item -LiteralPath $JackClientDll -Destination (Join-Path $driver 'libjack64.dll')
# SooperLooper imports JACK at load time. Use the same library as jackd.
Copy-Item -LiteralPath $JackClientDll -Destination (Join-Path $bin 'libjack64.dll')
foreach ($file in 'jackd.exe','libjacknet64.dll','libjackserver64.dll') {
    Copy-Item -LiteralPath (Join-Path $Jack $file) -Destination $driver
}
foreach ($folder in 'jack','tools','qjackctl') {
    Copy-Item -LiteralPath (Join-Path $Jack $folder) -Destination $driver -Recurse
}
foreach ($file in 'liblo.tar.gz','rubberband-3.3.0.tar.bz2','sooperlooper-source.tar.gz') {
    Copy-Item -LiteralPath (Join-Path $Sources $file) -Destination $licenses
}
$docs = Join-Path $licenses 'cygwin'
New-Item -ItemType Directory $docs | Out-Null
Copy-Item -LiteralPath "$Cygwin\etc\setup\installed.db" -Destination $docs
Get-ChildItem "$Cygwin\usr\share\doc" -Recurse -File |
    Where-Object { $_.Name -match '^(COPYING|LICENSE|COPYRIGHT)([._-].*)?$' } |
    ForEach-Object {
        $folder = Join-Path $docs $_.Directory.Name
        New-Item -ItemType Directory -Force $folder | Out-Null
        Copy-Item -LiteralPath $_.FullName -Destination $folder -Force
    }
