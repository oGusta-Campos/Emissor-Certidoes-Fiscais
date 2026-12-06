[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$NotesFile,
    [string]$Python,
    [switch]$Offline
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$notes = (Resolve-Path -LiteralPath $NotesFile).Path
if (-not $Python) { $Python = Join-Path $root '.venv\Scripts\python.exe' }
$Python = (Get-Command $Python -ErrorAction Stop).Source
Push-Location -LiteralPath $root
try {
    & $Python (Join-Path $PSScriptRoot 'release_signing.py') --init
    if ($LASTEXITCODE) { throw 'A chave de assinatura não pôde ser preparada.' }
    & (Join-Path $PSScriptRoot 'Compilar.ps1') -Python $Python -Offline:$Offline
    if ($LASTEXITCODE) { throw 'A compilação não foi concluída.' }
    $version = (Get-Content -Raw -LiteralPath '.\package.json' | ConvertFrom-Json).version
    $exe = Join-Path $root "build\Emissor-TN-$version-Independente.exe"
    $output = Join-Path $root "build\releases\v$version"
    New-Item -ItemType Directory -Path $output -Force | Out-Null
    Copy-Item -LiteralPath $exe -Destination (Join-Path $output ([IO.Path]::GetFileName($exe))) -Force
    & $Python (Join-Path $PSScriptRoot 'release_signing.py') --exe $exe --version $version --output $output --notes-file $notes
    if ($LASTEXITCODE) { throw 'Não foi possível assinar os metadados da atualização.' }
    Write-Output "Release preparada em $output"
    Write-Output 'Publique os quatro arquivos dessa pasta como assets de uma release estável com a tag correspondente.'
} finally { Pop-Location }
