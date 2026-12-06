[CmdletBinding()]
param(
    [string]$Python = 'python',
    [string]$OutputDirectory,
    [switch]$SkipTests
)

$ErrorActionPreference = 'Stop'
$repositoryRoot = Split-Path -Parent $PSScriptRoot
$engineRoot = Join-Path $repositoryRoot 'automations/emissor-engine'
if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    $OutputDirectory = Join-Path $engineRoot 'dist'
}
$OutputDirectory = [IO.Path]::GetFullPath($OutputDirectory)
$descriptor = Get-Content -LiteralPath (Join-Path $engineRoot 'engine-host.json') -Raw | ConvertFrom-Json
$projectVersion = (Get-Content -Raw -LiteralPath (Join-Path $repositoryRoot 'package.json') | ConvertFrom-Json).version
if ($descriptor.engine -ne 'emissor' -or $descriptor.protocolVersion -ne 1 -or $descriptor.version -ne $projectVersion -or $descriptor.entrypoint -ne 'EmissorEngine.exe') {
    throw 'Descritor do motor incompatível com o protocolo e a versão reservados.'
}

Push-Location $engineRoot
$previousPythonPath = $env:PYTHONPATH
try {
    $env:PYTHONPATH = Join-Path $engineRoot 'src'
    & $Python -c "import sys, pypdf, cryptography, PyInstaller; assert sys.version_info >= (3, 11); import certidoes_app.hub_engine; assert not any(k.startswith(('PySide', 'PyQt', 'certidoes_app.ui')) for k in sys.modules); print('Runtime e importação sem Qt verificados.')"
    if ($LASTEXITCODE -ne 0) { throw 'Instale as dependências com python -m pip install -e .[build].' }
    if (-not $SkipTests) {
        & $Python -m pytest -q
        if ($LASTEXITCODE -ne 0) { throw 'Os testes do motor falharam; o pacote não será gerado.' }
    }
    $arguments = @(
        '-m', 'PyInstaller', '--noconfirm', '--clean', '--onedir', '--console',
        '--name', 'EmissorEngine', '--paths', (Join-Path $engineRoot 'src'),
        '--distpath', $OutputDirectory, '--workpath', (Join-Path $engineRoot 'build'),
        '--specpath', (Join-Path $engineRoot 'build'),
        '--add-data', ((Join-Path $engineRoot 'assets') + ';assets'),
        '--add-data', ((Join-Path $engineRoot 'extension') + ';extension'),
        '--exclude-module', 'PySide6', '--exclude-module', 'PyQt6',
        '--exclude-module', 'PyQt5', '--exclude-module', 'tkinter',
        '--icon', (Join-Path $engineRoot 'assets/emissor-certidoes-icon.ico'),
        (Join-Path $engineRoot 'engine_entry.py')
    )
    & $Python @arguments
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller não conseguiu gerar o motor.' }
    $compiledRoot = Join-Path $OutputDirectory 'EmissorEngine'
    Copy-Item -LiteralPath (Join-Path $engineRoot 'engine-host.json') -Destination (Join-Path $compiledRoot 'engine-host.json') -Force
    # Chrome loads a normal unpacked directory; retain a public extension copy
    # alongside PyInstaller's internal resource copy for installation by the HUB.
    Copy-Item -LiteralPath (Join-Path $engineRoot 'extension') -Destination $compiledRoot -Recurse -Force
    $executable = Join-Path $compiledRoot $descriptor.entrypoint
    if (-not (Test-Path -LiteralPath $executable -PathType Leaf)) { throw 'Executável do motor ausente.' }
    $runtimeJson = & $executable --check-runtime
    if ($LASTEXITCODE -ne 0) { throw 'O runtime empacotado não iniciou.' }
    $runtime = $runtimeJson | ConvertFrom-Json
    if ($runtime.version -ne $descriptor.version -or $runtime.protocolVersion -ne 1 -or $runtime.qtLoaded) {
        throw 'O runtime empacotado não corresponde ao descritor ou importou Qt.'
    }
    $unexpectedSecrets = Get-ChildItem -LiteralPath $compiledRoot -Recurse -File | Where-Object { $_.Extension -eq '.tri7cred' -or $_.Name -in @('property-api-connection.json', 'settings.json') }
    if ($unexpectedSecrets) { throw 'O resultado contém configuração de usuário e não pode ser distribuído.' }
    $hash = (Get-FileHash -LiteralPath $executable -Algorithm SHA256).Hash
    Write-Output "Motor $($descriptor.version) gerado em $compiledRoot"
    Write-Output "SHA256 EmissorEngine.exe: $hash"
    Write-Output 'O motor está pronto para ser incluído no executável do Emissor TN.'
}
finally {
    $env:PYTHONPATH = $previousPythonPath
    Pop-Location
}
