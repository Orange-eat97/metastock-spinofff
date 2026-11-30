[CmdletBinding()]
param(
    [string]$ProjectName = 'metastock-quant-engine-v03'
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $repoRoot
try { docker compose --project-name $ProjectName down }
finally { Pop-Location }

