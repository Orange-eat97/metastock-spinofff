[CmdletBinding()]
param(
    [int]$TimeoutSeconds = 240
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
    docker compose up --build -d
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
        docker compose ps
        throw 'Services did not become ready before the timeout.'
    }
    Write-Host 'Quant research services are ready on localhost ports 8001-8004.'
}
finally {
    Pop-Location
}

