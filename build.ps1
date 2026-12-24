param(
    [switch]$SkipInstall,
    [string]$ReleaseDirectory = 'dist'
)

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
$oldTemp = $env:TEMP
$oldTmp = $env:TMP
$oldPyi = $env:PYINSTALLER_CONFIG_DIR
$oldNotices = $env:MEDIAVAULT_NOTICES

function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program exited with code $LASTEXITCODE." }
}

try {
    $buildTemp = Join-Path $PSScriptRoot '.build-temp'
    $venv = Join-Path $PSScriptRoot '.venv-build'
    $venvPython = Join-Path $venv 'Scripts\python.exe'
    New-Item -ItemType Directory -Force -Path $buildTemp | Out-Null
    $env:TEMP = $buildTemp
    $env:TMP = $buildTemp
    $env:PYINSTALLER_CONFIG_DIR = Join-Path $buildTemp 'pyinstaller'
    if (-not (Test-Path -LiteralPath $venvPython)) {
        Invoke-Checked python @('-m', 'venv', $venv)
    }
    if (-not $SkipInstall) {
        Invoke-Checked $venvPython @('-m', 'pip', 'install', '-r', 'requirements-build.txt')
    }
    Invoke-Checked $venvPython @('-m', 'pip', 'check')
    Invoke-Checked $venvPython @('-c', "import platform, sys; sys.exit(0 if sys.platform == 'win32' and platform.machine().lower() == 'amd64' and platform.architecture()[0] == '64bit' else 'MediaVault releases require Windows x64 Python.')")
    Invoke-Checked $venvPython @('tools\create_icon.py')
    $staging = Join-Path $buildTemp ("package-" + [guid]::NewGuid().ToString('N'))
    $env:MEDIAVAULT_NOTICES = Join-Path $staging 'third-party-licenses'
    Invoke-Checked $venvPython @('tools\collect_notices.py', $env:MEDIAVAULT_NOTICES)
    Invoke-Checked $venvPython @('-m', 'PyInstaller', '--noconfirm', '--distpath', $staging, 'MediaVault.spec')
    New-Item -ItemType Directory -Force -Path $ReleaseDirectory | Out-Null
    $releaseExe = Join-Path $ReleaseDirectory 'MediaVault.exe'
    Copy-Item -LiteralPath (Join-Path $staging 'MediaVault.exe') -Destination $releaseExe -Force
    Copy-Item -LiteralPath 'LICENSE','THIRD_PARTY_NOTICES.md','RELEASE_NOTES.md' -Destination $ReleaseDirectory -Force
    $noticeArchive = Join-Path $ReleaseDirectory 'third-party-licenses.zip'
    Compress-Archive -LiteralPath $env:MEDIAVAULT_NOTICES -DestinationPath $noticeArchive -Force
    $exe = Get-Item -LiteralPath $releaseExe
    $hash = (Get-FileHash -LiteralPath $exe.FullName -Algorithm SHA256).Hash
    Set-Content -LiteralPath (Join-Path $ReleaseDirectory 'MediaVault.exe.sha256') -Encoding ascii -Value "$hash  MediaVault.exe"
    Write-Host "Built $($exe.FullName)"
}
finally {
    $env:TEMP = $oldTemp
    $env:TMP = $oldTmp
    $env:PYINSTALLER_CONFIG_DIR = $oldPyi
    $env:MEDIAVAULT_NOTICES = $oldNotices
    Pop-Location
}
