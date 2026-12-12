$ErrorActionPreference = 'Stop'

$plugin = Join-Path $env:CommonProgramFiles 'VST3\Tonelib-GFX.vst3'
if (Test-Path -LiteralPath $plugin) { exit 0 }

$source = 'https://tonelib.net/download.php?id=gfx&os=win'
$work = Join-Path $env:LOCALAPPDATA ('FX-Kit\installers\ToneLib-GFX-' + [Guid]::NewGuid())
$archive = Join-Path $work 'ToneLib-GFX-Win64.zip'
$installer = Join-Path $work 'ToneLib-GFX-Setup.exe'

try {
    New-Item -ItemType Directory -Path $work | Out-Null
    & "$env:SystemRoot\System32\curl.exe" --fail --location --silent --show-error --retry 2 --max-time 300 --proto '=https' --proto-redir '=https' --output $archive $source
    if ($LASTEXITCODE -ne 0) { throw 'Download da ToneLib non riuscito.' }

    Expand-Archive -LiteralPath $archive -DestinationPath $work
    if (!(Test-Path -LiteralPath (Join-Path $work 'ToneLib-GFX-Setup.data') -PathType Leaf)) {
        throw 'Archivio ufficiale incompleto.'
    }

    $signature = Get-AuthenticodeSignature -FilePath $installer
    if ($signature.Status -ne 'Valid' -or
        $signature.SignerCertificate.GetNameInfo([Security.Cryptography.X509Certificates.X509NameType]::SimpleName, $false) -ne 'Gadwin, Ltd.') {
        throw 'Firma dell''installer ToneLib non valida.'
    }

    Start-Process -FilePath $installer -WorkingDirectory $work -Wait
} catch {
    Add-Type -AssemblyName System.Windows.Forms
    [void][Windows.Forms.MessageBox]::Show("ToneLib GFX: $($_.Exception.Message)", 'FX-Kit', 'OK', 'Error')
    exit 1
} finally {
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
}
