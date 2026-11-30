[CmdletBinding()]
param(
    [int]$TimeoutSeconds = 240,
    [string]$ProjectName = 'metastock-quant-engine-v03',
    [switch]$EnableYahoo
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $repoRoot '.env'

if (-not (Test-Path -LiteralPath $envFile)) {
    $values = @(
        'POSTGRES_DB=quant_engine'
        'POSTGRES_PORT=55432'
        "POSTGRES_PASSWORD=$([guid]::NewGuid().ToString('N'))"
        "MARKET_RUNTIME_PASSWORD=$([guid]::NewGuid().ToString('N'))"
        "SIGNAL_RUNTIME_PASSWORD=$([guid]::NewGuid().ToString('N'))"
        "BACKTEST_RUNTIME_PASSWORD=$([guid]::NewGuid().ToString('N'))"
        "EVALUATION_RUNTIME_PASSWORD=$([guid]::NewGuid().ToString('N'))"
        "COORDINATOR_RUNTIME_PASSWORD=$([guid]::NewGuid().ToString('N'))"
    )
    [IO.File]::WriteAllLines($envFile, $values, [Text.UTF8Encoding]::new($false))
    Write-Host 'Created local .env with generated disposable-development credentials.'
}

docker version | Out-Null
Push-Location $repoRoot
try {
    $savedYahoo = [Environment]::GetEnvironmentVariable('MARKET_INSTALL_YAHOO', 'Process')
    [Environment]::SetEnvironmentVariable('MARKET_INSTALL_YAHOO', $(if ($EnableYahoo) { 'true' } else { 'false' }), 'Process')
    docker compose --project-name $ProjectName up --build -d
    if ($LASTEXITCODE -ne 0) { throw 'docker compose up failed' }
    $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    $urls = 8001..8004 | ForEach-Object { "http://127.0.0.1:$_/health/ready" }
    do {
        $ready = $true
        foreach ($url in $urls) {
            try { Invoke-RestMethod -Uri $url -TimeoutSec 3 | Out-Null }
            catch { $ready = $false; break }
        }
        if ($ready) { break }
        Start-Sleep -Seconds 2
    } while ([DateTime]::UtcNow -lt $deadline)
    if (-not $ready) {
        docker compose --project-name $ProjectName ps
        throw 'Services did not become ready before the timeout.'
    }
    $providerMode = if ($EnableYahoo) { 'with the optional Yahoo provider' } else { 'with offline providers only' }
    Write-Host "Quant research services are ready on localhost ports 8001-8004 ($providerMode)."
}
finally {
    [Environment]::SetEnvironmentVariable('MARKET_INSTALL_YAHOO', $savedYahoo, 'Process')
    Pop-Location
}

