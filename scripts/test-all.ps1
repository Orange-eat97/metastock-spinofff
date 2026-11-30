[CmdletBinding()]
param(
    [ValidateSet('Offline', 'Database', 'E2E', 'All')]
    [string]$Scope = 'All',
    [switch]$InstallDependencies,
    [switch]$IncludeDisposable
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$venvRoot = Join-Path $repoRoot '.qa-venvs'
$artifactRoot = Join-Path $repoRoot 'qa-artifacts/post-fix/unified'
$failures = [System.Collections.Generic.List[string]]::new()

function Ensure-Venv {
    param([string]$Name, [string[]]$InstallArgs)
    $python = Join-Path $venvRoot "$Name/Scripts/python.exe"
    if (-not (Test-Path -LiteralPath $python)) {
        if (-not $InstallDependencies) {
            throw "Missing $Name QA environment. Re-run with -InstallDependencies."
        }
        New-Item -ItemType Directory -Force $venvRoot | Out-Null
        & python -m venv (Join-Path $venvRoot $Name) | Out-Host
        if ($LASTEXITCODE -ne 0) { throw "Could not create $Name QA environment." }
    }
    if ($InstallDependencies) {
        & $python -m pip install @InstallArgs | Out-Host
        if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed for $Name." }
        & $python -m pip check | Out-Host
        if ($LASTEXITCODE -ne 0) { throw "pip check failed for $Name." }
    }
    return $python
}

function Invoke-QAStep {
    param(
        [string]$Name,
        [string]$Python,
        [string[]]$Arguments,
        [string]$WorkingDirectory,
        [hashtable]$Environment = @{}
    )
    Write-Host "`n== $Name =="
    $saved = @{}
    foreach ($key in $Environment.Keys) {
        $saved[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
        [Environment]::SetEnvironmentVariable($key, $Environment[$key], 'Process')
    }
    Push-Location $WorkingDirectory
    try {
        & $Python @Arguments
        if ($LASTEXITCODE -ne 0) { $failures.Add($Name) }
    }
    finally {
        Pop-Location
        foreach ($key in $Environment.Keys) {
            [Environment]::SetEnvironmentVariable($key, $saved[$key], 'Process')
        }
    }
}

function Read-LocalEnvironment {
    $path = Join-Path $repoRoot '.env'
    if (-not (Test-Path -LiteralPath $path)) {
        throw 'Missing .env. Run scripts/start-local.ps1 first.'
    }
    $values = @{}
    Get-Content -LiteralPath $path | ForEach-Object {
        if ($_ -match '^([^#=]+)=(.*)$') { $values[$matches[1]] = $matches[2] }
    }
    foreach ($required in @(
        'POSTGRES_DB', 'POSTGRES_PORT', 'POSTGRES_PASSWORD',
        'MARKET_RUNTIME_PASSWORD', 'BACKTEST_RUNTIME_PASSWORD',
        'EVALUATION_RUNTIME_PASSWORD', 'COORDINATOR_RUNTIME_PASSWORD'
    )) {
        if (-not $values.ContainsKey($required)) { throw "Missing $required in .env." }
    }
    return $values
}

New-Item -ItemType Directory -Force $artifactRoot | Out-Null
$rootPython = Ensure-Venv 'root' @('-r', (Join-Path $repoRoot 'requirements-qa.lock'))

if ($Scope -in @('Offline', 'All')) {
    $s1Python = Ensure-Venv 's1' @('-e', "$repoRoot/services/market-data[test]")
    $s2Python = Ensure-Venv 's2' @('-r', (Join-Path $repoRoot 'services/signal/requirements.lock'))
    $s3Python = Ensure-Venv 's3' @('-r', (Join-Path $repoRoot 'services/backtest/requirements.lock'))
    $s4Python = Ensure-Venv 's4' @('-r', (Join-Path $repoRoot 'services/evaluation/requirements-test.lock'))
    $coordinatorPython = Ensure-Venv 'coordinator' @(
        '-r', (Join-Path $repoRoot 'coordinator/requirements.lock'), 'pytest==9.0.2'
    )

    Invoke-QAStep 'S1 unit' $s1Python @(
        '-m', 'pytest', 'tests/test_domain.py', '-ra', '-v',
        "--junitxml=$artifactRoot/offline-s1.xml"
    ) (Join-Path $repoRoot 'services/market-data')
    Invoke-QAStep 'S2 unit and contract' $s2Python @(
        '-m', 'pytest', 'tests/unit', 'tests/contract', '-ra', '-v',
        "--junitxml=$artifactRoot/offline-s2.xml"
    ) (Join-Path $repoRoot 'services/signal')
    Invoke-QAStep 'S3 compatibility spike' $s3Python @(
        '-m', 'backtest.compatibility'
    ) (Join-Path $repoRoot 'services/backtest') @{
        PYTHONPATH = (Join-Path $repoRoot 'services/backtest/src')
    }
    Invoke-QAStep 'S3 unit and contract' $s3Python @(
        '-m', 'pytest', 'tests/unit', 'tests/contract', '-ra', '-v',
        "--junitxml=$artifactRoot/offline-s3.xml"
    ) (Join-Path $repoRoot 'services/backtest')
    Invoke-QAStep 'S4 unit and contract' $s4Python @(
        '-m', 'pytest', 'tests/unit', 'tests/contract', '-ra', '-v',
        "--junitxml=$artifactRoot/offline-s4.xml"
    ) (Join-Path $repoRoot 'services/evaluation')
    Invoke-QAStep 'Coordinator unit' $coordinatorPython @(
        '-m', 'pytest', 'tests/test_engine.py', '-ra', '-v',
        "--junitxml=$artifactRoot/offline-coordinator.xml"
    ) (Join-Path $repoRoot 'coordinator')
}

if ($Scope -in @('Database', 'All')) {
    $cfg = Read-LocalEnvironment
    $db = $cfg['POSTGRES_DB']
    $port = $cfg['POSTGRES_PORT']
    $common = @{
        MARKET_TEST_DSN = "postgresql://market_runtime:$($cfg['MARKET_RUNTIME_PASSWORD'])@127.0.0.1:$port/$db"
        COORDINATOR_TEST_DSN = "postgresql://coordinator_runtime:$($cfg['COORDINATOR_RUNTIME_PASSWORD'])@127.0.0.1:$port/$db"
        QA_ADMIN_DSN = "postgresql://postgres:$($cfg['POSTGRES_PASSWORD'])@127.0.0.1:$port/$db"
    }
    Invoke-QAStep 'S1 PostgreSQL/API integration' $rootPython @(
        '-m', 'pytest', 'services/market-data/tests/integration', '-ra', '-v',
        "--junitxml=$artifactRoot/database-s1.xml"
    ) $repoRoot $common

    $s3Python = Ensure-Venv 's3' @('-r', (Join-Path $repoRoot 'services/backtest/requirements.lock'))
    Invoke-QAStep 'S3 PostgreSQL integration' $s3Python @(
        '-m', 'pytest', 'services/backtest/tests/integration', '-ra', '-v',
        "--junitxml=$artifactRoot/database-s3.xml"
    ) $repoRoot @{
        BACKTEST_DATABASE_URL = "postgresql://backtest_runtime:$($cfg['BACKTEST_RUNTIME_PASSWORD'])@127.0.0.1:$port/$db"
        PYTHONPATH = (Join-Path $repoRoot 'services/backtest/src')
    }
    Invoke-QAStep 'Coordinator PostgreSQL integration' $rootPython @(
        '-m', 'pytest', 'coordinator/tests/integration', '-ra', '-v',
        "--junitxml=$artifactRoot/database-coordinator.xml"
    ) $repoRoot @{
        RESEARCH_TEST_DSN = "postgresql://coordinator_runtime:$($cfg['COORDINATOR_RUNTIME_PASSWORD'])@127.0.0.1:$port/$db"
        PYTHONPATH = (Join-Path $repoRoot 'coordinator/src')
    }
    Invoke-QAStep 'Published SQL contracts' $rootPython @(
        '-m', 'pytest', 'tests/integration', '-ra', '-v',
        "--junitxml=$artifactRoot/database-contracts.xml"
    ) $repoRoot @{ QA_ADMIN_DSN = $common['QA_ADMIN_DSN'] }
}

if ($Scope -in @('E2E', 'All')) {
    $cfg = Read-LocalEnvironment
    $db = $cfg['POSTGRES_DB']
    $port = $cfg['POSTGRES_PORT']
    Invoke-QAStep 'Golden pipeline and Coordinator workflow' $rootPython @(
        '-m', 'pytest', 'tests/e2e', '-ra', '-v',
        "--junitxml=$artifactRoot/e2e.xml"
    ) $repoRoot @{
        E2E_READER_DSN = "postgresql://evaluation_runtime:$($cfg['EVALUATION_RUNTIME_PASSWORD'])@127.0.0.1:$port/$db"
        RESEARCH_TEST_DSN = "postgresql://coordinator_runtime:$($cfg['COORDINATOR_RUNTIME_PASSWORD'])@127.0.0.1:$port/$db"
        PYTHONPATH = (Join-Path $repoRoot 'coordinator/src')
    }
}

if ($IncludeDisposable) {
    if (-not $env:SIGNAL_TEST_RUNTIME_DSN -or -not $env:SIGNAL_TEST_CONSUMER_DSN -or -not $env:EVALUATION_TEST_ADMIN_DSN) {
        throw 'Disposable suites require SIGNAL_TEST_RUNTIME_DSN, SIGNAL_TEST_CONSUMER_DSN, and EVALUATION_TEST_ADMIN_DSN for dedicated fresh databases.'
    }
    $s2Python = Ensure-Venv 's2' @('-r', (Join-Path $repoRoot 'services/signal/requirements.lock'))
    $s4Python = Ensure-Venv 's4' @('-r', (Join-Path $repoRoot 'services/evaluation/requirements-test.lock'))
    Invoke-QAStep 'S2 disposable PostgreSQL' $s2Python @(
        '-m', 'pytest', 'tests/integration', '-ra', '-v',
        "--junitxml=$artifactRoot/disposable-s2.xml"
    ) (Join-Path $repoRoot 'services/signal')
    Invoke-QAStep 'S4 disposable PostgreSQL' $s4Python @(
        '-m', 'pytest', 'tests/integration', '-ra', '-v',
        "--junitxml=$artifactRoot/disposable-s4.xml"
    ) (Join-Path $repoRoot 'services/evaluation')
}

if ($failures.Count -gt 0) {
    Write-Error ("QA failures: " + ($failures -join ', '))
    exit 1
}
Write-Host "`nAll requested QA steps passed. Evidence: $artifactRoot"
