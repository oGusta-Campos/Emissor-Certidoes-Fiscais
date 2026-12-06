[CmdletBinding()]
param(
    [string]$Python = 'python',
    [switch]$Offline
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $root
try {
    # Reuse the local toolchain prepared for this project when it is not on PATH.
    $localTools = Join-Path $env:LOCALAPPDATA 'EmissorTN-build-tools'
    if (-not (Get-Command cargo -ErrorAction SilentlyContinue) -and (Test-Path -LiteralPath (Join-Path $localTools 'cargo\bin\cargo.exe'))) {
        $env:RUSTUP_HOME = Join-Path $localTools 'rustup'
        $env:CARGO_HOME = Join-Path $localTools 'cargo'
        $env:PATH = (Join-Path $env:CARGO_HOME 'bin') + ';' + $env:PATH
    }
    $devShell = 'C:\BuildTools\EmissorTN\Common7\Tools\Microsoft.VisualStudio.DevShell.dll'
    if (-not (Get-Command cl.exe -ErrorAction SilentlyContinue) -and (Test-Path -LiteralPath $devShell)) {
        Import-Module $devShell
        Enter-VsDevShell -VsInstallPath 'C:\BuildTools\EmissorTN' -Arch amd64 -HostArch amd64 -SkipAutomaticLocation | Out-Null
    }
    $descriptor = Get-Content -Raw -Encoding UTF8 -LiteralPath '.\automations\emissor-engine\engine-host.json' | ConvertFrom-Json
    & $Python -c "import struct; assert struct.calcsize('P') == 8, 'Use Python de 64 bits'"
    if ($LASTEXITCODE) { throw 'O executável requer Python de 64 bits para a compilação.' }

    $build = Join-Path $root 'build'
    $engineBuild = Join-Path $build 'engine'
    & (Join-Path $PSScriptRoot 'build_emissor_engine.ps1') -Python $Python -OutputDirectory $engineBuild -SkipTests
    & $Python -B (Join-Path $PSScriptRoot 'pack_engine.py') (Join-Path $engineBuild 'EmissorEngine') '.\src-tauri\payload\engine.zip'
    if ($LASTEXITCODE) { throw 'Falha ao preparar o motor embarcado.' }

    $npmArgs = @('ci', '--no-audit', '--no-fund')
    if ($Offline) { $npmArgs += '--offline' }
    & npm @npmArgs
    if ($LASTEXITCODE) { throw 'Falha ao instalar as dependências das telas.' }
    & npm run build
    if ($LASTEXITCODE) { throw 'Falha ao compilar as telas.' }

    $cargoArgs = @('build', '--manifest-path', '.\src-tauri\Cargo.toml', '--release', '--features', 'custom-protocol', '--locked')
    if ($Offline) { $cargoArgs += '--offline' }
    & cargo @cargoArgs
    if ($LASTEXITCODE) { throw 'Falha ao compilar o aplicativo Windows.' }

    $target = if ($env:CARGO_TARGET_DIR) { $env:CARGO_TARGET_DIR } else { Join-Path $root 'src-tauri\target' }
    $compiled = Join-Path $target 'release\emissor-tn.exe'
    $destination = Join-Path $build "Emissor-TN-$($descriptor.version)-Independente.exe"
    Copy-Item -LiteralPath $compiled -Destination $destination -Force
    & $Python -c "import json,subprocess,sys; info=json.loads(subprocess.check_output([sys.argv[1],'--check-runtime'],timeout=45)); assert info['version']==sys.argv[2]; print(info)" $destination $descriptor.version
    if ($LASTEXITCODE) { throw 'Falha na verificação do motor incluído no executável.' }
    Get-FileHash -LiteralPath $destination -Algorithm SHA256
} finally {
    Pop-Location
}
